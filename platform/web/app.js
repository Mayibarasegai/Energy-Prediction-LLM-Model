import {PriceChart, curveData} from "/chart.js";
import {applyLanguage, datetime, isEnglish, marketName, number, source, t, unitName} from "/i18n.js";

const $ = id => document.getElementById(id);
const chart = new PriceChart($("plot"));
const algorithms = {enqw_daily:"EnQW", ridge:"岭回归", damped_trend:"阻尼趋势", enqw:"EnQW"};
const dailyAlgorithms = ["enqw_daily","ridge","damped_trend"];
const dailyMode = () => state.algorithm !== "enqw";
const modePrompts = {
  chat: [["解读当前预测", "解读当前价格预测。用简短结论说明模型方向、数据截止日期和应观察的两个市场信号。"],
         ["检查预测风险", "根据最新可用数据，说明哪些市场变化会导致当前预测偏离。"]],
  scenario: [["供应扰动", "假设主要产区的供应暂时减少，解释当前市场的价格反应路径。列出假设、可能方向和可以验证的指标。"],
             ["需求回落", "假设下游需求减弱而供应保持不变，分析所选品种的价格传导，并说明哪条观测会推翻这个判断。"]],
};
const state = {catalog:[], selected:null, algorithm:"enqw", preferredDaily:"enqw_daily", origin:null, horizon:4, days:366, frame:null, prediction:null,
  model:null, revision:0, dataRevision:null, sync:null, zoom:false, pendingForecast:null, forecastError:null, marketError:null, messages:[], uploads:[],
  sending:false, uploading:false, mode:"chat", display:{history:true,forecast:true,realized:false}};

function element(tag, css, text) {
  const x = document.createElement(tag);
  if (css) x.className = css;
  if (text !== undefined) x.textContent = text;
  return x;
}

function icon(id) {
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns,"svg"), use = document.createElementNS(ns,"use");
  svg.setAttribute("aria-hidden","true");
  use.setAttribute("href","#i-"+id);
  svg.append(use);
  return svg;
}

function button(css, text, action) {
  const node = element("button",css,text);
  node.type = "button";
  node.onclick = action;
  return node;
}

async function api(url, body, signal) {
  const response = await fetch(url, body === undefined ? {signal} : {
    method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify(body), signal,
  });
  const result = await response.json();
  if (!response.ok) {
    const error = new Error(result.error || t("请求失败"));
    error.code = result.code;
    throw error;
  }
  return result;
}

const unitPeriod = item => t(item.frequency === "monthly" ? "月" : "周");
const frequency = item => t(item.frequency === "daily" ? "日度" : item.frequency === "monthly" ? "月度" : "周度");
const errorText = error => error.code === "data_updated" ? t("数据版本已更新，请重新提交问题。") :
  isEnglish() && /[㐀-鿿]/.test(error.message) ? t("请求失败，请重试。") : error.message;
const priceText = x => typeof x==="number" && Number.isFinite(x) ? number(x, {maximumFractionDigits:3}) : "—";
const changeText = x => typeof x==="number" && Number.isFinite(x) ? `${x>0?"+":""}${x.toFixed(2)}%` : "—";
const delta = (newPrice, oldPrice) => oldPrice ? 100*(newPrice-oldPrice)/Math.abs(oldPrice) : null;
const trend = x => x > 0 ? "positive" : x < 0 ? "negative" : "";
const context = () => ({series:state.selected.id, origin:dailyMode() ? state.origin : state.frame?.origin || state.origin,
  frequency:dailyMode() ? "daily" : state.selected.frequency, algorithm:state.algorithm,
  horizon:state.horizon, data_revision:state.frame?.data_revision});

function setTrend(id, value) {
  const node = $(id);
  node.classList.toggle("positive",value>0);
  node.classList.toggle("negative",value<0);
}

function priceNote(id, unit, date) {
  const stamp=element("time",null,date);
  stamp.dateTime=date;
  $(id).replaceChildren(element("span",null,unit),element("span","metric-sep"," · "),stamp);
}

