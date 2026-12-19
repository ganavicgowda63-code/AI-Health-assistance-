"""Phase 2 (1/4): clean the MedQuAD medical question-answer table.

    python scripts/data/preprocessing/preprocess_medquad.py

Input   data/raw/medquad_raw.csv  (all 47,441 question rows flattened from the MedQuAD XML in an earlier phase; the raw XML repository is in data/raw/MedQuAD_repo)
Output  data/processed/medquad/
          medquad_clean.csv / .jsonl     one row per distinct answered question, in the standard structure
                                         {id, question, answer, source, source_url, category} plus provenance columns
          medquad_unanswered.csv         questions that have no answer text in MedQuAD (kept for reference, NOT invented)
          medquad_removed_duplicates.csv exact duplicate question+answer pairs that were dropped, each pointing at the row that was kept
Report  data/reports/preprocessing_medquad.json

What is done (and what is deliberately not):
  * completely empty rows and rows with no question are removed; rows with no answer move to medquad_unanswered.csv;
  * HTML tags and entities are removed, odd spaces and curly quotes normalised, whitespace and line breaks collapsed, the "?"-spacing quirk fixed;
  * `answer_original` keeps the answer as in the source wherever cleaning changed it (empty = identical to `answer`); `answer` is the cleaned one. A check proves that nothing except whitespace, tags, entities and quote style changed
    (numbers, units, "<" / ">" signs and medical terms are untouched; no lower-casing, no stemming, no punctuation stripping);
  * exact duplicate question+answer pairs are removed (first kept; the sources of the dropped copies are listed in `also_found_in`);
  * the same question with DIFFERENT answers is kept and flagged (`duplicate_question_group`), because the answers come from different NIH sources;
  * `category` is a coarse topic area taken from the NIH body that wrote the page (a documented mapping), `question_type` is MedQuAD's own type (symptoms, treatment, ...).
"""
from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from preprocessing.cleaners import clean_question, clean_text, dedupe_key, non_space_signature, normalize_unicode  # noqa: E402
from preprocessing.common import (MEDQUAD_RAW, PROCESSED, REPORTS, Report, get_logger, read_csv_text, records_of, require_columns, require_file, write_csv, write_jsonl)  # noqa: E402

log = get_logger("preprocess_medquad")
INPUT = MEDQUAD_RAW / "medquad_raw.csv"
OUT_DIR = PROCESSED / "medquad"
EXPECTED = ["doc_id", "source", "url", "focus", "qid", "qtype", "question", "answer"]

# Coarse topic area by the NIH body that wrote the page. This is a label on the SOURCE (documented here), not a medical classification of each answer.
CATEGORY_BY_SOURCE = {
    "CancerGov": "Cancer", "GARD": "Genetic and rare diseases", "GHR": "Genetics", "MPlusHealthTopics": "General health topics (MedlinePlus)",
    "NIDDK": "Diabetes, digestive and kidney diseases", "NINDS": "Neurological disorders and stroke", "NIHSeniorHealth": "Health of older adults",
    "NHLBI": "Heart, lung and blood diseases", "CDC": "Public health and infectious disease (CDC)", "ADAM": "Medical encyclopedia (MedlinePlus A.D.A.M.)",
    "MPlusDrugs": "Medicines (MedlinePlus)", "MPlusHerbsSupplements": "Herbs and supplements (MedlinePlus)",
}
INSTITUTION_BY_SOURCE = {
    "CancerGov": "National Cancer Institute", "GARD": "Genetic and Rare Diseases Information Center", "GHR": "Genetics Home Reference", "MPlusHealthTopics": "MedlinePlus Health Topics",
    "NIDDK": "National Institute of Diabetes and Digestive and Kidney Diseases", "NINDS": "National Institute of Neurological Disorders and Stroke", "NIHSeniorHealth": "NIH SeniorHealth",
    "NHLBI": "National Heart, Lung, and Blood Institute", "CDC": "Centers for Disease Control and Prevention", "ADAM": "MedlinePlus A.D.A.M. Medical Encyclopedia",
    "MPlusDrugs": "MedlinePlus Drugs", "MPlusHerbsSupplements": "MedlinePlus Herbs and Supplements",
}


def load_raw() -> pd.DataFrame:
    require_file(INPUT, "The flattened MedQuAD table", "python scripts/data/download_medquad.py (it runs scripts/data/parse_medquad.py)")
    df = read_csv_text(INPUT)
    require_columns(df, EXPECTED, "MedQuAD raw table")
    df.insert(0, "raw_row", range(len(df)))          # 0-based row number in the source file: the stable key for ids
    return df


