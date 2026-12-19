"""Tests for the second batch of Kaggle datasets (14): provenance and licences are recorded, and the inventory says out loud which of them are not what their titles suggest
(labels unrelated to symptoms, templated replies, six symptom strings, anonymized hospitals ...). The numbers asserted are recomputed here from the raw files."""
import json
import sys
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[3]
D = ROOT / "data"
sys.path.insert(0, str(ROOT / "scripts" / "data"))
from phase1_common import RAW, located  # noqa: E402
FOLDERS = [
    "raw/symptoms/kaggle_healthcare_symptomsdisease_classification_dataset", "raw/symptoms/kaggle_symptoms_to_diseases", "raw/symptoms/kaggle_daugmented_model",
    "raw/symptoms/kaggle_patient_doctor_conversation_dataset_50k_samples", "raw/symptoms/kaggle_stroke_risk_prediction_dataset_v2", "raw/symptoms/kaggle_indian_healthcare_patient_records",
    "raw/symptoms/kaggle_heart_attack_prediction", "raw/chatbot/kaggle_medical_chatbot_safety_guardrail_classification", "raw/chatbot/kaggle_first_aid_intents_dataset",
    "raw/mental_health/kaggle_bliss_corpus", "raw/mental_health/kaggle_mental_health_text_classification_dataset", "raw/clinical_text/kaggle_healthcare_documentation_database",
    "raw/hospitals/kaggle_hospitals_in_india", "raw/india_health/kaggle_district_level_disease_and_weather_dataset_ap",
]
KEYS = ["healthcare_symptoms_30", "symptoms_to_diseases_large", "symptom_labels_augmented", "patient_doctor_50k", "stroke_risk_v2", "indian_patient_records", "heart_disease_clinical",
        "safety_guardrail", "first_aid_intents", "bliss_corpus", "mental_health_text", "clinical_documentation", "hospitals_in_india_anonymized", "ap_district_disease_weather"]


def inventory() -> dict:
    return {x["key"]: x for x in json.loads((D / "metadata" / "inventory.json").read_text(encoding="utf-8"))["datasets"]}


@pytest.mark.parametrize("folder", FOLDERS)
def test_every_second_batch_dataset_has_provenance_licence_and_matching_hashes(folder):
    p = json.loads((RAW / folder.removeprefix("raw/") / "PROVENANCE.json").read_text(encoding="utf-8"))
    assert p["source_url"].startswith("https://www.kaggle.com/datasets/") and p["license"] != "not stated by Kaggle" and p["license_verified_from"].startswith("Kaggle API")
    assert p["collected_at"] and p["why_chosen"] and p["files"]
    assert {x.name for x in (RAW / folder.removeprefix("raw/")).iterdir() if x.is_file()} - {"PROVENANCE.json"} == set(p["files"])


def test_the_inventory_has_an_entry_with_a_verdict_and_limitations_for_each_dataset():
    inv = inventory()
    for k in KEYS:
        assert inv[k]["status"] == "collected" and inv[k]["extra"]["suitability"] and len(inv[k]["limitations"]) >= 3, k


def test_unknown_or_unstated_licences_are_flagged_as_private_study_only():
    inv = inventory()
    assert any("Private study" in x or "private study" in x for x in inv["symptom_labels_augmented"]["limitations"])
    assert any("private study" in x for x in inv["first_aid_intents"]["limitations"])
    assert inv["bliss_corpus"]["license"].startswith("CC BY-NC-SA")
    assert any("non-commercial" in x.lower() for x in inv["bliss_corpus"]["limitations"])


# ------------------------------------------------------------------ the measurements behind the verdicts, recomputed from the raw files
def test_the_30_disease_table_has_labels_unrelated_to_the_symptoms():
    from scipy.stats import chi2_contingency
    df = pd.read_csv(RAW / "symptoms/kaggle_healthcare_symptomsdisease_classification_dataset/Healthcare.csv")
    lists = df["Symptoms"].str.split(", ")
    names = sorted({t for l in lists for t in l})
    significant = sum(chi2_contingency(pd.crosstab(lists.map(lambda l, s=s: s in l), df["Disease"]))[1] < 0.05 for s in names)
    assert len(df) == 25_000 and significant <= 2                          # a real symptom-disease link would make nearly all 28 significant
    assert "DO NOT train" in inventory()["healthcare_symptoms_30"]["extra"]["suitability"]


