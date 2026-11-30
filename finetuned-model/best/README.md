# EnQW 能源市场微调模型

EnQW 在 Qwen3.5-9B 上完成了能源价格预测、数值计算、情景分析和问答的监督微调。训练在第 32,734 步完成，发布权重来自验证损失最低的第 20,200 步，也是本地能源研究台使用的检查点。

| 文件 | 用途 |
| --- | --- |
| `adapter_model.safetensors` 和 `adapter_config.json` | PEFT LoRA 适配器和加载配置 |
| `gguf/energy-lora-20200-17bffc281a.gguf` | llama.cpp 所用的同一适配器 |
| `selection.json` 和 `evaluation.json` | 检查点选择及分任务验证结果 |
| `model-manifest.json` | 基座下载地址、版本信息和文件 SHA-256 |

验证损失为 0.454210。它是四类任务的等权平均 token 负对数似然，用于挑选检查点。日频预测的价格误差需使用实际行情评估。

## 本地加载

通过 PEFT 使用时，将本目录的适配器加载到 [Qwen3.5-9B](https://huggingface.co/Qwen/Qwen3.5-9B)。通过 [llama.cpp b12774](https://github.com/ggml-org/llama.cpp/releases/tag/b12774) 使用时，先从 [固定版本的 GGUF 文件](https://huggingface.co/lmstudio-community/Qwen3.5-9B-GGUF/resolve/1379f25c6b505a3fc737bd7818cb09389cf807c1/Qwen3.5-9B-Q4_K_M.gguf) 下载基座，再在本目录运行下列命令。

~~~powershell
llama-server -m .\Qwen3.5-9B-Q4_K_M.gguf --lora .\gguf\energy-lora-20200-17bffc281a.gguf --host 127.0.0.1 --port 8066 --reasoning off
~~~

基座来源及 Apache-2.0 许可见 [Qwen3.5-9B 模型仓库](https://huggingface.co/Qwen/Qwen3.5-9B)。训练使用 [固定版本的文本 NF4 基座](https://huggingface.co/techwithsergiu/Qwen3.5-text-9B-bnb-4bit/tree/220c703421073067939e7ad5cd733b5a85e07118)。
