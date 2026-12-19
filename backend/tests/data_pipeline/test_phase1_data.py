"""Phase 1 tests: the collected data and the honesty of the records. They read the files in data/ and the raw downloads (nothing is downloaded) and fail if a dataset is
missing a source, a licence or a date, if an emergency excerpt is not word for word in its saved page, or if anything looks invented."""
import csv
import json
import re
import sys
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[3]
D = ROOT / "data"
sys.path.insert(0, str(ROOT / "scripts" / "data"))
from phase1_common import RAW, located  # noqa: E402
SCRIPTS = ["download_medquad", "collect_medical_data", "collect_symptom_data", "collect_emergency_data", "collect_hospital_data", "inspect_datasets"]


def jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


# ------------------------------------------------------------------ structure
def test_the_requested_folders_scripts_and_documents_exist():
    for folder in ("medquad", "symptoms", "emergency", "hospitals"):
        assert (RAW / folder).is_dir(), folder
    for folder in ("processed", "medical_documents", "metadata"):
        assert (D / folder).is_dir(), folder
    for name in SCRIPTS:
        assert (ROOT / "scripts" / "data" / f"{name}.py").is_file(), name
    for doc in ("dataset_sources.md", "dataset_inventory.md", "doctor_availability.md", "phase1_testing_report.md"):
        assert (ROOT / "docs" / "data" / doc).is_file(), doc


def test_every_script_compiles_and_has_a_docstring_saying_what_it_does():
    import ast
    for name in SCRIPTS:
        tree = ast.parse((ROOT / "scripts" / "data" / f"{name}.py").read_text(encoding="utf-8"))
        assert ast.get_docstring(tree) and len(ast.get_docstring(tree)) > 100, name


def test_no_secret_is_stored_in_the_phase_1_files():
    key_like = re.compile(r"(?i)(api[_-]?key|token|secret|password)\s*[=:]\s*['\"][A-Za-z0-9_\-]{16,}['\"]")
    for path in list((ROOT / "scripts").rglob("*.py")) + list(D.rglob("*.json")) + list(RAW.rglob("*.json")) + list((ROOT / "docs" / "data").glob("dataset*.md")):
        assert not key_like.search(path.read_text(encoding="utf-8", errors="ignore")), path


# ------------------------------------------------------------------ 1. MedQuAD
def test_medquad_rows_all_have_a_question_an_answer_a_category_a_source_url_and_a_license():
    df = pd.read_csv(D / "processed" / "medquad_qa.csv", dtype=str, keep_default_na=False)
    assert len(df) > 10_000
    for col in ("question", "answer", "question_category", "source_collection", "source_url", "license"):
        assert df[col].str.strip().ne("").all(), col
    assert df["source_url"].str.startswith("http").all()
    assert df["qa_uid"].is_unique and df["qa_uid"].str.startswith("medquad-").all()
    assert df["original_qa_id"].duplicated().any()                      # the repository's own ids repeat across collections: that is why qa_uid exists
    manifest = json.loads((D / "metadata" / "medquad.json").read_text(encoding="utf-8"))
    assert manifest["license"] == "CC BY 4.0" and manifest["pairs_with_answers"] == len(df)
    assert manifest["pairs_in_repository"] == len(df) + manifest["pairs_without_answers"]


# ------------------------------------------------------------------ 2. trusted documents
@pytest.mark.parametrize("file", ["medlineplus_topics.jsonl", "who_nhs_pages.jsonl"])
def test_every_trusted_document_keeps_its_url_title_licence_and_retrieval_date(file):
    docs = jsonl(D / "medical_documents" / file)
    assert len(docs) >= 60
    for d in docs:
        assert d["url"].startswith("https://") and d["title"] and d["text"].strip() and d["license"] and re.fullmatch(r"\d{4}-\d{2}-\d{2}", d["retrieved_date"]), d.get("url")
    assert len({d["url"] for d in docs}) == len(docs)


def test_publication_dates_are_copied_from_the_pages_or_left_empty_never_made_up():
    for d in jsonl(D / "medical_documents" / "who_nhs_pages.jsonl"):
        stated = [d.get(k) for k in ("date_published", "date_updated", "date_reviewed")]
        assert any(stated), d["url"]
        for value in filter(None, stated + [d.get("next_review_due")]):
            assert re.match(r"\d{4}-\d{2}-\d{2}", value), (d["url"], value)
    for d in jsonl(D / "medical_documents" / "medlineplus_topics.jsonl"):
        assert d["date_updated"] is None                       # MedlinePlus states no update date
        assert re.fullmatch(r"\d{2}/\d{2}/\d{4}", d["date_created"]), d["url"]


