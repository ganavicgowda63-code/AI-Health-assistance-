"""Shared helpers for the Phase 2 preprocessing scripts: paths, logging, input validation, writers, hashing and the per-dataset report object.

Rules every script follows (they are tested in backend/tests/data_pipeline/test_phase2_preprocessing.py):
  * raw data and Phase 1 outputs are only ever READ; cleaned data goes to data/processed/<name>/ and reports to data/reports/;
  * nothing is invented: a value that is missing in the source stays null/empty and is flagged;
  * every removal is written to a "removed" file with its reason, so no record disappears silently;
  * the same input always gives the same output (no randomness, stable ids from the source row number).
"""
from __future__ import annotations

import hashlib
import json
import logging
import sys
from pathlib import Path
from typing import Any, Iterable

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[3]
SCRIPTS = ROOT / "scripts" / "data"
for p in (SCRIPTS, SCRIPTS / "preprocessing"):     # lets scripts import phase1_common / collect_hospital_data when run from anywhere
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from phase1_common import RAW, shown  # noqa: E402

DATASET = ROOT / "data"
PROCESSED = DATASET / "processed"
REPORTS = DATASET / "reports"
MEDQUAD_RAW = RAW / "medquad"                       # MedQuAD's repository and the flat table made from it


def get_logger(name: str) -> logging.Logger:
    """A logger that prints to the console and appends to data/reports/preprocessing.log."""
    log = logging.getLogger(name)
    if log.handlers:
        return log
    log.setLevel(logging.INFO)
    fmt = logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s", "%H:%M:%S")
    console = logging.StreamHandler(sys.stdout)
    console.setFormatter(fmt)
    log.addHandler(console)
    try:
        REPORTS.mkdir(parents=True, exist_ok=True)
        file = logging.FileHandler(REPORTS / "preprocessing.log", encoding="utf-8")
        file.setFormatter(fmt)
        log.addHandler(file)
    except OSError:                                  # a read-only disk must not stop the cleaning
        pass
    return log


# ------------------------------------------------------------------ input validation
def require_file(path: Path, what: str, produced_by: str) -> Path:
    """Fail early and clearly when an input is missing, instead of a confusing error half way through."""
    if not path.is_file():
        raise FileNotFoundError(f"{what} not found at {path.relative_to(ROOT) if path.is_relative_to(ROOT) else path}. It is produced by: {produced_by}")
    if path.stat().st_size == 0:
        raise ValueError(f"{what} is empty: {path}")
    return path


def require_columns(df: pd.DataFrame, columns: Iterable[str], what: str) -> None:
    missing = [c for c in columns if c not in df.columns]
    if missing:
        raise ValueError(f"{what} is missing the expected column(s) {missing}; it has {list(df.columns)[:15]}")


def read_csv_text(path: Path, **kw) -> pd.DataFrame:
    """Reads every column as text (so '007' stays '007' and nothing is silently turned into a number) and keeps empty cells as ''."""
    return pd.read_csv(path, dtype=str, keep_default_na=False, na_values=[], encoding_errors="replace", **kw)


# ------------------------------------------------------------------ writers
def _clean(obj: Any):
    if isinstance(obj, (np.integer,)):
        return int(obj)
    if isinstance(obj, (np.floating,)):
        return None if np.isnan(obj) else float(obj)
    if isinstance(obj, (np.bool_,)):
        return bool(obj)
    if isinstance(obj, (set, tuple)):
        return list(obj)
    if isinstance(obj, Path):
        return str(obj)
    raise TypeError(f"cannot write {type(obj)} to JSON")


def write_json(path: Path, obj: Any) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=2, ensure_ascii=False, default=_clean) + "\n", encoding="utf-8")
    return path


def write_jsonl(path: Path, records: Iterable[dict]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as f:
        for r in records:
            f.write(json.dumps(r, ensure_ascii=False, default=_clean) + "\n")
    return path


def write_csv(df: pd.DataFrame, path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(path, index=False, encoding="utf-8")
    return path


def rel(path: Path) -> str:
    return shown(path)


def records_of(df: pd.DataFrame) -> list[dict]:
    """DataFrame rows as dicts with real nulls (NaN and pd.NA become None) for JSON output."""
    out = []
    for row in df.to_dict(orient="records"):
        out.append({k: (None if (v is None or (isinstance(v, float) and np.isnan(v)) or v is pd.NA) else v) for k, v in row.items()})
    return out


# ------------------------------------------------------------------ hashing (to prove raw data was not touched)
def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


# ------------------------------------------------------------------ the report every script writes
class Report:
    """Collects what a preprocessing script did, in numbers, and saves it as data/reports/<name>.json (docs/data/preprocessing_report.md is built from these)."""

    def __init__(self, dataset: str, inputs: list[Path], outputs_dir: Path):
        self.data: dict[str, Any] = {"dataset": dataset, "inputs": [rel(p) for p in inputs], "outputs_dir": rel(outputs_dir), "steps": [], "outputs": {}, "quality": {}, "notes": []}

    def step(self, name: str, records_before: int, records_after: int, detail: str = "") -> None:
        self.data["steps"].append({"step": name, "records_before": int(records_before), "records_after": int(records_after), "changed_or_removed": int(records_before - records_after), "detail": detail})

    def output(self, label: str, path: Path, rows: int | None = None) -> None:
        self.data["outputs"][label] = {"path": rel(path), "rows": rows}

    def quality(self, **kw) -> None:
        self.data["quality"].update(kw)

    def note(self, text: str) -> None:
        self.data["notes"].append(text)

    def save(self, name: str) -> Path:
        return write_json(REPORTS / f"{name}.json", self.data)
