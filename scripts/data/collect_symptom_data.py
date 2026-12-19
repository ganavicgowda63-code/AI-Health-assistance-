"""Phase 1 (3/6): symptom classification datasets (for the experimental text classifier in a later phase). Nothing is trained here.

    python scripts/data/collect_symptom_data.py

Three public datasets are placed in data/raw/symptoms/ with a provenance file each (source URL, licence, file hashes, date):

  symptom_to_diagnosis   Hugging Face gretelai/symptom_to_diagnosis: free-text symptom descriptions with one of 22 diagnosis labels.
                         Licence Apache-2.0 (read from the Hugging Face API at collection time). Downloaded directly, no account needed.
  kaggle_disease_prediction  Kaggle kaushil268/disease-prediction-using-machine-learning: 132 yes/no symptom columns -> 41 diseases.
  kaggle_disease_description Kaggle itachi9604/disease-symptom-description-dataset: disease-symptom lists, symptom severity weights, descriptions, precautions.
                         The two Kaggle sets need a free Kaggle account. If they are not on disk the script downloads them with your KAGGLE_USERNAME / KAGGLE_KEY (environment variables) or ~/.kaggle/kaggle.json,
                         otherwise it says exactly what to download by hand. Their licences are NOT stated in the files and could not be verified
                         without a Kaggle login: they are recorded as "not verified" rather than guessed. (With a token the licence is read from the Kaggle API:
                         scripts/data/collect_kaggle_extra.py does that and refreshes these two records.)

IMPORTANT about the labels: they are the disease names the dataset authors attached to the symptom lists. They are NOT confirmed medical diagnoses, and the
Kaggle tables look synthetic (see docs/data/dataset_inventory.md). Use them to experiment with a classifier, never as clinical truth.
"""
import os
import sys
from pathlib import Path

from phase1_common import RAW, ROOT, session, sha256_file, today, write_json, write_status

SYMPTOMS = RAW / "symptoms"
HF_BASE = "https://huggingface.co/datasets/gretelai/symptom_to_diagnosis/resolve/main"
HF_FILES = ["README.md", "train.jsonl", "test.jsonl"]
KAGGLE = {
    "kaggle_disease_prediction": ("kaushil268/disease-prediction-using-machine-learning", "https://www.kaggle.com/datasets/kaushil268/disease-prediction-using-machine-learning"),
    "kaggle_disease_description": ("itachi9604/disease-symptom-description-dataset", "https://www.kaggle.com/datasets/itachi9604/disease-symptom-description-dataset"),
}


def describe(folder: Path, **info) -> dict:
    files = {p.name: {"bytes": p.stat().st_size, "sha256": sha256_file(p)} for p in sorted(folder.iterdir()) if p.is_file() and p.name != "PROVENANCE.json"}
    record = {**info, "collected_at": today(), "files": files}
    write_json(folder / "PROVENANCE.json", record)
    return record


def hugging_face(s) -> dict:
    dest = SYMPTOMS / "symptom_to_diagnosis"
    dest.mkdir(parents=True, exist_ok=True)
    meta = s.get("https://huggingface.co/api/datasets/gretelai/symptom_to_diagnosis", timeout=30).json()
    for name in HF_FILES:
        r = s.get(f"{HF_BASE}/{name}", timeout=60)
        r.raise_for_status()
        (dest / name).write_bytes(r.content)
    return describe(dest, dataset="gretelai/symptom_to_diagnosis", source_url="https://huggingface.co/datasets/gretelai/symptom_to_diagnosis",
                    license=meta.get("cardData", {}).get("license", "unknown"), license_verified_from="Hugging Face API cardData.license",
                    upstream_revision=meta.get("sha"), status="downloaded")


def kaggle(folder: str, slug: str, url: str) -> dict:
    dest = SYMPTOMS / folder
    base = dict(dataset=slug, source_url=url, license="not verified (shown on the Kaggle page; needs a Kaggle login to read through the API)")
    prior = dest / "PROVENANCE.json"
    if prior.exists():                                                         # keep a licence that collect_kaggle_extra.py already verified
        import json
        known = json.loads(prior.read_text(encoding="utf-8")).get("license", "")
        if known and not known.startswith("not verified"):
            base["license"], base["license_verified_from"] = known, "Kaggle API listing (license_name)"
    if not (dest.exists() and any(dest.glob("*.csv"))):
        if (os.getenv("KAGGLE_USERNAME") and os.getenv("KAGGLE_KEY")) or (Path.home() / ".kaggle" / "kaggle.json").exists():
            from kaggle.api.kaggle_api_extended import KaggleApi
            api = KaggleApi()
            api.authenticate()
            dest.mkdir(parents=True, exist_ok=True)
            api.dataset_download_files(slug, path=str(dest), unzip=True)
            how = "downloaded with the Kaggle API"
        else:
            return {**base, "status": "NOT COLLECTED", "manual_instructions": f"Open {url} , click Download, unzip the CSV files into data/raw/symptoms/{folder}/ , "
                    "then run this script again (or set KAGGLE_USERNAME and KAGGLE_KEY and run it again)."}
    else:
        how = "already present"
    return describe(dest, **base, status="collected", how=how)


def main() -> int:
    SYMPTOMS.mkdir(parents=True, exist_ok=True)
    s = session()
    status = {}
    try:
        status["symptom_to_diagnosis"] = hugging_face(s)
    except Exception as e:  # noqa: BLE001
        status["symptom_to_diagnosis"] = {"status": "NOT COLLECTED", "reason": f"{type(e).__name__}: {e}",
                                          "manual_instructions": "Download train.jsonl and test.jsonl from https://huggingface.co/datasets/gretelai/symptom_to_diagnosis/tree/main "
                                                                 "into data/raw/symptoms/symptom_to_diagnosis/"}
    for folder, (slug, url) in KAGGLE.items():
        status[folder] = kaggle(folder, slug, url)
    for name, st in status.items():
        print(f"{name:<28} {st['status']}  {st.get('license', '')[:60]}")
    write_status("symptom_data", datasets={k: {x: y for x, y in v.items() if x != "files"} for k, v in status.items()})
    return 0 if all(v["status"] in ("downloaded", "collected") for v in status.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