function marquee() {
  const item = state.selected;
  const list = state.catalog.filter(x=>x.featured);
  if (item && !item.featured) list.push(item);
  $("watchlist").replaceChildren(...list.map(m=>{
    const choice = button("watch-row",undefined,()=>select(m));
    choice.classList.toggle("active",m.id===item?.id);
    if (m.id===item?.id) choice.setAttribute("aria-current","true");
    const label=element("span","watch-text"), quote=element("span","watch-quote");
    label.append(element("strong",null,marketName(m)),element("small",null,m.symbol));
    quote.append(element("strong",null,priceText(m.price)),element("small",trend(m.change),changeText(m.change)));
    choice.append(label,quote);
    choice.title = `${marketName(m)} · ${source(m.source_name)} · ${unitName(m)} · ${m.published}`;
    return choice;
  }));
}

function catalog() {
  const key=$("market-search").value.trim().toLowerCase();
  const visible=state.catalog.filter(m=>[marketName(m,false),marketName(m,true),m.symbol,m.sector,m.name,m.source_name,m.id].some(value=>value.toLowerCase().includes(key)));
  $("catalog-results").replaceChildren(...(visible.length ? visible.map(m=>{
    const row=button("catalog-row",undefined,()=>{ $("catalog-dialog").close(); select(m); });
    row.classList.toggle("active",m.id===state.selected?.id);
    const name=element("span",null,marketName(m));
    name.append(element("small",null,`${m.symbol}  ·  ${source(m.source_name)}  ·  ${frequency(m)}`));
    row.append(name,element("span",null,priceText(m.price)));
    return row;
  }) : [element("p","muted compact",t("没有找到该品种。"))]));
}

function showCatalog() {
  $("market-search").value="";
  catalog();
  $("catalog-dialog").showModal();
  $("market-search").focus();
}

function select(m) {
  if (state.selected?.id===m.id) return;
  state.selected=m;
  state.frame=null;
  state.zoom=Boolean(m.daily);
  chooseModel(m.daily ? state.preferredDaily : "enqw");
  marquee();
}

function chooseModel(algorithm) {
  const sameFrequency = dailyMode() && algorithm !== "enqw" && state.frame?.frequency === "daily";
  state.algorithm=algorithm;
  $("model-select").value=algorithm;
  if (dailyMode()) state.preferredDaily=algorithm;
  if (sameFrequency) {
    state.forecastError=null;
    selectDailyPath();
    updateMarket();
    runForecast();
    return;
  }
  state.origin=null;
  state.horizon=dailyMode()?10:state.selected.frequency==="monthly"?3:4;
  state.display.realized=false;
  loadMarket();
}

function selectDailyPath() {
  const path=state.frame.predictions[state.algorithm];
  state.prediction=path?.length===state.frame.horizon ? {path, algorithm:state.algorithm,
    generated_at:state.frame.prediction_generated_at?.[state.algorithm]} : null;
}

function status(model) {
  const node=$("model-status");
  const labels = {ready:"EnQW 在线", starting:"正在加载 EnQW", failed:"EnQW 暂不可用"};
  node.className="status "+model.state;
  const detail=element("i");
  node.replaceChildren(detail,document.createTextNode(t(labels[model.state] || labels.starting)));
  node.title=model.state==="ready" ? `EnQW · ${t("检查点 {0}",number(model.model.step))}` : model.detail||"";
  $("assistant-model").textContent = model.model ? `${t("EnQW · LoRA {0} 步",number(model.model.step))}` : t("EnQW · 能源微调");
}

async function refreshStatus() {
  const previous=state.model?.state;
  try {
    state.model=await api("/api/status");
    status(state.model);
    if (state.model.state==="ready" && previous!=="ready" && state.frame) {
      state.forecastError=null;
      runForecast();
    }
    if (previous!==state.model.state) updateMarket();
  } catch (error) {
    state.model={state:"failed",detail:error.message};
    status({state:"failed",detail:error.message});
    if (previous!=="failed") updateMarket();
  }
}

let frameRequest;
async function loadMarket() {
  const revision=++state.revision;
  if (frameRequest) frameRequest.abort();
  frameRequest=new AbortController();
  state.frame=null;
  state.prediction=null;
  state.pendingForecast=null;
  state.forecastError=null;
  state.marketError=null;
  updateMarket();
  try {
    const args=new URLSearchParams(Object.entries(context()).filter(([,v])=>v!=null));
    const frame=await api("/api/market?"+args, undefined, frameRequest.signal);
    if (revision!==state.revision) return;
    frame.realized=frame.realized.filter(row=>row.date>frame.origin);
    state.frame=frame;
    if (dailyMode()) selectDailyPath();
    $("origin").value=frame.origin;
    updateMarket();
    runForecast();
  } catch(error) {
    if (revision!==state.revision || error.name==="AbortError") return;
    state.marketError=errorText(error);
    updateMarket();
  }
}

