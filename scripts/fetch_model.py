"""Acquire the pinned GGUF and Windows Vulkan runtime, with SHA-256 verification."""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib
import json
from pathlib import Path
from time import sleep
from uuid import uuid4
from zipfile import ZipFile

import requests

ROOT = Path(__file__).resolve().parents[1]
MODEL = "Qwen3.5-9B-Q4_K_M.gguf"
REVISION = "1379f25c6b505a3fc737bd7818cb09389cf807c1"
HF = f"https://huggingface.co/lmstudio-community/Qwen3.5-9B-GGUF/resolve/{REVISION}/{MODEL}"
MIRROR = (
    "https://www.modelscope.cn/api/v1/models/lmstudio-community/Qwen3.5-9B-GGUF/repo"
    f"?Revision=master&FilePath={MODEL}"
)
RUNTIME = "llama-b12774-bin-win-vulkan-x64.zip"
GITHUB = f"https://github.com/ggml-org/llama.cpp/releases/download/b12774/{RUNTIME}"
MODEL_SHA = "cd76ec205963b3b33350093e6904d9de16c4e666fd104e1f632d25c7f15f2a13"
RUNTIME_SHA = "d29a16265d26ef7598209caaf1a544cbfa6abe2858c24b0ce4ae6bff87a76f22"


def digest(path):
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def fetch_ranges(dest, sources, size, expected, workers):
    if dest.exists():
        if dest.stat().st_size != size or digest(dest) != expected:
            raise ValueError(f"Checksum mismatch on {dest}")
        return
    dest.parent.mkdir(parents=True, exist_ok=True)
    partial = dest.with_suffix(dest.suffix + ".download")
    state = dest.with_suffix(dest.suffix + ".ranges.json")
    chunk_size = 48 * 1024 ** 2
    starts = range(0, size, chunk_size)
    if state.exists() and partial.exists() and partial.stat().st_size == size:
        finished = set(json.loads(state.read_text()))
    else:
        finished = set()
        with partial.open("wb") as output:
            output.truncate(size)

    def segment(start):
        end = min(start + chunk_size, size) - 1
        for attempt in range(6):
            url = sources[attempt % len(sources)]
            query = "&" if "?" in url else "?"
            try:
                with requests.get(
                    url + query + "request=" + uuid4().hex,
                    headers={"Range": f"bytes={start}-{end}", "Accept-Encoding": "identity"},
                    timeout=(12, 40),
                    stream=True,
                ) as response:
                    expected_range = f"bytes {start}-{end}/{size}"
                    if response.status_code != 206 or response.headers.get("Content-Range") != expected_range:
                        raise ValueError(f"Expected {expected_range}; HTTP {response.status_code}")
                    cursor = start
                    with partial.open("r+b") as output:
                        output.seek(start)
                        for block in response.iter_content(1024 ** 2):
                            if cursor + len(block) > end + 1:
                                raise ValueError("Oversized range")
                            output.write(block)
                            cursor += len(block)
                        if cursor != end + 1:
                            raise ValueError("Incomplete range")
                return start
            except (requests.RequestException, ValueError, OSError):
                if attempt == 5:
                    raise RuntimeError(f"Unable to download bytes {start}-{end} of {dest.name}") from None
                sleep(min(2 ** attempt, 10))

    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(segment, start) for start in starts if start not in finished]
        for future in as_completed(futures):
            finished.add(future.result())
            temp = state.with_suffix(".tmp")
            temp.write_text(json.dumps(sorted(finished)))
            temp.replace(state)
            if len(finished) % 5 == 0 or len(finished) == len(starts):
                total = sum(min(chunk_size, size - start) for start in finished)
                print(f"{dest.name}: {total:,} / {size:,} bytes", flush=True)
    if digest(partial) != expected:
        raise ValueError(f"Downloaded bytes failed SHA-256 at {partial}")
    partial.replace(dest)
    state.unlink()
    print(f"{dest.name}: verified {expected}", flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("asset", choices=["model", "runtime"])
    args = parser.parse_args()
    if args.asset == "model":
        dest = ROOT / "models" / MODEL
        fetch_ranges(dest, [MIRROR, HF], 5627044256, MODEL_SHA, workers=8)
        manifest = {
            "base": "https://huggingface.co/Qwen/Qwen3.5-9B",
            "quantization": "published lmstudio-community Q4_K_M, text-only GGUF",
            "revision": REVISION, "url": HF, "mirror": MIRROR, "license": "Apache-2.0",
            "bytes": dest.stat().st_size, "sha256": MODEL_SHA,
        }
        (dest.parent / "model.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    else:
        archive = ROOT / "runtime" / RUNTIME
        fetch_ranges(archive, [GITHUB], 39160850, RUNTIME_SHA, workers=1)
        with ZipFile(archive) as release:
            release.extractall(archive.parent / "llama")


if __name__ == "__main__":
    main()
