"""Phase 2 (2/4): clean the symptom datasets collected in Phase 1.

    python scripts/data/preprocessing/preprocess_symptoms.py

Processed (each independently; the original files are never changed):
  matrix   Kaggle kaushil268 Training.csv + Testing.csv: 132 yes/no symptom columns -> 41 diseases
           -> symptom_matrix_clean.csv, symptom_catalog.csv (with the severity weights), symptom_name_map.csv
  text     5 datasets with a text and a label -> text_<name>_clean.csv
             gretelai_symptom_to_diagnosis   (Hugging Face, train + test, 22 diseases)
             symptom2disease                 (Kaggle niyarrbarman, 24 diseases)
             medical_conversations           (Kaggle artemminiailo, 24 diseases; patient turns extracted into patient_text)
             symptoms_to_diseases_large      (Kaggle abhishekgodara, 254 diseases)
             symptom_labels_augmented        (Kaggle sarimahsan, 105 SYMPTOM labels: text -> symptom, not disease)
  Always: disease_label_map.csv (every label as found -> as standardised, with the reason) and class-distribution files in data/reports/.

NOT processed, on purpose: datasets that Phase 1 measured as unusable for training (25,000 rows whose labels are unrelated to the symptoms, 100,000 rows built from 6 symptom
strings, 5 distinct examples repeated, 20 distinct questions repeated, 6 canned replies, ...). They stay raw and are listed with their reasons in the report.
The list-layout copy of the Kaggle table (itachi9604 dataset.csv, and three more downloads) holds exactly the same distinct rows as the matrix (proved in Phase 1) and is not processed twice.

Rules: symptom names are standardised only for format (case, spaces, brackets) plus two certain spelling fixes; different symptoms are never merged; a text with several different
labels is KEPT and flagged (the same symptoms really do fit several diseases); exact duplicates are removed (first kept; in a train/test pair the train copy is kept).
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from preprocessing.cleaners import (SYMPTOM_REVIEW, clean_text, dedupe_key, display_name, imbalance_summary, standardize_label, standardize_symptom_name)  # noqa: E402
from preprocessing.common import (PROCESSED, RAW, REPORTS, Report, get_logger, read_csv_text, require_columns, require_file, write_csv, write_json)  # noqa: E402

log = get_logger("preprocess_symptoms")
SYM = RAW / "symptoms"
OUT_DIR = PROCESSED / "symptoms"

# The severity table spells one symptom differently from the matrix ('foul_smell_ofurine' for 'foul_smell_of urine'): the same symptom, joined explicitly and reported.
SEVERITY_NAME_ALIASES = {"foul_smell_ofurine": "foul_smell_of_urine"}

NOT_PROCESSED = {
    "healthcare_symptoms_30": "labels statistically unrelated to the symptoms (0 of 28 symptoms significant): training on it would learn nothing",
    "indian_patient_records": "100,000 rows built from only 6 symptom strings and 10 diagnoses; looks generated",
    "ai_symptom_checker_2025": "1,000 rows built from 5 distinct symptom strings, AI-generated",
    "medical_conditions_50000": "50,000 rows holding only 20 distinct questions; also lists medicines",
    "patient_doctor_50k": "templated: 6 canned doctor replies, 10 symptoms, 7 unrelated conditions",
    "patient_profile": "349 rows for 116 diseases (about 3 each): too small",
    "stroke_risk_v2": "synthetic flag table; a risk score, not a diagnosis",
    "heart_disease_clinical": "294-row numeric clinical table, not symptom text",
    "disease_and_symptoms / kaggle_symptom_treatment / doctor_specialist (Original_Dataset)": "the same distinct rows as the matrix (proved in Phase 1): not processed twice",
}


# =============================================================================== the binary symptom matrix
def resolve_duplicate_columns(df: pd.DataFrame, notes: list[str]) -> pd.DataFrame:
    """The source file contains the column 'fluid_overload' twice (pandas names the second 'fluid_overload.1'). If one copy is all zeros and the other has data, the empty copy is a
    dead duplicate and is dropped; identical copies collapse to one; copies that disagree are kept and reported, never guessed."""
    for col in [c for c in df.columns if re.fullmatch(r".+\.\d+", c)]:
        base = re.sub(r"\.\d+$", "", col)
        if base not in df.columns:
            continue
        a, b = df[base].astype(int), df[col].astype(int)
        if (a == b).all():
            df = df.drop(columns=[col])
            notes.append(f"'{col}' is an identical copy of '{base}': dropped")
        elif a.sum() == 0:
            df = df.drop(columns=[base]).rename(columns={col: base})
            notes.append(f"the source has the column '{base}' twice; the first copy is all zeros ({int(b.sum())} ones in the second): kept the second as '{base}'")
        elif b.sum() == 0:
            df = df.drop(columns=[col])
            notes.append(f"the source has the column '{base}' twice; the second copy is all zeros: dropped it")
        else:
            notes.append(f"the source has '{base}' twice with DIFFERENT data in both: both kept, needs manual review")
    return df


def process_matrix(report: Report, label_rows: list[dict]) -> dict:
    train = require_file(SYM / "kaggle_disease_prediction" / "Training.csv", "Kaggle Training.csv", "python scripts/data/collect_symptom_data.py")
    test = require_file(SYM / "kaggle_disease_prediction" / "Testing.csv", "Kaggle Testing.csv", "python scripts/data/collect_symptom_data.py")
    sev_path = require_file(SYM / "kaggle_disease_description" / "Symptom-severity.csv", "Kaggle Symptom-severity.csv", "python scripts/data/collect_symptom_data.py")
    notes: list[str] = []
    frames = []
    for split, path in (("train", train), ("test", test)):
        df = read_csv_text(path)
        require_columns(df, ["prognosis"], f"{path.name}")
        empty_cols = [c for c in df.columns if c.startswith("Unnamed") and df[c].str.strip().eq("").all()]
        df = df.drop(columns=empty_cols)
        if empty_cols:
            notes.append(f"{path.name}: dropped {len(empty_cols)} empty unnamed column(s)")
        df["split"], df["source_row"] = split, range(len(df))
        frames.append(df)
    if set(frames[0].columns) != set(frames[1].columns):
        raise ValueError("Training.csv and Testing.csv do not have the same columns")
    raw = pd.concat(frames, ignore_index=True)
    n_raw = len(raw)

    raw_symptoms = [c for c in raw.columns if c not in ("prognosis", "split", "source_row")]
    raw = resolve_duplicate_columns(raw, notes)
    raw_symptoms = [c for c in raw.columns if c not in ("prognosis", "split", "source_row")]

    # validate cell values: only 0/1 allowed
    bad_cells = int((~raw[raw_symptoms].isin(["0", "1"])).to_numpy().sum())
    if bad_cells:
        raise ValueError(f"{bad_cells} symptom cells are not 0/1")
    X = raw[raw_symptoms].astype(int)

    # standardise names (and prove no two different symptoms collapsed into one)
    name_rows, mapping = [], {}
    for c in raw_symptoms:
        std, change = standardize_symptom_name(c)
        mapping[c] = std
        name_rows.append({"original_name": c, "standard_name": std, "change_type": change, "review_note": SYMPTOM_REVIEW.get(std, "")})
    collisions = pd.Series(list(mapping.values())).duplicated().sum()
    if collisions:
        raise ValueError("two different symptom columns map to the same standard name: " + str([k for k, v in mapping.items() if list(mapping.values()).count(v) > 1]))
    X = X.rename(columns=mapping)
    symptoms = list(X.columns)

    # labels
    labels = raw["prognosis"].map(standardize_label)
    raw["disease"], raw["label_change"] = labels.map(lambda t: t[0]), labels.map(lambda t: t[1])
    for orig, (clean, why) in {o: standardize_label(o) for o in raw["prognosis"].unique()}.items():
        label_rows.append({"dataset": "matrix", "label_original": orig, "label_clean": clean, "change": why})
    before_dist = raw["disease"].value_counts().to_dict()

    # invalid rows: no symptom at all
    all_zero = X.sum(axis=1) == 0
    invalid = int(all_zero.sum())

    # exact duplicates: same symptom vector AND same disease; train copy wins over test
    key = X.astype(str).agg("".join, axis=1) + "|" + raw["disease"]
    raw["_key"] = key.values
    raw["_split_rank"] = raw["split"].map({"train": 0, "test": 1})
    ordered = raw.assign(_i=range(len(raw))).sort_values(["_split_rank", "_i"], kind="stable")
    copies = ordered.groupby("_key")["_key"].transform("size")
    first = ~ordered.duplicated("_key", keep="first")
    kept = ordered[first].copy()
    kept["n_copies_in_source"] = copies[first].astype(int).values
    removed = ordered[~first]
    test_copies_of_train = int(((removed["split"] == "test") & removed["_key"].isin(kept[kept["split"] == "train"]["_key"])).sum())
    # same symptoms, different disease?
    vec = X.astype(str).agg("".join, axis=1)
    conflicts = int((raw.assign(_v=vec.values).groupby("_v")["disease"].nunique() > 1).sum())

    kept = kept.sort_values("_i")
    Xk = X.loc[kept.index]
    out = pd.concat([pd.DataFrame({"record_id": [f"symmat-{i:04d}" for i in range(1, len(kept) + 1)], "disease": kept["disease"].values, "disease_original": kept["prognosis"].values,
                                   "split": kept["split"].values, "source_row": kept["source_row"].values, "n_copies_in_source": kept["n_copies_in_source"].values,
                                   "n_symptoms": Xk.sum(axis=1).values}), Xk.reset_index(drop=True)], axis=1)
    write_csv(out, OUT_DIR / "symptom_matrix_clean.csv")
    removed_out = pd.DataFrame({"source_split": removed["split"].values, "source_row": removed["source_row"].values, "disease": removed["disease"].values, "reason": "exact duplicate of another row (same symptoms, same disease)"})
    write_csv(removed_out, OUT_DIR / "symptom_matrix_removed_duplicates.csv")

    # catalogue with the severity weight from the second Kaggle table
    sev = read_csv_text(sev_path)
    require_columns(sev, ["Symptom", "weight"], "Symptom-severity.csv")
    sev["standard_name"] = sev["Symptom"].map(lambda s: SEVERITY_NAME_ALIASES.get(standardize_symptom_name(s)[0], standardize_symptom_name(s)[0]))
    weights = dict(zip(sev["standard_name"], sev["weight"]))
    cat = pd.DataFrame(name_rows)
    cat.insert(0, "symptom_id", [f"S{i:03d}" for i in range(1, len(cat) + 1)])
    cat["display_name"] = cat["standard_name"].map(display_name)
    cat["severity_weight"] = cat["standard_name"].map(weights).map(lambda v: int(v) if pd.notna(v) else pd.NA)
    cat["severity_source"] = cat["severity_weight"].map(lambda v: "Kaggle itachi9604 Symptom-severity.csv (unvalidated)" if pd.notna(v) else "")
    cat["rows_with_symptom_after_cleaning"] = cat["standard_name"].map(Xk.sum().to_dict()).astype(int)
    write_csv(cat, OUT_DIR / "symptom_catalog.csv")
    write_csv(pd.DataFrame(name_rows), OUT_DIR / "symptom_name_map.csv")

    after_dist = kept["disease"].value_counts().to_dict()
    no_severity = sorted(set(symptoms) - set(weights))
    never = [s for s in symptoms if Xk[s].sum() == 0]
    info = {
        "original_records": n_raw, "records_after_cleaning": len(out), "duplicate_records_removed": len(removed), "test_rows_that_duplicated_a_train_row": test_copies_of_train,
        "invalid_records_all_zero_symptoms": invalid, "invalid_cells_not_0_or_1": bad_cells, "conflicting_labels_same_symptoms_different_disease": conflicts,
        "symptom_columns": len(symptoms), "symptom_names_changed": int((cat["change_type"] != "unchanged").sum()), "names_changed_by_spelling_fix": int((cat["change_type"] == "spelling").sum()),
        "severity_table_names_joined_by_alias": {k: v for k, v in SEVERITY_NAME_ALIASES.items() if k in set(sev["Symptom"].map(lambda x: standardize_symptom_name(x)[0]))},
        "symptom_columns_never_present": never, "symptoms_without_severity_weight": no_severity, "symptoms_flagged_for_review": {r["standard_name"]: r["review_note"] for r in name_rows if r["review_note"]},
        "labels_changed": int(raw["label_change"].astype(bool).groupby(raw["prognosis"]).first().sum()), "diseases": len(after_dist),
        "records_per_disease_before_dedup": before_dist, "records_per_disease_after_dedup": after_dist, "imbalance_after_dedup": imbalance_summary(after_dist),
        "symptoms_per_record": {"min": int(out["n_symptoms"].min()), "median": float(out["n_symptoms"].median()), "max": int(out["n_symptoms"].max())},
        "source_structure_notes": notes,
        "records_with_missing_values": 0, "records_requiring_manual_review": 0,
        "symptom_names_requiring_manual_review": len([r for r in name_rows if r["review_note"]]),
        "limitations": [f"Only {len(out)} distinct rows remain from {n_raw:,}: the Kaggle table is {100 * len(removed) / n_raw:.0f}% exact copies and looks synthetic (every disease had exactly 120 rows in Training.csv).",
                        "After de-duplication each disease has only 5 to 10 distinct rows: far too few to estimate how reliable a classifier would be.",
                        "Labels are disease names given by the uploader, not confirmed diagnoses; the symptom list per disease is idealised, not from patients.",
                        "Severity weights are copied from another Kaggle table of unstated origin."],
    }
    report.step("matrix: drop empty column, resolve the duplicated 'fluid_overload' column, standardise 132 symptom names", n_raw, n_raw, "; ".join(notes))
    report.step("matrix: remove exact duplicate rows (same symptoms and disease)", n_raw, len(out), f"{len(removed)} removed ({test_copies_of_train} of them test rows that copied a train row)")
    report.output("clean matrix", OUT_DIR / "symptom_matrix_clean.csv", len(out))
    report.output("symptom catalogue", OUT_DIR / "symptom_catalog.csv", len(cat))
    write_csv(pd.DataFrame({"disease": list(after_dist), "records_after_dedup": list(after_dist.values()), "records_before_dedup": [before_dist[k] for k in after_dist]}), REPORTS / "class_distribution_symptom_matrix.csv")
    return info


# =============================================================================== text + label datasets
def clean_text_dataset(name: str, df: pd.DataFrame, text_col: str, label_col: str, source: str, label_kind: str, label_rows: list[dict], split_col: str | None = None,
                       conversation: bool = False) -> tuple[pd.DataFrame, dict]:
    require_columns(df, [text_col, label_col] + ([split_col] if split_col else []), name)
    n0 = len(df)
    d = pd.DataFrame({"source_row": df["source_row"].values if "source_row" in df else range(n0), "text_original": df[text_col].astype(str).values, "label_original": df[label_col].astype(str).values})
    d["split"] = df[split_col].values if split_col else ""
    sep = " | " if conversation else ""
    d["text"] = d["text_original"].map(lambda t: clean_text(t.replace("</s>", sep)) if conversation else clean_text(t))
    lab = d["label_original"].map(standardize_label)
    d["label"], d["label_change"] = lab.map(lambda t: t[0]), lab.map(lambda t: t[1])
    for orig, (clean, why) in {o: standardize_label(o) for o in d["label_original"].unique()}.items():
        label_rows.append({"dataset": name, "label_original": orig, "label_clean": clean, "change": why})
    steps = []

    blank = d["text"].eq("") | d["label"].eq("")
    removed_blank = d[blank].assign(reason="empty text or label", kept_source_row="", kept_split="")
    d = d[~blank]
    steps.append(("remove rows with an empty text or label", n0, len(d)))

    d["_k"] = d["text"].map(dedupe_key) + "||" + d["label"]
    d["_rank"] = d["split"].map({"train": 0, "": 0, "test": 1}).fillna(0)
    d = d.assign(_i=range(len(d))).sort_values(["_rank", "_i"], kind="stable")
    first_row = d.drop_duplicates("_k", keep="first").set_index("_k")["source_row"]
    dup = d.duplicated("_k", keep="first")
    first_split = d.drop_duplicates("_k", keep="first").set_index("_k")["split"]
    removed_dup = d[dup].assign(reason="exact duplicate (same text and label); first copy kept", kept_source_row=lambda x: x["_k"].map(first_row).values,
                                kept_split=lambda x: x["_k"].map(first_split).values)
    cross = int((d[dup]["split"].eq("test") & d[dup]["_k"].isin(d[~dup & d["split"].eq("train")]["_k"])).sum()) if split_col else 0
    n = len(d)
    d = d[~dup].sort_values("_i")
    steps.append(("remove exact duplicates (same text and same label)", n, len(d)))

    nlabels = d.groupby(d["text"].map(dedupe_key))["label"].transform("nunique")
    d["text_has_multiple_labels"] = nlabels > 1
    d["text_changed"] = d["text_original"].map(lambda t: t.replace("</s>", sep) if conversation else t) != d["text"]
    d["text_words"] = d["text"].str.split().str.len()
    out = pd.DataFrame({"id": [f"{name}-{i:06d}" for i in range(1, len(d) + 1)], "text": d["text"].values, "label": d["label"].values, "label_original": d["label_original"].values,
                        "label_kind": label_kind, "split": d["split"].values, "source_dataset": source, "source_row": d["source_row"].values, "text_changed": d["text_changed"].values,
                        "text_has_multiple_labels": d["text_has_multiple_labels"].values, "text_words": d["text_words"].values})
    if conversation:
        out["patient_text"] = [" ".join(re.sub(r"^\s*User:\s*", "", seg).strip() for seg in re.split(r"</s>", t) if seg.strip().startswith("User:")) for t in d["text_original"]]
        out["patient_text"] = out["patient_text"].map(clean_text)
    write_csv(out, OUT_DIR / f"text_{name}_clean.csv")
    removed = pd.concat([removed_blank, removed_dup])[["split", "source_row", "label_original", "reason", "kept_split", "kept_source_row"]]
    write_csv(removed, OUT_DIR / f"text_{name}_removed.csv")

    dist = out["label"].value_counts().to_dict()
    write_csv(pd.DataFrame({"label": list(dist), "records": list(dist.values())}), REPORTS / f"class_distribution_{name}.csv")
    multi = out[out["text_has_multiple_labels"]]
    info = {
        "source": source, "original_records": n0, "records_after_cleaning": len(out), "duplicate_records_removed": len(removed_dup), "records_removed_empty": len(removed_blank),
        "records_with_missing_values": int(len(removed_blank)), "invalid_records": int(len(removed_blank)),
        "records_requiring_manual_review": int(len(multi)), "manual_review_reason": "the same text appears under more than one label (kept and flagged)",
        "texts_with_multiple_labels": int(multi["text"].map(dedupe_key).nunique()), "texts_changed_by_cleaning": int(out["text_changed"].sum()),
        "labels_changed_by_standardisation": int(d.groupby("label_original")["label_change"].first().astype(bool).sum()), "label_kind": label_kind,
        "classes": len(dist), "class_distribution": dist, "imbalance": imbalance_summary(dist), "text_words_median": float(out["text_words"].median()), "text_words_max": int(out["text_words"].max()),
        "train_test_duplicates_removed_from_test": cross, "split_counts": out["split"].value_counts().to_dict() if split_col else {}, "columns": {c: str(t) for c, t in out.dtypes.items()},
    }
    return out, {"info": info, "steps": steps}


def source_frames() -> dict[str, dict]:
    """The five text datasets as DataFrames with the columns clean_text_dataset needs."""
    g_train = pd.read_json(require_file(SYM / "symptom_to_diagnosis" / "train.jsonl", "gretelai train.jsonl", "python scripts/data/collect_symptom_data.py"), lines=True)
    g_test = pd.read_json(require_file(SYM / "symptom_to_diagnosis" / "test.jsonl", "gretelai test.jsonl", "python scripts/data/collect_symptom_data.py"), lines=True)
    g_train["split"], g_test["split"] = "train", "test"
    g_train["source_row"], g_test["source_row"] = range(len(g_train)), range(len(g_test))
    s2d = read_csv_text(require_file(SYM / "kaggle_symptom2disease" / "Symptom2Disease.csv", "Symptom2Disease.csv", "python scripts/data/collect_kaggle_extra.py"))
    s2d["source_row"] = range(len(s2d))
    conv = read_csv_text(require_file(SYM / "kaggle_medicalconversations2disease" / "medical_conversations.csv", "medical_conversations.csv", "python scripts/data/collect_kaggle_extra.py"))
    conv["source_row"] = range(len(conv))
    big = read_csv_text(require_file(SYM / "kaggle_symptoms_to_diseases" / "final_symptoms_to_disease.csv", "final_symptoms_to_disease.csv", "python scripts/data/collect_kaggle_extra.py"))
    big["source_row"] = range(len(big))
    aug = read_csv_text(require_file(SYM / "kaggle_daugmented_model" / "medical_llm_dataset.csv", "medical_llm_dataset.csv", "python scripts/data/collect_kaggle_extra.py"))
    aug["source_row"] = range(len(aug))
    return {
        "gretelai_symptom_to_diagnosis": dict(df=pd.concat([g_train, g_test], ignore_index=True), text_col="input_text", label_col="output_text", source="Hugging Face gretelai/symptom_to_diagnosis (Apache-2.0)", label_kind="disease", split_col="split"),
        "symptom2disease": dict(df=s2d, text_col="text", label_col="label", source="Kaggle niyarrbarman/symptom2disease (CC0)", label_kind="disease"),
        "medical_conversations": dict(df=conv, text_col="conversations", label_col="disease", source="Kaggle artemminiailo/medicalconversations2disease (Apache-2.0)", label_kind="disease", conversation=True),
        "symptoms_to_diseases_large": dict(df=big, text_col="symptom_text", label_col="diseases", source="Kaggle abhishekgodara/symptoms-to-diseases (ODbL)", label_kind="disease"),
        "symptom_labels_augmented": dict(df=aug, text_col="text", label_col="label_enc", source="Kaggle sarimahsan/daugmented-model (licence unstated: private study only)", label_kind="symptom"),
    }


def main() -> int:
    report = Report("symptoms", [SYM / "kaggle_disease_prediction" / "Training.csv", SYM / "kaggle_disease_prediction" / "Testing.csv", SYM / "kaggle_disease_description" / "Symptom-severity.csv"], OUT_DIR)
    label_rows: list[dict] = []
    datasets: dict[str, dict] = {}

    log.info("matrix: cleaning Kaggle Training.csv + Testing.csv")
    datasets["symptom_matrix"] = process_matrix(report, label_rows)
    log.info("matrix: %s -> %s rows", f"{datasets['symptom_matrix']['original_records']:,}", datasets["symptom_matrix"]["records_after_cleaning"])

    for name, kw in source_frames().items():
        log.info("%s: cleaning %s rows", name, f"{len(kw['df']):,}")
        out, res = clean_text_dataset(name, label_rows=label_rows, **kw)
        info = res["info"]
        datasets[name] = info
        for step, b, a in res["steps"]:
            report.step(f"{name}: {step}", b, a)
        report.output(f"{name} (clean)", OUT_DIR / f"text_{name}_clean.csv", len(out))
        log.info("%s: %s -> %s rows (%s duplicates removed, %s texts with several labels)", name, f"{info['original_records']:,}", f"{info['records_after_cleaning']:,}", info["duplicate_records_removed"], info["texts_with_multiple_labels"])

    mx = datasets["symptom_matrix"]
    review_rows = [{"dataset": "matrix", "item_type": "symptom name", "item": k, "note": v} for k, v in mx["symptoms_flagged_for_review"].items()]
    review_rows += [{"dataset": "matrix", "item_type": "symptom without a severity weight", "item": k, "note": "no weight in the source severity table"} for k in mx["symptoms_without_severity_weight"]]
    review_rows += [{"dataset": r["dataset"], "item_type": "label corrected", "item": f"{r['label_original']} -> {r['label_clean']}", "note": r["change"]} for r in label_rows
                    if r["change"] and not r["change"].startswith("format")]
    review_rows += [{"dataset": k, "item_type": "texts with several labels (kept, flagged in the clean file)", "item": str(v["texts_with_multiple_labels"]), "note": "the same symptoms are listed under more than one disease"}
                    for k, v in datasets.items() if k != "symptom_matrix" and v["texts_with_multiple_labels"]]
    write_csv(pd.DataFrame(review_rows).drop_duplicates(), REPORTS / "manual_review_symptoms.csv")
    lm = pd.DataFrame(label_rows).drop_duplicates().sort_values(["dataset", "label_original"])
    write_csv(lm, OUT_DIR / "disease_label_map.csv")
    report.output("label map (every label as found -> as standardised)", OUT_DIR / "disease_label_map.csv", len(lm))

    # do the disease labels agree across datasets?
    sets = {k: set(v["class_distribution"]) for k, v in datasets.items() if k not in ("symptom_matrix", "symptom_labels_augmented") and v.get("label_kind") == "disease"}
    matrix_labels = set(datasets["symptom_matrix"]["records_per_disease_after_dedup"])
    overlap = {k: {"classes": len(v), "also_in_matrix": len(v & matrix_labels), "not_in_matrix": sorted(v - matrix_labels)} for k, v in sets.items()}
    report.quality(datasets=datasets, not_preprocessed=NOT_PROCESSED, label_overlap_with_matrix=overlap)
    report.note("raw files under data/raw/symptoms were not modified; cleaned data is in data/processed/symptoms/")
    report.save("preprocessing_symptoms")
    return 0


if __name__ == "__main__":
    sys.exit(main())