async function runForecast() {
  if (!state.frame || state.prediction || state.pendingForecast!==null ||
      !state.algorithm.startsWith("enqw") || state.model?.state!=="ready") return;
  const shot=state.revision, algorithm=state.algorithm;
  state.pendingForecast=shot;
  state.forecastError=null;
  updateMarket();
  try {
    const forecast=await api("/api/forecast",context());
    if (shot!==state.revision) return;
    if (algorithm==="enqw_daily") {
      state.frame.predictions[algorithm]=forecast.path;
      state.frame.prediction_generated_at[algorithm]=forecast.generated_at;
      state.frame.performance=forecast.performance;
    }
    if (algorithm===state.algorithm) state.prediction=forecast;
  } catch(error) {
    if (shot!==state.revision) return;
    if (error.code === "data_updated") {
      await syncData();
      return;
    }
    if (algorithm===state.algorithm) state.forecastError=errorText(error);
  } finally {
    if (shot===state.revision) {
      state.pendingForecast=null;
      updateMarket();
    }
  }
}

function updateMarket() {
  const f=state.frame, m=state.selected;
  $("export").disabled=!f;
  $("open-data").disabled=!f;
  $("analyze").disabled=!(f && state.prediction && !state.sending && state.model?.state==="ready");
  $("send").disabled=state.model?.state!=="ready" || !f || state.sending;
  $("forecast-view").disabled=!f;
  $("forecast-view").textContent=t(state.zoom ? "完整走势" : "仅看预测");
  $("forecast-view").setAttribute("aria-pressed",state.zoom);
  $("history-controls").hidden=state.zoom;
  document.querySelector('[data-line="history"]').hidden=state.zoom;
  $("forecast-note").hidden=!(f && (state.zoom || dailyMode()));
  if (!m) return;
  const controls=$("model-select");
  for (const option of controls.options) option.hidden=option.value!=="enqw" && !m.daily;
  controls.disabled=!m.daily;
  controls.value=state.algorithm;
  $("native-model").textContent=t(m.frequency==="monthly"?"EnQW · 月频":"EnQW · 周频");
  $("forecast-legend").textContent=t(algorithms[state.algorithm]);
  renderTracking(f);
  renderFreshness();
  const unit=unitPeriod(m);
  $("instrument").textContent=marketName(m);
  $("ticker").textContent=m.symbol;
  $("instrument-sub").textContent=`${frequency(f || (dailyMode()?{frequency:"daily"}:m))} · ${source(m.source_name)} · ${unitName(m)}`;
  const statusText=state.marketError || state.forecastError || (state.algorithm.startsWith("enqw") && !state.prediction && state.model?.state==="failed"?t("EnQW 暂不可用"):"");
  $("notice").hidden=!statusText;
  $("notice").textContent=statusText;
  if (!f) {
    chart.model=null;
    $("plot").replaceChildren(element("div","chart-placeholder",state.marketError || t("正在读取本地市场数据")));
    for (const id of ["current-price","target-price","target-change","insight-direction","insight-recent"]) $(id).textContent="—";
    $("current-note").textContent=t("等待历史数据");
    $("target-note").textContent=t("等待预测");
    return;
  }
  $("origin").min=dailyMode()?f.first_origin:m.first;
  $("origin").max=dailyMode()?new Date().toISOString().slice(0,10):m.latest;
  if (document.activeElement!==$("origin")) $("origin").value=f.origin;
  $("latest").hidden=!state.origin;
  if ($("horizons").dataset.signature!==f.horizons.join()+unit+state.algorithm+Number(isEnglish())) {
    $("horizons").dataset.signature=f.horizons.join()+unit+state.algorithm+Number(isEnglish());
    $("horizons").replaceChildren(...f.horizons.map(h=>{
      const node=button("",dailyMode()?t("{0} 个工作日",h):`${h} ${unit}`,()=>{
        if (h===state.horizon) return;
        state.horizon=h;
        loadMarket();
      });
      node.dataset.horizon=h;
      return node;
    }));
  }
  for (const b of $("horizons").children) b.setAttribute("aria-pressed",Number(b.dataset.horizon)===f.horizon);
  $("current-price").textContent=priceText(f.price);
  const quoteUnit=unitName(f);
  priceNote("current-note",quoteUnit,f.latest_input);
  const target=state.prediction?.path.at(-1);
  const move=target?delta(target.price,f.price):null;
  $("target-price").textContent=priceText(target?.price);
  if (target) {
    priceNote("target-note",quoteUnit,target.date);
    if (dailyMode()) $("target-note").append(element("span",null," · "+t(algorithms[state.algorithm])));
  }
  else $("target-note").textContent=state.forecastError?t("预测失败"):state.pendingForecast!==null?t("模型正在计算"):
    state.algorithm.startsWith("enqw") && state.model?.state==="starting"?t("正在加载 EnQW"):t("目标日 {0}",f.target_date);
  $("target-change").textContent=changeText(move);
  setTrend("target-change",move);
  if (!state.frame.realized.length) state.display.realized=false;
  document.querySelector('[data-line="realized"]').hidden=!state.frame.realized.length;
  $("insight-direction").textContent=move===null?"—":t(Math.abs(move)<0.05?"持平":move>0?"上涨":"回落");
  setTrend("insight-direction",move);
  $("insight-recent").textContent=changeText(f.recent_change);
  setTrend("insight-recent",f.recent_change);
  $("analysis-caption").textContent=dailyMode() ? t("输入截至 {0} · {1}",f.latest_input,t(algorithms[state.algorithm])) :
    t("预测时点 {0} · 使用滞后 {1} {2}的观测",f.origin,f.lag,unit);
  for (const b of document.querySelectorAll("[data-line]")) b.setAttribute("aria-pressed",state.display[b.dataset.line]);
  $("forecast-note").textContent = dailyMode() ? [f.origin+" → "+f.target_date,
    t("工作日逐点计算。节假日若无官方报价，该日不计入实测对比。")].join(" · ") :
    state.zoom ? [t(f.frequency==="weekly" ? "周频预测点" : "月频预测点"), f.origin+" → "+f.target_date,
      t("圆点为模型实际输出，连线用于显示趋势。")].join(" · ") : "";
  chart.draw({...f, name:marketName(m), unit:quoteUnit, algorithm_label:algorithms[state.algorithm]},
    state.prediction,state.days,state.display,state.zoom);
  if ($("data-dialog").open) renderData();
}