def test_licences_match_what_each_source_says():
    lic = {d["source"]: d["license"] for d in jsonl(D / "medical_documents" / "who_nhs_pages.jsonl")}
    assert "CC BY-NC-SA 3.0 IGO" in lic["WHO"] and "Open Government Licence v3.0" in lic["NHS"]
    assert "Public domain" in jsonl(D / "medical_documents" / "medlineplus_topics.jsonl")[0]["license"]


# ------------------------------------------------------------------ 3. symptoms
def test_symptom_datasets_are_present_with_provenance_and_labels_that_are_not_features():
    s = RAW / "symptoms"
    prov = json.loads((s / "symptom_to_diagnosis" / "PROVENANCE.json").read_text(encoding="utf-8"))
    assert prov["license"] == "apache-2.0" and "huggingface.co" in prov["source_url"]
    train = pd.read_json(s / "symptom_to_diagnosis" / "train.jsonl", lines=True)
    assert {"input_text", "output_text"} <= set(train.columns) and train["output_text"].nunique() == 22
    kag = pd.read_csv(s / "kaggle_disease_prediction" / "Training.csv", dtype=str, keep_default_na=False)
    assert "prognosis" in kag.columns and kag["prognosis"].nunique() == 41
    for folder in ("kaggle_disease_prediction", "kaggle_disease_description"):
        p = json.loads((s / folder / "PROVENANCE.json").read_text(encoding="utf-8"))
        assert p["source_url"].startswith("https://www.kaggle.com/") and p["license"]          # a licence is recorded; "not verified" is allowed but must say so
        assert p["license"].startswith("not verified") or p["license_verified_from"].startswith("Kaggle API")


def test_the_inventory_says_the_kaggle_table_is_mostly_copies_and_labels_are_not_diagnoses():
    text = (ROOT / "docs" / "data" / "dataset_inventory.md").read_text(encoding="utf-8")
    assert "not confirmed diagnoses" in text.lower() and "unique rows" in text.lower()
    inv = {x["key"]: x for x in json.loads((D / "metadata" / "inventory.json").read_text(encoding="utf-8"))["datasets"]}
    assert inv["kaggle_disease_prediction"]["extra"]["unique_rows"] < 400


# ------------------------------------------------------------------ 4. emergency warning signs
def test_emergency_records_have_source_sign_guidance_date_and_every_excerpt_is_word_for_word_in_the_saved_page():
    doc = json.loads((D / "processed" / "emergency_warning_signs.json").read_text(encoding="utf-8"))
    assert "NOT clinically validated" in doc["disclaimer"] and doc["record_count"] == len(doc["records"]) >= 30
    norm = lambda t: re.sub(r"\s+", " ", t).strip()
    for r in doc["records"]:
        assert r["source"] in ("NHS", "MedlinePlus", "CDC") and r["source_url"].startswith("https://") and r["license"]
        assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", r["date_accessed"])
        assert r["warning_signs"] or r["emergency_statements"], r["id"]
        assert r["safety_guidance"] or r["emergency_statements"] or r["action_heading"], r["id"]
        raw = norm(located(r["raw_text_file"]).read_text(encoding="utf-8"))
        for x in r["warning_signs"] + r["safety_guidance"] + r["emergency_statements"]:
            assert norm(x) in raw, (r["id"], x[:60])
        assert r["verbatim_verified"] is True


def test_the_required_warning_sign_topics_are_covered_and_the_gaps_are_declared():
    doc = json.loads((D / "processed" / "emergency_warning_signs.json").read_text(encoding="utf-8"))
    cov = doc["coverage_by_topic"]
    for topic in ("cardiac", "breathing", "stroke", "unconsciousness", "severe_bleeding"):
        assert cov[topic]["records"] >= 1, topic
    status = json.loads((D / "metadata" / "emergency_data.json").read_text(encoding="utf-8"))
    assert "gaps" in status and status["failed_verbatim_check"] == []


