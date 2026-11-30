"""Assistant-only QLoRA for the project's full training split."""
import argparse
from collections import defaultdict
import gc
from datetime import datetime, timezone
import hashlib
import json
import math
import mmap
from pathlib import Path
import random
import shutil
import struct
import time
import warnings

HERE = Path(__file__).resolve().parent
CORPUS = HERE.parent / "data" / "corpus"
BASE = HERE / "base"
TASKS = ("forecast", "numerical", "scenario", "qa")

SEED = 20261126
MAX_TOKENS = 512
ACCUMULATION = 2
SAVE_STEPS = 200
RECOVERY_STEPS = 20
VAL_PER_TASK = 16
LR = 1e-4
WARMUP_STEPS = 100
LORA_RANK = 16
LORA_ALPHA = 32
LORA_BLOCK = 31
LORA_TARGETS = ["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"]
STREAMED_BLOCKS = 16


def stamp():
    return datetime.now(timezone.utc).isoformat()


def write_json(path, value):
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
    temp.replace(path)


def event(**fields):
    fields = {"time_utc": stamp(), **fields}
    with (HERE / "logs" / "metrics.jsonl").open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(fields, ensure_ascii=False, allow_nan=False)+"\n")
    print(json.dumps(fields, ensure_ascii=False, allow_nan=False), flush=True)


def data_path(split):
    manifest = json.loads((CORPUS / "manifest.json").read_text(encoding="utf-8"))
    path = CORPUS / f"{split}.jsonl"
    with path.open("rb") as handle:
        if hashlib.file_digest(handle, "sha256").hexdigest() != manifest["splits"][split]["sha256"]:
            raise ValueError(f"{split} does not match the source manifest.")
    return path, manifest["splits"][split]


def offsets(path):
    with path.open("rb") as corpus:
        entries = []
        while True:
            pos = corpus.tell()
            if not corpus.readline():
                return entries
            entries.append(pos)


def validation_rows(path):
    groups = defaultdict(list)
    with path.open("rb") as file:
        for line in file:
            row = json.loads(line)
            groups[row["task"]].append({"id": row["id"], "messages": row["messages"], "task": row["task"]})
    rng = random.Random(SEED + 1)
    return [row for task in TASKS for row in rng.sample(groups[task], VAL_PER_TASK)]


class ReadOnlyWeights:
    """Read the verified safetensors file without reserving a Windows COW mapping."""

    def __init__(self, path):
        with path.open("rb") as file:
            length = struct.unpack("<Q", file.read(8))[0]
            if length > 16*1024**2:
                raise ValueError("Invalid safetensors header length")
            self.header = json.loads(file.read(length))
            self.offset = 8 + length
            self.mapping = mmap.mmap(file.fileno(), 0, access=mmap.ACCESS_READ)
        self.header.pop("__metadata__", None)

    def get_tensor(self, name):
        import torch

        item = self.header[name]
        start, stop = item["data_offsets"]
        dtype = {"BF16": torch.bfloat16, "F16": torch.float16, "F32": torch.float32,
                 "U8": torch.uint8, "I8": torch.int8, "I32": torch.int32, "I64": torch.int64,
                 "BOOL": torch.bool}[item["dtype"]]
        view = memoryview(self.mapping)[self.offset+start:self.offset+stop]
        with warnings.catch_warnings():
            warnings.filterwarnings("ignore", message="The given buffer is not writable")
            return torch.frombuffer(view, dtype=dtype).reshape(item["shape"])


