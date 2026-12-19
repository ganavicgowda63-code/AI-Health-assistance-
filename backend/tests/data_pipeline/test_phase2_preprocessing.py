"""Phase 2 tests: the cleaning functions (unit tests on small inputs) and the cleaned files (loaded from data/processed/).

They check what the task asked to be verified: output files exist and load, duplicates are really gone, missing values are handled (null, not invented), latitude/longitude are valid,
source information is kept, and the raw datasets are unchanged. They never download or change anything.
"""
import json
import re
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "scripts" / "data"))
from phase1_common import RAW, located  # noqa: E402
from preprocessing import cleaners, geo  # noqa: E402
from preprocessing.common import sha256_file  # noqa: E402

PROC = ROOT / "data" / "processed"
REP = ROOT / "data" / "reports"


def report(name: str) -> dict:
    return json.loads((REP / f"preprocessing_{name}.json").read_text(encoding="utf-8"))


# =============================================================================== unit tests: text cleaning
def test_html_tags_and_entities_are_removed_but_medical_comparison_signs_survive():
    assert cleaners.clean_text("Lead <b>level</b> is <i>high</i>") == "Lead level is high"
    assert cleaners.clean_text("Fasting glucose &gt; 126 mg/dL &amp; HbA1c") == "Fasting glucose > 126 mg/dL & HbA1c"
    assert cleaners.clean_text("serum iron (< 45 ug/dL) and ferritin (>850 ng/mL)") == "serum iron (< 45 ug/dL) and ferritin (>850 ng/mL)"
    assert cleaners.clean_text("a <10 ug/dL value") == "a <10 ug/dL value"
    assert cleaners.clean_text("line one<br/>line two") == "line one line two"


def test_whitespace_line_breaks_odd_spaces_and_curly_quotes_are_normalised():
    assert cleaners.clean_text("  too   many\n\n spaces\t here  ") == "too many spaces here"
    assert cleaners.clean_text("it’s a test “quoted”") == "it's a test \"quoted\""
    assert cleaners.clean_text(None) == ""
    assert cleaners.clean_text("25–60 years, 5 µg") == "25–60 years, 5 µg"          # dashes and micro signs are kept


def test_medquad_question_spacing_quirk_is_fixed_and_nothing_else():
    assert cleaners.clean_question("What is (are) Asthma ?") == "What is (are) Asthma?"
    assert cleaners.clean_question("Do you have information about A1C") == "Do you have information about A1C"


def test_cleaning_never_lowercases_or_strips_medical_terms():
    text = "Type 2 diabetes: HbA1c >= 6.5%; BRCA1 and TNF-alpha; 10 mg/kg"
    assert cleaners.clean_text(text) == text


# =============================================================================== unit tests: symptom names and labels
def test_spelling_and_format_variants_of_one_symptom_map_to_one_name():
    names = {cleaners.standardize_symptom_name(x)[0] for x in ["Stomach pain", "stomach_pain", "Stomach Pain", " stomach_pain "]}
    assert names == {"stomach_pain"}
    assert cleaners.standardize_symptom_name("dischromic _patches")[0] == "dischromic_patches"
    assert cleaners.standardize_symptom_name("toxic_look_(typhos)")[0] == "toxic_look_typhos"
    assert cleaners.standardize_symptom_name("cold_hands_and_feets") == ("cold_hands_and_feet", "spelling")


def test_different_symptoms_with_similar_names_are_never_merged():
    similar = ["stomach_pain", "abdominal_pain", "belly_pain", "joint_pain", "hip_joint_pain", "knee_pain", "muscle_pain", "muscle_weakness", "weakness_in_limbs", "yellow_urine", "dark_urine", "yellowish_skin"]
    assert len({cleaners.standardize_symptom_name(x)[0] for x in similar}) == len(similar)


def test_disease_labels_are_standardised_with_only_certain_corrections():
    assert cleaners.standardize_label("Diabetes ")[0] == "diabetes"
    assert cleaners.standardize_label("Chicken pox")[0] == "chicken pox"
    assert cleaners.standardize_label("Peptic ulcer diseae")[0] == "peptic ulcer disease"
    assert cleaners.standardize_label("(vertigo) Paroymsal  Positional Vertigo")[0] == "(vertigo) paroxysmal positional vertigo"
    assert cleaners.standardize_label("GERD")[0] == "gastroesophageal reflux disease"
    # different diseases stay different
    assert cleaners.standardize_label("Hepatitis A")[0] != cleaners.standardize_label("Hepatitis B")[0]
    assert cleaners.standardize_label("Jaundice")[0] != cleaners.standardize_label("Hepatitis A")[0]


