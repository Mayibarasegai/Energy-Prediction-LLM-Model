# Energy-Prediction-LLM-Model
Energy Prediction LLM Model, with finetuned model and platform

## EnQW

[下载微调模型及加载说明](finetuned-model/best/README.md)

# 能源价格预测本地系统

图形工作台使用本项目最优 LoRA 生成预测曲线，支持历史回看、情景研判和附件问答。双击项目根目录的 `打开能源研究台.cmd` 即可启动并打开本地服务。详见 [能源研究台使用说明](platform/README.md)。

项目包含本地语言模型、带可查证标签的训练语料，以及按历史时间回测的数值预测入口。

## 本地运行

量化权重位于 `models/Qwen3.5-9B-Q4_K_M.gguf`，大小 5.63 GB。它来自 LM Studio Community 对 Qwen3.5-9B 的公开 Q4_K_M 量化，固定了发布修订版并校验 SHA-256。项目按文本推理配置，使用 llama.cpp b12774 的 Windows Vulkan 版本。默认选择这台机器的 RTX 4070 Laptop GPU，配置 4096 token 上下文和单并发。

~~~powershell
# 在项目根目录运行。第一个终端启动本地模型
.\start-model.ps1

# 第二个终端用本地数据预测 NY Harbor ULSD 现货价格
python .\scripts\forecast.py predict --horizon 4

# 可选，由本地模型解释数值预测结果
python .\scripts\forecast.py predict --horizon 4 --explain
~~~

本地服务地址为 `http://127.0.0.1:8066`，可打开自带界面，也可调用 `/v1/chat/completions`。数值接口支持 `--series` 和 `--as-of YYYY-MM-DD`。周频期限以周计，月频期限以月计。默认时点取已下载序列的最近一期，实际输入截止日另行输出。数值预测分别计算最近报价持久性、四期均值和按期限拟合的 Ridge，按验证集已记录的 MAE 选择方法，样本不足时采用持久性。模型解释独立显示。

训练完成后按验证损失选出的 EnQW 适配器位于 `finetuned-model/best`。GGUF 供本地推理。在常用的 QLoRA 训练流程中，从 Qwen 的原始 Transformers 检查点加载再进行训练量化。

