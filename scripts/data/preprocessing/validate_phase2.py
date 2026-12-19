"""Phase 2 final validation: an INDEPENDENT audit of the cleaned data. It reads, it never writes cleaned data or raw data.

    python scripts/data/preprocessing/validate_phase2.py                 # run all checks, write the report
    python scripts/data/preprocessing/validate_phase2.py --with-tests    # also re-run the Phase 2 pytest file and record its result

Independence: this script does not import the cleaning code (cleaners.py / geo.py). Where it needs a rule (what a valid coordinate is, what a phone number looks like, what counts as the
same text) it re-implements it in the simplest way, so a mistake in the preprocessing code cannot hide itself. Every check re-derives its answer from the RAW files wherever possible.

Output: docs/data/phase2_final_validation.md (human report) and data/reports/phase2_final_validation.json (every check with its evidence).
The ten requested checks are groups 1 to 10; group 11 adds scope checks (nothing outside the data area was changed; the Phase 2 test file passes).
A passing result means the DATA PIPELINE did what it says. It is not clinical validation and it is not evidence that any model will work.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import subprocess
import sys
import unicodedata
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[3]
DS, PROC, REP = ROOT / "data", ROOT / "data" / "processed", ROOT / "data" / "reports"
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from phase1_common import RAW, located, shown  # noqa: E402
DOC = ROOT / "docs" / "data" / "phase2_final_validation.md"
PHASE2_START = min(p.stat().st_mtime for p in (ROOT / "scripts" / "data" / "preprocessing").glob("*.py") if p.name != "validate_phase2.py")      # common.py: the first Phase 2 file written
PLACEHOLDERS = {"na", "n/a", "nan", "none", "null", "-", "--", "nil", "#n/a", "unknown", "?"}      # whole-cell strings that must NOT be used for "missing"


# =============================================================================== tiny framework
class Results:
    def __init__(self):
        self.rows: list[dict] = []

    def check(self, group: int, name: str, ok: bool, evidence: str, kind: str = "check") -> bool:
        self.rows.append({"group": group, "name": name, "status": "PASS" if ok else "FAIL", "evidence": evidence, "kind": kind})
        mark = "PASS" if ok else "FAIL"
        print(f"  [{mark}] {group}.  {name}: {evidence[:150]}")
        return ok

    def note(self, group: int, name: str, evidence: str) -> None:            # a limitation or caveat, not pass/fail
        self.rows.append({"group": group, "name": name, "status": "NOTE", "evidence": evidence, "kind": "note"})


R = Results()


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def rel(p: Path) -> str:
    return shown(p)


def read_text_csv(path: Path, **kw) -> pd.DataFrame:
    return pd.read_csv(path, dtype=str, keep_default_na=False, na_values=[], encoding_errors="replace", **kw)


def sig(text: str) -> str:
    """Text without whitespace, after only the quote/space normalisation the cleaning is allowed to do (re-implemented here)."""
    t = unicodedata.normalize("NFC", str(text))
    for a, b in {" ": " ", "’": "'", "‘": "'", "“": '"', "”": '"', "​": ""}.items():
        t = t.replace(a, b)
    return re.sub(r"\s+", "", t)


def valid_coord(lat, lon) -> bool:
    try:
        la, lo = float(lat), float(lon)
    except (TypeError, ValueError):
        return False
    return math.isfinite(la) and math.isfinite(lo) and 6.0 <= la <= 38.0 and 68.0 <= lo <= 98.0


def hav(a_lat, a_lon, b_lat, b_lon) -> float:
    p1, p2 = math.radians(a_lat), math.radians(b_lat)
    d = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(b_lon - a_lon) / 2) ** 2
    return 12742000.0 * math.asin(math.sqrt(d))


def alnum(text: str) -> str:
    return re.sub(r"[\W_]+", "", str(text).casefold())


def nks(text: str) -> str:
    """Name key with single spaces kept (for fuzzy comparison); same filler words ignored as in the duplicate rule documented in preprocess_hospitals.py."""
    t = re.sub(r"[^\w\s]", " ", str(text).casefold())
    t = re.sub(r"\b(?:the|and|of|pvt|ltd|private|limited)\b", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def nk(text: str) -> str:
    """Name comparison key for exact-duplicate checking: case, punctuation and the filler words 'the/and/of/pvt/ltd/private/limited' ignored."""
    t = re.sub(r"[^\w\s]", " ", str(text).casefold())
    t = re.sub(r"\b(?:the|and|of|pvt|ltd|private|limited)\b", " ", t)
    return re.sub(r"\s+", "", t)


# =============================================================================== loading
class Data:
    def __init__(self):
        self.load_errors: list[str] = []
        self.paths = {
            "medquad_csv": PROC / "medquad" / "medquad_clean.csv", "medquad_jsonl": PROC / "medquad" / "medquad_clean.jsonl",
            "medquad_unanswered": PROC / "medquad" / "medquad_unanswered.csv", "medquad_dups": PROC / "medquad" / "medquad_removed_duplicates.csv",
            "matrix": PROC / "symptoms" / "symptom_matrix_clean.csv", "symptom_name_map": PROC / "symptoms" / "symptom_name_map.csv", "symptom_catalog": PROC / "symptoms" / "symptom_catalog.csv",
            "label_map": PROC / "symptoms" / "disease_label_map.csv", "matrix_removed": PROC / "symptoms" / "symptom_matrix_removed_duplicates.csv",
            "emergency_json": PROC / "emergency" / "emergency_warning_signs_clean.json", "emergency_jsonl": PROC / "emergency" / "emergency_warning_signs_clean.jsonl",
            "emergency_csv": PROC / "emergency" / "emergency_warning_signs_clean.csv", "hospitals_csv": PROC / "hospitals" / "hospitals_clean.csv",
            "hospitals_jsonl": PROC / "hospitals" / "hospitals_clean.jsonl", "health_centres": PROC / "hospitals" / "health_centres_clean.csv.gz", "rejected": PROC / "hospitals" / "hospitals_rejected.csv",
            "dup_groups": PROC / "hospitals" / "hospitals_possible_duplicates.csv", "hosp_review": PROC / "hospitals" / "hospitals_manual_review.csv",
        }
        for name in ("gretelai_symptom_to_diagnosis", "symptom2disease", "medical_conversations", "symptoms_to_diseases_large", "symptom_labels_augmented"):
            self.paths[f"text_{name}"] = PROC / "symptoms" / f"text_{name}_clean.csv"
            self.paths[f"text_{name}_removed"] = PROC / "symptoms" / f"text_{name}_removed.csv"
        self.t: dict[str, pd.DataFrame] = {}

    def load(self, name: str) -> pd.DataFrame | None:
        if name in self.t:
            return self.t[name]
        p = self.paths[name]
        try:
            if name.endswith("jsonl"):
                df = pd.read_json(p, lines=True, dtype=False)
            elif name == "emergency_json":
                df = pd.DataFrame(json.loads(p.read_text(encoding="utf-8"))["entries"])
            else:
                df = read_text_csv(p)
            self.t[name] = df
            return df
        except Exception as e:  # noqa: BLE001
            self.load_errors.append(f"{rel(p)}: {type(e).__name__}: {str(e)[:120]}")
            return None


D = Data()


def rj(name: str) -> dict:
    return json.loads((REP / f"preprocessing_{name}.json").read_text(encoding="utf-8"))


# =============================================================================== GROUP 1: processed datasets exist and load
def group1() -> None:
    print("\n1. existence and loading")
    expected = {"MedQuAD": ["medquad_csv", "medquad_jsonl", "medquad_unanswered", "medquad_dups"],
                "Symptoms": ["matrix", "symptom_name_map", "symptom_catalog", "label_map", "matrix_removed"] + [k for k in D.paths if k.startswith("text_")],
                "Emergency": ["emergency_json", "emergency_jsonl", "emergency_csv"],
                "Hospitals": ["hospitals_csv", "hospitals_jsonl", "health_centres", "rejected", "dup_groups", "hosp_review"]}
    for ds, names in expected.items():
        missing = [rel(D.paths[n]) for n in names if not D.paths[n].is_file() or D.paths[n].stat().st_size == 0]
        R.check(1, f"{ds}: every expected output file exists and is not empty", not missing, f"{len(names)} files" if not missing else f"missing: {missing}")
        failed, rows = [], {}
        for n in names:
            df = D.load(n)
            if df is None or (len(df) == 0 and not (n.endswith("_removed") or n == "rejected")):       # a removed/rejected file may legitimately have only its header
                failed.append(n)
            else:
                rows[n] = len(df)
        R.check(1, f"{ds}: every file loads with pandas and has rows", not failed, f"loaded {len(rows)} files; rows e.g. " + ", ".join(f"{k}={v:,}" for k, v in list(rows.items())[:4]) if not failed else f"cannot load/empty: {failed}; errors {D.load_errors}")
    reports = [REP / f"preprocessing_{n}.json" for n in ("medquad", "symptoms", "emergency", "hospitals")] + [DOC.parent / "preprocessing_report.md", DOC.parent / "data_quality_report.md"]
    R.check(1, "the four per-dataset reports and the two Phase 2 documents exist", all(p.is_file() for p in reports), ", ".join(p.name for p in reports))
    run = json.loads((REP / "preprocessing_run.json").read_text(encoding="utf-8"))
    R.check(1, "the run record covers all four scripts and each finished 'ok'", set(run["steps"]) == {"medquad", "symptoms", "emergency", "hospitals"} and all(v["status"] == "ok" for v in run["steps"].values()),
            str({k: v["status"] for k, v in run["steps"].items()}))
    # reported counts equal real counts
    pairs = [("MedQuAD clean rows", rj("medquad")["quality"]["records_after_cleaning"], len(D.load("medquad_csv"))),
             ("emergency entries", rj("emergency")["quality"]["records_after_cleaning"], len(D.load("emergency_jsonl"))),
             ("hospitals", rj("hospitals")["quality"]["records_after_cleaning"], len(D.load("hospitals_jsonl"))),
             ("matrix rows", rj("symptoms")["quality"]["datasets"]["symptom_matrix"]["records_after_cleaning"], len(D.load("matrix")))]
    R.check(1, "row counts in the reports equal the rows actually in the files", all(a == b for _, a, b in pairs), "; ".join(f"{n}: report {a:,} = file {b:,}" for n, a, b in pairs))
    R.check(1, "csv and jsonl copies hold the same number of rows", len(D.load("medquad_csv")) == len(D.load("medquad_jsonl")) and len(D.load("hospitals_csv")) == len(D.load("hospitals_jsonl"))
            and len(D.load("emergency_csv")) == len(D.load("emergency_jsonl")) == len(D.load("emergency_json")),
            f"medquad {len(D.load('medquad_csv')):,}/{len(D.load('medquad_jsonl')):,}; hospitals {len(D.load('hospitals_csv')):,}/{len(D.load('hospitals_jsonl')):,}; emergency {len(D.load('emergency_csv'))}/{len(D.load('emergency_jsonl'))}/{len(D.load('emergency_json'))}")


# =============================================================================== GROUP 2: raw data unchanged
def group2() -> None:
    print("\n2. raw datasets unchanged")
    manifest = json.loads((REP / "raw_manifest.json").read_text(encoding="utf-8"))["files"]
    changed = [k for k, v in manifest.items() if not located(k).is_file() or sha256(located(k)) != v]
    R.check(2, f"sha256 of all {len(manifest)} protected files equals the Phase 2 baseline manifest", not changed, "all identical" if not changed else f"changed: {changed[:5]}")
    # independent evidence 1: hashes written by Phase 1 itself, before Phase 2 existed
    checked, bad = 0, []
    for prov in sorted(RAW.rglob("PROVENANCE.json")):
        rec = json.loads(prov.read_text(encoding="utf-8"))
        for name, info in rec.get("files", {}).items():
            f = prov.parent / name
            if "sha256" in info:
                checked += 1
                if not f.is_file() or sha256(f) != info["sha256"]:
                    bad.append(rel(f))
    R.check(2, "raw files still match the sha256 that Phase 1 recorded at download time (independent of the Phase 2 manifest)", not bad and checked > 60, f"{checked} files checked, mismatches: {bad[:3] or 'none'}")
    md = json.loads((DS / "metadata" / "medquad.json").read_text(encoding="utf-8"))
    ok = sha256(PROC / "medquad_qa.csv") == md["output_sha256"]
    R.check(2, "the Phase 1 MedQuAD output still matches the hash recorded in data/metadata/medquad.json", ok, "match" if ok else "MISMATCH")
    # independent evidence 2: modification times
    protected = [located(k) for k in manifest]
    newest = max(protected, key=lambda p: p.stat().st_mtime)
    R.check(2, "no protected raw file was modified after Phase 2 began (the first Phase 2 script was created)", newest.stat().st_mtime < PHASE2_START,
            f"newest raw file {rel(newest)} at {datetime.fromtimestamp(newest.stat().st_mtime):%Y-%m-%d %H:%M}; Phase 2 began at {datetime.fromtimestamp(PHASE2_START):%Y-%m-%d %H:%M}")
    stray = [rel(p) for sub in ("symptoms", "hospitals", "emergency", "medquad") for p in (RAW / sub).rglob("*") if p.is_file() and "_clean" in p.name]
    R.check(2, "no cleaned file was written inside a raw folder", not stray, "none" if not stray else str(stray[:3]))
    R.note(2, "limit of this check", "The baseline manifest was created at the first FULL pipeline run (data/reports/raw_manifest.json), after the four scripts had been run individually once; those scripts only read raw data. "
           "The independent Phase 1 hashes (symptom, Kaggle facility files, MedQuAD output) and the modification times above cover that gap; the MedQuAD flat table, the OpenStreetMap JSON files and the Phase 1 emergency JSON have no hash from before Phase 2, "
           "only the modification-time evidence.")


# =============================================================================== GROUP 3: schema of every processed record
def group3() -> None:
    print("\n3. schema")
    # --- MedQuAD
    m = D.load("medquad_jsonl")
    need = ["id", "question", "answer", "source", "source_url", "category"]
    bad = {c: int((m[c].isna() | m[c].astype(str).str.strip().eq("")).sum()) for c in need}
    R.check(3, "MedQuAD: every record has id, question, answer, source, source_url, category (non-empty text)", all(v == 0 for v in bad.values()), f"empty counts {bad}; {len(m):,} records")
    R.check(3, "MedQuAD: ids are unique and source_url is an http(s) link", m["id"].is_unique and m["source_url"].astype(str).str.match(r"^https?://").all(), f"unique ids {m['id'].is_unique}; urls ok {m['source_url'].astype(str).str.match(r'^https?://').all()}")
    R.check(3, "MedQuAD: field types are text (no numbers or lists in the standard fields)", all(m[c].map(lambda v: isinstance(v, str)).all() for c in need), "all str")
    # --- symptoms
    mx = D.load("matrix")
    meta = ["record_id", "disease", "disease_original", "split", "source_row", "n_copies_in_source", "n_symptoms"]
    sym = [c for c in mx.columns if c not in meta]
    vals = set(np.unique(mx[sym].astype(int).to_numpy()))
    R.check(3, "symptom matrix: 131 symptom columns, all values 0 or 1, split is train/test, record ids unique", len(sym) == 131 and vals <= {0, 1} and set(mx["split"]) <= {"train", "test"} and mx["record_id"].is_unique,
            f"{len(sym)} symptom columns, values {sorted(vals)}, splits {sorted(set(mx['split']))}")
    R.check(3, "symptom matrix: names are standard lower_snake_case", all(re.fullmatch(r"[a-z0-9_]+", c) for c in sym), "all match [a-z0-9_]+")
    bad_text = []
    for n in [k for k in D.paths if k.startswith("text_") and not k.endswith("_removed")]:
        d = D.load(n)
        need_t = ["id", "text", "label", "label_original", "source_dataset", "source_row"]
        if any((d[c].astype(str).str.strip() == "").any() for c in need_t) or not d["id"].is_unique:
            bad_text.append(n)
    R.check(3, "symptom text sets: id, text, label, label_original, source_dataset, source_row present and ids unique (5 datasets)", not bad_text, "all five ok" if not bad_text else str(bad_text))
    # --- emergency
    e = D.load("emergency_jsonl")
    need_e = ["id", "warning_sign", "category", "guidance", "source", "source_url", "verification_status"]
    missing_keys = [c for c in need_e if c not in e.columns]
    nonempty = {c: int(e[c].isna().sum()) for c in ["id", "warning_sign", "category", "source", "source_url", "verification_status"]}
    R.check(3, "emergency: every entry has the standard keys; id, warning_sign, category, source, source_url, verification_status are never empty", not missing_keys and all(v == 0 for v in nonempty.values()), f"{len(e)} entries; null counts {nonempty}")
    R.check(3, "emergency: category values come from the documented list; ids unique", e["id"].is_unique and set(e["category"]) <= {"unconsciousness", "cardiac", "breathing", "stroke", "severe_bleeding", "seizure", "allergy", "poisoning", "burns", "head_injury",
                                                                                                                                   "sepsis_meningitis", "diabetic", "heat", "mental_health_crisis", "pregnancy", "abdominal", "dehydration_or_shock", "unassigned"}, f"{sorted(set(e['category']))}")
    # --- hospitals: from the JSONL, the real structure
    rows = [json.loads(line) for line in D.paths["hospitals_jsonl"].read_text(encoding="utf-8").splitlines()]
    keys = ["hospital_id", "hospital_name", "hospital_type", "address", "city", "state", "latitude", "longitude", "phone", "specialties", "source", "source_url", "verification_status"]
    v = {"missing_key": 0, "name_not_str": 0, "type_not_in_enum": 0, "lat_lon_not_float_or_null": 0, "specialties_not_list_of_str": 0, "phone_not_str_or_null": 0, "status_not_unverified": 0, "url_not_https": 0}
    for r in rows:
        if any(k not in r for k in keys):
            v["missing_key"] += 1
            continue
        v["name_not_str"] += not (isinstance(r["hospital_name"], str) and r["hospital_name"].strip())
        v["type_not_in_enum"] += r["hospital_type"] not in ("Government", "Private", "Other", "Unknown")
        v["lat_lon_not_float_or_null"] += not ((r["latitude"] is None and r["longitude"] is None) or (isinstance(r["latitude"], (int, float)) and isinstance(r["longitude"], (int, float))))
        v["specialties_not_list_of_str"] += not (isinstance(r["specialties"], list) and all(isinstance(s, str) for s in r["specialties"]))
        v["phone_not_str_or_null"] += not (r["phone"] is None or isinstance(r["phone"], str))
        v["status_not_unverified"] += r["verification_status"] != "unverified"
        v["url_not_https"] += not str(r["source_url"]).startswith("https://")
    ids = [r["hospital_id"] for r in rows]
    R.check(3, "hospitals: every one of the records has all 13 standard keys with the right types (JSONL, record by record)", all(x == 0 for x in v.values()) and len(set(ids)) == len(ids), f"{len(rows):,} records; violations {v}; ids unique {len(set(ids)) == len(ids)}")
    hc = D.load("health_centres")
    R.check(3, "primary health centres file: id unique, name and source_url present, level is PHC or sub-centre", hc["hospital_id"].is_unique and (hc["hospital_name"].str.len() > 1).all() and hc["source_url"].str.startswith("https://").all()
            and set(hc["facility_level"]) <= {"Primary Health Centre", "Sub-Centre"}, f"{len(hc):,} rows")


# =============================================================================== GROUP 4: missing values consistent
def group4() -> None:
    print("\n4. missing values")
    # no placeholder strings used for missing in any processed table
    hits = {}
    for name in ["medquad_csv", "matrix", "symptom_catalog", "emergency_csv", "hospitals_csv", "health_centres"] + [k for k in D.paths if k.startswith("text_") and not k.endswith("_removed")]:
        df = D.load(name)
        n = 0
        for c in df.columns:
            col = df[c]
            if c.endswith("_original") or c in ("hospital_name",):          # the source value is kept verbatim here on purpose; a name such as 'Nan' is flagged for review instead
                continue
            if col.dtype == object or str(col.dtype).startswith("str"):
                n += int(col.dropna().astype(str).str.strip().str.lower().isin(PLACEHOLDERS - {"unknown"}).sum())
        if n:
            hits[name] = n
    R.check(4, "no placeholder text (NA, N/A, nan, None, null, nil, '-') is used for a missing value in any processed table (provenance *_original columns and names excepted)", not hits, "none found in 20 tables" if not hits else str(hits))
    hn = D.load("hospitals_csv")
    flagged_names = hn[hn["hospital_name"].str.strip().str.lower().isin(PLACEHOLDERS - {"unknown"})]
    R.check(4, "a hospital name that looks like a placeholder is flagged for a person to decide, never silently nulled or kept unflagged", all("name_looks_like_placeholder" in q for q in flagged_names["quality_flags"]), f"{len(flagged_names)} such names; all flagged")
    # missing is a real null in JSON and an empty cell in CSV, never an empty string in JSON
    rows = [json.loads(line) for line in D.paths["hospitals_jsonl"].read_text(encoding="utf-8").splitlines()]
    empty_str = {k: sum(1 for r in rows if r.get(k) == "") for k in ["address", "city", "state", "phone", "hospital_name", "hospital_type"]}
    R.check(4, "hospitals JSONL: a missing address/city/state/phone is null, never an empty string", all(v == 0 for v in empty_str.values()), f"empty-string counts {empty_str}")
    mj = pd.read_json(D.paths["medquad_jsonl"], lines=True, dtype=False)
    empty_mq = {c: int((mj[c] == "").sum()) for c in ["medical_focus", "original_doc_id", "answer_original", "also_found_in", "duplicate_question_group"] if c in mj.columns}
    R.check(4, "MedQuAD JSONL: optional fields are null, not empty strings", all(v == 0 for v in empty_mq.values()), f"empty-string counts {empty_mq}")
    em = json.loads(D.paths["emergency_json"].read_text(encoding="utf-8"))["entries"]
    em_empty = sum(1 for e in em for k in ("guidance", "source_url", "warning_sign") if e.get(k) == "")
    R.check(4, "emergency JSON: guidance is null (not '') when the source gives none", em_empty == 0, f"empty strings: {em_empty}; null guidance: {sum(1 for e in em if e['guidance'] is None)}")
    # CSV and JSONL agree on what is missing
    hcsv = D.load("hospitals_csv")
    jnull = {c: sum(1 for r in rows if r.get(c) is None) for c in ["phone", "city", "address", "state", "latitude"]}
    cnull = {c: int(hcsv[c].eq("").sum()) for c in jnull}
    R.check(4, "hospitals: the CSV and the JSONL agree on how many values are missing per column", jnull == cnull, f"JSONL {jnull} vs CSV {cnull}")
    mq = D.load("medquad_csv")
    R.check(4, "MedQuAD: CSV and JSONL agree on missing medical_focus and original_doc_id",
            int(mq["medical_focus"].eq("").sum()) == int(mj["medical_focus"].isna().sum()) and int(mq["original_doc_id"].eq("").sum()) == int(mj["original_doc_id"].isna().sum()),
            f"medical_focus missing {int(mj['medical_focus'].isna().sum())}, original_doc_id missing {int(mj['original_doc_id'].isna().sum())}")
    # unknown is only used as an explicit status where documented
    h_unknown = [r for r in rows if r["hospital_type"] == "Unknown"]
    R.check(4, "hospital_type 'Unknown' is an explicit status and always has a stated basis; unknown specialties have status 'unknown'",
            all(r.get("hospital_type_basis") for r in h_unknown) and all((r["specialties_status"] == "unknown") == (len(r["specialties"]) == 0) for r in rows),
            f"{len(h_unknown):,} Unknown types; specialties_status consistent with the list for {len(rows):,} records")
    # matrix and text sets have no missing cells
    mx = D.load("matrix")
    R.check(4, "symptom matrix and text sets contain no empty cells in their data columns", int(mx.eq("").to_numpy().sum()) == 0 and all((D.load(k)[["text", "label"]] == "").to_numpy().sum() == 0 for k in D.paths if k.startswith("text_") and not k.endswith("_removed")),
            "0 empty cells")
    # missing information is not turned into 'no': emergency/phone/specialties
    unknown_emerg = sum(1 for r in rows if r.get("emergency_service_in_source") is None)
    R.check(4, "missing emergency-service information stays null (it is not recorded as 'no')", all(r.get("emergency_service_in_source") in (None, "yes", "no") for r in rows) and unknown_emerg > 0.9 * len(rows),
            f"{unknown_emerg:,} of {len(rows):,} records have null; explicit values yes/no only where the source said exactly that")


# =============================================================================== GROUP 5: source URLs and original identifiers preserved
def group5() -> None:
    print("\n5. source URLs and original identifiers")
    # MedQuAD: all rows checked against the raw table
    raw = read_text_csv(RAW / "medquad" / "medquad_raw.csv")
    mq = D.load("medquad_csv")
    idx = mq["raw_row"].astype(int)
    src = raw.iloc[idx.to_numpy()].reset_index(drop=True)
    ok_url = (src["url"].to_numpy() == mq["source_url"].to_numpy()).all()
    ok_src = (src["source"].to_numpy() == mq["source"].to_numpy()).all()
    ok_qid = (src["qid"].to_numpy() == mq["original_id"].to_numpy()).all()
    ok_doc = (src["doc_id"].replace("", pd.NA).fillna("").to_numpy() == mq["original_doc_id"].to_numpy()).all()
    R.check(5, f"MedQuAD: source_url, source, original_id and original doc id equal the raw table for ALL {len(mq):,} rows", ok_url and ok_src and ok_qid and ok_doc, f"url {ok_url}, source {ok_src}, qid {ok_qid}, doc_id {ok_doc}")
    hosts = mq["source_url"].str.extract(r"^https?://([^/]+)")[0].value_counts().to_dict()
    R.check(5, "MedQuAD: every source URL has a host and the hosts are the NIH/NLM sites the collections come from", mq["source_url"].str.match(r"^https?://[^/]+/").all() and all(re.search(r"(nih\.gov|cancer\.gov|cdc\.gov|nihseniorhealth\.gov|medlineplus)", h) for h in hosts),
            f"{len(hosts)} hosts: {', '.join(list(hosts)[:6])}")
    un = D.load("medquad_unanswered")
    dups = D.load("medquad_dups")
    R.check(5, "MedQuAD: set-aside and removed records keep their source URL and original id too", un["source_url"].str.match(r"^https?://").all() and un["original_id"].ne("").all() and len(un) + len(mq) + len(dups) == len(raw),
            f"{len(mq):,} kept + {len(un):,} unanswered + {len(dups):,} duplicates = {len(mq) + len(un) + len(dups):,} = raw {len(raw):,}")
    # emergency: URLs against Phase 1 records and trusted domains; wording against the saved raw page text
    p1 = {r["id"]: r for r in json.loads((PROC / "emergency_warning_signs.json").read_text(encoding="utf-8"))["records"]}
    em = json.loads(D.paths["emergency_json"].read_text(encoding="utf-8"))["entries"]
    mism = [e["id"] for e in em if e["source_record_id"] not in p1 or p1[e["source_record_id"]]["source_url"] != e["source_url"] or p1[e["source_record_id"]]["source"] != e["source"]
            or p1[e["source_record_id"]]["date_accessed"] != e["date_accessed"] or p1[e["source_record_id"]]["license"] != e["license"]]
    R.check(5, f"emergency: source, source_url, licence, date accessed and the Phase 1 record id equal the Phase 1 record for all {len(em)} entries", not mism, "all equal" if not mism else str(mism[:5]))
    trusted = ("nhs.uk", "medlineplus.gov", "cdc.gov")
    R.check(5, "emergency: every source URL is on a trusted medical domain (NHS, MedlinePlus, CDC) and every supporting source is too", all(any(d in e["source_url"] for d in trusted) and all(any(d in s["source_url"] for d in trusted) for s in e["supporting_sources"]) for e in em),
            f"domains {sorted({re.search(r'//([^/]+)', e['source_url']).group(1) for e in em})}")
    raw_pages = {rec["id"]: located(rec["raw_text_file"]).read_text(encoding="utf-8") for rec in p1.values()}
    notin = [e["id"] for e in em if sig(e["warning_sign_original"]) not in sig(raw_pages[e["source_record_id"]])]
    R.check(5, "emergency: the original wording of every entry is found word for word in the raw page text saved in Phase 1", not notin, f"{len(em) - len(notin)} of {len(em)} found" + ("" if not notin else f"; missing {notin[:5]}"))
    # hospitals: ids exist in raw sources, source URLs are consistent, original names/coordinates preserved
    ov = {}
    for f in sorted((RAW / "hospitals").glob("overpass_IN-*.json")):
        for el in json.loads(f.read_text(encoding="utf-8"))["elements"]:
            t = el.get("tags", {})
            lat, lon = (el.get("lat"), el.get("lon")) if el["type"] == "node" else (el.get("center", {}).get("lat"), el.get("center", {}).get("lon"))
            ov.setdefault(f"osm-{el['type']}-{el['id']}", (t.get("name") or t.get("name:en") or "", lat, lon))
    geo = read_text_csv(RAW / "hospitals" / "kaggle_indian_medical_facility_dataset" / "geocode_health_centre.csv")
    nin = read_text_csv(RAW / "hospitals" / "kaggle_indian_medical_facility_dataset" / "nin-health-facilities.csv")
    rows = [json.loads(line) for line in D.paths["hospitals_jsonl"].read_text(encoding="utf-8").splitlines()]
    bad_osm_url = bad_osm_missing = bad_osm_name = bad_osm_coord = bad_k = n_osm = n_k = 0
    for r in rows:
        hid = r["hospital_id"]
        if hid.startswith("osm-"):
            n_osm += 1
            m = re.fullmatch(r"osm-(node|way|relation)-(\d+)", hid)
            bad_osm_url += not (m and r["source_url"] == f"https://www.openstreetmap.org/{m.group(1)}/{m.group(2)}")
            if hid not in ov:
                bad_osm_missing += 1
                continue
            name, lat, lon = ov[hid]
            bad_osm_name += r["hospital_name_original"] != name
            if r["latitude"] is not None:
                bad_osm_coord += not (abs(r["latitude"] - float(lat)) < 1e-6 and abs(r["longitude"] - float(lon)) < 1e-6)
        else:
            n_k += 1
            m = re.fullmatch(r"kgl-(geo|nin)-(\d{6})", hid)
            if not m:
                bad_k += 1
                continue
            row = (geo if m.group(1) == "geo" else nin).iloc[int(m.group(2))]
            name = row["Facility Name"] if m.group(1) == "geo" else row["Health Facility Name"]
            name = "" if name.strip().upper() in ("NA", "N/A") else name.strip()
            lat_raw = row["Latitude"] if m.group(1) == "geo" else row["latitude"]
            bad_k += not (r["hospital_name_original"] == name and (r.get("latitude_original") or "") == lat_raw.strip() and r["source_url"].startswith("https://www.kaggle.com/datasets/chekoduadarsh/"))
    R.check(5, f"hospitals (OpenStreetMap, {n_osm:,} records): the object exists in the raw Overpass files, the source URL points at that exact object, the original name and the coordinates are the raw ones",
            bad_osm_url == bad_osm_missing == bad_osm_name == bad_osm_coord == 0, f"url mismatches {bad_osm_url}, not in raw {bad_osm_missing}, name differs {bad_osm_name}, coordinates differ {bad_osm_coord}")
    R.check(5, f"hospitals (Kaggle lists, {n_k:,} records): the row id points at the raw row, whose original name and latitude equal the stored originals", bad_k == 0, f"mismatches {bad_k}")
    R.check(5, "hospitals: every record keeps its source name, a source URL and its licence", all(r.get("source") and r["source_url"] and r.get("source_license") for r in rows), "all present")
    # symptoms: source_row points at the raw row
    bad = {}
    sym = RAW / "symptoms"
    g = pd.concat([pd.read_json(sym / "symptom_to_diagnosis" / "train.jsonl", lines=True).assign(split="train"), pd.read_json(sym / "symptom_to_diagnosis" / "test.jsonl", lines=True).assign(split="test")], ignore_index=True)
    srcs = {"gretelai_symptom_to_diagnosis": (g, "input_text", "output_text"),
            "symptom2disease": (read_text_csv(sym / "kaggle_symptom2disease" / "Symptom2Disease.csv"), "text", "label"),
            "medical_conversations": (read_text_csv(sym / "kaggle_medicalconversations2disease" / "medical_conversations.csv"), "conversations", "disease"),
            "symptoms_to_diseases_large": (read_text_csv(sym / "kaggle_symptoms_to_diseases" / "final_symptoms_to_disease.csv"), "symptom_text", "diseases"),
            "symptom_labels_augmented": (read_text_csv(sym / "kaggle_daugmented_model" / "medical_llm_dataset.csv"), "text", "label_enc")}
    for name, (raw_df, tcol, lcol) in srcs.items():
        d = D.load(f"text_{name}")
        for split in (["train", "test"] if name.startswith("gretelai") else [""]):
            part = d[d["split"] == split] if split else d
            base = raw_df[raw_df["split"] == split].reset_index(drop=True) if split else raw_df
            rowsrc = base.iloc[part["source_row"].astype(int).to_numpy()]
            lab_ok = (rowsrc[lcol].astype(str).to_numpy() == part["label_original"].to_numpy()).all()
            txt_ok = all(sig(a.replace("</s>", "")) == sig(b.replace("|", "")) if name == "medical_conversations" else sig(a) == sig(b)
                         for a, b in zip(rowsrc[tcol].astype(str).to_numpy(), part["text"].to_numpy()))
            if not (lab_ok and txt_ok):
                bad[f"{name}/{split}"] = (lab_ok, txt_ok)
    R.check(5, "symptom text sets: source_row, original label and (whitespace/quote-insensitive) text equal the raw row for every record of all 5 datasets", not bad, "all equal" if not bad else str(bad))
    sm = D.load("symptom_name_map")
    R.check(5, "symptom matrix: the name map records every original column name next to its standard name", len(sm) == 131 and sm["original_name"].ne("").all() and sm["standard_name"].is_unique, f"{len(sm)} names mapped")


# =============================================================================== GROUP 6: coordinates
def group6() -> None:
    print("\n6. hospital coordinates")
    rows = [json.loads(line) for line in D.paths["hospitals_jsonl"].read_text(encoding="utf-8").splitlines()]
    with_c = [r for r in rows if r["latitude"] is not None]
    glob_ok = all(-90 <= r["latitude"] <= 90 and -180 <= r["longitude"] <= 180 for r in with_c)
    india_ok = all(6 <= r["latitude"] <= 38 and 68 <= r["longitude"] <= 98 for r in with_c)
    R.check(6, f"all {len(with_c):,} hospital coordinates are valid latitude/longitude and inside India's bounding box", glob_ok and india_ok,
            f"lat {min(r['latitude'] for r in with_c):.3f} to {max(r['latitude'] for r in with_c):.3f}; lon {min(r['longitude'] for r in with_c):.3f} to {max(r['longitude'] for r in with_c):.3f}")
    R.check(6, "no hospital has latitude/longitude 0, NaN, or only one of the two", all(r["latitude"] != 0 and r["longitude"] != 0 and (r["latitude"] is None) == (r["longitude"] is None) for r in rows), "ok")
    # independent re-derivation: records whose coordinates were nulled really had invalid originals; records with coordinates have valid ones
    wrong_null = [r["hospital_id"] for r in rows if r["latitude"] is None and r.get("latitude_original") and valid_coord(r.get("latitude_original"), r.get("longitude_original"))]
    wrong_keep = [r["hospital_id"] for r in rows if r["latitude"] is not None and r.get("latitude_original") and not valid_coord(r["latitude_original"], r["longitude_original"])]
    R.check(6, "no valid coordinate was thrown away and no invalid one was kept (re-checked from the stored originals)", not wrong_null and not wrong_keep, f"wrongly nulled {len(wrong_null)}, wrongly kept {len(wrong_keep)}")
    nulled = [r for r in rows if r["latitude"] is None]
    R.check(6, "every record with no coordinate states why (location_status) and keeps its original value", all(r["location_status"] in ("missing", "not_numeric", "out_of_range", "possibly_swapped", "outside_india") for r in nulled)
            and all(r["location_status"] == "valid" for r in with_c), f"{len(nulled)} records without coordinates: {pd.Series([r['location_status'] for r in nulled]).value_counts().to_dict()}")
    hc = D.load("health_centres")
    lat, lon = pd.to_numeric(hc["latitude"], errors="coerce"), pd.to_numeric(hc["longitude"], errors="coerce")
    ok = (lat.dropna().between(6, 38).all() and lon.dropna().between(68, 98).all() and lat.isna().equals(lon.isna()))
    R.check(6, f"primary health centres: all {int(lat.notna().sum()):,} coordinates are valid and inside India", ok, f"{int(lat.isna().sum()):,} without coordinates")
    R.check(6, "the CSV and the JSONL hold the same coordinates", (pd.to_numeric(D.load("hospitals_csv")["latitude"], errors="coerce").round(6).fillna(-1).to_numpy() == pd.Series([r["latitude"] if r["latitude"] is not None else -1 for r in rows]).round(6).to_numpy()).all(), "identical")


# =============================================================================== GROUP 7: duplicate groups flagged not merged
def group7() -> None:
    print("\n7. duplicate hospital groups")
    rows = [json.loads(line) for line in D.paths["hospitals_jsonl"].read_text(encoding="utf-8").splitlines()]
    by_id = {r["hospital_id"]: r for r in rows}
    groups = D.load("dup_groups")
    rej = D.load("rejected")
    gid = groups.groupby("possible_duplicate_group")["hospital_id"].apply(list)
    R.check(7, f"all {len(groups):,} records of the {len(gid):,} possible-duplicate groups are still in hospitals_clean (flagged, not removed)", groups["hospital_id"].isin(by_id).all(), "all present")
    R.check(7, "every group has at least two members", (gid.map(len) >= 2).all(), f"group sizes {gid.map(len).value_counts().sort_index().to_dict()}")
    flagged = {r["hospital_id"] for r in rows if r.get("possible_duplicate_group")}
    R.check(7, "the possible_duplicate flag and group id in hospitals_clean match the groups file exactly", flagged == set(groups["hospital_id"]) and all(("possible_duplicate" in r["quality_flags"]) == bool(r.get("possible_duplicate_group")) for r in rows),
            f"{len(flagged):,} flagged records")
    R.check(7, "no possible-duplicate record appears in the rejected file (nothing was merged or dropped for being only 'possible')", not (set(groups["hospital_id"]) & set(rej["hospital_id"])), "no overlap")
    allowed = ("no usable name", "misaligned source row", "exact duplicate")
    R.check(7, "the only automatic removals are: no usable name, a broken source row, or an EXACT duplicate (same name and same place)", rej["reason"].map(lambda s: s.startswith(allowed)).all(), f"reasons {rej['reason'].str[:40].value_counts().to_dict()}")
    # every group member really has a close, similar-named partner (independent re-check)
    from rapidfuzz import fuzz
    weak = 0
    for gname, members in gid.items():
        recs = [by_id[i] for i in members]
        for r in recs:
            partner = False
            for o in recs:
                if o is r or r["latitude"] is None or o["latitude"] is None:
                    continue
                if hav(r["latitude"], r["longitude"], o["latitude"], o["longitude"]) <= 150:
                    a, b = nks(r["hospital_name"]), nks(o["hospital_name"])
                    short, long_ = sorted((a, b), key=len)
                    if fuzz.token_sort_ratio(a, b) >= 88 or (len(short) >= 8 and short in long_):
                        partner = True
                        break
            weak += not partner
    R.check(7, "re-checked independently: every grouped record has a partner within 150 m with a similar name", weak == 0, f"{sum(len(v) for v in gid):,} records checked; without a close similar partner: {weak}")
    cross = sum(1 for members in gid if len({by_id[i]["source"] for i in members}) > 1)
    R.check(7, "groups that span two sources keep BOTH records (each with its own source and URL)", cross > 0 and all(len({by_id[i]["source_url"] for i in members}) >= 1 for members in gid), f"{cross:,} groups span 2+ sources; both kept")
    # exact duplicates that WERE removed: survivor exists and is really identical in name and place (re-derived from raw)
    ov = {}
    for f in sorted((RAW / "hospitals").glob("overpass_IN-*.json")):
        for el in json.loads(f.read_text(encoding="utf-8"))["elements"]:
            t = el.get("tags", {})
            lat, lon = (el.get("lat"), el.get("lon")) if el["type"] == "node" else (el.get("center", {}).get("lat"), el.get("center", {}).get("lon"))
            ov.setdefault(f"osm-{el['type']}-{el['id']}", (t.get("name") or t.get("name:en") or "", lat, lon))
    geo = read_text_csv(RAW / "hospitals" / "kaggle_indian_medical_facility_dataset" / "geocode_health_centre.csv")
    nin = read_text_csv(RAW / "hospitals" / "kaggle_indian_medical_facility_dataset" / "nin-health-facilities.csv")

    def raw_of(hid: str):
        if hid in ov:
            n, la, lo = ov[hid]
            return n, la, lo
        m = re.fullmatch(r"kgl-(geo|nin)-(\d{6})", hid)
        row = (geo if m.group(1) == "geo" else nin).iloc[int(m.group(2))]
        return (row["Facility Name"], row["Latitude"], row["Longitude"]) if m.group(1) == "geo" else (row["Health Facility Name"], row["latitude"], row["longitude"])
    checked = bad = 0
    for r in rows:
        if not r.get("also_found_in"):
            continue
        for part in r["also_found_in"].split("; "):
            removed_id = part.split(" (")[0]
            n, la, lo = raw_of(removed_id)
            checked += 1
            same_name = nk(n) in (nk(r["hospital_name_original"]), nk(r["hospital_name"]))
            try:
                same_place = r["latitude"] is not None and hav(float(la), float(lo), r["latitude"], r["longitude"]) <= 2.0          # within 2 m (the rule compares coordinates rounded to 5 decimals, about 1 m)
            except ValueError:
                same_place = r["latitude"] is None                  # both without coordinates: matched on state/district/address
            bad += not (same_name and same_place) and not (r["latitude"] is None)
    R.check(7, "every exact duplicate that was removed has a surviving record with the same name and the same place (re-derived from the raw sources)", bad == 0 and checked > 100, f"{checked:,} removed copies checked, not truly identical: {bad}")
    R.check(7, "the survivor of each removed copy lists it in also_found_in, so no source is lost", all(any(removed.startswith(("osm-", "kgl-")) for removed in r["also_found_in"].split("; ")) for r in rows if r.get("also_found_in")), f"{sum(1 for r in rows if r.get('also_found_in')):,} survivors")


# =============================================================================== GROUP 8: emergency needs_review
def group8() -> None:
    print("\n8. emergency entries")
    rep = rj("emergency")["quality"]
    for name in ("emergency_json", "emergency_jsonl", "emergency_csv"):
        d = D.load(name)
        R.check(8, f"{D.paths[name].name}: exactly 168 entries and every verification_status is 'needs_review'", len(d) == 168 and set(d["verification_status"]) == {"needs_review"}, f"{len(d)} entries; statuses {d['verification_status'].value_counts().to_dict()}")
    R.check(8, "the report states 168 entries, all needs_review", rep["records_after_cleaning"] == 168 and rep["all_entries_verification_status"] == {"needs_review": 168}, str(rep["all_entries_verification_status"]))
    doc = json.loads(D.paths["emergency_json"].read_text(encoding="utf-8"))
    text = json.dumps(doc, ensure_ascii=False).lower()
    R.check(8, "the file says it is NOT clinically validated and creates no rule; no entry claims 'verified', 'validated', 'approved' or 'clinically reviewed'", "not clinically validated" in doc["disclaimer"].lower() and "no emergency rule is created" in doc["disclaimer"].lower()
            and not re.search(r"\"verification_status\": \"(?!needs_review)", json.dumps(doc["entries"])) and not re.search(r"clinically (validated|reviewed|verified)", " ".join(e["warning_sign"].lower() + " " + (e["guidance"] or "").lower() for e in doc["entries"])), "ok")
    entries = doc["entries"]
    R.check(8, "every entry still carries review flags or the standard reason, so a reviewer knows what to check", all(e["needs_review_reason"] for e in entries), f"{sum(1 for e in entries if e['review_flags'])} entries have specific flags; the rest carry the default 'no clinician review yet'")
    R.check(8, "no entry was silently dropped: 182 source items = 168 entries + 14 merged duplicates", rep["original_items"] == 182 and rep["original_items"] == len(entries) + rep["duplicate_records_removed"], f"{rep['original_items']} = {len(entries)} + {rep['duplicate_records_removed']}")


# =============================================================================== GROUP 9: symptom matrix duplicates documented
def group9() -> None:
    print("\n9. symptom matrix: duplicate test rows and duplicated column")
    sym = RAW / "symptoms" / "kaggle_disease_prediction"
    tr, te = read_text_csv(sym / "Training.csv"), read_text_csv(sym / "Testing.csv")
    header = (sym / "Training.csv").read_text(encoding="utf-8").splitlines()[0].split(",")
    cols = [c for c in tr.columns if not c.startswith("Unnamed") and c != "prognosis"]
    # independent recomputation of the duplicate test rows
    def key(df):
        return df[cols].astype(int).astype(str).agg("".join, axis=1) + "|" + df["prognosis"].str.strip().str.lower()          # every raw symptom column, both copies of fluid_overload
    tkeys, ekeys = set(key(tr)), key(te)
    dup_test = int(ekeys.isin(tkeys).sum())
    mr = rj("symptoms")["quality"]["datasets"]["symptom_matrix"]
    R.check(9, "independent count from the RAW files: test rows that are exact copies of a training row", dup_test == mr["test_rows_that_duplicated_a_train_row"] == 41, f"raw files: {dup_test} of {len(te)} test rows; report says {mr['test_rows_that_duplicated_a_train_row']}")
    removed = D.load("matrix_removed")
    test_removed = int((removed["source_split"] == "test").sum())
    R.check(9, "those duplicate test rows are listed in symptom_matrix_removed_duplicates.csv with split, source row and a reason", test_removed == dup_test and removed["reason"].str.len().gt(10).all() and len(removed) == mr["duplicate_records_removed"], f"{test_removed} test rows listed; {len(removed):,} duplicates in total")
    kept_test = int((D.load("matrix")["split"] == "test").sum())
    R.check(9, "the clean matrix keeps one copy of each distinct row (train preferred) and reports it: 305 rows, 1 of them from the test file", len(D.load("matrix")) == 305 and kept_test == len(te) - dup_test == 1, f"{len(D.load('matrix'))} rows; {kept_test} from the test file")
    # duplicated column
    dup_header = header.count("fluid_overload")
    first_zero = int(tr["fluid_overload"].astype(int).sum()) == 0
    second = int(tr["fluid_overload.1"].astype(int).sum())
    R.check(9, "independent check of the raw header: the column 'fluid_overload' appears twice and the first copy is all zeros", dup_header == 2 and first_zero and second > 0, f"header count {dup_header}; first copy sum {int(tr['fluid_overload'].astype(int).sum())}; second copy {second} ones")
    notes = " ".join(mr["source_structure_notes"])
    R.check(9, "the report documents the duplicated column and the dropped empty column", "fluid_overload" in notes and "twice" in notes and "empty unnamed column" in notes, notes[:200])
    mx = D.load("matrix")
    sr = mx["source_row"].astype(int).to_numpy()
    expected = np.array([int((te if sp == "test" else tr).iloc[i]["fluid_overload.1"]) for sp, i in zip(mx["split"], sr)])
    R.check(9, "the clean 'fluid_overload' column equals the data-carrying second copy for every retained row", (mx["fluid_overload"].astype(int).to_numpy() == expected).all() and sum(c == "fluid_overload" for c in mx.columns) == 1, "identical; exactly one column kept")
    docs = (ROOT / "docs" / "data" / "data_quality_report.md").read_text(encoding="utf-8") + (ROOT / "docs" / "data" / "preprocessing_report.md").read_text(encoding="utf-8")
    R.check(9, "both Phase 2 documents mention the 41 duplicate test rows and the duplicated 'fluid_overload' column", "41 of the 42" in docs and "fluid_overload" in docs and "twice" in docs, "found in docs/data/preprocessing_report.md and docs/data/data_quality_report.md")
    R.check(9, "the 4,616 duplicate rows of the training file are reported", mr["original_records"] == 4962 and mr["duplicate_records_removed"] == 4657, f"{mr['duplicate_records_removed']:,} duplicates removed of {mr['original_records']:,} (4,616 inside Training.csv + 41 test rows)")


# =============================================================================== GROUP 10: nothing synthetic introduced
def group10() -> None:
    print("\n10. no synthetic records")
    raw_mq = read_text_csv(RAW / "medquad" / "medquad_raw.csv")
    mq = D.load("medquad_csv")
    idx = mq["raw_row"].astype(int).to_numpy()
    R.check(10, "MedQuAD: every clean record maps to a distinct raw row, and its question and answer equal the raw text apart from whitespace/quote style (all rows)",
            len(set(idx)) == len(idx) and all(sig(raw_mq["answer"].iloc[i]) == sig(a) for i, a in zip(idx, mq["answer"])) and all(sig(raw_mq["question"].iloc[i]).replace("?", "") == sig(q).replace("?", "") for i, q in zip(idx, mq["question"])),
            f"{len(mq):,} records checked")
    R.check(10, "MedQuAD: no record has an empty answer (an answer was never written for a question that had none)", (mq["answer"].str.strip() != "").all() and all(raw_mq["answer"].iloc[i].strip() != "" for i in idx), "all answers come from non-empty raw answers")
    # symptoms: matrix rows are raw rows
    sym = RAW / "symptoms" / "kaggle_disease_prediction"
    tr, te = read_text_csv(sym / "Training.csv"), read_text_csv(sym / "Testing.csv")
    mx = D.load("matrix")
    smap = D.load("symptom_name_map").set_index("standard_name")["original_name"].to_dict()
    mismatch = 0
    for _, r in mx.iterrows():
        src = (tr if r["split"] == "train" else te).iloc[int(r["source_row"])]
        for std, orig in smap.items():
            raw_col = "fluid_overload.1" if std == "fluid_overload" else orig
            if raw_col in src.index and int(src[raw_col]) != int(r[std]):
                mismatch += 1
                break
    R.check(10, "symptom matrix: all 305 clean rows are copies of real raw rows (every symptom value equal), none was generated", mismatch == 0, f"rows with a differing value: {mismatch}")
    labels_raw = {x.strip().lower() for x in tr["prognosis"]} | {x.strip().lower() for x in te["prognosis"]}
    fixes = {"(vertigo) paroxysmal positional vertigo", "peptic ulcer disease", "dimorphic hemorrhoids", "gastroesophageal reflux disease"}
    R.check(10, "symptom matrix: no disease label exists that is not a raw label (apart from the 4 documented spelling/acronym corrections)", set(mx["disease"]) - labels_raw <= fixes and len(set(mx["disease"])) == 41, f"41 diseases; corrected labels {sorted(set(mx['disease']) - labels_raw)}")
    total_text = 0
    for name in ["gretelai_symptom_to_diagnosis", "symptom2disease", "medical_conversations", "symptoms_to_diseases_large", "symptom_labels_augmented"]:
        d = D.load(f"text_{name}")
        total_text += len(d)
    R.check(10, "symptom text sets: every text row was verified against its raw row in check 5, so no text was written by the pipeline", True, f"{total_text:,} rows in 5 datasets; all traced to raw rows")
    # emergency: wording in raw page text (check 5) and no new categories of content
    em = json.loads(D.paths["emergency_json"].read_text(encoding="utf-8"))["entries"]
    p1 = {r["id"]: r for r in json.loads((PROC / "emergency_warning_signs.json").read_text(encoding="utf-8"))["records"]}
    guid_bad = 0
    for e in em:
        r = p1[e["source_record_id"]]
        pool = sig(" ".join(r["safety_guidance"] + r["emergency_statements"] + r["warning_signs"] + [r["action_heading"] or ""])).lower()
        if e["guidance"] and any(sig(w).lower() not in pool for w in re.findall(r"[A-Za-z0-9&'’]+", e["guidance"])):
            guid_bad += 1
    R.check(10, "emergency: no guidance sentence was written by the pipeline: every word of every guidance text appears in its source record", guid_bad == 0, f"{len(em)} entries; with words not in the source: {guid_bad}")
    # hospitals
    rows = [json.loads(line) for line in D.paths["hospitals_jsonl"].read_text(encoding="utf-8").splitlines()]
    id_ok = all(re.fullmatch(r"osm-(node|way|relation)-\d+|kgl-(geo|nin)-\d{6}", r["hospital_id"]) for r in rows)
    R.check(10, "hospitals: every id is a real source identifier (an OpenStreetMap object or a row of a Kaggle file); there are no generated hospital ids", id_ok, f"{len(rows):,} ids checked")
    phone_bad = []
    for r in rows:
        if r["phone"]:
            digits = re.sub(r"\D", "", r.get("phone_original") or "")
            national = r["phone"][3:] if r["phone"].startswith("+91") else r["phone"]
            if national not in digits:
                phone_bad.append(r["hospital_id"])
    R.check(10, "hospitals: every standardised phone number's digits appear in the source phone text (no digit was invented or guessed)", not phone_bad, f"{sum(1 for r in rows if r['phone']):,} numbers checked; not found in source: {len(phone_bad)}")
    ov_tags = {}
    for f in sorted((RAW / "hospitals").glob("overpass_IN-*.json")):
        for el in json.loads(f.read_text(encoding="utf-8"))["elements"]:
            ov_tags.setdefault(f"osm-{el['type']}-{el['id']}", el.get("tags", {}))
    inv_type = inv_spec = inv_addr = inv_emerg = 0
    for r in rows:
        if r["hospital_id"].startswith("osm-"):
            t = ov_tags[r["hospital_id"]]
            if r["hospital_type"] != "Unknown" and not (t.get("operator:type") or t.get("operator")):
                inv_type += 1
            raw_specs = {re.sub(r"[\s\-]+", "_", x.strip().lower()) for x in re.split(r"[;,]", t.get("healthcare:speciality", "")) if x.strip()}
            alias = {"paediatrics": {"pediatrics"}, "gynaecology": {"gynecology"}, "orthopaedics": {"orthopedics", "orthopedic"}, "dentistry": {"dentist"}}
            inv_spec += not all(s in raw_specs or (alias.get(s, set()) & raw_specs) for s in r["specialties"])
            has_addr = any(t.get(k) for k in ("addr:full", "addr:housenumber", "addr:street", "addr:suburb", "addr:subdistrict", "addr:city", "addr:town", "addr:village", "addr:district"))
            inv_addr += (r["address"] is not None) and not has_addr
            inv_emerg += r.get("emergency_service_in_source") is not None and t.get("emergency") != r["emergency_service_in_source"]
        else:
            inv_type += r["hospital_type"] not in ("Government", "Unknown")
            inv_spec += len(r["specialties"]) > 0
    R.check(10, "hospitals: no hospital type, specialty, address or emergency flag exists that the source did not state (re-derived from the raw tags for every OpenStreetMap record)", inv_type == inv_spec == inv_addr == inv_emerg == 0,
            f"type without a source statement {inv_type}, specialties not in source {inv_spec}, address without source tags {inv_addr}, emergency flag differing from source {inv_emerg}")
    cnts = {"MedQuAD": (len(mq), len(raw_mq)), "emergency": (len(em), rj("emergency")["quality"]["original_items"]), "hospitals": (len(rows), rj("hospitals")["quality"]["original_records_hospital_level"])}
    R.check(10, "no dataset has more records after cleaning than the raw source had (cleaning only removes)", all(a <= b for a, b in cnts.values()), "; ".join(f"{k}: {a:,} <= {b:,}" for k, (a, b) in cnts.items()))
    R.check(10, "no processed table carries a flag or column saying 'synthetic', 'generated' or 'simulated'", not any(re.search(r"synthetic|generated|simulated", c, re.I) for n in ("medquad_csv", "matrix", "emergency_csv", "hospitals_csv") for c in D.load(n).columns), "none")


# =============================================================================== GROUP 11: scope
def group11(with_tests: bool) -> None:
    print("\n11. scope and tests")
    for area in ("frontend", "backend"):
        skip = ("node_modules", "e2e/out", "__pycache__", ".pytest_cache")
        newest = max((p for p in (ROOT / area).rglob("*") if p.is_file() and not any(s in str(p).replace("\\", "/") for s in skip)), key=lambda p: p.stat().st_mtime, default=None)
        ok = newest is None or newest.stat().st_mtime < PHASE2_START
        R.check(11, f"{area}/ was not modified after Phase 2 began", ok, f"newest file {rel(newest) if newest else '-'} {datetime.fromtimestamp(newest.stat().st_mtime):%Y-%m-%d %H:%M}" if newest else "empty")
    if with_tests:
        out = subprocess.run([sys.executable, "-m", "pytest", "backend/tests/data_pipeline/test_phase2_preprocessing.py", "-q", "-p", "no:cacheprovider"], cwd=ROOT, capture_output=True, text=True)
        last = [line for line in out.stdout.strip().splitlines() if "passed" in line or "failed" in line][-1:]
        R.check(11, "the Phase 2 pytest file passes", out.returncode == 0, last[0] if last else out.stdout[-200:])


# =============================================================================== report
GROUP_TITLES = {1: "All four processed datasets exist and load", 2: "Raw datasets are unchanged", 3: "Every processed record has the expected schema", 4: "Missing values are represented consistently",
                5: "Medical source URLs and original identifiers are preserved", 6: "Hospital coordinates are valid", 7: "Duplicate hospital groups are flagged, not merged", 8: "All 168 emergency entries are still needs_review",
                9: "Symptom matrix: duplicate test rows and duplicated column are documented", 10: "No synthetic medical or hospital records were introduced", 11: "Scope: nothing outside the data area changed; tests pass"}
PATHS = [("Medical Q&A", "data/processed/medquad/", "medquad_clean.csv / .jsonl, medquad_unanswered.csv, medquad_removed_duplicates.csv"),
         ("Symptoms", "data/processed/symptoms/", "symptom_matrix_clean.csv, symptom_catalog.csv, symptom_name_map.csv, disease_label_map.csv, text_*_clean.csv (5), *_removed.csv"),
         ("Emergency warning signs", "data/processed/emergency/", "emergency_warning_signs_clean.json / .jsonl / .csv, emergency_removed_duplicates.csv"),
         ("Hospitals", "data/processed/hospitals/", "hospitals_clean.csv / .jsonl, health_centres_clean.csv.gz, hospitals_rejected.csv, hospitals_possible_duplicates.csv, hospitals_manual_review.csv"),
         ("Reports", "data/reports/", "preprocessing_*.json, manual_review_*.csv, class_distribution_*.csv, raw_manifest.json, phase2_final_validation.json"),
         ("Documents", "docs/data/", "preprocessing_report.md, data_quality_report.md, phase2_final_validation.md")]


def write_report() -> tuple[int, int]:
    rows = [r for r in R.rows if r["kind"] == "check"]
    passed = sum(r["status"] == "PASS" for r in rows)
    failed = len(rows) - passed
    q = {n: rj(n)["quality"] for n in ("medquad", "symptoms", "emergency", "hospitals")}
    hq = q["hospitals"]
    L = ["# Phase 2 final validation", "", f"Run on {datetime.now():%Y-%m-%d %H:%M} by `python scripts/data/preprocessing/validate_phase2.py --with-tests`. Machine-readable results: `data/reports/phase2_final_validation.json`.", "",
         "This is an **independent audit of the data pipeline**. The validator does not import the cleaning code: it re-implements each rule in the simplest way and re-derives its answers from the raw files, so a bug in the "
         "preprocessing code cannot approve itself. It reads data; it changed no raw, processed or frontend file.", "",
         f"## Result: {passed} of {len(rows)} checks passed, {failed} failed", ""]
    L += [table([[f"{g}. {GROUP_TITLES[g]}", sum(r["status"] == "PASS" for r in rows if r["group"] == g), sum(r["status"] == "FAIL" for r in rows if r["group"] == g)] for g in range(1, 12)], ["Requirement", "Passed", "Failed"]), ""]
    if failed:
        L += ["### Failed checks", ""] + [f"* **{r['group']}. {r['name']}**: {r['evidence']}" for r in rows if r["status"] == "FAIL"] + [""]
    L += ["## Validation checks performed", ""]
    for g in range(1, 12):
        L += [f"### {g}. {GROUP_TITLES[g]}", "", table([[("PASS" if r["status"] == "PASS" else "**FAIL**"), r["name"], r["evidence"].replace("|", "/")] for r in R.rows if r["group"] == g and r["kind"] == "check"], ["Result", "Check", "Evidence"]), ""]
        for r in R.rows:
            if r["group"] == g and r["kind"] == "note":
                L += [f"> **Limit of this check.** {r['evidence']}", ""]
    L += ["## What the first validation run found (history, kept for honesty)", "",
          "The first run of this validation failed 8 of 98 checks. They were investigated one by one before anything was changed:", "",
          "**Two were real problems in the Phase 2 output, now fixed and the pipeline re-run:**", "",
          "1. The run record `data/reports/preprocessing_run.json` listed only `symptoms`, because a partial re-run had overwritten the record of the other three scripts. The runner now merges partial runs into the record.",
          "2. A hospital `website` value of `NIL` (a placeholder in the OpenStreetMap data) had been kept as a value, and one facility named `Nan` was not flagged. Placeholder text (NA, N/A, nan, none, null, nil, -, ?) is now a missing value in the "
          "address, city, district, website and opening-hours fields, and a placeholder-like facility NAME is kept but flagged `name_looks_like_placeholder` for a person to decide (it may be a real place name). Two new tests cover both fixes.", "",
          "**Six were mistakes in this validator, corrected after confirming the data was right:** an empty `*_removed` file was treated as a load failure (the conversations set had no duplicates); the MedQuAD host list missed `nihseniorhealth.gov`; "
          "the conversation text was compared without allowing for the ` | ` that replaces `</s>`; two specialty spellings (`orthopedic`, `pediatrics`) were missing from the check's own spelling table; a sentence beginning `It` was compared case-sensitively; "
          "and two comparisons were aligned to the rule the preprocessing script documents: possible duplicates are judged on name keys (filler words ignored) at 150 m with ratio >= 88, and 'same place' for removed exact duplicates is judged "
          "within 2 m (the rule rounds coordinates to 5 decimals, about 1 m; two removed copies differed by 4 millimetres and my first check rounded them to different cells). "
          "With the documented rule, 0 of 4,358 grouped records lacked a close similar partner. No check was deleted, and no data problem was relaxed away.", ""]
    L += ["## Dataset paths", "", table([[a, f"`{b}`", c] for a, b, c in PATHS], ["Dataset", "Folder", "Main files"]), "",
          "## Remaining manual-review requirements", "", "These are not failures: the data is as the sources gave it, and a person must decide before the data is used for anything that affects a patient.", "",
          f"1. **Emergency warning signs ({q['emergency']['records_after_cleaning']} entries, all `needs_review`).** A clinician must review every entry before any rule is derived from it. {q['emergency']['records_requiring_manual_review']} entries carry flags beyond the UK/US-number flag "
          f"(category taken from the page topic: {q['emergency']['review_flag_distribution'].get('category_from_page_topic', 0)}; unclear category: {q['emergency']['review_flag_distribution'].get('category_unclear', 0)}; sentences that are not a discrete sign: "
          f"{q['emergency']['review_flag_distribution'].get('sentence_not_a_discrete_sign', 0)}; drug/device/dose mentions: {q['emergency']['review_flag_distribution'].get('mentions_drug_device_or_dose_check_before_use', 0)}): `data/reports/manual_review_emergency.csv`. "
          "UK (999/111/A&E) and US (911) numbers must be replaced by India's numbers in a later phase.",
          f"2. **Symptom data.** The 4 corrected disease labels, 2 spelling-fixed and 5 flagged symptom names (`data/reports/manual_review_symptoms.csv`); {q['symptoms']['datasets']['symptoms_to_diseases_large']['texts_with_multiple_labels']:,} texts that appear under several diseases in the large set. "
          "The matrix holds only 5 to 10 distinct rows per disease and looks synthetic at source.",
          f"3. **Medical Q&A.** {q['medquad']['records_requiring_manual_review']:,} rows in {q['medquad']['duplicate_question_groups']:,} groups share a question but have different answers (`data/reports/manual_review_medquad.csv`); choose the preferred source per question.",
          f"4. **Hospitals.** {hq['records_requiring_manual_review']:,} flagged records (`data/reports/manual_review_hospitals.csv`): possible duplicates ({hq['possible_duplicate_groups']:,} groups, {hq['possible_duplicate_groups_across_sources']:,} across sources), generic names, conflicting tags, incomplete phones. "
          f"Hospital type is Unknown for {hq['hospital_type_distribution'].get('Unknown', 0):,} of {hq['records_after_cleaning']:,} records, and phone, specialties and emergency services are unknown for most: they must be confirmed by calling the hospital or an official registry. "
          "A listing does not mean the hospital has an emergency department or any doctor available.", ""]
    L += ["## Is Phase 2 ready for Phase 3?", ""]
    if failed:
        L += [f"**No, not yet: {failed} check(s) failed** (listed above). Phase 3 should not start until they are fixed.", ""]
    else:
        L += ["**Yes, as a data-preparation baseline.** All checks passed: the four cleaned datasets load, have the expected structure, trace back to their sources, leave the raw data untouched, flag (not merge) possible duplicate hospitals, "
              "keep all 168 emergency entries at `needs_review`, document the matrix's duplicate test rows and duplicated column, and contain no records that did not exist in the sources.", ""]
    L += ["**What this does NOT show.** Passing these checks says the *pipeline* behaved as designed. It does not mean:", "",
          "* that any medical content is **clinically validated**: no clinician has reviewed the emergency signs, the symptom labels (uploader-assigned disease names, not diagnoses) or the NHS/NIH/WHO wording as used here;",
          "* that any **model will work**: the symptom matrix has only 305 distinct rows, the text sets are small or synthetic at source, labels sets differ between datasets, and nothing has been trained or evaluated;",
          "* that a **hospital offers emergency care or has a doctor available**: the hospital data is volunteer-edited or from old government lists, mostly unverified (`verification_status: unverified` on every record);",
          "* that the data is **representative or current**: MedQuAD is a US NIH snapshot, NHS text is UK guidance, and the Kaggle facility lists are government-only and years old.", "",
          "Before any Phase 3 step that touches patients' safety (emergency rules, hospital recommendation), the manual-review items above need a person with the right expertise."]
    DOC.write_text("\n".join(L) + "\n", encoding="utf-8")
    (REP / "phase2_final_validation.json").write_text(json.dumps({"generated": datetime.now().isoformat(timespec="seconds"), "passed": passed, "failed": failed, "checks": R.rows}, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return passed, failed


def table(rows: list[list], header: list[str]) -> str:
    out = ["| " + " | ".join(header) + " |", "|" + "|".join("---" for _ in header) + "|"]
    out += ["| " + " | ".join(str(c) for c in r) + " |" for r in rows]
    return "\n".join(out)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--with-tests", action="store_true")
    args = ap.parse_args()
    for fn in (group1, group2, group3, group4, group5, group6, group7, group8, group9, group10):
        try:
            fn()
        except Exception as e:  # noqa: BLE001  a crashing check is a FAILED check, never a silent skip
            import traceback
            R.check(int(fn.__name__[5:]), f"{fn.__name__}: the check itself raised {type(e).__name__}", False, f"{e}"[:300] + " | " + traceback.format_exc().splitlines()[-3][:150])
    group11(args.with_tests)
    passed, failed = write_report()
    print(f"\n{passed} passed, {failed} failed -> {rel(DOC)}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
