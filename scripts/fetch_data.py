"""Download immutable FinQA files and snapshot public energy data."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
from pathlib import Path
from time import sleep

import requests

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw"
FINQA = "https://raw.githubusercontent.com/czyssrs/FinQA/0f16e2867befa6840783e58be38c9efb9229d742/"
EIA = "https://www.eia.gov"
SOURCES = {
    "eia_petroleum_spot.xls": EIA + "/dnav/pet/xls/PET_PRI_SPT_S1_W.xls",
    "eia_diesel_retail.xls": EIA + "/petroleum/gasdiesel/xls/psw18vwall.xls",
    "eia_gasoline_retail.xls": EIA + "/petroleum/gasdiesel/xls/pswrgvwall.xls",
    "eia_henry_hub.xls": EIA + "/dnav/ng/hist_xls/RNGWHHDw.xls",
    "eia_distillate_stocks.xls": EIA + "/dnav/pet/hist_xls/WDISTUS1w.xls",
    "eia_distillate_exports.xls": EIA + "/dnav/pet/hist_xls/WDIEXUS2w.xls",
    "eia_distillate_demand.xls": EIA + "/dnav/pet/hist_xls/WDIUPUS2w.xls",
    "eia_refinery_utilization.xls": EIA + "/dnav/pet/hist_xls/WPULEUS3w.xls",
    "world_bank_pink_sheet.xlsx": (
        "https://thedocs.worldbank.org/en/doc/"
        "74e8be41ceb20fa0da750cda2f6b9e4e-0050012026/related/CMO-Historical-Data-Monthly.xlsx"
    ),
    "finqa_LICENSE.txt": FINQA + "LICENSE",
    **{f"finqa_{split}.json": FINQA + f"dataset/{split}.json" for split in ("train", "dev", "test")},
    **{
        f"eia_glossary_{fuel}.html": EIA + f"/tools/glossary/index.php?id={fuel}"
        for fuel in ("petroleum", "natural%20gas", "electricity", "coal", "renewable")
    },
}


def download(item):
    name, url = item
    dest = RAW / name
    partial = dest.with_suffix(dest.suffix + ".part")
    if not dest.exists():
        for attempt in range(3):
            try:
                with requests.get(url, timeout=(15, 80), stream=True) as response:
                    response.raise_for_status()
                    if dest.suffix != ".html" and "text/html" in response.headers.get("Content-Type", ""):
                        raise ValueError(f"Expected data for {name}, received HTML")
                    with partial.open("wb") as output:
                        for chunk in response.iter_content(1024 * 1024):
                            output.write(chunk)
                partial.replace(dest)
                break
            except (requests.RequestException, ValueError) as error:
                if attempt == 2:
                    raise RuntimeError(f"{name}: {error}") from error
                sleep(2 ** attempt)
    with dest.open("rb") as file:
        digest = sha256()
        while chunk := file.read(1024 * 1024):
            digest.update(chunk)
    print(f"{name}: {dest.stat().st_size:,} bytes", flush=True)
    return name, {"url": url, "sha256": digest.hexdigest(), "bytes": dest.stat().st_size}


if __name__ == "__main__":
    from datetime import datetime, timezone

    RAW.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(max_workers=6) as executor:
        entries = dict(executor.map(download, SOURCES.items()))
    (RAW / "sources.json").write_text(
        json.dumps({"manifest_created_utc": datetime.now(timezone.utc).isoformat(), "files": entries}, indent=2),
        encoding="utf-8",
    )
