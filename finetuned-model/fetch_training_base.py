"""Fetch the pinned text-only training checkpoint and Windows CUDA wheel."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sys

import requests

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "scripts"))
from fetch_model import fetch_ranges

REPO = "techwithsergiu/Qwen3.5-text-9B-bnb-4bit"
REV = "220c703421073067939e7ad5cd733b5a85e07118"
BASE = f"https://huggingface.co/{REPO}/resolve/{REV}"
WHEEL = "torch-2.12.0+cu126-cp312-cp312-win_amd64.whl"
TORCH = "https://download-r2.pytorch.org/whl/cu126/" + WHEEL.replace("+", "%2B")


def checkpoint():
    digest = "bc488058e3c236a104f503d06ac7347741a3e94da6c176efd3e1b4a0324c96a3"
    directory = HERE / "base"
    directory.mkdir(exist_ok=True)

    def small_file(name):
        response = requests.get(f"{BASE}/{name}", timeout=(15, 90))
        response.raise_for_status()
        (directory / name).write_bytes(response.content)

    with ThreadPoolExecutor(max_workers=6) as pool:
        list(pool.map(small_file, ("config.json", "tokenizer.json", "tokenizer_config.json",
                                  "chat_template.jinja", "generation_config.json", "README.md")))
    fetch_ranges(directory / "model.safetensors", [BASE + "/model.safetensors"],
                 7640179842, digest, workers=12)
    (directory / "provenance.json").write_text(json.dumps({
        "original_model": "Qwen/Qwen3.5-9B", "repository": REPO,
        "revision": REV, "sha256": digest, "quantization": "NF4 double quant, text-only",
    }, indent=2))


def cuda_wheel():
    fetch_ranges(HERE / "runtime" / WHEEL, [TORCH], 2620765517,
                 "194f5bd0721b968e769777b8ab4dbe51dd7ffdfdf295db045093b94a1b9765bb",
                 workers=6)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("asset", choices=["base", "cuda"])
    (checkpoint if parser.parse_args().asset == "base" else cuda_wheel)()
