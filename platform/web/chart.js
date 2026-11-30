import {number, t} from "/i18n.js";

const NS = "http://www.w3.org/2000/svg";
const MS = 86400000;
const COLORS = {history:"#93adf5", forecast:"#63dfc0", realized:"#c4a4ef"};
const LABELS = {history:"历史观测", forecast:"模型预测", realized:"事后实测"};

function svgElement(tag, attrs = {}, text) {
  const node = document.createElementNS(NS, tag);
  for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, value);
  if (text !== undefined) node.textContent = text;
  return node;
}

function amount(value, decimals=3) {
  return number(value, {maximumFractionDigits:Math.max(3, Math.min(8, decimals))});
}

function niceTicks(min, max) {
  const step = (max-min) / 5;
  const scale = 10 ** Math.floor(Math.log10(step));
  const size = [1, 2, 2.5, 5, 10].find(x => x * scale >= step) * scale;
  const low = Math.floor(min/size)*size;
  const high = Math.ceil(max/size)*size;
  const ticks = Array.from({length:Math.round((high-low)/size)+1}, (_,i) => low+i*size);
  return {low, high, ticks, decimals:Math.max(0, 1-Math.floor(Math.log10(size)))};
}

function linePath(values, x, y) {
  let open = false;
  return values.map(row => {
    if (!Number.isFinite(row.price)) {
      open = false;
      return "";
    }
    const point = (open ? "L" : "M") + x(row.date).toFixed(2) + "," + y(row.price).toFixed(2);
    open = true;
    return point;
  }).join(" ");
}

export function curveData(frame, prediction, days, zoom=false) {
  const start = Date.parse(frame.latest_input) - days * MS;
  return {
    history: zoom ? [] : frame.history.filter(row => Date.parse(row.date) >= start),
    forecast: prediction?.path || [],
    realized: frame.realized,
  };
}

export class PriceChart {
  constructor(container) {
    this.container = container;
    this.model = null;
    this.beforeWidth = 0;
    const resize = new ResizeObserver(() => {
      if (Math.abs(this.beforeWidth - this.container.clientWidth) >= 1 && this.model) {
        this.draw(...this.model);
      }
    });
    resize.observe(container);
  }