function reportRows() {
  const data=curveData(state.frame,state.prediction,state.days,state.zoom);
  if (!state.display.realized) data.realized=[];
  const rows = new Map();
  for (const [key, values] of Object.entries(data)) {
    for (const p of values) {
      if (!rows.has(p.date)) rows.set(p.date,{date:p.date});
      rows.get(p.date)[key]=p.price;
    }
  }
  return [...rows.values()].sort((a,b)=>a.date.localeCompare(b.date));
}

function renderData() {
  if (!state.frame) return;
  $("data-meta").textContent = `${marketName(state.selected)} · ${unitName(state.frame)} · ${t("预测时点 {0}",state.frame.origin)}`;
  $("data-source").href=state.frame.source;
  const rows=reportRows().reverse();
  $("data-rows").replaceChildren(...rows.map(row=>{
    const tr=element("tr");
    tr.append(...["date","history","forecast","realized"].map(k=>element("td",null,k==="date"?row[k]:priceText(row[k]))));
    return tr;
  }));
}

function showData() {
  if (state.frame) {
    renderData();
    $("data-dialog").showModal();
  }
}

function exportData() {
  if (!state.frame) return;
  const labels=["date","history","forecast","realized"];
  const rows=reportRows().map(row=>labels.map(k=>row[k]??"").join(","));
  const blob=new Blob(["\ufeff"+labels.join(",")+"\r\n"+rows.join("\r\n")],{type:"text/csv;charset=utf-8"});
  const url=URL.createObjectURL(blob);
  const link=element("a");
  link.download=`${state.frame.series}-${state.algorithm}-${state.frame.origin}.csv`;
  link.href=url;
  link.click();
  setTimeout(()=>URL.revokeObjectURL(url),1000);
}

function populatePresets() {
  $("presets").replaceChildren(...modePrompts[state.mode].map(([label,question])=>{
    const item=button("preset",t(label),()=>{
      if (state.mode==="chat") ask(t(question));
      else { $("question").value=t(question); $("question").focus(); }
    });
    item.append(icon("arrow"));
    return item;
  }));
}

