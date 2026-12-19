"""Phase 1 (1/6): the MedQuAD medical question-answer dataset.

    python scripts/data/download_medquad.py

MedQuAD (https://github.com/abachaa/MedQuAD, CC BY 4.0) holds 47,441 question-answer pairs written by NIH websites. What this script does:
  1. makes sure the repository is on disk (data/raw/medquad/MedQuAD_repo; cloned with git if missing: 72 MB, so it is kept once),
  2. makes sure it has been flattened to one table (data/raw/medquad_raw.csv, by scripts/data/parse_medquad.py),
  3. writes data/processed/medquad_qa.csv with only the pairs that HAVE an answer (about 30,000 pairs have none: the authors removed the answer text of
     three collections, ADAM, MPlusDrugs and MPlusHerbsSupplements, to respect MedlinePlus copyright), with the question category, the condition,
     the source collection, the source URL and the licence on every row,
  4. records provenance (repository commit, file hashes, counts) in data/metadata/medquad.json.
Nothing is invented: every row comes from the repository's XML files.
"""
import subprocess
import sys
from pathlib import Path

import pandas as pd

from phase1_common import META, PROCESSED, RAW, sha256_file, shown, today, write_json

REPO = RAW / "medquad" / "MedQuAD_repo"
FLAT = RAW / "medquad" / "medquad_raw.csv"
OUT = PROCESSED / "medquad_qa.csv"
# folder name in the repository -> the NIH body that wrote it (taken from the repository's readme)
COLLECTIONS = {
    "CancerGov": "National Cancer Institute (cancer.gov)", "GARD": "Genetic and Rare Diseases Information Center", "GHR": "Genetics Home Reference",
    "MPlus Health Topics": "MedlinePlus Health Topics", "NIDDK": "National Institute of Diabetes and Digestive and Kidney Diseases",
    "NINDS": "National Institute of Neurological Disorders and Stroke", "SeniorHealth": "NIH SeniorHealth", "NHLBI": "National Heart, Lung, and Blood Institute",
    "CDC": "Centers for Disease Control and Prevention", "ADAM": "MedlinePlus A.D.A.M. Medical Encyclopedia", "MPlusDrugs": "MedlinePlus Drugs",
    "MPlusHerbsSupplements": "MedlinePlus Herbs and Supplements",
}


def ensure_repo() -> None:
    if REPO.exists() and any(REPO.iterdir()):
        return
    REPO.parent.mkdir(parents=True, exist_ok=True)
    print("cloning MedQuAD (about 72 MB) ...")
    subprocess.run(["git", "clone", "--depth", "1", "https://github.com/abachaa/MedQuAD", str(REPO)], check=True)


def ensure_flat_table() -> None:
    if FLAT.exists():
        return
    subprocess.run([sys.executable, str(Path(__file__).with_name("parse_medquad.py"))], check=True)


def main() -> int:
    ensure_repo()
    ensure_flat_table()
    raw = pd.read_csv(FLAT, dtype=str, keep_default_na=False)
    has_answer = raw["answer"].str.strip().ne("")
    qa = raw[has_answer].copy()
    for col in ("question", "answer"):                        # the XML keeps its indentation and line breaks; collapse them, change nothing else
        qa[col] = qa[col].str.replace(r"\s+", " ", regex=True).str.strip()
    qa["source_institution"] = qa["source"].map(COLLECTIONS).fillna("unknown")
    qa = qa.rename(columns={"qid": "original_qa_id", "qtype": "question_category", "focus": "medical_focus", "source": "source_collection", "url": "source_url"})
    # MedQuAD numbers its questions separately inside each of the 12 collections (every collection has a 0000001-1), so the original id is NOT unique across the
    # file (6,765 rows share 2,491 ids). qa_uid is a unique id made here, in file order; keep original_qa_id for tracing a row back to the repository.
    qa.insert(0, "qa_uid", [f"medquad-{i:06d}" for i in range(1, len(qa) + 1)])
    qa["license"] = "CC BY 4.0 (MedQuAD); original text by the NIH source named in source_institution"
    qa["dataset"] = "MedQuAD"
    cols = ["qa_uid", "original_qa_id", "doc_id", "question", "answer", "question_category", "medical_focus", "source_collection", "source_institution", "source_url", "license", "dataset"]
    PROCESSED.mkdir(parents=True, exist_ok=True)
    qa[cols].to_csv(OUT, index=False, encoding="utf-8")

    commit = subprocess.run(["git", "-C", str(REPO), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip() or "unknown"
    manifest = {
        "dataset": "MedQuAD", "source_url": "https://github.com/abachaa/MedQuAD", "repository_commit": commit, "license": "CC BY 4.0",
        "retrieved_or_verified": today(), "pairs_in_repository": int(len(raw)), "pairs_with_answers": int(len(qa)), "pairs_without_answers": int((~has_answer).sum()),
        "why_answers_are_missing": "the authors removed the answers of the ADAM, MPlusDrugs and MPlusHerbsSupplements collections to respect MedlinePlus copyright",
        "answered_by_collection": qa["source_collection"].value_counts().to_dict(), "question_categories": qa["question_category"].value_counts().to_dict(),
        "original_qa_ids_repeat_across_collections": int(qa["original_qa_id"].duplicated(keep=False).sum()), "output": shown(OUT), "output_sha256": sha256_file(OUT), "raw_repository_location": shown(REPO),
        "note": "the raw repository lives under the raw downloads folder (data/raw/medquad/MedQuAD_repo); it is referenced, not copied",
    }
    write_json(META / "medquad.json", manifest)
    (RAW / "medquad" / "README.md").write_text(
        "# Raw MedQuAD\n\nThe untouched repository (XML per collection, CC BY 4.0) is in `data/raw/medquad/MedQuAD_repo/` and the one-table flattening of it in "
        "`data/raw/medquad_raw.csv`. They were collected before this folder structure existed and are not duplicated here (72 MB). "
        "Provenance: `data/metadata/medquad.json`. Re-create with `python scripts/data/download_medquad.py`.\n", encoding="utf-8")
    print(f"{len(raw):,} pairs in the repository, {len(qa):,} with answers -> {shown(OUT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
