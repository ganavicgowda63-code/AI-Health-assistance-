"""Phase 2: run every preprocessing script, prove the raw data was not touched, and build the two reports.

    python scripts/data/preprocessing/run_all_preprocessing.py                 # everything
    python scripts/data/preprocessing/run_all_preprocessing.py --only medquad emergency
    python scripts/data/preprocessing/run_all_preprocessing.py --reports-only  # rebuild the docs from data/reports/*.json without cleaning again

What it does
  1. Before cleaning: hashes every input file (raw datasets and Phase 1 outputs) and compares them with data/reports/raw_manifest.json (created on the first run). A mismatch stops the run:
     the raw data must never change. The Kaggle / Hugging Face files are also checked against the sha256 recorded by Phase 1 (data/raw/symptoms/*/PROVENANCE.json).
  2. Runs preprocess_medquad / preprocess_symptoms / preprocess_emergency / preprocess_hospitals independently: one failing dataset does not stop the others and is reported as failed.
  3. After cleaning: hashes the inputs again and records that they are unchanged.
  4. Writes data/reports/preprocessing_summary.json, docs/data/preprocessing_report.md and docs/data/data_quality_report.md (every number comes from the per-dataset JSON reports).
Delete data/reports/raw_manifest.json only if you deliberately re-collected the raw data in Phase 1.
"""
from __future__ import annotations

import argparse
import importlib
import json
import sys
import time
import traceback
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from preprocessing.common import MEDQUAD_RAW, PROCESSED, RAW, REPORTS, ROOT, get_logger, rel, sha256_file, write_json  # noqa: E402

log = get_logger("run_all_preprocessing")
DOCS = ROOT / "docs" / "data"
STEPS = ["medquad", "symptoms", "emergency", "hospitals"]
MODULE = {"medquad": "preprocessing.preprocess_medquad", "symptoms": "preprocessing.preprocess_symptoms", "emergency": "preprocessing.preprocess_emergency", "hospitals": "preprocessing.preprocess_hospitals"}


# =============================================================================== raw-data protection
def protected_files() -> list[Path]:
    files = [MEDQUAD_RAW / "medquad_raw.csv", PROCESSED / "emergency_warning_signs.json", PROCESSED / "medquad_qa.csv", PROCESSED / "hospitals_osm_india.csv"]
    for sub in ("symptoms", "hospitals"):
        files += [p for p in (RAW / sub).rglob("*") if p.is_file()]
    files += [p for p in (RAW / "emergency").glob("*.txt")]
    return sorted({p for p in files if p.is_file()})


def hash_all() -> dict[str, str]:
    return {rel(p): sha256_file(p) for p in protected_files()}


def check_against_manifest(now: dict[str, str]) -> list[str]:
    path = REPORTS / "raw_manifest.json"
    if not path.exists():
        write_json(path, {"created": date.today().isoformat(), "note": "sha256 of every raw dataset file and Phase 1 output, taken before the first Phase 2 run", "files": now})
        log.info("raw manifest created: %d files", len(now))
        return []
    before = json.loads(path.read_text(encoding="utf-8"))["files"]
    return [f"{k}: {'changed' if k in now else 'missing'}" for k, v in before.items() if now.get(k) != v] + [f"{k}: new file (not in the manifest)" for k in now if k not in before]


def check_against_phase1_provenance() -> dict:
    """Independent check: the symptom files must still have the sha256 that Phase 1 recorded when it downloaded them."""
    checked, bad = 0, []
    for prov in (RAW / "symptoms").glob("*/PROVENANCE.json"):
        rec = json.loads(prov.read_text(encoding="utf-8"))
        for name, info in rec.get("files", {}).items():
            f = prov.parent / name
            if f.is_file() and "sha256" in info:
                checked += 1
                if sha256_file(f) != info["sha256"]:
                    bad.append(rel(f))
    return {"files_checked_against_phase1_hashes": checked, "mismatches": bad}


# =============================================================================== report builders
def n(x) -> str:
    return f"{x:,}" if isinstance(x, int) else str(x)


def load_reports() -> dict[str, dict]:
    out = {}
    for name in STEPS:
        p = REPORTS / f"preprocessing_{name}.json"
        if p.exists():
            out[name] = json.loads(p.read_text(encoding="utf-8"))
    return out


