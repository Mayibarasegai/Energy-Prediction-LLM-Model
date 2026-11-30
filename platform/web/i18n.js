let language = localStorage.getItem("energy-desk-language") === "en" ? "en" : "zh";
const english = {
  "预测模型":"Forecast model",
  "岭回归 · 日频":"Ridge regression · Daily",
  "阻尼趋势 · 日频":"Damped trend · Daily",
  "EnQW · 日频":"EnQW · Daily",
  "EnQW · 原频率":"EnQW · Original frequency",
  "EnQW · 周频":"EnQW · Weekly","EnQW · 月频":"EnQW · Monthly","EnQW 在线":"EnQW online",
  "正在加载 EnQW":"Loading EnQW","EnQW 暂不可用":"EnQW unavailable",
  "岭回归":"Ridge regression",
  "阻尼趋势":"Damped trend",
  "原频率":"Original frequency",
  "日度":"Daily",
  "工作日":"weekdays",
  "{0} 个工作日":"{0} weekdays",
  "日频逐点预测":"One forecast per weekday",
  "工作日逐点计算。节假日若无官方报价，该日不计入实测对比。":"Each weekday is estimated separately. Dates without an official quote are excluded from scoring.",
  "实测跟踪":"Live forecast performance",
  "三种模型使用同一批目标日评分。MAE 为平均绝对误差，越低越好。":"All three models are scored on the same target dates. Lower mean absolute error (MAE) is better.",
  "已配对 {0} 条实测 · {1}":"{0} matched observations · {1}",
  "等待目标日的官方报价":"Awaiting published target-day prices",
  "平台在目标日前记录预测，三种模型都有记录时计算误差。":"Forecasts are saved ahead of time. Scores use dates with records from all three models.",
  "目标日":"Target date",
  "实测价":"Actual",
  "平均绝对误差":"Mean absolute error",
  "当前预测模型":"Selected model",
  "输入截至 {0} · {1}":"Inputs through {0} · {1}",
  "目标日 {0} · {1}":"Target {0} · {1}",
  "工作日自适应横轴":"Weekday forecast timeline",
  "首次同步到的官方报价用于评分，历史回看仅用于查看。":"Scores use the first official quote synced by the desk. Historical previews are for exploration.",
  "查看近期配对":"View recent matches",
  "预测发出日":"Forecast issued",
  "解读当前价格预测。用简短结论说明模型方向、数据截止日期和应观察的两个市场信号。":"Explain the current price forecast, the input cutoff and two market signals to watch.",
  "检查预测风险":"Check forecast risks",
  "根据最新可用数据，说明哪些市场变化会导致当前预测偏离。":"Use the latest available inputs to explain what market changes could invalidate this forecast.",

  "能源研究台":"Energy Desk","市场预测":"Market Forecast","情景研判":"Scenario Analysis","附件问答":"Ask with Files",
  "市场自选":"Watchlist","浏览全部品种":"Browse all markets","本地历史数据":"Historical data","EIA · 世界银行":"EIA · World Bank",
  "研究工作台":"Research Desk","加载本地模型":"Loading local model","导出 CSV":"Export CSV","切换品种":"Switch market",
  "能源品种与导航":"Markets and navigation","功能":"Navigation","价格概览":"Price overview","模型输入截止价":"Last model input price",
  "等待历史数据":"Waiting for market data","模型目标价":"Model target price","等待预测":"Waiting for forecast","较输入截止价":"vs. last model input",
  "目标价变化幅度":"Target price change","市场价格":"Market price","历史与预测路径":"History and forecasts",
  "图表的历史时间范围":"Chart history range","3 月":"3M","6 月":"6M","1 年":"1Y","3 年":"3Y","预测期限":"Horizon",
  "预测时点":"Forecast origin","回到最新":"Use latest","日期会匹配到不晚于选择日期的可用观测期。":"The latest eligible observation on or before the selected date is used.",
  "时间序列图":"Time-series chart","正在读取本地市场数据":"Loading local market data","曲线显示选项":"Chart series",
  "历史观测":"Observed price","模型预测":"Model forecast","统计基准":"Statistical baseline","事后实测":"Subsequent actuals","查看数据":"View data",
  "分析与判断":"Analysis","以当前预测时点的可用数据为准":"Based on observations available at the forecast origin","用模型解读":"Ask the model",
  "预期方向":"Expected direction","目标价相对输入截止价":"Target vs. last model input","模型目标价 − 统计基准价":"Model target − baseline",
  "同一目标日":"Same target date","近期变化":"Recent movement","最近四期累计变化":"Change over the last four periods",
  "研究助手":"Research Assistant","EnQW · 能源微调":"EnQW · Energy fine-tune","清空对话":"Clear conversation","研究模式":"Research mode",
  "市场问答":"Market Q&A","从当前行情开始":"Start with this market","可结合所选市场、预测曲线和附件生成分析。":"Analyze the selected market, forecast and attachments.",
  "添加研究附件":"Add research files","拖放或点击 · PDF / Word / Excel / 文本":"Drop or select · PDF / Word / Excel / Text",
  "向研究助手提问":"Ask the research assistant","输入问题，或描述你要分析的情景…":"Ask a question or describe a scenario…","发送问题":"Send question",
  "切换市场":"Switch market","搜索品种、代码或数据源":"Search by market, symbol or source","关闭":"Close","如：原油、柴油、WTI":"E.g. crude oil, diesel, WTI",
  "搜索品种":"Search markets","曲线数据":"Chart data","日期":"Date","查看原始数据":"View source data",
  "周度":"Weekly","月度":"Monthly","周":"wk","月":"mo","世界银行":"World Bank","没有找到该品种。":"No matching markets.",
  "本地微调模型在线":"Fine-tuned model online","正在加载本地模型":"Loading local model","本地模型暂不可用":"Local model unavailable",
  "检查点 {0}":"Checkpoint {0}","EnQW · LoRA {0} 步":"EnQW · LoRA step {0}",
  "预测失败":"Forecast failed","模型正在计算":"Generating forecast","目标日 {0}":"Target {0}",
  "持平":"Flat","上涨":"Up","回落":"Down","预测时点 {0} · 使用滞后 {1} {2}的观测":"Origin {0} · Observations lagged by {1} {2}",
  "预测时点 {0}":"Forecast origin {0}","你":"You","提示":"Notice",
  "描述假设、变化幅度或影响范围…":"Describe the assumptions, magnitude or scope…","输入问题，或让模型解读附件…":"Ask a question or analyze an attachment…",
  "从一个市场假设开始":"Start with a market assumption","本地模型就绪后即可提问。":"Questions are available once the local model is ready.",
  "正在读取上下文并生成分析…":"Reading context and generating analysis…","已提取的节选":"Extracted excerpt","已提取的文字":"Extracted text",
  "预览已提取的节选":"Preview extracted excerpt","预览附件文字":"Preview extracted text","移除 {0}":"Remove {0}",
  "无法读取所选文件。":"Unable to read the selected file.","正在提取文字…":"Extracting text…","最多同时使用 3 个附件。":"Up to three attachments are supported.",
  "单个附件须在 8 MB 以内。":"Each attachment must be under 8 MB.","长文件使用文字节选，可点击文件名预览。":"Long files are excerpted. Select a file to preview the text.",
  "已读取附件，可结合问题进行分析。":"Files are ready to reference in your question.","请求失败":"Request failed","请求失败，请重试。":"Request failed. Please try again.",
  "价格走势（{0}）":"Price chart ({0})","{0}的价格图。用方向键查看日期。":"{0} price chart. Use the arrow keys to browse dates.",
  "预测区":"Forecast window","请至少启用一条有效曲线":"Enable a series with available data.","该曲线暂无数据":"No data for the selected series.",
  "仅看预测":"Forecast only","完整走势":"Full chart","周频预测点":"Weekly forecast points","月频预测点":"Monthly forecast points",
  "圆点为模型实际输出，连线用于显示趋势。":"Dots are model outputs. Lines connect them to show the trend.",
  "基准说明":"About the baseline","最近一期价格（持久性）":"Last price (persistence)","四期均价":"Four-period average","岭回归":"Ridge regression",
  "把模型输入截止期的价格作为目标期估计。":"Uses the most recent model input price as the estimate.",
  "取模型输入中最近四期价格的算术平均。":"Takes the arithmetic mean of the final four model inputs.",
  "用可用历史拟合价格变化，使用最近价格、历史变动和季节特征。":"Fits price changes from available history using recent prices, past changes and seasonality.",
  "每个品种、每个期限可选不同方法。2019–2021 年验证集平均绝对误差最小的方法作为对照。":"Each market and horizon can use a different method. The lowest mean absolute error on the 2019–2021 validation set determines the comparison method.",
  "早于 2022 年或验证样本不足时，使用最近一期价格。":"Forecast origins before 2022 and insufficient validation samples use the last price.",
  "基准是用相同输入截止规则计算的同日价格估计。差值 = 模型目标价 − 统计基准价，单位与报价相同。正值表示模型估计更高。":"The baseline estimates the price on the same target date using the same input cutoff. Difference = model target − baseline, in the quoted unit. Positive means the model estimate is higher.",
  "{0} · 基准价 {1} {2}":"{0} · Baseline {1} {2}","{0} 个验证样本 · MAE {1} {2}":"{0} validation samples · MAE {1} {2}",
  "数据更新":"Data updates","立即检查":"Check now","正在检查":"Checking","最新发布期":"Latest published period","模型输入截至":"Model input cutoff",
  "上次检查":"Last checked","上次成功检查":"Last successful check","目标价生成于":"Target generated","数据源":"Source","待检查":"Not checked yet",
  "已同步":"Updated","已检查，无新数据":"Checked · no changes","同步失败，使用上次可用数据":"Sync failed · using the last available data",
  "服务运行时每 {0} 分钟检查官方数据。价格仍按数据源发布频率更新。":"Official data is checked every {0} minutes while the service is running. Prices follow the source's publication schedule.",
  "保持最近预测":"Following latest","历史回看":"Historical view","数据版本已更新，请重新提交问题。":"Market data changed. Please submit your question again.",
  "解读当前预测":"Explain this forecast","与统计基准比较":"Compare with the baseline","供应扰动":"Supply disruption","需求回落":"Demand slowdown",
  "解读当前价格预测。用简短结论说明模型方向，与统计基准的差异，以及应观察的两个市场信号。":"Explain the current price forecast, including direction, the baseline comparison and two market signals to watch.",
  "比较模型预测与同期限统计基准。用当前数据解释差异，并说明数据能够支持的判断。":"Compare the model and statistical baseline for the same horizon. Explain the gap and what the available evidence supports.",
  "假设主要产区的供应暂时减少，解释当前市场的价格反应路径。列出假设、可能方向和可以验证的指标。":"Assume a temporary supply loss in the main producing region. Explain how prices could respond, the assumptions and indicators to check.",
  "假设下游需求减弱而供应保持不变，分析所选品种的价格传导，并说明哪条观测会推翻这个判断。":"Assume weaker downstream demand with unchanged supply. Explain how prices could respond and what evidence would overturn your conclusion.",
};
const shortEnglish = {
  EER_EPD2DXL0_PF4_Y35NY_DPG:"New York Harbor ULSD", RWTC:"WTI Crude", RBRTE:"Brent Crude",
  RNGWHHD:"Henry Hub Natural Gas", EMD_EPD2D_PTE_NUS_DPG:"U.S. Retail Diesel",
  WB_COAL_AUSTRALIAN:"Australian Thermal Coal", WB_COPPER:"Copper",
};
const chinese = {
  EER_EPD2DC_PF4_Y05LA_DPG:"洛杉矶低硫柴油现货", EER_EPD2DXL0_PF4_RGC_DPG:"美国墨西哥湾沿岸低硫柴油现货",
  EER_EPD2F_PF4_Y35NY_DPG:"纽约港取暖油现货", EER_EPJK_PF4_RGC_DPG:"美国墨西哥湾沿岸航空煤油现货",
  EER_EPLLPA_PF4_Y44MB_DPG:"蒙特贝尔维尤丙烷现货", EER_EPMRR_PF4_Y05LA_DPG:"洛杉矶改质汽油现货",
  EER_EPMRU_PF4_RGC_DPG:"美国墨西哥湾沿岸普通汽油现货", EER_EPMRU_PF4_Y35NY_DPG:"纽约港普通汽油现货",
  WB_ALUMINUM:"国际铝价", WB_COAL_SOUTH_AFRICAN:"南非动力煤", WB_CRUDE_OIL_AVERAGE:"国际原油均价",
  WB_CRUDE_OIL_BRENT:"布伦特原油月均价", WB_CRUDE_OIL_DUBAI:"迪拜原油", WB_CRUDE_OIL_WTI:"WTI 原油月均价",
  WB_GOLD:"国际金价", WB_IRON_ORE_CFR_SPOT:"铁矿石到岸现货", WB_LIQUEFIED_NATURAL_GAS_JAPAN:"日本液化天然气",
  WB_MAIZE:"国际玉米", WB_NATURAL_GAS_EUROPE:"欧洲天然气", WB_NATURAL_GAS_INDEX:"天然气价格指数",
  WB_NATURAL_GAS_US:"美国天然气月均价", WB_SILVER:"国际银价", WB_WHEAT_US_HRW:"美国硬红冬小麦",
};
const regions = {NUS:"美国",R10:"美国东海岸",R1X:"新英格兰",R1Y:"美国中大西洋",R1Z:"美国南大西洋",
  R20:"美国中西部",R30:"美国墨西哥湾沿岸",R40:"美国落基山区",R50:"美国西海岸",R5XCA:"美国西海岸（除加州）",SCA:"加州"};