def test_imbalance_summary_flags_small_classes_and_high_ratio():
    s = cleaners.imbalance_summary({"a": 100, "b": 90, "c": 10})
    assert s["highly_imbalanced"] and s["small_classes"] == ["c"] and s["ratio_max_to_min"] == 10.0
    assert not cleaners.imbalance_summary({"a": 10, "b": 11})["highly_imbalanced"]


# =============================================================================== unit tests: hospitals
@pytest.mark.parametrize("raw, expected", [
    ("+91-4822-247343", ["+914822247343"]), ("+91 44 4095 6100", ["+914440956100"]), ("07312563432", ["+917312563432"]), ("8632224797", ["+918632224797"]),
    ("040 2773 0674", ["+914027730674"]), ("+91 9400904730;0484 2955310", ["+919400904730", "+914842955310"]), ("1800-123-4567", ["18001234567"]),
    ("2955310", []), ("108", []), ("12345", []), ("+1 555 123 4567", []), ("", []), (None, []),
])
def test_phone_numbers_are_standardised_and_incomplete_ones_are_never_repaired(raw, expected):
    assert geo.standardize_phone(raw)["phones"] == expected


def test_incomplete_numbers_get_an_issue_not_invented_digits():
    r = geo.standardize_phone("2955310")
    assert r["primary"] is None and r["issues"] == ["missing_std_code_or_too_short"]
    assert geo.standardize_phone("108")["issues"] == ["short_service_code"]


@pytest.mark.parametrize("lat, lon, status", [("12.97", "77.59", "valid"), ("77.59", "12.97", "possibly_swapped"), ("16.1", "NA", "missing"), ("abc", "77", "not_numeric"), ("95", "200", "out_of_range"),
                                              ("40.7", "-74.0", "outside_india"), ("0", "0", "outside_india"), ("", "", "missing"), (None, None, "missing")])
def test_coordinates_are_valid_only_inside_india_and_otherwise_null_with_a_reason(lat, lon, status):
    la, lo, st = geo.check_coordinates(lat, lon)
    assert st == status and ((la is not None) == (status == "valid"))


@pytest.mark.parametrize("raw, expected", [("Maharashtra;Maharastra", "Maharashtra"), ("Maharastra", "Maharashtra"), ("A & N Islands", "Andaman and Nicobar Islands"), (" Sikkim ", "Sikkim"), ("Telengana", "Telangana"),
                                           ("Tamilnadu", "Tamil Nadu"), ("Jammu & Kashmir", "Jammu and Kashmir"), ("Daman & Diu", "Dadra and Nagar Haveli and Daman and Diu"), ("Orissa", "Odisha"),
                                           ("Andhra Pradesh Old", None), ("0", None), ("Community Health Center", None), ("", None), ("Karnataka;Kerala", None)])
def test_state_names_are_standardised_and_ambiguous_ones_stay_unresolved(raw, expected):
    assert geo.canonical_state(raw) == expected


def test_hospital_names_get_normal_capitalisation_without_changing_the_words():
    assert geo.standardize_name("GOVERNMENT GENERAL HOSPITAL") == "Government General Hospital"
    assert geo.standardize_name("city hospital") == "City Hospital"
    assert geo.standardize_name("ESI HOSPITAL II") == "ESI Hospital II"
    assert geo.standardize_name("  -Apollo Clinic-  ") == "Apollo Clinic"
    assert geo.standardize_name("KEM Hospital") == "KEM Hospital"                 # already mixed case: untouched
    assert geo.standardize_name("St. John's Medical College & Hospital") == "St. John's Medical College & Hospital"
    assert geo.standardize_name("प्रार्थमिक स्वास्थ्य") == "प्रार्थमिक स्वास्थ्य"


def test_hospital_type_comes_only_from_what_the_source_states():
    assert geo.map_hospital_type("government", "")[0] == "Government"
    assert geo.map_hospital_type("GOVERNEMNT", "")[0] == "Government"
    assert geo.map_hospital_type("private", "")[0] == "Private"
    assert geo.map_hospital_type("charitable", "")[0] == "Other"
    assert geo.map_hospital_type("", "Department of Health Services")[0] == "Government"
    assert geo.map_hospital_type("", "") == ("Unknown", "not stated")
    assert geo.map_hospital_type("lonkar", "")[0] == "Unknown"          # a person's name is not a type
    assert geo.map_hospital_type("", "") [0] == "Unknown"               # and "Civil Hospital" in a NAME is not evidence, so the name is never passed in


