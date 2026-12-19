"""Shared helpers for the Phase 1 dataset scripts (paths, dates, a polite HTTP session, provenance records)."""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import time
from pathlib import Path

import requests
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / ".env")
DATASET = ROOT / "data"
RAW = Path(os.getenv("RAW_DATA_DIR") or DATASET / "raw")      # the original downloads: large, needed only to rebuild the data, and allowed to live outside the project
PROCESSED = DATASET / "processed"
DOCS = DATASET / "medical_documents"
META = DATASET / "metadata"
USER_AGENT = "healthassist-dataset-collector/1.0 (educational project; polite, rate-limited)"


def shown(path: Path) -> str:
    """The name a file is recorded under: relative to the project, with the raw downloads always written as data/raw/... wherever they really are."""
    path = Path(path)
    if path.is_relative_to(RAW):
        return (Path("data/raw") / path.relative_to(RAW)).as_posix()
    return path.relative_to(ROOT).as_posix()


def located(name: str) -> Path:
    """The file a recorded name points to. Also reads the names written before the data folders were merged (dataset/...)."""
    name = name.replace("\\", "/")
    if name == "data/raw/medquad_raw.csv":
        name = "data/raw/medquad/medquad_raw.csv"
    for prefix in ("dataset/raw/", "data/raw/"):
        if name.startswith(prefix):
            return RAW / name[len(prefix):]
    if name.startswith("dataset/"):
        return DATASET / name[len("dataset/"):]
    return ROOT / name


def today() -> str:
    return dt.date.today().isoformat()


def session() -> requests.Session:
    s = requests.Session()
    s.headers.update({"User-Agent": USER_AGENT, "Accept": "*/*"})
    return s


def polite_get(s: requests.Session, url: str, delay: float = 1.5, retries: int = 2, **kw) -> requests.Response:
    """GET with a pause before each request and a couple of retries; raises on the final failure."""
    last: Exception | None = None
    for attempt in range(retries + 1):
        time.sleep(delay)
        try:
            r = s.get(url, timeout=kw.pop("timeout", 40), **kw)
            r.raise_for_status()
            return r
        except requests.RequestException as e:
            last = e
            delay *= 2
    raise last  # type: ignore[misc]


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def write_json(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def write_status(name: str, **fields) -> None:
    """Every collection script records what it did (and honestly what it could not do) in data/metadata/<name>.json."""
    write_json(META / f"{name}.json", {"collected_at": today(), **fields})