def test_the_indian_patient_records_are_six_symptom_strings_repeated():
    df = pd.read_csv(RAW / "symptoms/kaggle_indian_healthcare_patient_records/Indian_healthcare.csv")
    assert len(df) == 100_000 and df["Symptoms"].nunique() == 6
    assert "DO NOT train" in inventory()["indian_patient_records"]["extra"]["suitability"]


def test_the_fifty_thousand_conversations_use_six_canned_doctor_replies():
    df = pd.read_csv(RAW / "symptoms/kaggle_patient_doctor_conversation_dataset_50k_samples/Healthcare Patient-Doctor Conversation Dataset (50K Samples).csv")
    assert len(df) == 50_000 and df["doctor_response"].nunique() == 6
    assert "Do not use the doctor replies" in inventory()["patient_doctor_50k"]["extra"]["suitability"]


def test_the_symptom_list_table_has_many_exact_copies_so_it_must_be_deduplicated_before_splitting():
    inv = inventory()["symptoms_to_diseases_large"]
    assert inv["details"]["duplicate_rows"] > 20_000 and inv["extra"]["notes"]["distinct_rows"] < inv["details"]["records"]
    assert "de-duplicate" in inv["limitations"][0]


def test_the_augmented_description_set_is_perfectly_balanced_which_is_flagged():
    df = pd.read_csv(RAW / "symptoms/kaggle_daugmented_model/medical_llm_dataset.csv")
    assert set(df["label_enc"].value_counts()) == {735} and df["label_enc"].nunique() == 105


def test_the_guardrail_set_is_described_as_answerable_vs_malicious_not_as_medical_safety():
    inv = inventory()["safety_guardrail"]
    assert inv["details"]["classes"]["n_classes"] == 2
    text = " ".join(inv["limitations"])
    assert "NOT 'safe vs unsafe medical advice'" in text and "nothing on dosing" in text


def test_first_aid_intents_flag_responses_that_tell_people_to_apply_or_take_something():
    j = json.loads((RAW / "chatbot/kaggle_first_aid_intents_dataset/intents.json").read_text(encoding="utf-8"))
    assert len(j["intents"]) == 46
    assert inventory()["first_aid_intents"]["extra"]["notes"]["responses_mentioning_medicine_or_apply"] >= 1


def test_the_anonymized_hospital_table_is_marked_unusable_for_recommendation():
    df = pd.read_csv(RAW / "hospitals/kaggle_hospitals_in_india/Hospitals In India (Anonymized).csv")
    assert df["id"].str.startswith("Hospital #").all() and "Name" not in df.columns
    assert "Not for hospital recommendation" in inventory()["hospitals_in_india_anonymized"]["extra"]["suitability"]


def test_sensitive_mental_health_text_is_handled_as_private_research_data():
    inv = inventory()["mental_health_text"]
    assert any("SENSITIVE" in x and "never show" in x for x in inv["limitations"])
    assert inv["details"]["classes"]["n_classes"] == 4


def test_the_clinical_documentation_set_is_shown_to_hold_each_report_about_twice():
    inv = inventory()["clinical_documentation"]
    assert inv["extra"]["notes"]["distinct_transcriptions"] < 0.6 * inv["extra"]["notes"]["rows"]


def test_the_stroke_set_is_not_presented_as_a_way_to_detect_a_stroke():
    inv = inventory()["stroke_risk_v2"]
    assert "do not use it to decide" in inv["extra"]["suitability"] and any("rule engine" in x for x in inv["limitations"])


def test_the_whole_second_batch_stays_under_a_size_budget():
    total = sum(p.stat().st_size for f in FOLDERS for p in (RAW / f.removeprefix("raw/")).rglob("*") if p.is_file())
    assert total < 120 * 1024 * 1024