def test_specialties_are_listed_as_found_with_spelling_variants_unified_and_nothing_added():
    assert geo.standardize_specialties("general;Pediatrics; gynecology;general;eye care") == ["general", "paediatrics", "gynaecology", "eye_care"]
    assert geo.standardize_specialties("") == [] and geo.standardize_specialties(None) == []


def test_pin_codes_must_be_six_digits_not_starting_with_zero():
    assert geo.valid_pincode("560 034") == "560034" and geo.valid_pincode("8411235") is None and geo.valid_pincode("New Jaganpura") is None and geo.valid_pincode("012345") is None


def test_possible_duplicates_need_both_a_nearby_location_and_a_similar_name():
    items = [(0, geo.name_key("Rambagh Hospital Gandhidham"), 23.07539, 70.10008), (1, geo.name_key("RAMBAGH HOSPITAL - GANDHIDHAM"), 23.07529, 70.10005),
             (2, geo.name_key("Rambagh Hospital Gandhidham"), 28.5, 77.2),                                        # same name, another city: not a duplicate
             (3, geo.name_key("City Dental Care"), 23.07539, 70.10008),                                            # same spot, unrelated name: not a duplicate
             (4, geo.name_key("Sunrise Nursing Home"), 12.9, 77.6), (5, geo.name_key("Sunrise Nursing Home"), 12.9001, 77.6001)]
    groups = geo.possible_duplicate_groups(items)
    assert groups[0] == groups[1] and 2 not in groups and 3 not in groups and groups[4] == groups[5] and groups[0] != groups[4]


# =============================================================================== unit tests: the cleaning pipelines on small inputs
def test_symptom_text_cleaning_removes_exact_duplicates_keeps_train_over_test_and_flags_multi_label_texts(tmp_path, monkeypatch):
    from preprocessing import preprocess_symptoms as ps
    monkeypatch.setattr(ps, "OUT_DIR", tmp_path)
    monkeypatch.setattr(ps, "REPORTS", tmp_path)
    df = pd.DataFrame({"text": ["I have a  cough\n", "I have a cough", "I have a cough", "My head hurts", "", "Itchy skin"],
                       "label": ["Common Cold ", "common cold", "common cold", "Migraine", "allergy", "Psoriasis"],
                       "split": ["train", "train", "test", "train", "train", "train"], "source_row": [0, 1, 0, 2, 3, 4]})
    # the same symptom text under two different diseases
    df.loc[5, "text"] = "My head hurts"
    out, res = ps.clean_text_dataset("unit", df, "text", "label", "unit test", "disease", [], split_col="split")
    assert len(out) == 3                                            # 'cough' x3 -> 1 (train kept), empty text dropped, 'My head hurts' under 2 labels kept twice
    assert set(out["label"]) == {"common cold", "migraine", "psoriasis"}
    assert out[out["label"] == "common cold"]["split"].tolist() == ["train"]
    assert out.loc[out["text"] == "My head hurts", "text_has_multiple_labels"].all() and not out.loc[out["label"] == "common cold", "text_has_multiple_labels"].any()
    assert res["info"]["duplicate_records_removed"] == 2 and res["info"]["records_removed_empty"] == 1 and res["info"]["train_test_duplicates_removed_from_test"] == 1
    removed = pd.read_csv(tmp_path / "text_unit_removed.csv")
    assert len(removed) == 3 and removed["reason"].str.len().min() > 10


def test_medquad_dedup_keeps_the_first_copy_records_the_other_source_and_flags_same_question_different_answer():
    from preprocessing import preprocess_medquad as pm
    from preprocessing.common import Report
    rows = [dict(raw_row=0, question="What is X?", answer="X is a thing.", source="A", url="u1", qid="1", doc_id="d", focus="X", qtype="information", question_original="What is X ?", answer_original="X is a thing."),
            dict(raw_row=1, question="What is X?", answer="x is a thing.", source="B", url="u2", qid="2", doc_id="d", focus="X", qtype="information", question_original="What is X ?", answer_original="x is a thing."),
            dict(raw_row=2, question="What is X?", answer="X is another thing.", source="C", url="u3", qid="3", doc_id="d", focus="X", qtype="information", question_original="What is X ?", answer_original="X is another thing."),
            dict(raw_row=3, question="What is Y?", answer="Y.", source="A", url="u4", qid="4", doc_id="d", focus="Y", qtype="symptoms", question_original="What is Y ?", answer_original="Y.")]
    kept, removed = pm.deduplicate(pd.DataFrame(rows), Report("t", [], ROOT))
    assert kept["raw_row"].tolist() == [0, 2, 3] and removed["raw_row"].tolist() == [1]
    assert "B (u2)" in kept.loc[kept["raw_row"] == 0, "also_found_in"].iloc[0]
    assert kept.loc[kept["raw_row"] == 0, "duplicate_question_group"].iloc[0] != "" and kept.loc[kept["raw_row"] == 3, "duplicate_question_group"].iloc[0] == ""


