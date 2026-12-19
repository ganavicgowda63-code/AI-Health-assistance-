"""Phase 1 (6/6): inspect every collected dataset with pandas and write the inventory report.

    python scripts/data/inspect_datasets.py

Reads the files in data/ and the raw downloads (and nothing else), measures them, and writes
    docs/data/dataset_inventory.md           the human-readable report
    data/metadata/inventory.json     the same numbers for programs (the Phase 1 tests read this)
Every number in the report is computed here from the files on disk on the day it is run; the licence, source URL and limitation texts are written below and
checked by hand against the sources' own pages (see docs/data/dataset_sources.md). A dataset whose files are missing is reported as NOT COLLECTED with the reason
recorded by its collection script, never silently skipped.

Definitions: "missing" = null, or an empty / whitespace-only string. "duplicate rows" = rows identical in every column to an earlier row (list values are compared
as JSON text). For text datasets a second figure counts rows whose main text field repeats.
"""
import json
import sys
from pathlib import Path

import pandas as pd

from phase1_common import DOCS, META, PROCESSED, RAW, ROOT, shown, today, write_json

REPORT = ROOT / "docs" / "data" / "dataset_inventory.md"
SYM = RAW / "symptoms"


def load(path: Path, **opts) -> pd.DataFrame:
    s = path.suffix
    if s == ".csv":
        return pd.read_csv(path, dtype=str, keep_default_na=False, na_values=[], encoding_errors="replace", **opts)
    if s == ".parquet":
        return pd.read_parquet(path)
    if s == ".jsonl":
        return pd.read_json(path, lines=True, dtype=False)
    if s == ".json":
        d = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(d, dict) and "records" in d:
            return pd.json_normalize(d["records"])
        if isinstance(d, dict) and "intents" in d:
            return pd.json_normalize(d["intents"])
        return pd.json_normalize(d)
    raise ValueError(path)


def blank_mask(df: pd.DataFrame) -> pd.DataFrame:
    def blank(col):
        return col.isna() | col.map(lambda v: isinstance(v, str) and v.strip() == "" or (isinstance(v, (list, dict)) and len(v) == 0))
    return df.apply(blank)


def stable(df: pd.DataFrame) -> pd.DataFrame:
    return df.map(lambda v: json.dumps(v, sort_keys=True, ensure_ascii=False) if isinstance(v, (list, dict)) else v)


def measure(files: list[Path], text_key: str | None = None, class_col: str | None = None, **opts) -> dict:
    df = pd.concat([load(p, **opts) if p.suffix == ".csv" else load(p) for p in files], ignore_index=True)
    miss = blank_mask(df).sum()
    out = {
        "files": [shown(p) for p in files], "records": int(len(df)), "columns": int(df.shape[1]), "column_names": [str(c) for c in df.columns],
        "missing_cells": int(miss.sum()), "columns_with_missing": {str(k): int(v) for k, v in miss[miss > 0].sort_values(ascending=False).items()},
        "duplicate_rows": int(stable(df).duplicated().sum()),
    }
    if text_key and text_key in df:
        out["duplicate_text_rows"] = int(df[text_key].astype(str).duplicated().sum())
        lengths = df[text_key].astype(str).str.split().str.len()
        out["text_words_median"], out["text_words_max"] = int(lengths.median()), int(lengths.max())
    if class_col and class_col in df:
        vc = df[class_col].value_counts()
        out["classes"] = {"column": class_col, "n_classes": int(vc.size), "min_per_class": int(vc.min()), "max_per_class": int(vc.max()), "median_per_class": float(vc.median()),
                          "top5": {str(k): int(v) for k, v in vc.head(5).items()}, "bottom5": {str(k): int(v) for k, v in vc.tail(5).items()}}
    return out


def read_status(name: str) -> dict:
    p = META / f"{name}.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


def kaggle_license(folder: str) -> str:
    p = SYM / folder / "PROVENANCE.json"
    lic = json.loads(p.read_text(encoding="utf-8")).get("license", "unknown") if p.exists() else "unknown"
    return lic if not lic.startswith("not verified") else lic + " (run scripts/data/collect_kaggle_extra.py with a Kaggle token to read it)"


def symptom_binary_features(files: list[Path]) -> dict:
    df = pd.read_csv(files[0], dtype=str)
    feat = [c for c in df.columns if c != "prognosis"]
    uniq = df.drop_duplicates()
    return {"feature_columns": len(feat), "unique_rows": int(len(uniq)), "unique_share": round(len(uniq) / len(df), 4),
            "rows_per_disease_min_max": [int(df["prognosis"].value_counts().min()), int(df["prognosis"].value_counts().max())]}


