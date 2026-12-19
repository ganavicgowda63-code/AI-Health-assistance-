"""Download a GGUF model from Hugging Face and register it with Ollama (use when `ollama pull` keeps failing).

`ollama pull` fetches the big file from a Cloudflare storage host; on some networks its DNS lookup fails intermittently
("no such host", "connection aborted") and the pull dies. This script downloads the same kind of file over plain HTTPS with
range requests: it resumes after every dropped connection, prints real progress, and checks the SHA-256 published by Hugging Face.

    python scripts/tools/fetch_local_model.py                    # Qwen2.5-3B-Instruct Q4_K_M -> Ollama model "qwen2.5-3b-local"
    python scripts/tools/fetch_local_model.py --repo bartowski/Llama-3.2-3B-Instruct-GGUF --file Llama-3.2-3B-Instruct-Q4_K_M.gguf \
        --name llama3.2-3b-local --template llama3

The GGUF is saved outside the project (the project lives in OneDrive and a 2 GB file would sync): under %LOCALAPPDATA%\\healthcare-assistant\\models.
Ollama copies it into its own store, so the download can be removed afterwards (--delete-download).
Then set OLLAMA_MODEL=<name> in .env.
"""
import argparse
import hashlib
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import requests
from huggingface_hub import HfApi

TEMPLATES = {
    # ChatML (Qwen and many others)
    "chatml": ('TEMPLATE """{{- range $i, $_ := .Messages }}\n{{- $last := eq (len (slice $.Messages $i)) 1 -}}\n'
               '<|im_start|>{{ .Role }}\n{{ .Content }}<|im_end|>\n{{ if $last }}<|im_start|>assistant\n{{ end }}\n{{- end }}"""\n'
               'PARAMETER stop "<|im_start|>"\nPARAMETER stop "<|im_end|>"\n'),
    # Llama 3.x
    "llama3": ('TEMPLATE """{{- range .Messages }}<|start_header_id|>{{ .Role }}<|end_header_id|>\n\n{{ .Content }}<|eot_id|>{{- end }}'
               '<|start_header_id|>assistant<|end_header_id|>\n\n"""\nPARAMETER stop "<|eot_id|>"\nPARAMETER stop "<|end_header_id|>"\n'),
}


def models_dir() -> Path:
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / ".local" / "share")
    d = Path(base) / "healthcare-assistant" / "models"
    d.mkdir(parents=True, exist_ok=True)
    return d


def expected_file(repo: str, filename: str) -> tuple[int, str]:
    info = HfApi().model_info(repo, files_metadata=True)
    for s in info.siblings:
        if s.rfilename == filename:
            return int(s.size), str(s.lfs["sha256"] if isinstance(s.lfs, dict) else s.lfs.sha256)
    sys.exit(f"{filename} not found in {repo}")


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(8 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def download(url: str, dest: Path, size: int, retries: int) -> None:
    """Resumable download: appends to dest from wherever it stopped."""
    last_report = -1
    for attempt in range(1, retries + 1):
        pos = dest.stat().st_size if dest.exists() else 0
        if pos == size:
            return
        if pos > size:                      # corrupt leftover
            dest.unlink()
            pos = 0
        try:
            t0, start = time.time(), pos
            with requests.get(url, headers={"Range": f"bytes={pos}-"}, stream=True, timeout=(15, 45), allow_redirects=True) as r:
                if r.status_code not in (200, 206):
                    raise RuntimeError(f"HTTP {r.status_code}")
                if r.status_code == 200 and pos:    # server ignored the range: start over
                    pos = 0
                with dest.open("ab" if pos else "wb") as f:
                    for chunk in r.iter_content(1 << 20):
                        f.write(chunk)
                        pos += len(chunk)
                        pct = int(pos * 100 / size)
                        if pct != last_report and pct % 2 == 0:
                            last_report = pct
                            speed = (pos - start) / max(time.time() - t0, 1e-6) / 1e6
                            print(f"  {pct:3d}%  {pos / 1e6:7.0f} / {size / 1e6:.0f} MB  {speed:4.1f} MB/s", flush=True)
        except Exception as e:                  # dropped connection, timeout, DNS blip: resume
            print(f"  attempt {attempt}/{retries} interrupted at {pos / 1e6:.0f} MB: {type(e).__name__}: {str(e)[:120]}", flush=True)
            time.sleep(4)
    if (dest.stat().st_size if dest.exists() else 0) != size:
        sys.exit("download did not complete; run the script again to resume")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", default="Qwen/Qwen2.5-3B-Instruct-GGUF")
    ap.add_argument("--file", default="qwen2.5-3b-instruct-q4_k_m.gguf")
    ap.add_argument("--name", default="qwen2.5-3b-local")
    ap.add_argument("--template", choices=sorted(TEMPLATES), default="chatml")
    ap.add_argument("--retries", type=int, default=200)
    ap.add_argument("--delete-download", action="store_true")
    args = ap.parse_args()

    size, sha = expected_file(args.repo, args.file)
    dest = models_dir() / args.file
    print(f"{args.repo}/{args.file}: {size / 1e9:.2f} GB -> {dest}", flush=True)
    download(f"https://huggingface.co/{args.repo}/resolve/main/{args.file}", dest, size, args.retries)
    print("download finished, verifying SHA-256 ...", flush=True)
    if sha256_of(dest) != sha:
        dest.unlink()
        sys.exit("checksum mismatch: the file was removed, run the script again")
    print("checksum OK", flush=True)

    modelfile = Path(tempfile.mkdtemp()) / "Modelfile"
    modelfile.write_text(f"FROM {dest.resolve().as_posix()}\n{TEMPLATES[args.template]}", encoding="utf-8")
    subprocess.run(["ollama", "create", args.name, "-f", str(modelfile)], check=True)
    print(f"registered with Ollama as '{args.name}'. Set OLLAMA_MODEL={args.name} in .env", flush=True)
    if args.delete_download:
        dest.unlink(missing_ok=True)
        print("removed the downloaded file")


if __name__ == "__main__":
    main()
