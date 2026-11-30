"""Download and restore EnQW release bundles into a project checkout."""
import argparse
from hashlib import sha256
import json
from pathlib import Path, PurePosixPath
import shutil
import tarfile
from urllib.request import urlopen

RELEASE = "https://github.com/Mayibarasegai/Energy-Prediction-LLM-Model/releases/download/project-2026-11-30/"
ROOT = Path(__file__).resolve().parents[1]
BUFFER = 4 * 1024**2


def write_checked(src, path, size, digest):
    hashed = sha256()
    written = 0
    with path.open("wb") as out:
        while data := src.read(BUFFER):
            out.write(data)
            hashed.update(data)
            written += len(data)
    if written != size or hashed.hexdigest() != digest:
        raise ValueError(f"Size or checksum mismatch: {path.name}")


def digest_file(path):
    with path.open("rb") as src:
        h = sha256()
        while data := src.read(BUFFER):
            h.update(data)
        return h.hexdigest()


def project_path(name):
    relative = PurePosixPath(name)
    if relative.is_absolute() or any(x in {".", ".."} or ":" in x or "\\" in x for x in relative.parts):
        raise ValueError(f"Unsafe bundle path: {name}")
    path = ROOT.joinpath(*relative.parts)
    if not path.resolve().is_relative_to(ROOT):
        raise ValueError(f"Path leads outside the project: {name}")
    return path


def fetch_parts(manifest, bundle, cache):
    stem = bundle["parts"][0]["file"].rsplit(".", 1)[0]
    target = cache/stem
    if target.is_file() and digest_file(target) == bundle["sha256"]:
        return target
    pieces = []
    for item in bundle["parts"]:
        name = item["file"]
        if Path(name).name != name:
            raise ValueError(f"Invalid asset name: {name}")
        piece = cache/name
        if not piece.is_file() or piece.stat().st_size != item["bytes"] or digest_file(piece) != item["sha256"]:
            print(f"Downloading {name}", flush=True)
            pending = piece.with_suffix(piece.suffix+".part")
            with urlopen(RELEASE+name, timeout=90) as src:
                write_checked(src, pending, item["bytes"], item["sha256"])
            pending.replace(piece)
        pieces.append(piece)
    pending = target.with_suffix(target.suffix + ".part")
    with pending.open("wb") as dest:
        for path in pieces:
            with path.open("rb") as src:
                shutil.copyfileobj(src, dest, BUFFER)
    if pending.stat().st_size != bundle["bytes"] or digest_file(pending) != bundle["sha256"]:
        raise ValueError(f"Bundle checksum mismatch: {target.name}")
    pending.replace(target)
    return target


def install(local, bundle):
    if bundle["format"] == "file":
        dest = project_path(bundle["target"])
        if dest.is_file():
            if digest_file(dest) == bundle["sha256"]:
                return
            raise FileExistsError(dest)
        dest.parent.mkdir(parents=True, exist_ok=True)
        pending = dest.with_suffix(dest.suffix + ".part")
        shutil.copyfile(local,pending)
        pending.replace(dest)
    else:
        allowed = ("finetuned-model/runtime/", "finetuned-model/cache/")
        with tarfile.open(local,"r:gz") as arc:
            for member in arc:
                if not member.name.startswith(allowed) and member.name not in {
                    "finetuned-model/cache", "finetuned-model/runtime"
                }:
                    raise ValueError(f"Unexpected environment path: {member.name}")
                target = project_path(member.name)
                if member.isdir():
                    target.mkdir(exist_ok=True, parents=True)
                elif member.isfile():
                    target.parent.mkdir(exist_ok=True, parents=True)
                    with arc.extractfile(member) as src:
                        if target.is_file():
                            with target.open("rb") as existing:
                                while data := src.read(BUFFER):
                                    if data != existing.read(len(data)):
                                        raise FileExistsError(target)
                                if existing.read(1):
                                    raise FileExistsError(target)
                        else:
                            with target.open("xb") as dest:
                                shutil.copyfileobj(src,dest,BUFFER)
                else:
                    raise ValueError(f"Unexpected archive entry: {member.name}")


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundle", choices=["all","deployment","training","runtime"], default="all", nargs="?")
    parser.add_argument("--cache", type=Path, default=ROOT/".release-downloads")
    args=parser.parse_args()
    args.cache.mkdir(parents=True,exist_ok=True)
    with urlopen(RELEASE+"asset-manifest.json", timeout=30) as src:
        manifest=json.load(src)
    for kind,bundle in zip(("training","deployment","runtime"),manifest["bundles"]):
        if args.bundle in ("all",kind):
            local=fetch_parts(manifest,bundle,args.cache)
            install(local,bundle)
            print(f"Restored {kind}.")
    if args.bundle in ("all","runtime"):
        for task in manifest["copies"]:
            source, dest = project_path(task["source"]), project_path(task["target"])
            if not source.is_file():
                print(f"Restore the training bundle before recreating {task['target']}.")
                continue
            if digest_file(source)!=task["sha256"]:
                raise ValueError(f"Source checksum mismatch: {source}")
            dest.parent.mkdir(parents=True,exist_ok=True)
            if not dest.exists():
                with source.open("rb") as src, dest.open("xb") as out:
                    shutil.copyfileobj(src,out,BUFFER)
            elif digest_file(dest)!=task["sha256"]:
                raise FileExistsError(dest)
        if manifest["local_links"]:
            print("Original machine links are listed in asset-manifest.json.")
            (args.cache/"asset-manifest.json").write_text(json.dumps(manifest,indent=2),encoding="utf-8")


if __name__ == "__main__":
    main()
