import fs from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { Workbook, SpreadsheetFile } from "@oai/artifact-tool";

const root = path.dirname(path.dirname(fileURLToPath(import.meta.url)));
const parameters = await fs.readFile(path.join(root, "parameters.json"), "utf8")
  .catch((error) => {
    if (error.code !== "ENOENT") throw error;
    return fs.readFile(path.join(root, "runtime", "parameters-planned.json"), "utf8");
  });
const p = JSON.parse(parameters);
const metricsPath = path.join(root, "logs", "metrics.jsonl");
const metricText = await fs.readFile(metricsPath, "utf8").catch((error) => {
  if (error.code !== "ENOENT") throw error;
  return "";
});
const events = metricText.split("\n").slice(0, -1).filter(Boolean).map(JSON.parse);
const evaluations = [...new Map(events.filter((event) => event.validation).map((event) => [event.step, event])).values()];
const best = events.filter((event) => event.best).at(-1)?.best;
const book = Workbook.create();
const configuration = book.worksheets.add("微调参数");
const results = book.worksheets.add("验证记录");

function header(sheet, address) {
  const range = sheet.getRange(address);
  range.format.fill = "#17364B";
  range.format.font.color = "#FFFFFF";
  range.format.font.bold = true;
  range.format.rowHeight = 23;
}

const rows = [
  ["模型", p.base_model, "文本 QLoRA，冻结基础权重"],
  ["训练基座格式", p.base_dtype, "公开训练权重的量化配置"],
  ["低显存配置", p.streamed_early_blocks == null ? "等待实测" : "CPU 暂存前部权重及词表投影",
    p.streamed_early_blocks == null ? "以实际训练参数为准" : `前 ${p.streamed_early_blocks} 层与 4,096 行词表分片`],
  ["模型版本", p.checkpoint.revision, "训练权重固定修订号"],
  ["训练设备", p.device, "CUDA 单卡"],
  ["训练样本", p.train_rows, "原语料完整 train.jsonl"],
  ["训练轮数", p.epochs, "全训练集遍历次数"],
  ["计划优化器步数", p.planned_optimizer_steps, "梯度更新计数"],
  ["随机种子", p.train_seed, "训练样本顺序和 LoRA 初始化"],
  ["最大序列长度", p.sequence_tokens, "Token，含提示与回答"],
  ["微批大小", p.microbatch, "条/微批"],
  ["梯度累积步数", p.gradient_accumulation, "微批/优化器步"],
  ["优化器", p.optimizer, "CPU 更新，回传 LoRA 参数"],
  ["最高学习率", p.peak_lr, "预热后余弦衰减"],
  ["预热步数", p.warmup_steps, "优化器步"],
  ["权重衰减", p.weight_decay, "AdamW"],
  ["梯度裁剪范数", p.max_grad_norm, "全局 L2 范数上限"],
  ["LoRA rank", p.adapter_rank, "适配矩阵秩"],
  ["LoRA alpha", p.adapter_alpha, "缩放分子"],
  ["LoRA dropout", p.adapter_dropout, "训练阶段"],
  ["LoRA 应用位置", p.adapter_block_zero_based+1, "最后一个 Transformer 层，按 1 起算"],
  ["LoRA 模块", p.adapter_targets.join(", "), "注意力投影与 MLP 投影"],
  ["可训练参数量", p.trainable_parameters ?? null, "加载后实测"],
  ["验证样本/任务", p.validation_rows_per_task, "固定分层抽样，四个任务"],
  ["验证种子", p.validation_seed, "验证样本固定选择"],
  ["最优选择规则", "四任务验证损失宏平均最低", "回答 token 的负对数似然"],
  ["检查点间隔", p.checkpoint_steps, "每达到该数目的优化器步保存一次"],
  ["训练环境", p.torch ?? "2.12.0+cu126", "PyTorch"],
];
configuration.getRange("A1:C1").merge();
configuration.getRange("A1").values = [["能源市场模型 · QLoRA 微调参数"]];
header(configuration, "A1:C1");
configuration.getRange("A3:C3").values = [["参数", "本次设置", "说明"]];
header(configuration, "A3:C3");
configuration.getRange(`A4:C${rows.length+3}`).values = rows;
configuration.getRange("A:A").format.columnWidthPx = 166;
configuration.getRange("B:B").format.columnWidthPx = 360;
configuration.getRange("C:C").format.columnWidthPx = 306;
configuration.getRange(`A4:C${rows.length+3}`).format.rowHeight = 19;
const modulesRow = rows.findIndex((row) => row[0] === "LoRA 模块") + 4;
configuration.getRange(`B${modulesRow}`).format.wrapText = true;
configuration.getRange(`B${modulesRow}`).format.rowHeight = 32;
configuration.getRange(`B${rows.findIndex((row) => row[0] === "最高学习率")+4}`).setNumberFormat("0.000000");
configuration.freezePanes.freezeRows(3);

results.getRange("A1:G1").merge();
results.getRange("A1").values = [["检查点验证损失"]];
header(results, "A1:G1");
results.getRange("A2").values = [["当前最优步"]];
results.getRange("B2").values = [[best?.step ?? null]];
results.getRange("C2").values = [["最低损失"]];
results.getRange("D2").values = [[best?.score ?? null]];
results.getRange("D2").setNumberFormat("0.000000");
results.getRange("A4:G4").values = [["步数", "宏平均", "预测", "计算", "情景", "问答", "记录类型"]];
header(results, "A4:G4");
if (evaluations.length) {
  const values = evaluations.map(e => [
    e.step, e.validation.score, ...["forecast", "numerical", "scenario", "qa"].map(t => e.validation.tasks[t].nll),
    e.type === "baseline" ? "未训练基线" : "微调检查点",
  ]);
  results.getRange(`A5:G${4+values.length}`).values = values;
  results.getRange(`B5:F${4+values.length}`).setNumberFormat("0.000000");
}
results.getRange("A:F").format.columnWidthPx = 103;
results.getRange("G:G").format.columnWidthPx = 157;
results.freezePanes.freezeRows(4);

book.recalculate();
const file = await SpreadsheetFile.exportXlsx(book);
await file.save(path.join(root, "微调参数.xlsx"));
const preview = await book.render({ sheetName: "微调参数", range: `A1:C${rows.length+3}`, scale: 1, format: "png" });
await fs.writeFile(path.join(root, "runtime", "parameters-preview.png"), new Uint8Array(await preview.arrayBuffer()));