def load_base():
    import bitsandbytes as bnb
    import torch
    from accelerate.utils import set_module_tensor_to_device
    from transformers import AutoTokenizer, Qwen3_5ForCausalLM, Qwen3_5TextConfig
    from transformers.models.qwen3_5.modeling_qwen3_5 import Qwen3_5TextRotaryEmbedding
    from linear_attention import chunk_delta

    class StreamedNLL(torch.autograd.Function):
        @staticmethod
        def forward(ctx, hidden, targets, head):
            ctx.head = head
            normalizer = hidden.new_full((len(targets),), -torch.inf, dtype=torch.float32)
            selected = torch.zeros_like(normalizer)
            start = 0
            for weight in head.stream_weights(hidden.device):
                end = start + weight.size(0)
                logits = torch.nn.functional.linear(hidden, weight).float()
                normalizer = torch.logaddexp(normalizer, logits.logsumexp(dim=-1))
                local = targets - start
                present = (targets >= start) & (targets < end)
                score = logits.gather(1, local.clamp(0, weight.size(0)-1).unsqueeze(1)).squeeze(1)
                selected += torch.where(present, score, 0.0)
                start = end
            ctx.save_for_backward(hidden, targets, normalizer)
            return (normalizer - selected).mean()

        @staticmethod
        def backward(ctx, loss_grad):
            hidden, targets, normalizer = ctx.saved_tensors
            hidden_grad = torch.zeros_like(hidden, dtype=torch.float32)
            start = 0
            for weight in ctx.head.stream_weights(hidden.device):
                end = start + weight.size(0)
                logits = torch.nn.functional.linear(hidden, weight).float()
                gradient = (logits - normalizer.unsqueeze(1)).exp_()
                local = (targets - start).clamp(0, weight.size(0)-1).unsqueeze(1)
                present = ((targets >= start) & (targets < end)).to(gradient.dtype).unsqueeze(1)
                gradient.scatter_add_(1, local, -present)
                gradient.mul_(loss_grad / len(targets))
                hidden_grad.add_((gradient.to(hidden.dtype) @ weight).float())
                start = end
            return hidden_grad.to(hidden.dtype), None, None

    class QuantizedHead(torch.nn.Module):
        def __init__(self, weight):
            super().__init__()
            self.in_features = weight.size(1)
            self.out_features = weight.size(0)
            self.parts = []
            for start in range(0, weight.size(0), 4096):
                shard = weight[start:start+4096].to("cuda:0")
                packed, state = bnb.functional.quantize_4bit(shard, compress_statistics=True, quant_type="nf4")
                self.parts.append((packed.cpu(), {k: v.cpu() for k, v in state.as_dict(packed=True).items()}))

        def stream_weights(self, device):
            for packed, stats in self.parts:
                state = bnb.functional.QuantState.from_dict(dict(stats), device=device)
                yield bnb.functional.dequantize_4bit(packed.to(device), quant_state=state)

        def loss(self, hidden, targets):
            return StreamedNLL.apply(hidden, targets, self)

    class PagedLinear(torch.nn.Module):
        def __init__(self, packed, stats):
            super().__init__()
            self.packed = packed
            self.stats = stats

        def forward(self, hidden):
            device = hidden.device
            state = bnb.functional.QuantState.from_dict(dict(self.stats), device=device)
            return bnb.matmul_4bit(hidden.to(torch.bfloat16), self.packed.to(device).t(),
                                   quant_state=state).to(hidden.dtype)

    config = Qwen3_5TextConfig.from_pretrained(BASE)
    config._attn_implementation = "sdpa"
    config.use_cache = False
    tokenizer = AutoTokenizer.from_pretrained(BASE)
    with torch.device("meta"):
        core = Qwen3_5ForCausalLM(config)
    core.model.rotary_emb = Qwen3_5TextRotaryEmbedding(config, device=torch.device("cuda:0"))
    core.name_or_path = "Qwen/Qwen3.5-9B"
    core.config._name_or_path = core.name_or_path

    # The source retains the original VLM language_model prefix. Map it to the text
    # architecture and keep the frozen lookup table file-backed on the CPU.
    source = ReadOnlyWeights(BASE / "model.safetensors")
    core._energy_weight_mapping = source
    rename = {key.replace("model.language_model.", "model.", 1): key for key in source.header}
    tensor_names = set(name for name, _ in core.named_parameters())
    loaded = set()
    for name, module in list(core.named_modules()):
        weight_key = name + ".weight"
        prefix = weight_key + "."
        quant_keys = [key for key in rename if key.startswith(prefix)]
        if not any(".quant_state.bitsandbytes__" in key for key in quant_keys):
            continue
        if not isinstance(module, torch.nn.Linear) or module.bias is not None:
            raise TypeError(f"Unexpected quantized module {name}")
        packed = source.get_tensor(rename[weight_key])
        stats = {key[len(prefix):]: source.get_tensor(rename[key]) for key in quant_keys}
        layer = int(name.split(".")[2])
        if layer < STREAMED_BLOCKS:
            replacement = PagedLinear(packed, stats)
        else:
            with torch.device("meta"):
                replacement = bnb.nn.Linear4bit(
                    module.in_features, module.out_features, bias=False,
                    compute_dtype=torch.bfloat16, quant_type="nf4",
                )
            replacement.weight = bnb.nn.Params4bit.from_prequantized(
                data=packed, quantized_stats=stats,
                requires_grad=False, device="cuda:0", module=replacement,
            )
        core.set_submodule(name, replacement)
        loaded.add(weight_key)
    for name in sorted(tensor_names - loaded):
        if name not in rename:
            raise KeyError(f"Missing weight {name}")
        target = "cpu" if name == "model.embed_tokens.weight" else "cuda:0"
        value = source.get_tensor(rename[name])
        if name == "lm_head.weight":
            core.lm_head = QuantizedHead(value)
        else:
            set_module_tensor_to_device(core, name, target, value=value, dtype=value.dtype)
        loaded.add(name)
    assert len(loaded) == len(tensor_names)
    for module in core.modules():
        for name, buffer in module.named_buffers(recurse=False):
            if buffer.is_meta:
                raise RuntimeError(f"Buffer was not initialized: {type(module).__name__}.{name}")
            if buffer.device.type == "cpu":
                setattr(module, name, buffer.to("cuda:0"))
    core.requires_grad_(False)
    core.is_loaded_in_4bit = True
    for block in core.model.layers:
        if hasattr(block, "linear_attn"):
            block.linear_attn.chunk_gated_delta_rule = chunk_delta
    return core, tokenizer