function chatView() {
  const node=$("messages");
  $("assistant-welcome").hidden=state.messages.length>0;
  for (const item of node.querySelectorAll(".message")) item.remove();
  for (const row of state.messages) {
    const div=element("div",`message ${row.role} ${row.type||""}`);
    div.append(element("span","message-role",t(row.role==="user"?"你":row.type==="error"?"提示":"研究助手")));
    for (const [i,piece] of (row.type==="pending" ? t(row.content) : row.content).split(/\*\*([^*\n]+)\*\*/).entries()) {
      if (i%2) div.append(element("strong",null,piece));
      else div.append(document.createTextNode(piece));
    }
    node.append(div);
  }
  node.scrollTop=node.scrollHeight;
  $("clear-conversation").disabled=state.sending || !state.messages.length;
}

function setMode(mode, focus=false) {
  state.mode=mode;
  for (const tab of document.querySelectorAll("[data-mode]")) tab.setAttribute("aria-pressed",tab.dataset.mode===mode);
  for (const id of ["nav-market","nav-scenario","nav-upload"]) $(id).classList.toggle("selected",id===(mode==="scenario"?"nav-scenario":"nav-market"));
  $("question").placeholder=t(mode==="scenario"?"描述假设、变化幅度或影响范围…":"输入问题，或让模型解读附件…");
  $("assistant-welcome").querySelector("h3").textContent=t(mode==="scenario"?"从一个市场假设开始":"从当前行情开始");
  populatePresets();
  if (focus) { $("assistant").scrollIntoView({block:"nearest",behavior:"smooth"}); $("question").focus({preventScroll:true}); }
}

async function ask(value) {
  const q=String(value).trim();
  if (!q || state.sending) return;
  if (!state.frame || state.model?.state!=="ready") {
    $("attachment-status").textContent=t("本地模型就绪后即可提问。");
    return;
  }
  const {origin, series}=state.frame;
  const algorithm=state.algorithm;
  const previous=state.messages.filter(row=>!row.type && row.series===series && row.origin===origin && row.algorithm===algorithm)
      .slice(-4).map(({role,content})=>({role,content}));
  const job={...context(), lang:isEnglish()?"en":"zh", question:q, previous, attachments:state.uploads};
  state.sending=true;
  state.messages.push({role:"user",content:q,series,origin,algorithm});
  const result={role:"assistant",content:"正在读取上下文并生成分析…",type:"pending",series,origin,algorithm};
  state.messages.push(result);
  $("question").value="";
  chatView();
  updateMarket();
  try {
    const response=await api("/api/analyze",job);
    result.content=response.answer;
    delete result.type;
  } catch(error) {
    result.type="error";
    result.content=errorText(error);
  } finally {
    state.sending=false;
    chatView();
    updateMarket();
  }
}

function showAttachment(item) {
  const dlg=element("dialog","dialog");
  const header=element("div","dialog-heading"), block=element("div");
  block.append(element("h2",null,item.name),element("p","muted compact",t(item.truncated?"已提取的节选":"已提取的文字")));
  const close=button("icon-button quiet",undefined,()=>dlg.close());
  close.ariaLabel=t("关闭");
  close.append(icon("x"));
  header.append(block,close);
  dlg.append(header,element("div","preview-text",item.text));
  dlg.addEventListener("close",()=>dlg.remove(),{once:true});
  document.body.append(dlg);
  dlg.showModal();
}

function renderAttachments() {
  $("file-list").replaceChildren(...state.uploads.map((item,index)=>{
    const pill=element("div","file-pill");
    const name=button("file-open",item.name,()=>showAttachment(item));
    name.title=t(item.truncated?"预览已提取的节选":"预览附件文字");
    const remove=button("",undefined,()=>{state.uploads.splice(index,1);renderAttachments();});
    remove.ariaLabel=t("移除 {0}",item.name);
    remove.append(icon("x"));
    pill.append(name,remove);
    return pill;
  }));
}

function asBase64(file) {
  return new Promise((resolve,reject)=>{
    const reader=new FileReader();
    reader.onerror=()=>reject(new Error(t("无法读取所选文件。")));
    reader.onload=()=>resolve(reader.result.split(",",2)[1]);
    reader.readAsDataURL(file);
  });
}