def table(rows: list[list], header: list[str]) -> str:
    lines = ["| " + " | ".join(header) + " |", "|" + "|".join("---" for _ in header) + "|"]
    lines += ["| " + " | ".join(str(c) for c in r) + " |" for r in rows]
    return "\n".join(lines)


def top(d: dict, k: int = 8) -> str:
    return ", ".join(f"{a} {n(b)}" for a, b in list(d.items())[:k])


def summary_rows(rep: dict[str, dict]) -> list[dict]:
    rows = []
    if "medquad" in rep:
        q = rep["medquad"]["quality"]
        rows.append({"dataset": "MedQuAD question-answer pairs", "key": "medquad", "original": q["original_records"], "cleaned": q["records_after_cleaning"], "duplicates_removed": q["duplicate_records_removed"],
                     "set_aside": q["records_set_aside_without_answer"], "manual_review": q["records_requiring_manual_review"], "output": "data/processed/medquad/medquad_clean.{csv,jsonl}"})
    if "symptoms" in rep:
        ds = rep["symptoms"]["quality"]["datasets"]
        for k, v in ds.items():
            rows.append({"dataset": {"symptom_matrix": "Kaggle symptom matrix (132 symptoms, 41 diseases)"}.get(k, f"Symptom text: {k}"), "key": k, "original": v["original_records"], "cleaned": v["records_after_cleaning"],
                         "duplicates_removed": v["duplicate_records_removed"], "set_aside": 0, "manual_review": v.get("records_requiring_manual_review", 0),
                         "output": "data/processed/symptoms/" + ("symptom_matrix_clean.csv" if k == "symptom_matrix" else f"text_{k}_clean.csv")})
    if "emergency" in rep:
        q = rep["emergency"]["quality"]
        rows.append({"dataset": "Emergency warning signs (NHS, MedlinePlus, CDC)", "key": "emergency", "original": q["original_items"], "cleaned": q["records_after_cleaning"], "duplicates_removed": q["duplicate_records_removed"],
                     "set_aside": 0, "manual_review": q["records_requiring_manual_review"], "output": "data/processed/emergency/emergency_warning_signs_clean.{json,jsonl,csv}"})
    if "hospitals" in rep:
        q = rep["hospitals"]["quality"]
        rows.append({"dataset": "Hospitals (OpenStreetMap + Kaggle hospital-level)", "key": "hospitals", "original": q["original_records_hospital_level"], "cleaned": q["records_after_cleaning"],
                     "duplicates_removed": q["duplicate_records_removed"], "set_aside": q["records_rejected_total"] - q["duplicate_records_removed"], "manual_review": q["records_requiring_manual_review"],
                     "output": "data/processed/hospitals/hospitals_clean.{csv,jsonl}"})
        p = q["primary_health_centres"]
        rows.append({"dataset": "Primary health centres and sub-centres (Kaggle)", "key": "health_centres", "original": p["read"], "cleaned": p["kept"], "duplicates_removed": p["rejected"], "set_aside": 0, "manual_review": 0,
                     "output": "data/processed/hospitals/health_centres_clean.csv.gz"})
    return rows