def build() -> list[dict]:
    inv: list[dict] = []
    med = read_status("medquad")
    add = inv.append

    p = PROCESSED / "medquad_qa.csv"
    add({"name": "MedQuAD question-answer pairs (answered only)", "key": "medquad_qa", "purpose": "medical question answering, RAG",
         "source_url": "https://github.com/abachaa/MedQuAD", "license": "CC BY 4.0 (MedQuAD); text written by NIH websites",
         "status": "collected" if p.exists() else "NOT COLLECTED: run python scripts/data/download_medquad.py",
         "details": measure([p], "answer", "question_category") if p.exists() else None,
         "extra": {"pairs_in_full_repository": med.get("pairs_in_repository"), "pairs_without_answers_in_repository": med.get("pairs_without_answers"), "repository_commit": med.get("repository_commit")},
         "limitations": ["Only 16,407 of the 47,441 pairs have an answer: the authors removed the answer text of the ADAM, MPlusDrugs and MPlusHerbsSupplements collections for MedlinePlus copyright reasons.",
                         "The answers are US NIH consumer pages (spelling, drug names, emergency number 911); they are not India-specific.",
                         "The pages are a snapshot from when MedQuAD was built (the paper is dated 2019, the pages are not re-dated here); medical guidance may have changed.",
                         "'question_category' is the question type given by MedQuAD (information, symptoms, treatment ...), not a clinical specialty.",
                         "MedQuAD numbers its questions separately inside each of its 12 collections, so 'original_qa_id' repeats across the file; use 'qa_uid' (unique, made by this project) as the key."]})

    for key, name, file, url, lic, lims in [
        ("medlineplus", "MedlinePlus health topics (English)", "medlineplus_topics.jsonl", "https://medlineplus.gov/xml.html",
         "Public domain (US federal government work)",
         ["Gives only the date a topic was created, not when it was last updated (date_updated is empty).", "US consumer health text: US drug names, US emergency number (911).",
          "The topic list includes tests, procedures and wellness topics as well as conditions."]),
        ("who_nhs", "WHO fact sheets and NHS condition pages", "who_nhs_pages.jsonl", "https://www.who.int/news-room/fact-sheets and https://www.nhs.uk/conditions/",
         "WHO: CC BY-NC-SA 3.0 IGO (non-commercial); NHS: Open Government Licence v3.0",
         ["A hand-chosen set (WHO fact sheets and NHS conditions), not a complete crawl.", "WHO licence is NON-COMMERCIAL and share-alike.",
          "NHS terms require attribution and that republished content is kept up to date (re-fetch at least every 7 days).", "NHS text is UK guidance (999 / 111, A&E, GP)."]),
    ]:
        p = DOCS / file
        st = read_status("medical_documents") or read_status(f"medical_documents_{key}")
        add({"name": name, "key": key, "purpose": "trusted documents for RAG and citations", "source_url": url, "license": lic,
             "status": "collected" if p.exists() else "NOT COLLECTED: run python scripts/data/collect_medical_data.py", "details": measure([p], "text") if p.exists() else None,
             "extra": st.get(key if key != "who_nhs" else "who_nhs", {}), "limitations": lims})

    sym_files = {"symptom_to_diagnosis": [SYM / "symptom_to_diagnosis" / "train.jsonl", SYM / "symptom_to_diagnosis" / "test.jsonl"],
                 "kaggle_disease_prediction": [SYM / "kaggle_disease_prediction" / "Training.csv", SYM / "kaggle_disease_prediction" / "Testing.csv"]}
    ok = all(f.exists() for f in sym_files["symptom_to_diagnosis"])
    d = measure(sym_files["symptom_to_diagnosis"], "input_text", "output_text") if ok else None
    add({"name": "Symptom descriptions to diagnosis (Hugging Face gretelai/symptom_to_diagnosis)", "key": "symptom_to_diagnosis", "purpose": "experimental text classification",
         "source_url": "https://huggingface.co/datasets/gretelai/symptom_to_diagnosis", "license": "Apache-2.0 (read from the Hugging Face API)",
         "status": "collected" if ok else "NOT COLLECTED: run python scripts/data/collect_symptom_data.py", "details": d, "extra": {},
         "limitations": ["Short free-text descriptions with one label from 22 conditions; written in a uniform first-person style, probably generated or edited, not real patient records.",
                         "Labels are the dataset authors' diagnosis names, NOT confirmed diagnoses; one symptom text can fit several diseases.",
                         "Small (about 1,000 texts), so test accuracy has wide error bars.", "English only; no age, sex, duration or severity fields."]})

    ok = all(f.exists() for f in sym_files["kaggle_disease_prediction"])
    d = measure(sym_files["kaggle_disease_prediction"], None, "prognosis") if ok else None
    extra = symptom_binary_features([sym_files["kaggle_disease_prediction"][0]]) if ok else {}
    add({"name": "Disease prediction by symptoms (Kaggle kaushil268/disease-prediction-using-machine-learning)", "key": "kaggle_disease_prediction", "purpose": "experimental symptom classification",
         "source_url": "https://www.kaggle.com/datasets/kaushil268/disease-prediction-using-machine-learning", "license": kaggle_license("kaggle_disease_prediction"),
         "status": "collected" if ok else "NOT COLLECTED: see data/metadata/symptom_data.json", "details": d, "extra": extra,
         "limitations": ["Binary symptom columns (0/1) for 41 diseases; the table looks synthetic: every disease has the same number of rows and most rows are exact copies.",
                         "Only the unique rows carry information (see unique_rows): a random train/test split of the full table leaks copies and inflates accuracy.",
                         "Labels are disease names given by the uploader, not confirmed diagnoses; the table's origin is not stated.",
                         "Training.csv has an empty trailing column (counted as 4,920 missing cells); Testing.csv has only 42 rows and no such column.",
                         "No age, sex, duration or severity."]})

    desc = [SYM / "kaggle_disease_description" / n for n in ("dataset.csv", "Symptom-severity.csv", "symptom_Description.csv", "symptom_precaution.csv")]
    ok = all(f.exists() for f in desc)
    parts = {f.name: measure([f]) for f in desc} if ok else None
    add({"name": "Disease-symptom lists, severity weights, descriptions, precautions (Kaggle itachi9604/disease-symptom-description-dataset)", "key": "kaggle_disease_description",
         "purpose": "symptom vocabulary, symptom severity, short disease descriptions", "source_url": "https://www.kaggle.com/datasets/itachi9604/disease-symptom-description-dataset",
         "license": kaggle_license("kaggle_disease_description"), "status": "collected" if ok else "NOT COLLECTED: see data/metadata/symptom_data.json",
         "details": ({**parts["dataset.csv"], "files": [shown(f) for f in desc], "per_file_records": {k: v["records"] for k, v in parts.items()}} if ok else None),
         "extra": {}, "limitations": ["Severity weights and descriptions are of unstated origin; treat them as teaching material, not clinical data.", "Disease and symptom names use inconsistent spelling and spacing in places.",
                                      "The table's origin is not stated."]})

    p = PROCESSED / "emergency_warning_signs.json"
    em = read_status("emergency_data")
    add({"name": "Emergency warning-sign excerpts (NHS, MedlinePlus, CDC)", "key": "emergency_warning_signs", "purpose": "source material for a later rule-based emergency detector",
         "source_url": "https://www.nhs.uk/ , https://medlineplus.gov/ , https://www.cdc.gov/stroke/signs-symptoms/",
         "license": "NHS: OGL v3.0; MedlinePlus and CDC: public domain", "status": "collected" if p.exists() else "NOT COLLECTED: run python scripts/data/collect_emergency_data.py",
         "details": measure([p]) if p.exists() else None, "extra": {"by_source": em.get("by_source"), "coverage_by_topic": em.get("coverage_by_topic"), "failed_verbatim_check": em.get("failed_verbatim_check")},
         "limitations": ["Excerpts are copied word for word; they are NOT clinically validated and were not reviewed by a clinician.",
                         "NHS text uses UK numbers (999, 111); MedlinePlus/CDC use US 911. Regional numbers for India are a later-phase task.",
                         "Weak coverage for 'severe uncontrolled bleeding' and 'unconsciousness' as separate topics: the NHS moved its first-aid pages to St John Ambulance (copyrighted), "
                         "and MedlinePlus's bleeding and coma summaries give no call-for-help instruction.",
                         "topic_tags are keyword labels added by the collector, not medical classifications; a record can have several."]})

    p = PROCESSED / "hospitals_osm_india.csv"
    hs = read_status("hospital_data_osm") or read_status("hospital_data")
    osm = hs.get("openstreetmap", {})
    d = measure([p], "name") if p.exists() else None
    if d:
        df = pd.read_csv(p, dtype=str, keep_default_na=False)
        have = lambda c: int(df[c].str.strip().ne("").sum())
        d["field_completeness"] = {c: have(c) for c in ("name", "address", "state", "latitude", "longitude", "phone", "category", "specialties", "emergency_department", "last_verified_date")}
    add({"name": "Hospitals in India from OpenStreetMap (Overpass API)", "key": "hospitals_osm_india", "purpose": "hospital discovery (later phase)", "source_url": "https://www.openstreetmap.org/ via https://overpass-api.de/",
         "license": "ODbL 1.0 - (c) OpenStreetMap contributors (attribution; share-alike for derived databases)",
         "status": "collected" if p.exists() else "NOT COLLECTED: run python scripts/data/collect_hospital_data.py", "details": d,
         "extra": {"states_failed_or_empty": osm.get("state_codes_with_no_hospitals_or_failed")},
         "limitations": ["Volunteer-edited: coverage and accuracy vary by state; some objects tagged as hospitals are clinics or ayurveda centres.",
                         "Phone, specialties, emergency-department and verification-date fields are filled for only a small share of records (see field_completeness).",
                         "The OSM 'emergency' tag is sometimes misused (values such as ambulance_station or a phone number): 'emergency_department' keeps only an exact yes/no and the raw value is in 'emergency_tag_raw'.",
                         "Many names repeat ('Hospital', 'Clinic', ...) and some objects have no name: do not treat the name as a unique key; use hospital_id.",
                         "last_verified_date is empty unless a mapper wrote a check_date tag; osm_last_edit is when the object was last edited, not when it was verified.",
                         "A listing does not confirm that the hospital is open, has an emergency department, or has any doctor available."]})

    inv += extras()
    for key, name, url, lic, why in [
        ("datagov_hospital_directory", "data.gov.in Hospital Directory (National Health Portal)", "https://data.gov.in/catalog/hospital-directory-national-health-portal",
         "Government Open Data License - India (stated on the portal)", "Downloading needs a free data.gov.in login; the catalogue entry was published 2015 and last updated 12/01/2018, so it is old. Not downloaded. "
         "Manual instructions and an API path are in scripts/data/collect_hospital_data.py and docs/data/dataset_sources.md."),
        ("abdm_hfr", "ABDM Health Facility Registry", "https://facility.abdm.gov.in/", "ABDM terms (partner agreement)",
         "No public bulk download or open API; access is through ABDM's partner onboarding (sandbox, then production). Not scraped."),
        ("doctor_availability", "Doctor names, specialties, timings, appointment slots", "see docs/data/doctor_availability.md", "n/a",
         "No open source of live doctor availability exists; it needs hospital partnerships or ABDM/UHI partner access. No records were created."),
    ]:
        add({"name": name, "key": key, "purpose": "see docs/data/dataset_sources.md", "source_url": url, "license": lic, "status": "NOT COLLECTED", "details": None, "extra": {"reason": why}, "limitations": [why]})
    return inv