def test_emergency_duplicates_are_merged_but_every_source_is_kept():
    from preprocessing import preprocess_emergency as pe
    base = {"entry_type": "warning_sign", "source_record_id": "r1"}
    entries = [dict(base, warning_sign="Someone has passed out", source="NHS", source_title="Heart attack", source_url="u1"),
               dict(base, warning_sign="someone has passed out", source="NHS", source_title="Sepsis", source_url="u2", source_record_id="r2"),
               dict(base, warning_sign="Another sign", source="CDC", source_title="Stroke", source_url="u3", source_record_id="r3")]
    kept, removed = pe.deduplicate(entries)
    assert len(kept) == 2 and len(removed) == 1 and [s["source_url"] for s in kept[0]["supporting_sources"]] == ["u1", "u2"]
    assert removed[0]["merged_into_id"] == kept[0]["id"] and kept[0]["id"] != kept[1]["id"]


# =============================================================================== output tests: MedQuAD
@pytest.fixture(scope="module")
def medquad() -> pd.DataFrame:
    return pd.read_csv(PROC / "medquad" / "medquad_clean.csv", dtype=str, keep_default_na=False)


def test_medquad_clean_file_loads_with_the_standard_structure_and_unique_ids(medquad):
    for col in ("id", "question", "answer", "source", "source_url", "category"):
        assert col in medquad.columns and medquad[col].str.strip().ne("").all(), col
    assert medquad["id"].is_unique and len(medquad) > 15_000
    first = json.loads((PROC / "medquad" / "medquad_clean.jsonl").read_text(encoding="utf-8").splitlines()[0])
    assert {"id", "question", "answer", "source", "source_url", "category"} <= set(first)


def test_medquad_has_no_duplicate_question_answer_pairs_html_or_stray_whitespace(medquad):
    key = medquad["question"].str.casefold() + "\u0001" + medquad["answer"].str.casefold()
    assert not key.duplicated().any()
    assert not medquad["answer"].str.contains(r"</?(?:b|i|p|br|a|ul|li|span|div|strong|em)\b", case=False, regex=True).any()
    assert not medquad["answer"].str.contains(r"\s{2,}|\n|^\s|\s$", regex=True).any() and not medquad["question"].str.contains(r"\s{2,}|\n|\s\?$", regex=True).any()


def test_medquad_records_add_up_and_nothing_is_lost_or_invented(medquad):
    unanswered = pd.read_csv(PROC / "medquad" / "medquad_unanswered.csv", dtype=str, keep_default_na=False)
    dups = pd.read_csv(PROC / "medquad" / "medquad_removed_duplicates.csv", dtype=str, keep_default_na=False)
    assert len(medquad) + len(unanswered) + len(dups) == 47_441
    assert unanswered["reason"].eq("no answer text in the source").all() and dups["kept_id"].isin(medquad["id"]).all()
    assert report("medquad")["quality"]["records_after_cleaning"] == len(medquad)


def test_medquad_provenance_and_original_text_are_preserved(medquad):
    raw = pd.read_csv(RAW / "medquad" / "medquad_raw.csv", dtype=str, keep_default_na=False)
    sample = medquad.sample(300, random_state=7)
    for _, r in sample.iterrows():
        src = raw.iloc[int(r["raw_row"])]
        assert src["source"] == r["source"] and src["url"] == r["source_url"] and src["qid"] == r["original_id"]
        original = r["answer_original"] if r["answer_original"] else r["answer"]                 # empty answer_original = identical to the cleaned answer
        assert original == src["answer"] or re.sub(r"\s+", "", original) == re.sub(r"\s+", "", src["answer"])
        assert re.sub(r"\s+", "", r["answer"]) == re.sub(r"\s+", "", cleaners.normalize_unicode(src["answer"]))      # only spaces and quote style may differ


def test_medquad_cleaning_changed_only_formatting():
    p = report("medquad")["quality"]["preservation_check"]
    assert p["answers_changed_beyond_whitespace_and_quote_style"] == 0 and p["questions_changed_beyond_whitespace_and_quote_style"] == 0


def test_medquad_questions_with_different_answers_are_kept_and_flagged(medquad):
    flagged = medquad[medquad["duplicate_question_group"] != ""]
    assert len(flagged) > 1000 and flagged["answer"].map(len).gt(0).all()
    assert flagged.groupby("duplicate_question_group")["answer"].nunique().min() >= 2