  draw(frame, prediction, days, visible, zoom) {
    this.model = [frame, prediction, days, visible, zoom];
    const box = this.container;
    const width = box.clientWidth;
    const height = box.clientHeight;
    this.beforeWidth = width;
    if (width < 220 || height < 120) return;
    const curves = curveData(frame, prediction, days, zoom);
    const enabled = Object.keys(curves).filter(id => visible[id] && (!zoom || id !== "history"));
    const numbers = enabled.flatMap(id => curves[id].map(point => point.price)).filter(Number.isFinite);
    const values = numbers.length ? numbers : [frame.price];
    const min = Math.min(...values), max = Math.max(...values);
    const margin = min === max ? Math.max(Math.abs(min)*0.045,0.02) : (max-min)*0.09;
    const {low, high, ticks, decimals} = niceTicks(min-margin, max+margin);
    const edge = {left:9, top:34, right:width-65, bottom:height-25};
    const start = Date.parse(zoom ? frame.origin : curves.history[0].date);
    const end = Date.parse(frame.target_date);
    const x = value => edge.left+(Date.parse(value)-start)/(end-start)*(edge.right-edge.left);
    const y = value => edge.bottom-(value-low)/(high-low)*(edge.bottom-edge.top);
    const svg = svgElement("svg", {viewBox:`0 0 ${width} ${height}`, tabindex:0,
      role:"img", "aria-label":t("{0}的价格图。用方向键查看日期。",frame.name)});
    svg.append(svgElement("title", {}, t("价格走势（{0}）",frame.unit)));
    const origin = x(frame.origin);
    svg.append(svgElement("rect", {x:origin,y:edge.top-12,width:Math.max(edge.right-origin,0),height:edge.bottom-edge.top+12,fill:"#1c3737","fill-opacity":.51}));
    for (const value of ticks) {
      const yy = y(value);
      svg.append(svgElement("line",{x1:edge.left,x2:edge.right,y1:yy,y2:yy,class:"tick"}),
                 svgElement("text",{x:edge.right+7,y:yy+3},amount(Math.abs(value)<1e-10?0:value, decimals)));
    }
    svg.append(svgElement("text",{x:edge.left,y:16,class:"axis-unit"},frame.unit),
               svgElement("line",{x1:origin,x2:origin,y1:edge.top-12,y2:edge.bottom,class:"divider"}));
    const zone = edge.right-origin;
    if (zone > 95 && !zoom) svg.append(svgElement("text",{x:origin+6,y:edge.top-16,class:"zone-label"},t("预测区")));
    const timeSteps = width < 460 ? 4 : 6;
    let timeTicks = Array.from({length:timeSteps}, (_, i) =>
      new Date(start+(end-start)*i/(timeSteps-1)).toISOString().slice(0,10));
    if (zoom) {
      // Keep the axis tied to model target dates and omit labels that would overlap.
      timeTicks = [frame.origin];
      for (const {date} of curves.forecast) {
        if (date !== frame.target_date && x(date)-x(timeTicks.at(-1)) >= 53 &&
            x(frame.target_date)-x(date) >= 58) timeTicks.push(date);
      }
      timeTicks.push(frame.target_date);
    }
    timeTicks.forEach((date, i) => {
      const label = !zoom && days > 370 ? date.slice(0,7) : date.slice(5).replace("-","/");
      if (zoom) svg.append(svgElement("line",{x1:x(date),x2:x(date),y1:edge.top,y2:edge.bottom,class:"time-tick"}));
      svg.append(svgElement("text",{x:x(date),y:edge.bottom+17,
        "text-anchor":i===0?"start":i===timeTicks.length-1?"end":"middle"},label));
    });
    for (const id of ["history", "realized", "forecast"]) {
      if (!enabled.includes(id)) continue;
      svg.append(svgElement("path",{d:linePath(curves[id],x,y),class:`series ${id}${id==="forecast" && frame.frequency==="daily" ? " daily" : ""}`}));
      if (id !== "history") {
        for (const row of curves[id]) {
          if (Number.isFinite(row.price)) svg.append(svgElement("circle",{cx:x(row.date),cy:y(row.price),r:id==="forecast"?(frame.frequency==="daily"?3.2:4.5):2.5,
            class:id==="forecast"?"forecast-dot":"",fill:COLORS[id]}));
        }
      }
    }
    if (enabled.includes("history")) svg.append(svgElement("circle",{cx:x(frame.latest_input),cy:y(frame.price),r:4,class:"cutoff-dot"}));
    if (!numbers.length) {
      svg.append(svgElement("text",{x:width/2,y:height/2,"text-anchor":"middle"},t(enabled.length ? "该曲线暂无数据" : "请至少启用一条有效曲线")));
    }
    const cursor = svgElement("g",{"aria-hidden":true,visibility:"hidden"});
    svg.append(cursor);
    const tip = document.createElement("div");
    tip.className = "tooltip";
    tip.hidden = true;
    tip.setAttribute("aria-hidden","true");
    const live = document.createElement("div");
    live.className = "visually-hidden";
    live.setAttribute("aria-live","polite");
    box.replaceChildren(svg, tip, live);
    const overlay = new Map();
    for (const id of enabled) {
      for (const p of curves[id].filter(row => Number.isFinite(row.price))) {
        if (!overlay.has(p.date)) overlay.set(p.date,[]);
        overlay.get(p.date).push({id, price:p.price});
      }
    }
    const dates = [...overlay.keys()].sort();
    let active = -1;
    const hide = () => { cursor.setAttribute("visibility","hidden"); tip.hidden=true; live.textContent=""; };
    const show = (index, announce) => {
      if (!dates.length) return;
      active = Math.min(Math.max(index,0),dates.length-1);
      const date = dates[active], xx = x(date), points = overlay.get(date);
      cursor.replaceChildren(svgElement("line",{x1:xx,x2:xx,y1:edge.top,y2:edge.bottom,class:"cursor"}));
      const title = document.createElement("strong");
      title.textContent = date;
      tip.replaceChildren(title);
      for (const point of points) {
        cursor.append(svgElement("circle",{cx:xx,cy:y(point.price),r:4.2,fill:COLORS[point.id],class:"cursor-dot"}));
        const row = document.createElement("span");
        row.textContent = `${t(point.id==="forecast" ? frame.algorithm_label ?? LABELS.forecast : LABELS[point.id])}  ${amount(point.price, decimals)}`;
        tip.append(row);
      }
      cursor.setAttribute("visibility","visible");
      tip.hidden = false;
      const near = xx + 9;
      tip.style.left = (near + tip.offsetWidth + 8 > width ? Math.max(0, xx-tip.offsetWidth-8) : near) + "px";
      tip.style.top = Math.min(height-tip.offsetHeight-22, Math.max(18,y(points[0].price)-tip.offsetHeight/2))+"px";
      if (announce) live.textContent = `${date}，${points.map(p=>t(p.id==="forecast" ? frame.algorithm_label ?? LABELS.forecast : LABELS[p.id])+" "+amount(p.price, decimals)).join(", ")}`;
    };
    const nearest = offset => dates.reduce((best, date, i) => Math.abs(x(date)-offset)<Math.abs(x(dates[best])-offset)?i:best,0);
    const point = evt => { if (dates.length) show(nearest(evt.clientX-svg.getBoundingClientRect().left),false); };
    svg.addEventListener("pointermove",point);
    svg.addEventListener("pointerdown",point);
    svg.addEventListener("pointerleave", () => { if (document.activeElement !== svg) hide(); });
    svg.addEventListener("focus",()=>{ if (dates.length) show(active<0?nearest(x(frame.latest_input)):active,true); });
    svg.addEventListener("blur",hide);
    svg.addEventListener("keydown",ev=>{
      if (ev.key === "Escape") hide();
      if (!["ArrowLeft","ArrowRight","Home","End"].includes(ev.key)) return;
      ev.preventDefault();
      show(ev.key==="Home"?0:ev.key==="End"?dates.length-1:active+(ev.key==="ArrowLeft"?-1:1),true);
    });
  }
}