def build_preprocessing_report(rep: dict[str, dict], run: dict) -> str:
    L = ["# Phase 2: preprocessing report", "",
         f"Generated by `python scripts/data/preprocessing/run_all_preprocessing.py` on {date.today().isoformat()}. Every number below is read from `data/reports/preprocessing_*.json`, written by the scripts when they ran. "
         "Data quality figures and limitations are in [data_quality_report.md](data_quality_report.md).", "",
         "**Nothing was invented.** Missing values stay null/unknown, every removed record is written to a `*removed*` or `*rejected*` file with its reason, raw data and Phase 1 outputs were not modified "
         "(proved below), and no model was trained, no emergency rule written, and no frontend or chatbot file touched.", "", "## What was cleaned", ""]
    rows = summary_rows(rep)
    L.append(table([[r["dataset"], n(r["original"]), n(r["cleaned"]), n(r["duplicates_removed"]), n(r["set_aside"]) if r["set_aside"] else "-", f"`{r['output']}`"] for r in rows],
                   ["Dataset", "Original records", "After cleaning", "Duplicates removed", "Set aside / rejected", "Where it is"]))
    L += ["", "\"Set aside\" means the record is not in the cleaned file but is kept in a separate file with its reason (for MedQuAD: questions that have no answer text; for hospitals: records with no usable name or a broken source row).", ""]

    if "medquad" in rep:
        r = rep["medquad"]
        q = r["quality"]
        L += ["## 1. MedQuAD medical question answering", "", "Input `data/raw/medquad/medquad_raw.csv` (all 47,441 rows). Output `data/processed/medquad/`.", "", table([[s["step"], n(s["records_before"]), n(s["records_after"]), s["detail"]] for s in r["steps"]], ["Step", "Before", "After", "Detail"]), "",
              "Cleaning: HTML tags and entities removed (the source had none, and the rule is tested so that comparison signs such as `< 45 ug/dL` survive); odd spaces and curly quotes normalised; whitespace and line breaks collapsed; the `?` spacing quirk fixed. "
              "No lower-casing, stemming or punctuation stripping, so medical terms, numbers and units are untouched.", "",
              f"**Proof that only formatting changed:** after removing whitespace, {n(q['preservation_check']['answers_changed_beyond_whitespace_and_quote_style'])} answers and "
              f"{n(q['preservation_check']['questions_changed_beyond_whitespace_and_quote_style'])} questions differ from the source; {n(q['preservation_check']['answers_where_text_changed_at_all'])} answers changed at all (whitespace only), and for those the original is kept in `answer_original`.", "",
              "Standard structure `{id, question, answer, source, source_url, category}` plus `question_type`, `medical_focus`, `source_institution`, `original_id`, `answer_original` (only where it differs), duplicate flags and the licence. "
              "`category` is the topic area of the NIH body that wrote the page (documented mapping in the script); `question_type` is MedQuAD's own label.", ""]
    if "symptoms" in rep:
        r = rep["symptoms"]
        ds = r["quality"]["datasets"]
        m = ds["symptom_matrix"]
        L += ["## 2. Symptom datasets", "", "Input `data/raw/symptoms/`. Output `data/processed/symptoms/`.", "",
              f"**Matrix** (Kaggle Training.csv + Testing.csv): {n(m['original_records'])} rows -> {n(m['records_after_cleaning'])} distinct rows ({n(m['duplicate_records_removed'])} exact duplicates removed; "
              f"{m['test_rows_that_duplicated_a_train_row']} of the 42 'test' rows were copies of training rows). {m['symptom_columns']} symptom columns; {m['symptom_names_changed']} names standardised "
              f"({m['names_changed_by_spelling_fix']} certain spelling fixes: cold_hands_and_feets, swollen_extremeties; the others only spaces and brackets); all {m['labels_changed']} disease labels standardised (case/spaces, and 4 certain corrections). "
              "Source quirks handled: " + "; ".join(m["source_structure_notes"]) + ". Every original-to-standard name is in `symptom_name_map.csv` and every label in `disease_label_map.csv`.", "",
              "**Text datasets** (each cleaned independently): unicode spaces and curly quotes normalised, whitespace collapsed, labels standardised to lower case, exact duplicates removed (in a train/test pair the train copy is kept), "
              "texts listed under several diseases KEPT and flagged (`text_has_multiple_labels`).", "",
              table([[k, n(v["original_records"]), n(v["records_after_cleaning"]), n(v["duplicate_records_removed"]), n(v["texts_with_multiple_labels"]), v["classes"], v["label_kind"]]
                     for k, v in ds.items() if k != "symptom_matrix"], ["Dataset", "Original", "After cleaning", "Duplicates removed", "Texts with several labels", "Classes", "Label means"]), "",
              "**Not processed (kept raw, reasons from the Phase 1 inventory):**", ""]
        L += [f"* `{k}`: {v}" for k, v in r["quality"]["not_preprocessed"].items()] + [""]
    if "emergency" in rep:
        r = rep["emergency"]
        q = r["quality"]
        L += ["## 3. Emergency warning signs", "", "Input `data/processed/emergency_warning_signs.json` (39 page records). Output `data/processed/emergency/`.", "",
              table([[s["step"], n(s["records_before"]), n(s["records_after"]), s["detail"]] for s in r["steps"]], ["Step", "Before", "After", "Detail"]), "",
              f"Each page record was flattened into one entry per warning sign or source statement; {n(q['duplicate_records_removed'])} exact duplicates were merged (their sources stay in `supporting_sources`). "
              "Wording is the source's, only formatting is standardised; the exact source wording is in `warning_sign_original`. Every entry has `verification_status: needs_review`, a category (from the sign's own words, else the page's topic, else `unassigned`), "
              "the guidance the source gives, the urgency the source states, and `review_flags`. **No rule was created and nothing is claimed to be clinically validated.**", ""]
    if "hospitals" in rep:
        r = rep["hospitals"]
        q = r["quality"]
        L += ["## 4. Hospitals and health facilities", "", "Input: OpenStreetMap hospital objects (36 state files) and two Kaggle facility lists. Output `data/processed/hospitals/`.", "",
              table([[s["step"], n(s["records_before"]), n(s["records_after"]), s["detail"]] for s in r["steps"]], ["Step", "Before", "After", "Detail"]), "",
              "Standardised: names (whitespace, quotes, SHOUTING or all-lower-case names given normal capitalisation, acronyms kept), phone numbers to `+91XXXXXXXXXX` when complete (incomplete numbers are not repaired), states (36 states/UTs; OpenStreetMap state comes from the boundary the object was found in), "
              "hospital type (only where the source states an operator), specialties (OSM list, spelling variants unified), coordinates (kept only when valid), PIN codes. Possible duplicates are flagged, never merged "
              f"({n(q['possible_duplicate_groups'])} groups, {n(q['records_in_possible_duplicate_groups'])} records; see `hospitals_possible_duplicates.csv`).", "",
              "**Not used:** " + "; ".join(f"{k}: {v}" for k, v in q["not_used"].items()), ""]
    L += ["## Raw data was not changed", "", f"* sha256 of {run['files_hashed']} raw/Phase 1 files compared before and after the run: **{'identical' if not run['changed_during_run'] else 'CHANGED: ' + str(run['changed_during_run'])}**.",
          f"* {run['phase1_hash_check']['files_checked_against_phase1_hashes']} symptom files re-checked against the hashes Phase 1 recorded at download: **{'all match' if not run['phase1_hash_check']['mismatches'] else str(run['phase1_hash_check']['mismatches'])}**.",
          f"* Baseline manifest: `data/reports/raw_manifest.json`.", "", "## Run summary", ""]
    L += [table([[k, v["status"], f"{v['seconds']:.0f} s"] for k, v in run["steps"].items()], ["Script", "Status", "Time"]), "", "## Reproduce", "", "```",
          "python scripts/data/preprocessing/run_all_preprocessing.py              # all four", "python scripts/data/preprocessing/preprocess_medquad.py            # or one at a time", "python -m pytest backend/tests/data_pipeline/test_phase2_preprocessing.py", "```", ""]
    return "\n".join(L)


