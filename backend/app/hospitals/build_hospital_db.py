"""Build the hospital database from the Phase 2 cleaned hospital file.

    python -m backend.app.hospitals.build_hospital_db                       # data/processed/hospitals/hospitals_clean.csv -> data/db/hospitals.sqlite
    python -m backend.app.hospitals.build_hospital_db --source other.csv --out other.sqlite

The source file is only read (its SHA-256 is recorded in the database so a rebuild shows whether the source changed). The database is built in a temporary file and moved into place at the end.
Takes a few seconds.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from .hospital_store import DEFAULT_DB, DEFAULT_SOURCE, build_database, read_cleaned_hospitals, sha256_of


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--source", type=Path, default=DEFAULT_SOURCE)
    ap.add_argument("--out", type=Path, default=DEFAULT_DB)
    args = ap.parse_args(argv)
    if not args.source.is_file():
        print(f"source file not found: {args.source}")
        return 1
    description = {"file": args.source.name, "sha256": sha256_of(args.source), "bytes": args.source.stat().st_size}
    report = build_database(read_cleaned_hospitals(args.source), args.out, description)
    print(json.dumps({**report, "source": description}, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
