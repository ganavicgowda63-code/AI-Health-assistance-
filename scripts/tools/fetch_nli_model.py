"""Download the meaning-based sentence checker (Phase 12) with the same careful downloader as the language model.

    python scripts/tools/fetch_nli_model.py

The model is cross-encoder/nli-deberta-v3-xsmall (Apache-2.0, 283 MB): given a passage and a sentence it says whether the passage
supports the sentence, contradicts it, or says nothing about it ("natural language inference"). It is saved OUTSIDE the project, under
%LOCALAPPDATA%\\healthcare-assistant\\models (the project lives in OneDrive and would sync it). Plain HTTPS with range requests, resumes
after every dropped connection, and the big files are checked against the SHA-256 that Hugging Face publishes.
"""
import sys
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fetch_local_model import download, expected_file, models_dir, sha256_of  # noqa: E402

REPO = "cross-encoder/nli-deberta-v3-xsmall"
NAME = "nli-deberta-v3-xsmall"
BIG = ("model.safetensors", "spm.model")                                   # checked against the published checksum
SMALL = ("config.json", "tokenizer.json", "tokenizer_config.json", "special_tokens_map.json", "added_tokens.json")


def target() -> Path:
    return models_dir() / NAME


def main() -> int:
    dest = target()
    dest.mkdir(parents=True, exist_ok=True)
    for name in SMALL:
        out = dest / name
        if not out.exists() or out.stat().st_size == 0:
            r = requests.get(f"https://huggingface.co/{REPO}/resolve/main/{name}", timeout=60)
            r.raise_for_status()
            out.write_bytes(r.content)
        print(f"ok    {name} ({out.stat().st_size:,} bytes)")
    for name in BIG:
        size, sha = expected_file(REPO, name)
        out = dest / name
        if not (out.exists() and out.stat().st_size == size and sha256_of(out) == sha):
            print(f"fetch {name} ({size / 1e6:.0f} MB)")
            download(f"https://huggingface.co/{REPO}/resolve/main/{name}", out, size, retries=40)
            if sha256_of(out) != sha:
                out.unlink()
                print(f"CHECKSUM MISMATCH for {name}: deleted, run this again")
                return 1
        print(f"ok    {name} (checksum verified)")
    print(f"\nready: {dest}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