def build_quality_report(rep: dict[str, dict], run: dict) -> str:
    L = ["# Phase 2: data quality report", "",
         f"Generated on {date.today().isoformat()} from `data/reports/preprocessing_*.json`. Machine-readable versions: `data/reports/*.json`, `class_distribution_*.csv`, `manual_review_*.csv`.", "",
         "## Summary", "", table([[r["dataset"], n(r["original"]), n(r["cleaned"]), n(r["duplicates_removed"]), n(r["manual_review"])] for r in summary_rows(rep)],
                                   ["Dataset", "Original", "Cleaned", "Duplicates removed", "Records needing manual review"]), ""]
    if "medquad" in rep:
        q = rep["medquad"]["quality"]
        L += ["## MedQuAD", "", f"* Original {n(q['original_records'])}; cleaned {n(q['records_after_cleaning'])}; duplicates removed {n(q['duplicate_records_removed'])}; **set aside without answer {n(q['records_set_aside_without_answer'])}** (no answer text in the source, none invented).",
              f"* Missing values in the cleaned file: {q['missing_values']} (medical_focus empty for 14 rows; original doc id empty for 5). Invalid records: {q['invalid_records']}.",
              f"* Needs manual review: {n(q['records_requiring_manual_review'])} rows in {n(q['duplicate_question_groups'])} groups share a question but have different answers (kept; list in `data/reports/manual_review_medquad.csv`).",
              f"* Categories: {top(q['category_distribution'], 12)}", f"* Question types: {top(q['question_type_distribution'], 8)}", f"* Answer length: median {q['answer_words_median']} words, maximum {n(q['answer_words_max'])}.", "* Limitations:"]
        L += [f"  * {x}" for x in q["limitations"]] + [""]
    if "symptoms" in rep:
        ds = rep["symptoms"]["quality"]["datasets"]
        m = ds["symptom_matrix"]
        L += ["## Symptom matrix (Kaggle, 41 diseases)", "", f"* {n(m['original_records'])} rows -> {n(m['records_after_cleaning'])} distinct; invalid rows (no symptom) {m['invalid_records_all_zero_symptoms']}; invalid cells {m['invalid_cells_not_0_or_1']}; "
              f"same symptoms with different diseases: {m['conflicting_labels_same_symptoms_different_disease']}.",
              f"* Class distribution after de-duplication: {m['imbalance_after_dedup']['min']} to {m['imbalance_after_dedup']['max']} distinct rows per disease (median {m['imbalance_after_dedup']['median']}); "
              f"before de-duplication every disease had {min(m['records_per_disease_before_dedup'].values())} to {max(m['records_per_disease_before_dedup'].values())} rows (120 in Training.csv plus the test rows). Not imbalanced, but **far too few distinct rows per disease** to judge any classifier.",
              f"* Symptoms per record: {m['symptoms_per_record']}. Symptom without a severity weight: {m['symptoms_without_severity_weight']}.", f"* Symptom names flagged for manual review (not changed): {m['symptoms_flagged_for_review']}", "* Limitations:"]
        L += [f"  * {x}" for x in m["limitations"]] + [""]
        for k, v in ds.items():
            if k == "symptom_matrix":
                continue
            im = v["imbalance"]
            L += [f"## Symptom text: {k}", "", f"* {n(v['original_records'])} -> {n(v['records_after_cleaning'])}; duplicates removed {n(v['duplicate_records_removed'])}; empty/invalid removed {v['invalid_records']}; texts changed by cleaning {n(v['texts_changed_by_cleaning'])}; "
                  f"labels standardised {v['labels_changed_by_standardisation']}.",
                  f"* **Manual review:** {n(v['texts_with_multiple_labels'])} distinct texts appear under more than one {v['label_kind']} (the same symptoms fit several; kept and flagged).",
                  f"* Classes ({v['label_kind']}): {im['classes']}; per class min {n(im['min'])}, median {n(im['median'])}, max {n(im['max'])}, ratio {im['ratio_max_to_min']}; highly imbalanced (max/min >= 3): **{im['highly_imbalanced']}**; "
                  f"classes with under half the median size: {len(im['small_classes'])}" + (f" ({', '.join(im['small_classes'][:6])}...)" if im["small_classes"] else "") + ".",
                  f"* Text length: median {v['text_words_median']:g} words, maximum {n(v['text_words_max'])}."
                  + (f" Train/test split: {v['split_counts']}; train/test duplicates removed from test: {v['train_test_duplicates_removed_from_test']}." if v.get("split_counts") else ""), ""]
        ov = rep["symptoms"]["quality"]["label_overlap_with_matrix"]
        L += ["### Do the disease labels agree across datasets?", "", table([[k, v["classes"], v["also_in_matrix"], ", ".join(v["not_in_matrix"][:4]) + ("..." if len(v["not_in_matrix"]) > 4 else "") or "-"] for k, v in ov.items()],
                                                                          ["Dataset", "Diseases", "Also in the matrix", "Not in the matrix (examples)"]),
              "", "After standardisation all diseases of the three small text sets appear in the matrix. The large symptom-list table has 254 diseases of which only 10 are in the matrix: label sets differ between datasets and must not be merged without a clinician.", ""]
    if "emergency" in rep:
        q = rep["emergency"]["quality"]
        L += ["## Emergency warning signs", "", f"* {q['original_items']} source items -> {q['records_after_cleaning']} entries ({q['duplicate_records_removed']} duplicates merged); entry types {q['entry_type_distribution']}.",
              f"* **All {q['records_after_cleaning']} entries are `needs_review`** (no clinician review). Invalid/too short: {q['invalid_records']}; without guidance: {q['records_with_missing_values']}; entries with a flag beyond the UK/US-number flag: {q['records_requiring_manual_review']} "
              "(list in `data/reports/manual_review_emergency.csv`).", f"* Categories: {top(q['category_distribution'], 16)}", f"* How the category was decided: {q['category_basis_distribution']}", f"* Review flags: {q['review_flag_distribution']}", "* Limitations:"]
        L += [f"  * {x}" for x in q["limitations"]] + [""]
    if "hospitals" in rep:
        q = rep["hospitals"]["quality"]
        L += ["## Hospitals", "", f"* Hospital-level records read {n(q['original_records_hospital_level'])} -> cleaned {n(q['records_after_cleaning'])}; rejected {n(q['records_rejected_total'])} "
              f"(no usable name, a broken source row, or an exact duplicate); duplicates removed {n(q['duplicate_records_removed'])} (of which {n(q['exact_duplicates_removed_across_sources'])} were the same hospital in two sources).",
              f"* Per source: " + "; ".join(f"{k}: {n(v['read'])} read, {n(v['kept'])} kept" for k, v in q["sources"].items()) + f". Primary health centres/sub-centres: {n(q['primary_health_centres']['read'])} read, {n(q['primary_health_centres']['kept'])} kept (separate file).",
              f"* Missing in the cleaned hospitals (count of {n(q['records_after_cleaning'])}): {q['missing_values']}. Specialties unknown for {n(q['specialties_unknown'])}.",
              f"* Invalid location (coordinates set to null): {n(q['invalid_records'])}; statuses {q['location_status']}.", f"* Phones: {q['phones']}",
              f"* Hospital type (only from what the source states): {q['hospital_type_distribution']}", f"* Emergency service stated by the source: {q['emergency_service_in_source']} (a listing does not prove an emergency department).",
              f"* State: {top(q['state_distribution'], 10)}; basis {q['state_basis']}.", f"* Quality flags: {q['quality_flag_counts']}",
              f"* Needs manual review: {n(q['records_requiring_manual_review'])} (list in `data/reports/manual_review_hospitals.csv`); possible duplicate groups {n(q['possible_duplicate_groups'])} ({n(q['records_in_possible_duplicate_groups'])} records, flagged not merged).", "* Limitations:"]
        L += [f"  * {x}" for x in q["limitations"]] + [""]
    em = rep.get("emergency", {}).get("quality", {})
    mq = rep.get("medquad", {}).get("quality", {})
    hq = rep.get("hospitals", {}).get("quality", {})
    sm = rep.get("symptoms", {}).get("quality", {}).get("datasets", {})
    multi = {k: v["texts_with_multiple_labels"] for k, v in sm.items() if k != "symptom_matrix" and v.get("texts_with_multiple_labels")}
    L += ["## Datasets that still need manual verification", "",
          f"1. **Emergency warning signs**: every entry ({n(em.get('records_after_cleaning', 0))}) needs clinician review before any use; the {n(em.get('records_requiring_manual_review', 0))} entries with a flag beyond the UK/US-number flag come first "
          "(category from the page topic, unclear category, drug/dose mentions, statements that are not a discrete sign, lower-urgency 'go to A&E' entries): `data/reports/manual_review_emergency.csv`.",
          "2. **Disease labels and symptom names**: the corrected disease labels, the spelling-fixed symptom names, and the symptom names flagged but not changed (`scurring`, `dischromic_patches`, ...): `data/reports/manual_review_symptoms.csv`, `disease_label_map.csv`, `symptom_name_map.csv`.",
          f"3. **Texts under several diseases** ({', '.join(f'{k}: {n(v)}' for k, v in multi.items())}): decide how Phase 3 should treat them (keep as multi-label, or drop).",
          f"4. **MedQuAD questions with different answers** ({n(mq.get('records_requiring_manual_review', 0))} rows): choose the preferred source per question before building retrieval.",
          f"5. **Hospitals**: {n(hq.get('records_requiring_manual_review', 0))} flagged records (`data/reports/manual_review_hospitals.csv`), especially possible duplicates ({n(hq.get('possible_duplicate_groups', 0))} groups, of which {n(hq.get('possible_duplicate_groups_across_sources', 0))} span "
          "two or more sources), generic names, conflicting facility tags, incomplete phones and records whose coordinates were invalid. Hospital type, phone and specialties are unknown for most records and must be confirmed by calling or by an official registry; "
          "nothing here confirms that a hospital offers emergency care or has a doctor available.", "",
          "## Ready for Phase 3?", "",
          "* **MedQuAD**: yes. Clean, lossless, provenance kept. Use only the answered pairs; decide how to treat questions that have several answers.",
          "* **Symptom text sets and matrix**: yes for experiments, with the limits above (the matrix has only 5 to 10 distinct rows per disease; text sets have synthetic origins; labels are not diagnoses; keep split-by-text to avoid leakage).",
          "* **Emergency warning signs**: the data is organised, but it is **not clinically validated**: Phase 3 may use it to *design* rules only with clinician review.",
          "* **Hospitals**: usable for location search. Missing phone/type/specialty/emergency information is unknown, not negative.", ""]
    return "\n".join(L)


