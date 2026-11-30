"""Export an existing PEFT adapter for the local llama.cpp runtime."""
from hashlib import file_digest
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
ADAPTER = ROOT / "finetuned-model" / "best"
VAR = HERE / "var"


def checksum(path):
    with path.open("rb") as file:
        return file_digest(file, "sha256").hexdigest()


def prepare():
    selection = json.loads((ADAPTER / "selection.json").read_text(encoding="utf-8"))
    digest = checksum(ADAPTER / "adapter_model.safetensors")
    base = json.loads((ROOT / "models" / "model.json").read_text(encoding="utf-8"))
    name = f"energy-lora-{selection['step']}-{digest[:10]}.gguf"
    manifest = {
        "model": "Qwen3.5-9B", "step": selection["step"], "score": selection["score"],
        "adapter_sha256": digest, "base_sha256": base["sha256"],
        "base_format": "Q4_K_M GGUF", "adapter_file": name,
    }
    VAR.mkdir(exist_ok=True)
    target = VAR / name
    if not target.exists():
        source = ROOT / "finetuned-model" / "base" / "config.json"
        config = json.loads(source.read_text(encoding="utf-8"))
        # Only the architecture is needed for adapter tensor mapping. The
        # source NF4 base is not dequantized or rewritten by the converter.
        config.pop("quantization_config", None)
        identity = VAR / "base-architecture"
        identity.mkdir(exist_ok=True)
        (identity / "config.json").write_text(json.dumps(config, indent=2), encoding="utf-8")
        partial = target.with_suffix(".pending")
        subprocess.run(
            [sys.executable, str(HERE / "vendor" / "convert_lora_to_gguf.py"),
             "--base", str(identity), "--outfile", str(partial), "--outtype", "f16", str(ADAPTER)],
            check=True,
        )
        partial.replace(target)
    manifest["gguf_sha256"] = checksum(target)
    snapshot = VAR / "model.json"
    pending = snapshot.with_suffix(".tmp")
    pending.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    pending.replace(snapshot)
    return manifest


if __name__ == "__main__":
    print(json.dumps(prepare(), indent=2))