# =============================================================================== output tests: symptoms
@pytest.fixture(scope="module")
def matrix() -> pd.DataFrame:
    return pd.read_csv(PROC / "symptoms" / "symptom_matrix_clean.csv")


def test_symptom_matrix_loads_has_standard_names_binary_values_and_no_duplicates(matrix):
    meta = ["record_id", "disease", "disease_original", "split", "source_row", "n_copies_in_source", "n_symptoms"]
    symptoms = [c for c in matrix.columns if c not in meta]
    assert len(symptoms) == 131 and all(re.fullmatch(r"[a-z0-9_]+", c) for c in symptoms)
    assert "fluid_overload" in symptoms and not any(c.endswith(".1") for c in symptoms)
    assert set(np.unique(matrix[symptoms].to_numpy())) <= {0, 1}
    assert not matrix.duplicated(symptoms + ["disease"]).any()
    assert matrix["record_id"].is_unique and matrix["disease"].nunique() == 41 and matrix["disease"].str.match(r"^[^A-Z]*$").all()
    assert (matrix[symptoms].sum(axis=1) == matrix["n_symptoms"]).all() and (matrix["n_symptoms"] > 0).all()


def test_symptom_matrix_keeps_the_original_label_and_the_copy_count(matrix):
    assert matrix["disease_original"].str.len().gt(0).all() and matrix["n_copies_in_source"].sum() == 4962 - 0
    assert report("symptoms")["quality"]["datasets"]["symptom_matrix"]["records_after_cleaning"] == len(matrix)


def test_symptom_name_map_covers_every_original_column_and_never_merges_two_symptoms():
    m = pd.read_csv(PROC / "symptoms" / "symptom_name_map.csv", keep_default_na=False)
    assert len(m) == 131 and m["standard_name"].is_unique and m["original_name"].is_unique
    assert set(m.loc[m["change_type"] == "spelling", "standard_name"]) == {"cold_hands_and_feet", "swollen_extremities"}


def test_disease_labels_agree_across_all_symptom_datasets_after_standardisation():
    ov = report("symptoms")["quality"]["label_overlap_with_matrix"]
    for k in ("gretelai_symptom_to_diagnosis", "symptom2disease", "medical_conversations"):
        assert ov[k]["not_in_matrix"] == [], k


@pytest.mark.parametrize("name", ["gretelai_symptom_to_diagnosis", "symptom2disease", "medical_conversations", "symptoms_to_diseases_large", "symptom_labels_augmented"])
def test_symptom_text_datasets_are_clean_deduplicated_and_traceable(name):
    d = pd.read_csv(PROC / "symptoms" / f"text_{name}_clean.csv", dtype=str, keep_default_na=False)
    assert d["id"].is_unique and d["text"].str.strip().ne("").all() and d["label"].str.strip().ne("").all()
    assert (d["label"] == d["label"].str.lower().str.strip()).all()
    key = d["text"].str.casefold() + "\u0001" + d["label"]
    assert not key.duplicated().any()
    assert not d["text"].str.contains(r"\s{2,}| |’", regex=True).any()
    assert d["source_dataset"].str.len().gt(5).all() and d["source_row"].str.fullmatch(r"\d+").all() and d["label_original"].str.len().gt(0).all()
    info = report("symptoms")["quality"]["datasets"][name]
    assert info["records_after_cleaning"] == len(d) and info["original_records"] - info["duplicate_records_removed"] - info["records_removed_empty"] == len(d)


def test_texts_under_several_diseases_are_kept_and_flagged_not_dropped():
    d = pd.read_csv(PROC / "symptoms" / "text_symptoms_to_diseases_large_clean.csv", dtype=str, keep_default_na=False)
    multi = d[d["text_has_multiple_labels"] == "True"]
    assert len(multi) > 5000 and multi.groupby(multi["text"].str.casefold())["label"].nunique().min() >= 2


def test_gretelai_test_split_has_no_text_that_is_also_in_train():
    d = pd.read_csv(PROC / "symptoms" / "text_gretelai_symptom_to_diagnosis_clean.csv", dtype=str, keep_default_na=False)
    train, test = set(d[d["split"] == "train"]["text"].str.casefold()), set(d[d["split"] == "test"]["text"].str.casefold())
    assert train and test and not train & test


