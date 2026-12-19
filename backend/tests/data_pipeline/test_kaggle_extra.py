"""Tests for the extra Kaggle datasets: every one has provenance and a licence, the inventory measures them instead of trusting their titles, and the datasets
that look big but are not (20 distinct questions, 5 distinct symptom strings, copies of a table we already had) are flagged as such."""
import json
import sys
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[3]
D = ROOT / "data"
sys.path.insert(0, str(ROOT / "scripts" / "data"))
from phase1_common import RAW, located  # noqa: E402
EXTRA_FOLDERS = [
    "raw/symptoms/kaggle_symptom2disease", "raw/symptoms/kaggle_medicalconversations2disease", "raw/symptoms/kaggle_disease_symptoms_and_patient_profile_dataset",
    "raw/symptoms/kaggle_ai_powered_symptom_checker_dataset_2025", "raw/symptoms/kaggle_disease_symptom_prediction_and_treatment_dataset",
    "raw/symptoms/kaggle_disease_and_symptoms_dataset", "raw/symptoms/kaggle_doctor_specialist_recommendation_system", "raw/medical_qa/kaggle_medical_conditions50000",
    "raw/medical_qa/kaggle_skin_disease_medical_text_data_for_fine_tuning", "raw/medical_qa/kaggle_mental_health_faq_for_chatbot",
    "raw/emergency/triage/kaggle_synthetic_healthcare_triage_dataset", "raw/emergency/triage/kaggle_emergency_service_triage_application",
    "raw/emergency/triage/kaggle_emergency_triage_venomous_bites_dataset", "raw/hospitals/kaggle_indian_medical_facility_dataset",
    "raw/hospitals/kaggle_hospitals_and_beds_in_india", "raw/hospitals/kaggle_hospitals_count_in_india_statewise",
]


def inventory() -> dict:
    return {x["key"]: x for x in json.loads((D / "metadata" / "inventory.json").read_text(encoding="utf-8"))["datasets"]}


@pytest.mark.parametrize("folder", EXTRA_FOLDERS)
def test_every_extra_dataset_has_provenance_with_source_licence_and_hashes(folder):
    p = json.loads((RAW / folder.removeprefix("raw/") / "PROVENANCE.json").read_text(encoding="utf-8"))
    assert p["source_url"].startswith("https://www.kaggle.com/datasets/") and p["license"] and p["license"] != "not stated by Kaggle"
    assert p["license_verified_from"].startswith("Kaggle API") and p["collected_at"] and p["why_chosen"]
    assert p["files"] and all(len(f["sha256"]) == 64 for f in p["files"].values())
    on_disk = {x.name for x in (RAW / folder.removeprefix("raw/")).iterdir() if x.is_file()} - {"PROVENANCE.json"}
    assert on_disk == set(p["files"])                                   # nothing was added or removed since the hashes were taken


def test_datasets_whose_licence_is_not_spelled_out_are_marked_all_rights_reserved_in_the_inventory():
    for key in ("disease_and_symptoms", "medical_conditions_50000", "mental_health_faq", "ktas_triage"):
        assert "all rights reserved" in inventory()[key]["license"], key


def test_no_extra_download_is_large_enough_to_strain_the_folder():
    total = sum(p.stat().st_size for f in EXTRA_FOLDERS for p in (RAW / f.removeprefix("raw/")).rglob("*") if p.is_file())
    assert total < 80 * 1024 * 1024


# ------------------------------------------------------------------ what the numbers say about the datasets
def test_the_fifty_thousand_row_set_is_shown_to_hold_twenty_examples():
    inv = inventory()["medical_conditions_50000"]
    assert inv["details"]["records"] == 50_000 and inv["extra"]["notes"]["distinct_questions"] == 20
    assert "DO NOT train" in inv["extra"]["suitability"]
    df = pd.read_csv(RAW / "medical_qa/kaggle_medical_conditions50000/medical_question_answer_dataset_50000.csv")
    assert df["Symptoms/Question"].nunique() == 20


def test_the_ai_symptom_checker_set_is_shown_to_be_five_examples_repeated():
    inv = inventory()["ai_symptom_checker_2025"]
    assert inv["extra"]["notes"]["distinct_symptom_strings"] == 5 and "DO NOT train" in inv["extra"]["suitability"]


def test_the_copies_of_the_41_disease_table_are_proven_identical_by_comparing_rows_not_by_assuming():
    inv = inventory()
    assert inv["kaggle_symptom_treatment"]["extra"]["notes"]["identical_distinct_rows_to_kaggle_disease_prediction_Training_csv"] is True
    assert inv["disease_and_symptoms"]["extra"]["notes"]["identical_distinct_rows_to_itachi9604_dataset_csv"] is True
    assert "No new training rows" in inv["kaggle_symptom_treatment"]["extra"]["suitability"]


def test_the_triage_sets_say_which_are_synthetic():
    inv = inventory()
    assert "SYNTHETIC" in " ".join(inv["synthetic_triage"]["limitations"]) and "SYNTHETIC" in " ".join(inv["venomous_bites"]["limitations"])
    ktas = pd.read_csv(RAW / "emergency/triage/kaggle_emergency_service_triage_application/data.csv", sep=";", encoding_errors="replace")
    assert len(ktas) == inv["ktas_triage"]["details"]["records"] > 1000 and ktas["KTAS_expert"].between(1, 5).all()


def test_the_symptom_text_sets_have_the_class_counts_the_inventory_reports():
    inv = inventory()
    assert inv["symptom2disease"]["details"]["classes"]["n_classes"] == 24 and inv["symptom2disease"]["details"]["duplicate_text_rows"] > 0
    assert inv["medical_conversations"]["details"]["classes"]["n_classes"] == 24


def test_the_geocoded_facility_list_is_kept_with_its_limits_stated():
    inv = inventory()["indian_facilities_geocoded"]
    notes = inv["extra"]["notes"]
    assert inv["details"]["records"] > 190_000 and notes["coordinates_inside_india_share"] > 0.99
    assert notes["facility_types"]["sub_cen"] > notes["facility_types"]["dis_h"] * 100            # mostly sub-centres: hospitals are a small part
    assert any("private hospitals are absent" in x for x in inv["limitations"])
    nin = inventory()["indian_facilities_nin"]
    assert nin["extra"]["notes"]["inside_india_share"] < 0.9                                        # honestly reported as dirty


def test_the_inventory_covers_all_sixteen_extra_datasets():
    keys = set(inventory())
    assert {"symptom2disease", "medical_conversations", "patient_profile", "ai_symptom_checker_2025", "kaggle_symptom_treatment", "disease_and_symptoms", "doctor_specialist",
            "medical_conditions_50000", "skin_disease_qa", "mental_health_faq", "synthetic_triage", "ktas_triage", "venomous_bites", "indian_facilities_geocoded",
            "hospitals_beds_statewise", "hospitals_beds_tables"} <= keys
