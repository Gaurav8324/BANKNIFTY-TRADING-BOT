"""
tools/download_weights.py - download the pinned Kronos weights into ./weights (local runs).

    python tools/download_weights.py              # -> <strategy folder>/weights
    python tools/download_weights.py --dir D:/kronos-weights

Result:
    weights/Kronos-Tokenizer-base/{config.json, model.safetensors}
    weights/Kronos-small/{config.json, model.safetensors}

Repos, revisions and SHA-256 hashes are read from the CONFIG block in main.py,
so the files always match what the strategy verifies at load time. Uses
huggingface_hub when installed, plain HTTPS otherwise. Not needed on Dhan Cloud
(the strategy downloads the same pinned files from Hugging Face into memory).
"""

import argparse
import hashlib
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import main  # noqa: E402  (importing main only reads its CONFIG; it does not start the strategy)

FILES = ("config.json", "model.safetensors")


def sha256_of(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def fetch(repo, revision, filename, dest):
    tmp = Path(tempfile.mkdtemp(prefix="kronos-dl-"))
    try:
        try:
            from huggingface_hub import hf_hub_download
            got = Path(hf_hub_download(repo_id=repo, filename=filename, revision=revision, local_dir=str(tmp)))
        except ImportError:
            import requests
            url = "https://huggingface.co/%s/resolve/%s/%s" % (repo, revision, filename)
            got = tmp / filename
            with requests.get(url, stream=True, timeout=(15, 300)) as r:
                r.raise_for_status()
                with open(got, "wb") as fh:
                    for chunk in r.iter_content(1 << 20):
                        fh.write(chunk)
        shutil.copyfile(got, dest)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def download(base, cfg, force=False):
    items = (
        ("Kronos-Tokenizer-base", cfg.KRONOS_TOKENIZER_REPO, cfg.KRONOS_TOKENIZER_REVISION,
         cfg.KRONOS_TOKENIZER_SHA256),
        ("Kronos-small", cfg.KRONOS_MODEL_REPO, cfg.KRONOS_MODEL_REVISION, cfg.KRONOS_MODEL_SHA256),
    )
    for subdir, repo, rev, sha in items:
        d = base / subdir
        d.mkdir(parents=True, exist_ok=True)
        for fn in FILES:
            dest = d / fn
            if dest.exists() and not force and (fn != "model.safetensors" or sha256_of(dest) == sha):
                print("ok      %s (already present)" % dest)
                continue
            print("fetch   %s@%s/%s" % (repo, rev[:8], fn))
            fetch(repo, rev, fn, dest)
        got = sha256_of(d / "model.safetensors")
        if got != sha:
            raise SystemExit("SHA-256 MISMATCH for %s: %s (expected %s)" % (d / "model.safetensors", got, sha))
        print("verified %s sha256=%s..." % (d / "model.safetensors", got[:16]))


def cli():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dir", default=str(ROOT / main.KRONOS_WEIGHTS_DIR), help="target folder (default ./weights)")
    ap.add_argument("--force", action="store_true", help="download again even if the files are present")
    a = ap.parse_args()
    download(Path(a.dir), main.build_config(), a.force)
    print("Done. Weights in %s" % a.dir)


if __name__ == "__main__":
    cli()