def test_conversation_set_keeps_the_patient_turns_separately_and_class_distributions_are_reported():
    d = pd.read_csv(PROC / "symptoms" / "text_medical_conversations_clean.csv", dtype=str, keep_default_na=False)
    assert d["patient_text"].str.len().gt(10).all() and not d["patient_text"].str.contains("Bot:|</s>", regex=True).any() and not d["text"].str.contains("</s>").any()
    dist = pd.read_csv(REP / "class_distribution_symptom_matrix.csv")
    assert len(dist) == 41 and (dist["records_after_dedup"] <= dist["records_before_dedup"]).all() and dist["records_before_dedup"].between(120, 125).all()
    assert report("symptoms")["quality"]["datasets"]["symptom_matrix"]["imbalance_after_dedup"]["min"] == 5


def test_unusable_phase_1_datasets_are_listed_as_not_processed_with_reasons():
    n = report("symptoms")["quality"]["not_preprocessed"]
    assert "healthcare_symptoms_30" in n and "indian_patient_records" in n and all(len(v) > 20 for v in n.values())
    assert not list((PROC / "symptoms").glob("*healthcare_symptoms_30*")) and not list((PROC / "symptoms").glob("*indian_patient*"))


# =============================================================================== output tests: emergency
@pytest.fixture(scope="module")
def emergency() -> list[dict]:
    return json.loads((PROC / "emergency" / "emergency_warning_signs_clean.json").read_text(encoding="utf-8"))["entries"]


def test_emergency_entries_have_the_standard_structure_and_are_all_marked_needs_review(emergency):
    assert len(emergency) > 100
    for e in emergency:
        assert {"id", "warning_sign", "category", "guidance", "source", "source_url", "verification_status"} <= set(e)
        assert e["verification_status"] == "needs_review" and e["source_url"].startswith("https://") and e["warning_sign"].strip()
    assert len({e["id"] for e in emergency}) == len(emergency)
    doc = json.loads((PROC / "emergency" / "emergency_warning_signs_clean.json").read_text(encoding="utf-8"))
    assert "NOT clinically validated" in doc["disclaimer"] and "no emergency rule is created" in doc["disclaimer"]


def test_emergency_duplicates_are_gone_but_their_sources_are_kept(emergency):
    keys = [(e["warning_sign"].casefold(), e["entry_type"]) for e in emergency]
    assert len(keys) == len(set(keys))
    merged = [e for e in emergency if len(e["supporting_sources"]) > 1]
    assert merged and all(s["source_url"] for e in merged for s in e["supporting_sources"])
    removed = pd.read_csv(PROC / "emergency" / "emergency_removed_duplicates.csv")
    assert len(removed) == report("emergency")["quality"]["duplicate_records_removed"] > 0 and removed["merged_into_id"].isin([e["id"] for e in emergency]).all()


def test_every_emergency_entry_traces_back_to_a_phase_1_record_with_the_same_source_and_wording(emergency):
    phase1 = {r["id"]: r for r in json.loads((PROC / "emergency_warning_signs.json").read_text(encoding="utf-8"))["records"]}
    for e in emergency:
        r = phase1[e["source_record_id"]]
        assert r["source"] == e["source"] and r["source_url"] == e["source_url"] and r["license"] == e["license"] and r["date_accessed"] == e["date_accessed"]
        assert e["warning_sign_original"] in (r["warning_signs"] + r["emergency_statements"])
        assert re.sub(r"\s+", " ", cleaners.normalize_unicode(e["warning_sign_original"])).strip().rstrip(";, ").lower() == e["warning_sign"].lower().rstrip(";, ")


def test_emergency_guidance_is_never_invented(emergency):
    phase1 = {r["id"]: r for r in json.loads((PROC / "emergency_warning_signs.json").read_text(encoding="utf-8"))["records"]}
    for e in emergency:
        r = phase1[e["source_record_id"]]
        source_text = cleaners.normalize_unicode(" ".join(r["safety_guidance"] + r["emergency_statements"] + r["warning_signs"] + [r["action_heading"] or ""]))
        for item in e["guidance_items"]:
            assert item in [cleaners.clean_text(g) for g in r["safety_guidance"]]
        if e["guidance"]:
            words = re.findall(r"[A-Za-z0-9&']+", e["guidance"])
            assert all(w.lower() in source_text.lower() for w in words), (e["id"], e["guidance"])


def test_emergency_categories_are_consistent_and_unclear_ones_are_flagged(emergency):
    allowed = {"unconsciousness", "cardiac", "breathing", "stroke", "severe_bleeding", "seizure", "allergy", "poisoning", "burns", "head_injury", "sepsis_meningitis", "diabetic", "heat",
               "mental_health_crisis", "pregnancy", "abdominal", "dehydration_or_shock", "unassigned"}
    assert {e["category"] for e in emergency} <= allowed
    for e in emergency:
        if e["category"] == "unassigned":
            assert "category_unclear" in e["review_flags"]
        if e["category_basis"] == "page_topic":
            assert "category_from_page_topic" in e["review_flags"]
        if "999" in e["warning_sign"] + (e["guidance"] or ""):
            assert "uk_specific_numbers_or_services" in e["review_flags"]
    required = {"cardiac", "breathing", "stroke", "unconsciousness", "severe_bleeding"}
    assert required <= {e["category"] for e in emergency}