def encode(tokenizer, row):
    prompt, answer = row["messages"]
    if prompt["role"] != "user" or answer["role"] != "assistant":
        raise ValueError(f"Unexpected roles in {row['id']}")
    prefix = tokenizer.apply_chat_template([prompt], tokenize=False, add_generation_prompt=True, enable_thinking=False)
    context = tokenizer(prefix, add_special_tokens=False)["input_ids"]
    response = tokenizer(answer["content"], add_special_tokens=False)["input_ids"]
    # Preserve the question and generation marker for unusual long evidence entries.
    answer_was_truncated = len(response) > MAX_TOKENS - 97
    if answer_was_truncated:
        response = response[:MAX_TOKENS-96]
    else:
        response.append(tokenizer.eos_token_id)
    budget = MAX_TOKENS - len(response)
    truncated = len(context) > budget or answer_was_truncated
    if len(context) > budget:
        keep = min(40, budget // 3)
        context = context[:keep] + context[-(budget-keep):]
    return context + response, len(context), truncated


def objective(core, example):
    import torch

    tokens, start, _ = example
    ids_cpu = torch.tensor(tokens, dtype=torch.long)
    embeds = core.model.embed_tokens(ids_cpu).unsqueeze(0).to(device="cuda:0", dtype=torch.bfloat16)
    targets = ids_cpu[start:].to("cuda:0")
    hidden = core.model(inputs_embeds=embeds, use_cache=False).last_hidden_state
    return core.lm_head.loss(hidden[0, start-1:-1], targets), len(targets)


def evaluate(core, rows, tokenizer):
    import torch

    core.eval()
    stats = defaultdict(lambda: [0.0, 0, 0])
    with torch.inference_mode():
        for row in rows:
            value, tokens = objective(core, encode(tokenizer, row))
            bucket = stats[row["task"]]
            bucket[0] += value.item()*tokens
            bucket[1] += tokens
            bucket[2] += 1
    tasks = {task: {"nll": numer / tokens, "examples": count, "tokens": tokens}
             for task, (numer, tokens, count) in stats.items()}
    return {"score": sum(row["nll"] for row in tasks.values())/len(TASKS), "tasks": tasks}


def checkpoints():
    return sorted(
        (p for p in (HERE / "checkpoints").glob("checkpoint-*")
         if p.name.split("-")[-1].isdigit() and (p / "training_state.pt").is_file()),
        key=lambda p: int(p.name.split("-")[-1]),
    )


def resume_state(optimizer, step, truncated):
    import torch

    return {"step": step, "optimizer": optimizer.state_dict(), "truncated": truncated,
            "cpu_rng": torch.get_rng_state(), "cuda_rng": torch.cuda.get_rng_state()}


def save_recovery(model, optimizer, step, truncated, path):
    import torch
    from peft import get_peft_model_state_dict

    data = resume_state(optimizer, step, truncated)
    data["adapter"] = {key: value.detach().cpu()
                       for key, value in get_peft_model_state_dict(model, save_embedding_layers=False).items()}
    temp = path.with_suffix(".tmp")
    torch.save(data, temp)
    temp.replace(path)
    write_json(path.with_suffix(".json"), {"step": step, "updated": stamp()})


def windows_free_commit():
    import ctypes
    import os

    if os.name != "nt":
        return None

    class Memory(ctypes.Structure):
        _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [
            (name, ctypes.c_ulonglong) for name in ("total_phys", "avail_phys", "total_commit", "avail_commit",
                                                   "total_virtual", "avail_virtual", "extended_virtual")
        ]

    status = Memory()
    status.length = ctypes.sizeof(status)
    return status.avail_commit / 2**20 if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)) else None