async function upload(files) {
  if (state.uploading) return;
  state.uploading=true;
  $("attachment-status").textContent=t("正在提取文字…");
  try {
    for (const file of files) {
      if (state.uploads.length>=3) throw new Error(t("最多同时使用 3 个附件。"));
      if (!file.size || file.size>8*1024*1024) throw new Error(t("单个附件须在 8 MB 以内。"));
      const item=await api("/api/attachments",{name:file.name,data:await asBase64(file)});
      state.uploads.push(item);
      renderAttachments();
    }
    $("attachment-status").textContent=state.uploads.some(a=>a.truncated)?t("长文件使用文字节选，可点击文件名预览。"):t("已读取附件，可结合问题进行分析。");
  } catch(error) {
    $("attachment-status").textContent=errorText(error);
  } finally {
    state.uploading=false;
    $("files").value="";
  }
}

$("browse-catalog").onclick=showCatalog;
$("open-catalog").onclick=showCatalog;
$("mobile-catalog").onclick=showCatalog;
$("market-search").oninput=catalog;
$("open-data").onclick=showData;
$("export").onclick=exportData;
$("origin").onchange=()=>{
  if (!$("origin").value || !$("origin").checkValidity()) return;
  state.origin=$("origin").value;
  state.display.realized=false;
  loadMarket();
};
$("latest").onclick=()=>{
  state.origin=null;
  state.display.realized=false;
  loadMarket();
};
$("nav-market").onclick=()=>{
  setMode("chat");
  window.scrollTo({top:0,behavior:"smooth"});
};
$("nav-scenario").onclick=()=>setMode("scenario",true);
$("nav-upload").onclick=()=>{
  setMode("chat");
  $("assistant").scrollIntoView({block:"nearest",behavior:"smooth"});
  $("files").click();
};
for (const tab of document.querySelectorAll("[data-mode]")) tab.onclick=()=>setMode(tab.dataset.mode);
for (const b of document.querySelectorAll("[data-days]")) b.onclick=()=>{
  state.days=Number(b.dataset.days);
  for (const node of document.querySelectorAll("[data-days]")) node.setAttribute("aria-pressed",node===b);
  updateMarket();
};
for (const b of document.querySelectorAll("[data-line]")) b.onclick=()=>{
  state.display[b.dataset.line]=!state.display[b.dataset.line];
  updateMarket();
};
$("clear-conversation").onclick=()=>{state.messages=[];chatView();};
$("analyze").onclick=()=>{
  setMode("chat");
  $("assistant").scrollIntoView({block:"nearest",behavior:"smooth"});
  ask(t(modePrompts.chat[0][1]));
};
$("question-form").onsubmit=event=>{event.preventDefault();ask($("question").value);};
$("question").onkeydown=event=>{
  if (event.key==="Enter" && !event.shiftKey && !event.isComposing) {
    event.preventDefault();
    $("question-form").requestSubmit();
  }
};
$("upload").onclick=()=>$("files").click();
$("files").onchange=()=>upload($("files").files);
for (const type of ["dragover","dragleave","drop"]) $("upload").addEventListener(type,event=>{
  event.preventDefault();
  $("upload").classList.toggle("dragging",type==="dragover");
  if (type==="drop") upload(event.dataTransfer.files);
});


function renderFreshness() {
  const selected=state.selected, f=state.frame, sync=state.sync;
  const feed=sync && selected && Object.values(sync.feeds).find(item=>Boolean(item.daily)===dailyMode() && item.series.includes(selected.id));
  const published=f?.published ?? (dailyMode()?selected?.daily_latest:selected?.published);
  const outcomes={updated:"已同步",unchanged:"已检查，无新数据",failed:"同步失败，使用上次可用数据"};
  const outcome=t(sync?.running ? "正在检查" : outcomes[feed?.outcome] ?? "待检查");
  $("published-date").textContent=published ? t("最新发布期")+" "+published : "";
  $("feed-state").textContent=outcome;
  $("feed-state").classList.toggle("feed-failed",feed?.outcome==="failed" && !sync.running);
  $("refresh-data").disabled=Boolean(sync?.running || sync?.cooling_down);
  $("refresh-data").textContent=t(sync?.running ? "正在检查" : "立即检查");
  if (!$("freshness-dialog").open) return;
  $("sync-policy").textContent=t("服务运行时每 {0} 分钟检查官方数据。价格仍按数据源发布频率更新。",sync?.interval_minutes ?? "60");
  const rows=[
    ["数据源",selected ? source(selected.source_name)+" · "+frequency(f || (dailyMode()?{frequency:"daily"}:selected)) : "—"],
    ["最新发布期",published],
    ["预测时点",f ? f.origin+" · "+t(state.origin ? "历史回看" : "保持最近预测") : "—"],
    ["模型输入截至",f?.latest_input],
    ["目标价生成于",datetime(state.prediction?.generated_at)],
    ["上次检查",feed?.checked_at ? datetime(feed.checked_at)+" · "+outcome : outcome],
    ["上次成功检查",datetime(feed?.successful_at)],
  ];
  $("freshness-details").replaceChildren(...rows.flatMap(([label,value])=>[
    element("dt",null,t(label)),element("dd",null,value ?? "—"),
  ]));
}

