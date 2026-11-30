# 能源语料 QLoRA 微调

在 RTX 4070 Laptop 上对 Qwen3.5-9B 文本模型进行监督微调。训练权重为 NF4 双量化版本，冻结基础参数和词嵌入，在最后一个 Transformer 层的注意力与 MLP 投影训练 LoRA 适配器。前部冻结权重按需从只读文件映射传输到 GPU，输出投影以 NF4 分片缓存在 CPU。训练损失只计算回答 token，词表分片使用同一个 softmax 归一化项。文本模型、固定修订号和校验值记录在 `base/provenance.json`。

- `微调参数.xlsx` 记录超参数和生成表格时已完成的验证结果。
- `checkpoints/checkpoint-000200/` 起每 200 个优化器步保留一份检查点。每份包含 LoRA 权重、验证结果、优化器和随机数状态。
- `best/adapter_model.safetensors` 保存目前验证表现最佳的已训练权重，`best/selection.json` 记录对应步数和分数。
- `status.json` 和 `logs/metrics.jsonl` 记录训练进度与验证历史。最佳候选按固定的 64 条验证样本评选，四种任务各 16 条。每种任务先计算回答 token 的平均负对数似然，再取四种任务的等权平均。

训练计划遍历 `../data/corpus/train.jsonl` 一次，共 65,468 条。单个微批一条样本，每两个微批更新一次，共 32,734 个优化器步。训练集、验证集会核对项目数据清单中的 SHA-256。最优权重为 PEFT 适配器，使用时与此处留存的 4 位基座一起加载。

从项目根目录运行 `./finetuned-model/launch-training.ps1` 可从最近一个完整检查点继续。已达到全部计划步数后会直接保留最终状态。启动前可用 `-Smoke` 检查前向、反向和验证。训练时可直接查看 `logs/worker.stdout.log` 与 `logs/worker.stderr.log`。

基础权重来源 [Qwen3.5-9B](https://huggingface.co/Qwen/Qwen3.5-9B) · [用于训练的文本 NF4 检查点](https://huggingface.co/techwithsergiu/Qwen3.5-text-9B-bnb-4bit/tree/220c703421073067939e7ad5cd733b5a85e07118)