def clean(df: pd.DataFrame, report: Report) -> tuple[pd.DataFrame, pd.DataFrame]:
    n0 = len(df)
    all_blank = df[EXPECTED].apply(lambda c: c.str.strip().eq("")).all(axis=1)
    df = df[~all_blank].copy()
    report.step("remove completely empty rows", n0, len(df))

    df["question_original"], df["answer_original"] = df["question"], df["answer"]
    df["question"] = df["question"].map(clean_question)
    df["answer"] = df["answer"].map(clean_text)

    n = len(df)
    no_q = df["question"].eq("")
    removed_no_question = df[no_q]
    df = df[~no_q]
    report.step("remove rows with no question", n, len(df), f"{len(removed_no_question)} removed")

    n = len(df)
    no_a = df["answer"].eq("")
    unanswered = df[no_a].copy()
    df = df[~no_a].copy()
    report.step("set aside rows with no answer text (not invented, saved separately)", n, len(df),
                f"{len(unanswered):,} questions have no answer in MedQuAD (the authors removed the answer text of the ADAM, MPlusDrugs and MPlusHerbsSupplements collections for copyright reasons)")
    return df, unanswered


def preservation_check(df: pd.DataFrame) -> dict:
    """Proves the cleaning changed formatting only: after removing whitespace, original and cleaned answers/questions are identical unless the original had tags, entities or typographic characters."""
    def changed_beyond_format(orig: pd.Series, cleaned: pd.Series) -> int:
        n = 0
        for o, c in zip(orig, cleaned):
            if non_space_signature(normalize_unicode(o)) != non_space_signature(c):
                n += 1
        return n
    return {"answers_changed_beyond_whitespace_and_quote_style": changed_beyond_format(df["answer_original"], df["answer"]),
            "questions_changed_beyond_whitespace_and_quote_style": changed_beyond_format(df["question_original"].str.replace(r"\s+\?$", "?", regex=True), df["question"]),
            "answers_with_html_tags_in_source": int(df["answer_original"].str.contains(r"</?(?:b|i|p|br|a|ul|li|span|div)\b", regex=True, case=False).sum()),
            "answers_where_text_changed_at_all": int((df["answer_original"] != df["answer"]).sum())}


def deduplicate(df: pd.DataFrame, report: Report) -> tuple[pd.DataFrame, pd.DataFrame]:
    df = df.sort_values("raw_row", kind="stable").copy()
    df["_q"], df["_a"] = df["question"].map(dedupe_key), df["answer"].map(dedupe_key)
    dup = df.duplicated(["_q", "_a"], keep="first")
    # which kept row does each dropped row duplicate?
    first = df[~dup].set_index(["_q", "_a"])
    removed = df[dup].copy()
    removed["kept_raw_row"] = [first.loc[(q, a), "raw_row"] for q, a in zip(removed["_q"], removed["_a"])]
    kept = df[~dup].copy()
    # remember where the dropped copies came from
    sources = removed.groupby("kept_raw_row").apply(lambda g: "; ".join(f"{s} ({u})" for s, u in zip(g["source"], g["url"])), include_groups=False)
    kept["also_found_in"] = kept["raw_row"].map(sources).fillna("")
    report.step("remove exact duplicate question+answer pairs (first kept)", len(df), len(kept), f"{len(removed)} removed; their sources are kept in also_found_in")
    # same question, different answers: keep, flag
    qcount = kept.groupby("_q")["_q"].transform("size")
    kept["duplicate_question_count"] = qcount.astype(int)
    kept["duplicate_question_group"] = kept["_q"].map({q: f"dq-{i:05d}" for i, q in enumerate(sorted(kept.loc[qcount > 1, "_q"].unique()), 1)}).fillna("")
    return kept.drop(columns=["_q", "_a"]), removed.drop(columns=["_q", "_a"])


def standardize(df: pd.DataFrame) -> pd.DataFrame:
    out = pd.DataFrame({
        "id": df["raw_row"].map(lambda i: f"medquad-{i:06d}"),
        "question": df["question"], "answer": df["answer"],
        "source": df["source"], "source_url": df["url"], "category": df["source"].map(CATEGORY_BY_SOURCE).fillna("Unknown"),
        "question_type": df["qtype"].str.strip(), "medical_focus": df["focus"].map(clean_text).replace("", pd.NA),
        "source_institution": df["source"].map(INSTITUTION_BY_SOURCE).fillna("Unknown"),
        # the source text is stored only where cleaning changed it (empty = identical to `answer`); this keeps the files half the size and loses nothing
        "answer_original": df["answer_original"].where(df["answer_original"] != df["answer"], pd.NA), "answer_changed_by_cleaning": df["answer_original"] != df["answer"],
        "original_id": df["qid"], "original_doc_id": df["doc_id"].replace("", pd.NA), "raw_row": df["raw_row"],
        "answer_words": df["answer"].str.split().str.len(), "duplicate_question_group": df["duplicate_question_group"].replace("", pd.NA),
        "duplicate_question_count": df["duplicate_question_count"], "also_found_in": df["also_found_in"].replace("", pd.NA),
        "license": "CC BY 4.0 (MedQuAD); text written by the NIH source named in source_institution",
    })
    return out.reset_index(drop=True)