function renderTracking(frame) {
  const scores=frame?.performance;
  $("tracking").hidden=!scores;
  if (!scores) return;
  const unit=unitName(frame);
  const lead=t("{0} 个工作日",frame.horizon);
  $("tracking-models").replaceChildren(...dailyAlgorithms.map(algorithm=>{
    const card=element("div");
    card.append(element("span",null,t(algorithms[algorithm])),
      element("strong","comparison-value",scores.count?priceText(scores.mae[algorithm])+" "+unit:"—"),
      element("small",null,scores.count?t("已配对 {0} 条实测 · {1}",scores.count,lead):t("等待目标日的官方报价")));
    return card;
  }));
  $("tracking-note").textContent=scores.count?t("首次同步到的官方报价用于评分，历史回看仅用于查看。"):
    t("平台在目标日前记录预测，三种模型都有记录时计算误差。");
  $("tracking-detail").hidden=!scores.count;
  $("tracking-rows").replaceChildren(...scores.recent.map(row=>{
    const tr=element("tr");
    tr.append(...[row.origin,row.day,priceText(row.actual),...dailyAlgorithms.map(id=>priceText(row[id]))].map(v=>element("td",null,v)));
    return tr;
  }));
}

let latestSyncRequest=Promise.resolve();
function syncData(request=false) {
  latestSyncRequest=latestSyncRequest.catch(()=>{}).then(async()=>{
    try {
      state.sync=await (request ? api("/api/refresh-data",{}) : api("/api/data-status"));
      if (state.sync.revision!==state.dataRevision) {
        const result=await api("/api/catalog");
        state.dataRevision=result.revision;
        state.catalog=result.markets;
        if (state.selected) {
          state.selected=state.catalog.find(row=>row.id===state.selected.id) ?? state.selected;
          marquee();
          if ($("catalog-dialog").open) catalog();
          await loadMarket();
        } else {
          select(state.catalog.find(row=>row.id===result.default) || state.catalog[0]);
        }
      }
      renderFreshness();
    } catch (error) {
      if (!state.selected) $("plot").replaceChildren(element("div","chart-placeholder",errorText(error)));
      if (request) $("feed-state").textContent=errorText(error);
    }
  });
  return latestSyncRequest;
}

$("language").onclick=()=>{
  applyLanguage(isEnglish()?"zh":"en");
  setMode(state.mode);
  chatView();
  renderAttachments();
  if (state.model) status(state.model);
  marquee();
  catalog();
  updateMarket();
};
$("forecast-view").onclick=()=>{
  state.zoom=!state.zoom;
  updateMarket();
};
$("model-select").onchange=event=>{
  const next=event.target.value;
  if (next!==state.algorithm) chooseModel(next);
};
$("show-freshness").onclick=()=>{
  $("freshness-dialog").showModal();
  renderFreshness();
  syncData();
};
$("refresh-data").onclick=()=>{
  $("refresh-data").disabled=true;
  syncData(true);
};

function boot() {
  applyLanguage();
  setMode(state.mode);
  chatView();
  refreshStatus();
  syncData();
  const check=setInterval(()=>{
    if (document.visibilityState==="visible" || state.model?.state!=="ready") refreshStatus();
    if (document.visibilityState==="visible") syncData();
  },3500);
  document.addEventListener("visibilitychange",()=>{
    if (document.visibilityState==="visible") syncData();
  });
  window.addEventListener("pagehide",event=>{ if (!event.persisted) clearInterval(check); },{once:true});
}
boot();