def save_checkpoint(model, optimizer, step, evaluation, truncated, best):
    import torch

    directory = HERE / "checkpoints" / f"checkpoint-{step:06d}"
    tmp = directory.with_name(directory.name + ".pending")
    tmp.mkdir(parents=True, exist_ok=True)
    model.save_pretrained(tmp, save_embedding_layers=False)
    torch.save(resume_state(optimizer, step, truncated), tmp / "training_state.pt")
    write_json(tmp / "evaluation.json", evaluation)
    tmp.replace(directory)
    if best is None or evaluation["score"] < best["score"]:
        best = {"step": step, "score": evaluation["score"], "checkpoint": directory.name, "evaluated_at": stamp()}
        dest = HERE / "best"
        dest.mkdir(exist_ok=True)
        for filename in ("adapter_model.safetensors", "adapter_config.json", "evaluation.json"):
            partial = dest / (filename + ".tmp")
            shutil.copyfile(directory / filename, partial)
            partial.replace(dest / filename)
        write_json(dest / "selection.json", best)
    event(type="checkpoint", step=step, validation=evaluation, best=best)
    return best


def train(smoke):
    import torch
    import bitsandbytes
    import peft
    import transformers
    from peft import LoraConfig, PeftModel, get_peft_model, set_peft_model_state_dict

    if not torch.cuda.is_available() or not torch.cuda.is_bf16_supported():
        raise RuntimeError("A CUDA device supporting BF16 is required.")
    torch.manual_seed(SEED)
    torch.cuda.manual_seed(SEED)
    torch.set_num_threads(2)
    torch.set_float32_matmul_precision("highest")
    file, data_meta = data_path("train")
    val_file, val_meta = data_path("validation")
    schedule = offsets(file)
    assert len(schedule) == data_meta["total"]
    random.Random(SEED).shuffle(schedule)
    validation = validation_rows(val_file)
    total_steps = math.ceil(len(schedule)/ACCUMULATION)
    configuration = {
        "base_model": "Qwen/Qwen3.5-9B", "checkpoint": json.loads((BASE / "provenance.json").read_text()),
        "method": "assistant-only 4-bit QLoRA", "base_dtype": "NF4 double quant + BF16 CPU embeddings",
        "output_head": "frozen NF4, 4,096-row CPU shards streamed to GPU in forward and backward",
        "streamed_early_blocks": STREAMED_BLOCKS, "output_loss": "vocabulary-sharded softmax with exact normalizer",
        "device": torch.cuda.get_device_name(), "sequence_tokens": MAX_TOKENS,
        "train_seed": SEED, "validation_seed": SEED+1, "epochs": 1, "planned_optimizer_steps": total_steps,
        "train_rows": len(schedule), "train_sha256": data_meta["sha256"],
        "validation_sha256": val_meta["sha256"], "validation_rows_per_task": VAL_PER_TASK,
        "validation_members": [row["id"] for row in validation],
        "selection_metric": "lowest macro-average assistant NLL across four tasks",
        "adapter_rank": LORA_RANK, "adapter_alpha": LORA_ALPHA, "adapter_dropout": 0.05,
        "adapter_block_zero_based": LORA_BLOCK, "adapter_targets": LORA_TARGETS,
        "microbatch": 1, "gradient_accumulation": ACCUMULATION, "optimizer": "AdamW (CPU)",
        "weight_decay": 0.01, "max_grad_norm": 1.0, "peak_lr": LR, "warmup_steps": WARMUP_STEPS,
        "schedule": "warmup then cosine decay", "checkpoint_steps": SAVE_STEPS,
        "recovery_interval_steps": RECOVERY_STEPS,
        "torch": str(torch.__version__), "transformers": transformers.__version__,
        "peft": peft.__version__, "bitsandbytes": bitsandbytes.__version__,
        "linear_attention": "PyTorch chunk recurrence with equivalent batched triangular solve",
        "float32_matmul_precision": "highest",
    }
    print("Loading frozen Qwen backbone.", flush=True)
    core, tokenizer = load_base()
    previous = checkpoints() if not smoke else []
    last_full_step = int(previous[-1].name.split("-")[-1]) if previous else 0
    recovery = HERE / "runtime" / "recovery.pt"
    state = torch.load(recovery, map_location="cpu", weights_only=True) if recovery.exists() and not smoke else None
    resume_partial = bool(state and state["step"] > last_full_step)
    if previous and not resume_partial:
        model = PeftModel.from_pretrained(core, previous[-1], is_trainable=True)
        state = torch.load(previous[-1] / "training_state.pt", map_location="cpu", weights_only=True)
    else:
        model = get_peft_model(core, LoraConfig(
            r=LORA_RANK, lora_alpha=LORA_ALPHA, lora_dropout=0.05, task_type="CAUSAL_LM",
            target_modules=LORA_TARGETS, layers_to_transform=[LORA_BLOCK], layers_pattern="layers",
        ))
        if resume_partial:
            set_peft_model_state_dict(model, state.pop("adapter"))
    parameters = [p for p in model.parameters() if p.requires_grad]
    if not parameters or not all(p.device.type == "cuda" for p in parameters):
        raise RuntimeError("LoRA parameters were not attached to the CUDA layers.")
    configuration["trainable_parameters"] = sum(p.numel() for p in parameters)
    print(json.dumps({"trainable_parameters": configuration["trainable_parameters"],
                      "model_allocated_mib": torch.cuda.memory_allocated()/2**20}), flush=True)
    torch.cuda.empty_cache()
    master_parameters = [torch.nn.Parameter(p.detach().cpu().clone()) for p in parameters]
    cpu_grads = [torch.empty_like(p) for p in master_parameters]
    optimizer = torch.optim.AdamW(master_parameters, lr=LR, weight_decay=0.01, foreach=False, fused=False)
    completed = truncated = 0
    best_file = HERE / "best" / "selection.json"
    best = json.loads(best_file.read_text()) if previous and best_file.exists() else None
    if state:
        optimizer.load_state_dict(state["optimizer"])
        completed, truncated = state["step"], state["truncated"]
        torch.set_rng_state(state["cpu_rng"])
        torch.cuda.set_rng_state(state["cuda_rng"])
        del state
    if not smoke:
        if completed:
            recorded = json.loads((HERE / "parameters.json").read_text(encoding="utf-8"))
            if recorded != configuration:
                raise ValueError("The training inputs or parameters changed since the previous checkpoint.")
        write_json(HERE / "parameters.json", configuration)
        event(type="started", step=completed, total_steps=total_steps)
    if smoke:
        validation = [next(row for row in validation if row["task"]==task) for task in TASKS]
    elif completed == 0:
        core.train()
        cpu_rng = torch.get_rng_state()
        gpu_rng = torch.cuda.get_rng_state()
        with file.open("rb") as sample:
            sample.seek(schedule[0])
            first_sample = json.loads(sample.readline())
        initial_loss, count = objective(core, encode(tokenizer, first_sample))
        initial_loss.backward()
        torch.cuda.synchronize()
        torch.cuda.empty_cache()
        for master, grad, gpu in zip(master_parameters, cpu_grads, parameters):
            if gpu.grad is not None:
                grad.copy_(gpu.grad)
                master.grad = grad
        norm = torch.nn.utils.clip_grad_norm_(master_parameters, 1.0, error_if_nonfinite=True, foreach=False).item()
        event(type="preflight", step=0, response_tokens=count, nll=initial_loss.detach().item(),
              gradient_norm=norm, peak_allocated_mib=torch.cuda.max_memory_allocated()/2**20)
        del initial_loss
        for gpu in parameters:
            gpu.grad = None
        optimizer.zero_grad(set_to_none=True)
        torch.set_rng_state(cpu_rng)
        torch.cuda.set_rng_state(gpu_rng)
        event(type="baseline", step=0, validation=evaluate(core, validation, tokenizer))
    if resume_partial and (completed % SAVE_STEPS == 0 or completed == total_steps):
        best = save_checkpoint(model, optimizer, completed, evaluate(core, validation, tokenizer), truncated, best)

    t0 = time.perf_counter()
    accumulated_losses = []
    run_until = 2 if smoke else total_steps
    with file.open("rb") as corpus:
        for step in range(completed+1, run_until+1):
            core.train()
            optimizer.zero_grad(set_to_none=True)
            for gpu in parameters:
                gpu.grad = None
            samples = schedule[(step-1)*ACCUMULATION:step*ACCUMULATION]
            progress = max(0.0, (step-WARMUP_STEPS)/max(1, total_steps-WARMUP_STEPS))
            lr = LR * min(step/WARMUP_STEPS, (1 + math.cos(math.pi*progress))/2)
            optimizer.param_groups[0]["lr"] = lr
            step_loss = 0.0
            for position in samples:
                corpus.seek(position)
                row = json.loads(corpus.readline())
                example = encode(tokenizer, row)
                truncated += example[-1]
                loss, _ = objective(core, example)
                (loss/len(samples)).backward()
                step_loss += loss.detach().item()/len(samples)
                del loss
            for master, grad, gpu in zip(master_parameters, cpu_grads, parameters):
                if gpu.grad is not None:
                    grad.copy_(gpu.grad)
                    master.grad = grad
            grad_norm = torch.nn.utils.clip_grad_norm_(master_parameters, 1.0, error_if_nonfinite=True, foreach=False)
            optimizer.step()
            with torch.no_grad():
                for gpu, master in zip(parameters, master_parameters):
                    gpu.copy_(master)
            accumulated_losses.append(step_loss)
            if step % 10 == 0 or step == 1 or smoke:
                values = {"step": step, "learning_rate": lr, "mean_train_nll": sum(accumulated_losses)/len(accumulated_losses),
                          "gradient_norm": grad_norm.item(), "peak_allocated_mib": torch.cuda.max_memory_allocated()/2**20,
                          "elapsed_seconds": time.perf_counter()-t0, "free_commit_mib": windows_free_commit()}
                if smoke:
                    print(json.dumps(values), flush=True)
                else:
                    event(type="train", **values)
                    write_json(HERE / "status.json", {"phase": "training", "planned_steps": total_steps, "updated": stamp(), **values})
                accumulated_losses.clear()
                gc.collect()
                torch.cuda.empty_cache()
            if not smoke and (step % RECOVERY_STEPS == 0 or step == total_steps):
                save_recovery(model, optimizer, step, truncated, recovery)
            if not smoke and (step % SAVE_STEPS == 0 or step == total_steps):
                validation_metrics = evaluate(core, validation, tokenizer)
                best = save_checkpoint(model, optimizer, step, validation_metrics, truncated, best)

    if smoke:
        (HERE / "logs").mkdir(exist_ok=True)
        result = evaluate(core, validation, tokenizer)
        print(json.dumps({"smoke_validation": result}), flush=True)
    else:
        write_json(HERE / "status.json", {"phase": "completed", "step": total_steps,
                   "truncated_train_rows": truncated, "best": best, "updated": stamp()})
        event(type="completed", step=total_steps, best=best)


if __name__ == "__main__":
    from filelock import FileLock

    parser = argparse.ArgumentParser()
    parser.add_argument("--smoke", action="store_true")
    args = parser.parse_args()
    with FileLock(HERE / "runtime" / "training.lock", timeout=0):
        try:
            train(args.smoke)
        except Exception as error:
            if not args.smoke:
                exhausted = any(fragment in str(error).casefold() for fragment in (
                    "not enough memory", "out of memory", "cublas_status_execution_failed",
                ))
                write_json(HERE / "status.json", {"phase": "restarting" if exhausted else "failed",
                           "error": str(error), "updated": stamp()})
                if exhausted:
                    print(str(error), flush=True)
                    raise SystemExit(75) from error
            raise