- [Qwen 官方模型卡，Apache 2.0](https://huggingface.co/Qwen/Qwen3.5-9B)
- [GGUF 发布仓库](https://huggingface.co/lmstudio-community/Qwen3.5-9B-GGUF/tree/1379f25c6b505a3fc737bd7818cb09389cf807c1)
- [llama.cpp b12774](https://github.com/ggml-org/llama.cpp/releases/tag/b12774)

## 语料

`data/corpus/` 包含 100,000 条去重的 SFT JSONL 样本，每条有 `messages`、`task` 和 `metadata`。训练程序应使用 `messages` 渲染提示和监督输出。审计字段 `metadata.target` 以及助理消息中的真实标签只用于构建监督目标或计算误差，推理时只能把用户消息传给模型。

| 类型 | 条数 | 内容 |
| --- | ---: | --- |
| 实测价格预测 | 42,000 | 47 条周频或月频价格和价格指数，以后续实际观测为标签，覆盖近远期预测 |
| 数值计算 | 31,135 | 23,000 条历史观测计算，另有 8,135 条带报表证据的 FinQA |
| 情景解析 | 15,000 | 12 类设定参数的情景，包括出口限制、炼厂停工、储备投放、燃气发电成本、裂解价差和基差对冲 |
| 问答 | 11,865 | 历史记录查证和 836 条 EIA 能源术语题 |

训练、验证、测试分别为 65,468、13,718、20,814 条。已标准化 51 条序列和 69,135 个观测，核心序列包括纽约港 ULSD、WTI、Brent、地区零售柴油和汽油、Henry Hub、国际天然气与煤炭，以及铜、黄金等商品。目录在 `data/series_catalog.json`，原始快照与来源哈希在 `data/raw/`。

真实时序任务按观测期划分，训练截至 2018 年，2019–2021 年验证，2022–2025 年测试。同一窗口的历史观测、预测时点与目标期全部属于同一划分，历史输入采用两周或两个月的保守发布滞后。回测采用当前下载的历史快照，可能包含事后修订。窗口在各自划分内有重叠，因此样本数代表任务数，独立市场事件的数量较少。2022–2024 曾在先前研究中检查过，回测报告另列 2025 年结果。FinQA 按发行方和报告年分组，使用原作者标注的证据。公开数据也可能已出现在通用模型预训练中。情景题在三份划分中使用相同的 12 类机制和不同的参数组合，用于测试同类情景的推演和计算。

- [EIA 石油现货价格](https://www.eia.gov/dnav/pet/pet_pri_spt_s1_w.htm)、[柴油与汽油零售价格](https://www.eia.gov/petroleum/gasdiesel/)、[Henry Hub](https://www.eia.gov/dnav/ng/hist/rngwhhdw.htm)、[能源词汇](https://www.eia.gov/tools/glossary/)与[内容再利用说明](https://www.eia.gov/about/copyrights_reuse.php)
- [World Bank Prospects Group，《Commodity Price Data (The Pink Sheet)》](https://www.worldbank.org/en/research/commodity-markets)，采用 2026-11-03 更新的历史月度表。[数据使用条款](https://www.worldbank.org/ext/en/legal/terms-conditions/datasets)
- [FinQA 作者发布仓库](https://github.com/czyssrs/FinQA)，固定数据版本和原仓库 MIT 许可文件已保存在项目内。底层年报的权利分别归属原发布方。

## 复现与检查

~~~powershell
python -m pip install -r requirements.txt
python .\scripts\fetch_data.py
python .\scripts\build_corpus.py
python .\scripts\verify_corpus.py
python .\scripts\forecast.py backtest
~~~

已有原始文件会复用；保留快照以复现同一划分和数据集哈希。模型或运行时缺失时，可分别运行 `python scripts/fetch_model.py model` 和 `python scripts/fetch_model.py runtime`。下载脚本支持分段续传并验证文件。

`reports/corpus_audit.json` 记录标签重算、跨划分隔离和去重审计。`reports/forecast_backtest.json` 保存各序列和期限的 MAE、RMSE 及相对持久性误差。回测的 Ridge 只在训练集拟合。在全部 7,560 条测试预测中，以持久性为 1.000，四期均值和 Ridge 的宏平均相对 MAE 分别为 1.138 和 1.018。`reports/forecast_example.json` 保存 RTX 4070 上端到端运行的纽约港柴油预测与模型解释。

## GitHub 下载与复现

`main` 包含能源研究台、训练与数据脚本、原始数据和训练语料、分析报告、部署运行文件及最优 EnQW 适配器。两份量化基座和较大的训练环境文件位于 [项目 Release](https://github.com/Mayibarasegai/Energy-Prediction-LLM-Model/releases/tag/project-2026-11-30)。

在克隆后的仓库根目录运行以下任一命令。恢复脚本会下载分卷、校验 SHA-256，并将文件恢复到项目原路径。

~~~powershell
# 仅下载启动预测平台所需的 GGUF 基座
python .\scripts\restore_release.py deployment

# 恢复两份基座和归档的训练运行环境
python .\scripts\restore_release.py all
~~~

安装 `requirements.txt` 中的 Python 依赖后，可双击 `打开能源研究台.cmd` 启动本地平台。训练基座和部署基座分别来自 [文本 NF4 版本](https://huggingface.co/techwithsergiu/Qwen3.5-text-9B-bnb-4bit/tree/220c703421073067939e7ad5cd733b5a85e07118) 和 [Q4_K_M GGUF 版本](https://huggingface.co/lmstudio-community/Qwen3.5-9B-GGUF/tree/1379f25c6b505a3fc737bd7818cb09389cf807c1)。上游许可证见 [NOTICE-BASE-MODELS.txt](NOTICE-BASE-MODELS.txt)。