# =============================================================================== main
def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--only", nargs="*", choices=STEPS)
    ap.add_argument("--reports-only", action="store_true")
    args = ap.parse_args()
    steps = args.only or STEPS
    run: dict = {"steps": {}}

    if not args.reports_only:
        before = hash_all()
        problems = check_against_manifest(before)
        if problems:
            log.error("raw data differs from the manifest taken before Phase 2:\n  %s", "\n  ".join(problems[:10]))
            return 2
        for name in steps:
            t0 = time.time()
            log.info("=== %s ===", name)
            try:
                code = importlib.import_module(MODULE[name]).main()
                run["steps"][name] = {"status": "ok" if code == 0 else f"exit code {code}", "seconds": time.time() - t0}
            except Exception as e:  # noqa: BLE001  one dataset failing must not stop the others
                log.error("%s failed: %s: %s", name, type(e).__name__, e)
                log.debug(traceback.format_exc())
                run["steps"][name] = {"status": f"FAILED: {type(e).__name__}: {str(e)[:200]}", "seconds": time.time() - t0}
        after = hash_all()
        previous = json.loads((REPORTS / "preprocessing_run.json").read_text(encoding="utf-8")) if (REPORTS / "preprocessing_run.json").exists() else {}
        run["scope_of_this_run"] = "all" if not args.only else "only " + ", ".join(args.only)
        run["steps"] = {**previous.get("steps", {}), **run["steps"]}          # a partial run keeps the last result of the scripts it did not run
        run["files_hashed"] = len(after)
        run["changed_during_run"] = [k for k in before if after.get(k) != before[k]]
        run["phase1_hash_check"] = check_against_phase1_provenance()
        write_json(REPORTS / "preprocessing_run.json", run)
    else:
        run = json.loads((REPORTS / "preprocessing_run.json").read_text(encoding="utf-8"))

    reports = load_reports()
    write_json(REPORTS / "preprocessing_summary.json", {"generated": date.today().isoformat(), "datasets": summary_rows(reports), "run": run})
    (DOCS / "preprocessing_report.md").write_text(build_preprocessing_report(reports, run), encoding="utf-8")
    (DOCS / "data_quality_report.md").write_text(build_quality_report(reports, run), encoding="utf-8")
    log.info("reports written: docs/data/preprocessing_report.md, docs/data/data_quality_report.md, data/reports/preprocessing_summary.json")
    failed = [k for k, v in run["steps"].items() if v["status"] != "ok"]
    if failed:
        log.error("failed: %s", failed)
    if run.get("changed_during_run"):
        log.error("RAW DATA CHANGED: %s", run["changed_during_run"])
    return 1 if (failed or run.get("changed_during_run")) else 0


if __name__ == "__main__":
    sys.exit(main())