def main() -> int:
    report = Report("medquad", [INPUT], OUT_DIR)
    raw = load_raw()
    original = len(raw)
    log.info("read %s rows from %s", f"{original:,}", INPUT.name)
    df, unanswered = clean(raw, report)
    preserved = preservation_check(df)
    df, removed = deduplicate(df, report)
    clean_df = standardize(df)

    unanswered_out = pd.DataFrame({"id": unanswered["raw_row"].map(lambda i: f"medquad-{i:06d}"), "question": unanswered["question"], "source": unanswered["source"],
                                   "source_url": unanswered["url"], "category": unanswered["source"].map(CATEGORY_BY_SOURCE).fillna("Unknown"),
                                   "original_id": unanswered["qid"], "reason": "no answer text in the source"})
    removed_out = pd.DataFrame({"id": removed["raw_row"].map(lambda i: f"medquad-{i:06d}"), "kept_id": removed["kept_raw_row"].map(lambda i: f"medquad-{i:06d}"),
                                "question": removed["question"], "source": removed["source"], "source_url": removed["url"], "reason": "exact duplicate question and answer"})

    p1 = write_csv(clean_df, OUT_DIR / "medquad_clean.csv")
    write_jsonl(OUT_DIR / "medquad_clean.jsonl", records_of(clean_df))
    p2 = write_csv(unanswered_out, OUT_DIR / "medquad_unanswered.csv")
    p3 = write_csv(removed_out, OUT_DIR / "medquad_removed_duplicates.csv")
    review = clean_df[clean_df["duplicate_question_group"].notna()][["id", "duplicate_question_group", "duplicate_question_count", "question", "source", "source_url"]].sort_values(["duplicate_question_group", "id"])
    write_csv(review, REPORTS / "manual_review_medquad.csv")
    report.output("clean dataset (csv; jsonl has the same rows)", p1, len(clean_df))
    report.output("manual review: same question with different answers", REPORTS / "manual_review_medquad.csv", len(review))
    report.output("questions without answers", p2, len(unanswered_out))
    report.output("removed exact duplicates", p3, len(removed_out))

    missing = {"missing_medical_focus": int(clean_df["medical_focus"].isna().sum()), "missing_original_doc_id": int(clean_df["original_doc_id"].isna().sum()),
               "missing_question": 0, "missing_answer": 0}
    report.quality(
        original_records=original, records_after_cleaning=len(clean_df), duplicate_records_removed=len(removed), records_set_aside_without_answer=len(unanswered_out),
        records_with_missing_values=int(clean_df[["medical_focus", "original_doc_id"]].isna().any(axis=1).sum()), missing_values=missing,
        invalid_records=0, records_requiring_manual_review=int(clean_df["duplicate_question_group"].notna().sum()),
        manual_review_reason="same question appears with different answers (kept; answers come from different NIH sources)",
        duplicate_question_groups=int(clean_df["duplicate_question_group"].nunique()), preservation_check=preserved,
        category_distribution=clean_df["category"].value_counts().to_dict(), question_type_distribution=clean_df["question_type"].value_counts().to_dict(),
        source_distribution=clean_df["source"].value_counts().to_dict(), answer_words_median=int(clean_df["answer_words"].median()), answer_words_max=int(clean_df["answer_words"].max()),
        columns={c: str(t) for c, t in clean_df.dtypes.items()},
        limitations=["Only about a third of MedQuAD has answer text; the rest (31,034 questions) could not be used and no answer was invented.",
                     "Answers are US NIH consumer pages (US spellings and drug names, emergency number 911): not India-specific, and a snapshot from when MedQuAD was built.",
                     "'category' is the topic area of the NIH body that wrote the page, not a clinical specialty; 'question_type' is MedQuAD's own label.",
                     "The same question can appear with different answers from different NIH sources (flagged in duplicate_question_group); choose among them deliberately in later phases."])
    report.note("raw data/raw/medquad/medquad_raw.csv and the Phase 1 file data/processed/medquad_qa.csv were not modified")
    report.save("preprocessing_medquad")
    log.info("MedQuAD: %s -> %s answered distinct rows (%s unanswered set aside, %s exact duplicates removed)", f"{original:,}", f"{len(clean_df):,}", f"{len(unanswered_out):,}", f"{len(removed_out):,}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