# =============================================================================== output tests: hospitals
@pytest.fixture(scope="module")
def hospitals() -> pd.DataFrame:
    return pd.read_json(PROC / "hospitals" / "hospitals_clean.jsonl", lines=True, dtype=False)


def test_hospital_file_loads_with_the_standard_structure(hospitals):
    for col in ("hospital_id", "hospital_name", "hospital_type", "address", "city", "state", "latitude", "longitude", "phone", "specialties", "source", "source_url", "verification_status"):
        assert col in hospitals.columns, col
    assert hospitals["hospital_id"].is_unique and len(hospitals) > 60_000
    assert hospitals["hospital_name"].str.len().ge(2).all() and hospitals["source"].str.len().gt(3).all() and hospitals["source_url"].str.startswith("https://").all()
    assert hospitals["verification_status"].eq("unverified").all()
    assert hospitals["hospital_type"].isin(["Government", "Private", "Other", "Unknown"]).all()


def test_hospital_latitudes_and_longitudes_are_valid_or_null_with_a_status(hospitals):
    has = hospitals["latitude"].notna()
    assert (hospitals["longitude"].notna() == has).all()
    lat, lon = hospitals.loc[has, "latitude"].astype(float), hospitals.loc[has, "longitude"].astype(float)
    assert lat.between(6, 38).all() and lon.between(68, 98).all()
    assert (hospitals["location_status"].eq("valid") == has).all()
    assert set(hospitals.loc[~has, "location_status"]) <= {"missing", "not_numeric", "out_of_range", "possibly_swapped", "outside_india"}
    assert (~has).sum() == report("hospitals")["quality"]["invalid_records"] > 0                        # invalid ones exist in the source and were nulled, not "fixed"


def test_hospital_missing_values_are_null_not_invented(hospitals):
    assert hospitals["phone"].isna().mean() > 0.8 and hospitals["city"].isna().mean() > 0.8
    assert hospitals["emergency_service_in_source"].dropna().isin(["yes", "no"]).all() and hospitals["emergency_service_in_source"].isna().mean() > 0.9
    assert (hospitals["hospital_type"] == "Unknown").mean() > 0.5                                       # most sources do not say: so it stays Unknown
    assert hospitals["specialties"].map(lambda s: isinstance(s, list)).all()
    assert (hospitals["specialties"].map(len) > 0).mean() < 0.1
    no_spec = hospitals[hospitals["specialties"].map(len) == 0]
    assert (no_spec["specialties_status"] == "unknown").all()


def test_hospital_phone_numbers_are_standardised_or_null(hospitals):
    phones = hospitals["phone"].dropna().astype(str)
    assert len(phones) > 3000 and phones.str.fullmatch(r"\+91[1-9]\d{9}|1800\d{6,7}|1860\d{6,7}").all()
    incomplete = hospitals[hospitals["quality_flags"].map(lambda f: isinstance(f, list) and "phone_incomplete" in f)]
    assert incomplete["phone"].isna().all() and incomplete["phone_original"].notna().all()           # not repaired, original kept


def test_hospital_states_are_standard_names_and_osm_states_come_from_the_boundary(hospitals):
    states = set(hospitals["state"].dropna())
    assert states <= set(geo.STATES) and len(states) >= 34
    osm = hospitals[hospitals["source"] == "OpenStreetMap"]
    assert osm["state"].notna().all() and (osm["state_basis"] == "osm_boundary_query").all()
    assert not hospitals["state"].astype(str).str.contains("Maharastra").any()


def test_hospital_exact_duplicates_are_gone_but_possible_duplicates_are_flagged_and_kept(hospitals):
    key = hospitals["hospital_name"].map(geo.name_key) + "|" + hospitals["latitude"].round(5).astype(str) + "," + hospitals["longitude"].round(5).astype(str)
    located = hospitals["latitude"].notna()
    assert not key[located].duplicated().any()
    groups = pd.read_csv(PROC / "hospitals" / "hospitals_possible_duplicates.csv")
    assert groups["hospital_id"].isin(hospitals["hospital_id"]).all() and groups.groupby("possible_duplicate_group").size().min() >= 2     # flagged records are still in the clean file
    assert hospitals["possible_duplicate_group"].notna().sum() == len(groups)