const units = {"Dollars per Gallon":"USD/gal","Dollars per Barrel":"USD/bbl","Dollars per Million Btu":"USD/MMBtu",
  "$/bbl":"USD/bbl","$/mt":"USD/t","$/mmbtu":"USD/MMBtu","$/troy oz":"USD/troy oz","$/kg":"USD/kg","$/dmtu":"USD/dmtu"};

export const isEnglish = () => language === "en";
export const locale = () => isEnglish() ? "en-US" : "zh-CN";
export const t = (key, ...values) => (isEnglish() ? english[key] ?? key : key).replace(/\{(\d+)\}/g, (_, n) => values[n] ?? "");
export const number = (x, options) => new Intl.NumberFormat(locale(), options).format(x);
export const datetime = stamp => stamp ? new Intl.DateTimeFormat(locale(), {dateStyle:"short",timeStyle:"short"}).format(new Date(stamp)) : "—";
export const source = name => name === "World Bank" ? t("世界银行") : name;
export const unitName = row => isEnglish() ? units[row.unit_en] ?? row.unit_en : row.unit === "$/dmtu" ? "美元/干吨度" : row.unit;
export function marketName(item, en = isEnglish()) {
  if (en) return shortEnglish[item.id] ?? item.name.replace(/^Weekly /, "");
  const region = item.id.match(/^(EMD|EMM).*_([^_]+)_DPG$/);
  if (!item.featured && region && regions[region[2]]) return regions[region[2]] + (region[1] === "EMD" ? "柴油零售" : "普通汽油零售");
  return chinese[item.id] ?? item.label;
}
export function applyLanguage(lang = language) {
  language = lang;
  localStorage.setItem("energy-desk-language",lang);
  document.documentElement.lang = locale();
  document.title = t("能源研究台") + " · " + t("市场预测");
  for (const el of document.querySelectorAll("[data-i18n]")) el.textContent = t(el.dataset.i18n);
  for (const attr of ["aria-label","title","placeholder"]) {
    for (const el of document.querySelectorAll(`[data-${attr}]`)) el.setAttribute(attr, t(el.getAttribute("data-"+attr)));
  }
  document.getElementById("language").textContent = isEnglish() ? "中文" : "EN";
  document.getElementById("language").ariaLabel = isEnglish() ? "切换为中文" : "Switch to English";
}