def extras() -> list[dict]:
    from inspect_kaggle_extra import build_extras
    return build_extras(measure, load)


def fmt(n) -> str:
    return f"{n:,}" if isinstance(n, int) else str(n)


def render(inv: list[dict]) -> str:
    out = [f"# Dataset inventory (Phase 1)\n", f"Generated by `python scripts/data/inspect_datasets.py` on {today()} from the files in `data/`. Every count below was measured by that script with pandas.\n",
           "Definitions: *missing* = null or empty/whitespace-only text; *duplicate rows* = identical in every column to an earlier row. "
           "**Labels in the symptom datasets are not confirmed diagnoses.** Nothing in `data/` was invented; datasets that could not be collected are listed as NOT COLLECTED with the reason.\n",
           "## Summary\n", "| # | Dataset | Status | Records | Columns | Missing cells | Duplicate rows | License |", "|---|---|---|---|---|---|---|---|"]
    for i, d in enumerate(inv, 1):
        det = d["details"]
        short = d["status"].split(":")[0]
        out.append(f"| {i} | {d['name']} | {short} | {fmt(det['records']) if det else '-'} | {fmt(det['columns']) if det else '-'} | {fmt(det['missing_cells']) if det else '-'} | {fmt(det['duplicate_rows']) if det else '-'} | {d['license']} |")
    for i, d in enumerate(inv, 1):
        det = d["details"]
        out += ["", f"## {i}. {d['name']}", "", f"- **Source:** {d['source_url']}", f"- **License:** {d['license']}", f"- **Intended use:** {d['purpose']}", f"- **Collection status:** {d['status']}"]
        if det:
            out += [f"- **Files:** {', '.join('`' + f + '`' for f in det['files'])}", f"- **Records:** {fmt(det['records'])}   **Columns:** {det['columns']}",
                    f"- **Available features (columns):** {', '.join('`' + c + '`' for c in det['column_names'][:40])}{' ...' if len(det['column_names']) > 40 else ''}",
                    f"- **Missing cells:** {fmt(det['missing_cells'])}" + (" (" + ", ".join(f"`{k}` {fmt(v)}" for k, v in list(det['columns_with_missing'].items())[:8]) + ")" if det["columns_with_missing"] else ""),
                    f"- **Duplicate rows:** {fmt(det['duplicate_rows'])}" + (f"   **Rows repeating the main text:** {fmt(det['duplicate_text_rows'])}" if "duplicate_text_rows" in det else "")]
            if "text_words_median" in det:
                out.append(f"- **Text length (words):** median {det['text_words_median']}, max {fmt(det['text_words_max'])}")
            if "classes" in det:
                c = det["classes"]
                out.append(f"- **Class distribution (`{c['column']}`):** {c['n_classes']} classes; per class min {c['min_per_class']}, median {c['median_per_class']:g}, max {c['max_per_class']}; largest: "
                           + ", ".join(f"{k} {v}" for k, v in c["top5"].items()) + "; smallest: " + ", ".join(f"{k} {v}" for k, v in c["bottom5"].items()))
            if "field_completeness" in det:
                out.append("- **Filled fields (of " + fmt(det["records"]) + "):** " + ", ".join(f"`{k}` {fmt(v)} ({v / det['records']:.0%})" for k, v in det["field_completeness"].items()))
        ex = d["extra"] or {}
        if d["key"] == "kaggle_disease_prediction" and ex:
            out.append(f"- **Unique rows:** {fmt(ex['unique_rows'])} of {fmt(det['records'])} ({ex['unique_share']:.1%}); {ex['feature_columns']} symptom columns; rows per disease {ex['rows_per_disease_min_max'][0]}-{ex['rows_per_disease_min_max'][1]}")
        if d["key"] == "kaggle_disease_description" and det:
            out.append("- **Records per file:** " + ", ".join(f"`{k}` {fmt(v)}" for k, v in det["per_file_records"].items()) + " (the figures above describe `dataset.csv`)")
        if d["key"] == "medquad_qa" and ex.get("pairs_in_full_repository"):
            out.append(f"- **In the full repository:** {fmt(ex['pairs_in_full_repository'])} pairs, of which {fmt(ex['pairs_without_answers_in_repository'])} have no answer text (commit `{str(ex['repository_commit'])[:10]}`)")
        if d["key"] in ("who_nhs",) and ex.get("failed"):
            out.append(f"- **Pages that failed to fetch:** {len(ex['failed'])}")
        if d["key"] == "who_nhs" and ex:
            out.append(f"- **Pages with at least one stated date:** {ex.get('pages_with_a_stated_date')} of {ex.get('saved')}")
        if d["key"] == "emergency_warning_signs" and ex.get("by_source"):
            out.append("- **Records by source:** " + ", ".join(f"{k} {v}" for k, v in ex["by_source"].items()) + f"; excerpts failing the word-for-word check: {len(ex.get('failed_verbatim_check') or [])}")
            out.append("- **Topic coverage (records / sources):** " + "; ".join(f"{t} {c['records']} ({', '.join(c['sources']) or 'none'})" for t, c in (ex["coverage_by_topic"] or {}).items()))
        if d["key"] == "hospitals_osm_india":
            if ex.get("states_failed_or_empty"):
                out.append("- **States/UTs that failed or returned nothing:** " + ", ".join(ex["states_failed_or_empty"]))
        if ex.get("suitability"):
            out.append(f"- **Suitability for training:** {ex['suitability']}")
        if ex.get("notes"):
            out.append("- **Measured facts:** " + "; ".join(f"{k}: {v}" for k, v in ex["notes"].items()))
        if ex.get("other_files_rows"):
            out.append("- **Other files in the download (rows):** " + ", ".join(f"`{k}` {fmt(v)}" for k, v in ex["other_files_rows"].items()))
        if ex.get("measured_file"):
            out.append(f"- **Measured file:** `{ex['measured_file']}` (Kaggle last updated {ex.get('kaggle_last_updated') or 'unknown'})")
        if d["status"] == "NOT COLLECTED" and ex.get("reason"):
            out.append(f"- **Why:** {ex['reason']}")
        out += ["- **Limitations:**"] + [f"  - {x}" for x in d["limitations"]]
    return "\n".join(out) + "\n"


def main() -> int:
    inv = build()
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(render(inv), encoding="utf-8")
    write_json(META / "inventory.json", {"generated": today(), "datasets": inv})
    for d in inv:
        det = d["details"]
        print(f"{d['key']:<30} {d['status'].split(':')[0]:<14} {fmt(det['records']) if det else '-':>9} records")
    print(f"report: {REPORT.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