def test_hospital_removals_are_all_written_down_with_reasons_and_the_counts_add_up(hospitals):
    rej = pd.read_csv(PROC / "hospitals" / "hospitals_rejected.csv", dtype=str, keep_default_na=False)
    q = report("hospitals")["quality"]
    primary = q["primary_health_centres"]
    assert rej["reason"].str.len().gt(15).all() and rej["hospital_id"].is_unique
    assert q["original_records_hospital_level"] == len(hospitals) + (q["records_rejected_total"])
    assert len(rej) == q["records_rejected_total"] + primary["rejected"] and q["exact_duplicates_removed_across_sources"] > 0
    assert not set(rej["hospital_id"]) & set(hospitals["hospital_id"])


def test_hospital_names_cleaned_and_originals_kept(hospitals):
    assert not hospitals["hospital_name"].str.contains(r"\s{2,}|^\s|\s$", regex=True).any()
    shouting = hospitals["hospital_name_original"].astype(str).map(lambda s: s.isupper() and len(s) > 6 and s.isascii())
    assert shouting.sum() > 100 and not hospitals.loc[shouting, "hospital_name"].map(lambda s: s.isupper()).mean() > 0.05
    assert hospitals["hospital_name_original"].notna().all()


def test_primary_health_centres_are_kept_in_a_separate_gzip_file():
    p = pd.read_csv(PROC / "hospitals" / "health_centres_clean.csv.gz", dtype=str, keep_default_na=False)
    assert len(p) > 150_000 and p["facility_level"].isin(["Primary Health Centre", "Sub-Centre"]).all() and p["hospital_id"].is_unique


# =============================================================================== reports and raw data
def test_reports_exist_and_say_what_was_done():
    for f in ("preprocessing_report.md", "data_quality_report.md"):
        text = (ROOT / "docs" / "data" / f).read_text(encoding="utf-8")
        assert len(text) > 3000
    quality = (ROOT / "docs" / "data" / "data_quality_report.md").read_text(encoding="utf-8")
    assert "Datasets that still need manual verification" in quality and "Ready for Phase 3" in quality
    summary = json.loads((REP / "preprocessing_summary.json").read_text(encoding="utf-8"))
    keys = {d["key"] for d in summary["datasets"]}
    assert {"medquad", "symptom_matrix", "emergency", "hospitals", "health_centres"} <= keys
    for name in ("medquad", "symptoms", "emergency", "hospitals"):
        q = report(name)["quality"]
        assert report(name)["steps"] and report(name)["outputs"]
    assert all(v["status"] == "ok" for v in summary["run"]["steps"].values())


def test_raw_datasets_and_phase_1_outputs_are_unchanged():
    manifest = json.loads((REP / "raw_manifest.json").read_text(encoding="utf-8"))["files"]
    assert len(manifest) > 100
    for rel, digest in manifest.items():
        assert sha256_file(located(rel)) == digest, rel
    run = json.loads((REP / "preprocessing_run.json").read_text(encoding="utf-8"))
    assert run["changed_during_run"] == [] and run["phase1_hash_check"]["mismatches"] == [] and run["phase1_hash_check"]["files_checked_against_phase1_hashes"] > 20


def test_no_cleaned_file_is_written_into_a_raw_folder():
    for raw in ("symptoms", "hospitals", "emergency", "medquad"):
        names = [p.name for p in (RAW / raw).rglob("*") if p.is_file()]
        assert not [n for n in names if "_clean" in n or n.endswith("_clean.csv")], raw


def test_placeholder_text_is_a_missing_value_in_the_hospital_tables_and_placeholder_like_names_are_flagged():
    placeholders = {"na", "n/a", "nan", "none", "null", "nil", "-", "--", "?", "#n/a"}
    h = pd.read_csv(PROC / "hospitals" / "hospitals_clean.csv", dtype=str, keep_default_na=False)
    for col in ("address", "city", "district", "website", "opening_hours", "pincode", "phone", "state"):
        assert not h[col].str.strip().str.lower().isin(placeholders).any(), col
    odd = h[h["hospital_name"].str.strip().str.lower().isin(placeholders)]
    assert odd["quality_flags"].str.contains("name_looks_like_placeholder").all() and odd["needs_manual_review"].eq("True").all()
    assert geo.standardize_name("Nil") != ""                                  # a name that looks like a placeholder is kept (and flagged), not silently dropped


def test_a_partial_pipeline_run_keeps_the_record_of_the_other_scripts():
    run = json.loads((REP / "preprocessing_run.json").read_text(encoding="utf-8"))
    assert set(run["steps"]) == {"medquad", "symptoms", "emergency", "hospitals"} and all(v["status"] == "ok" for v in run["steps"].values())
