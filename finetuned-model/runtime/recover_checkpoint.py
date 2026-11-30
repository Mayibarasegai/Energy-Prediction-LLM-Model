"""Recover completed byte ranges from interrupted transfers and verify the publisher hash."""
from concurrent.futures import ThreadPoolExecutor, as_completed
from hashlib import file_digest
import json
from pathlib import Path
import shutil
import sys
import time
from uuid import uuid4

import numpy as np
import requests

TRAIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TRAIN))
from fetch_training_base import BASE, REPO, REV

SIZE = 7640179842
SHA = "bc488058e3c236a104f503d06ac7347741a3e94da6c176efd3e1b4a0324c96a3"
MIB = 1024**2
DEST = TRAIN / "base" / "model.safetensors"
TEMP = TRAIN / "base" / "model.safetensors.recovering"
XET = TRAIN / "cache" / "xet"


def ready(path):
    if path.is_file() and path.stat().st_size == SIZE:
        with path.open("rb") as f:
            return file_digest(f, "sha256").hexdigest() == SHA
    return False


def publish(path):
    if not ready(path):
        raise RuntimeError(f"Final SHA-256 verification failed for {path.name}")
    path.replace(DEST)
    (DEST.parent / "provenance.json").write_text(json.dumps({
        "original_model": "Qwen/Qwen3.5-9B", "repository": REPO,
        "revision": REV, "sha256": SHA, "quantization": "NF4 double quant, text-only",
    }, indent=2))
    print("Verified training checkpoint", SHA, flush=True)


def rescue():
    completed = XET / DEST.name
    if completed.exists():
        publish(completed)
        return
    incomplete = next(XET.rglob("*.incomplete"))
    with incomplete.open("rb") as source, TEMP.open("wb") as dest:
        shutil.copyfileobj(source, dest, length=8*MIB)
    direct = DEST.with_suffix(DEST.suffix + ".download")
    parts = json.loads(DEST.with_suffix(DEST.suffix + ".ranges.json").read_text())
    with direct.open("rb") as source, TEMP.open("r+b") as dest:
        for start in parts:
            source.seek(start)
            dest.seek(start)
            dest.write(source.read(min(48*MIB, SIZE-start)))

    missing = []
    with TEMP.open("rb") as stream:
        for start in range(0, SIZE, MIB):
            block = stream.read(MIB)
            zeros = (len(block)//4096)*4096
            if np.any(~np.frombuffer(block[:zeros], dtype=np.uint8).reshape(-1,4096).any(axis=1)):
                missing.append(start)
    spans = []
    for start in missing:
        stop = min(start+MIB, SIZE)
        if spans and spans[-1][1] == start and stop-spans[-1][0] <= 8*MIB:
            spans[-1] = (spans[-1][0], stop)
        else:
            spans.append((start, stop))
    print("Recovering", len(spans), "ranges,", sum(b-a for a,b in spans), "bytes", flush=True)

    def fetch(pair):
        start, end = pair
        for attempt in range(9):
            if completed.exists():
                return
            try:
                with requests.get(BASE+"/model.safetensors?recover="+uuid4().hex,
                                  headers={"Range": f"bytes={start}-{end-1}", "Accept-Encoding":"identity"},
                                  timeout=(10,24)) as response:
                    if (response.status_code != 206 or response.headers.get("Content-Range") !=
                            f"bytes {start}-{end-1}/{SIZE}" or len(response.content) != end-start):
                        raise ValueError(f"Invalid HTTP range {response.status_code}")
                    with TEMP.open("r+b") as handle:
                        handle.seek(start)
                        handle.write(response.content)
                    return
            except (requests.RequestException, ValueError):
                if attempt == 8:
                    raise RuntimeError(f"Could not retrieve bytes {start}-{end-1}") from None
                time.sleep(min(1+attempt, 6))

    with ThreadPoolExecutor(max_workers=14) as pool:
        for count, future in enumerate(as_completed([pool.submit(fetch, pair) for pair in spans]), start=1):
            future.result()
            if count % 12 == 0 or count == len(spans):
                print(f"Recovered ranges {count}/{len(spans)}", flush=True)
    publish(completed if completed.exists() else TEMP)


if __name__ == "__main__":
    rescue()