def test_heart_attack_record_matches_the_nhs_page_as_seen_when_it_was_collected():
    doc = json.loads((D / "processed" / "emergency_warning_signs.json").read_text(encoding="utf-8"))
    r = next(x for x in doc["records"] if x["id"] == "nhs-conditions-heart-attack-1")
    assert "you have chest pain that feels tight or like squeezing on your chest" in r["warning_signs"]
    assert any("Do not drive yourself" in g for g in r["safety_guidance"])


# ------------------------------------------------------------------ 5. hospitals
def hospitals() -> pd.DataFrame:
    path = D / "processed" / "hospitals_osm_india.csv"
    if not path.exists():
        pytest.skip("hospital collection not finished: python scripts/data/collect_hospital_data.py")
    return pd.read_csv(path, dtype=str, keep_default_na=False)


def test_hospital_records_have_ids_coordinates_in_india_and_a_source_and_licence():
    df = hospitals()
    assert len(df) > 1000 and df["hospital_id"].is_unique
    lat, lon = pd.to_numeric(df["latitude"], errors="coerce"), pd.to_numeric(df["longitude"], errors="coerce")
    inside = lat.between(6, 38) & lon.between(68, 98)
    assert inside.mean() > 0.99                                        # OSM has a few mistakes: report them, do not hide them
    assert df["source"].str.contains("OpenStreetMap").all() and df["source_license"].str.contains("ODbL").all()


def test_missing_hospital_facts_are_left_empty_not_filled_in():
    df = hospitals()
    verified = df["last_verified_date"].str.strip()
    assert verified[verified.ne("")].str.match(r"^\d{4}(-\d{2}(-\d{2})?)?$").all()          # only a mapper's own check_date, never a date made up here
    assert (df["phone"].str.strip() == "").mean() > 0.3                  # most OSM hospitals have no phone: if every row had one, something was invented
    assert set(df["emergency_department"].str.strip()) <= {"", "yes", "no"}
    assert (df["osm_last_edit"].str.strip() != "").mean() > 0.9


# ------------------------------------------------------------------ 6. doctors
def test_no_doctor_or_availability_records_exist_and_the_limitation_is_documented():
    # Files that WOULD hold named doctors or their availability. (The specialist lookup table and the patient-doctor CONVERSATION sets are chat text and lookups, not doctor records.)
    pattern = re.compile(r"doctors?[ _-]?(list|profiles?|directory|availability|slots|fees?|schedule)|practo|appointment|healthcare[ _-]professionals|availability")
    names = [p.name.lower() for folder in (D, RAW) for p in folder.rglob("*") if p.is_file() and D / "metadata" not in p.parents and not {D / "knowledge_base", D / "db", RAW / "medquad"} & set(p.parents)]
    assert not [n for n in names if pattern.search(n)]
    status = json.loads((D / "metadata" / "doctor_availability.json").read_text(encoding="utf-8"))
    assert status["records_created"] == 0 and status["status"].startswith("NOT COLLECTED")
    text = (ROOT / "docs" / "data" / "doctor_availability.md").read_text(encoding="utf-8")
    assert "none was invented" in text and "Integration routes" in text


# ------------------------------------------------------------------ inventory agrees with the files
def test_the_inventory_record_counts_equal_the_real_counts():
    inv = {x["key"]: x for x in json.loads((D / "metadata" / "inventory.json").read_text(encoding="utf-8"))["datasets"]}
    assert inv["medquad_qa"]["details"]["records"] == len(pd.read_csv(D / "processed" / "medquad_qa.csv", dtype=str, keep_default_na=False))
    assert inv["medlineplus"]["details"]["records"] == len(jsonl(D / "medical_documents" / "medlineplus_topics.jsonl"))
    assert inv["who_nhs"]["details"]["records"] == len(jsonl(D / "medical_documents" / "who_nhs_pages.jsonl"))
    assert inv["emergency_warning_signs"]["details"]["records"] == json.loads((D / "processed" / "emergency_warning_signs.json").read_text(encoding="utf-8"))["record_count"]
    hp = D / "processed" / "hospitals_osm_india.csv"
    if hp.exists() and inv["hospitals_osm_india"]["details"]:
        with hp.open(encoding="utf-8", newline="") as f:
            assert inv["hospitals_osm_india"]["details"]["records"] == sum(1 for _ in csv.DictReader(f))
    for key in ("datagov_hospital_directory", "abdm_hfr", "doctor_availability"):
        assert inv[key]["status"] == "NOT COLLECTED" and inv[key]["details"] is None
