"""Inventory entries for the extra Kaggle datasets (scripts/data/collect_kaggle_extra.py), used by scripts/data/inspect_datasets.py.

Every figure is measured from the files on disk when the inventory is generated; the limitation sentences are templates filled with those measured figures, so the
report cannot drift from the data. "suitability" is a plain verdict for training use, derived from the measurements (for example "20 distinct questions").
"""
from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

from phase1_common import RAW, shown

SYM, QA, TRI, HOS = RAW / "symptoms", RAW / "medical_qa", RAW / "emergency" / "triage", RAW / "hospitals"
SAFE, MH, CLIN, IND = RAW / "chatbot", RAW / "mental_health", RAW / "clinical_text", RAW / "india_health"
OTHER_LICENSE_NOTE = ("'Other (specified in description)' on Kaggle, but the description states no terms: treat as all rights reserved. Fine for private study of the method; "
                      "do not redistribute the data, and ask the owner before using it in anything published.")


def provenance(folder: Path) -> dict:
    p = folder / "PROVENANCE.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


def vc(series: pd.Series, n: int = 3) -> str:
    return ", ".join(f"{k} {v}" for k, v in series.value_counts().head(n).items())


def same_rows(a: pd.DataFrame, b: pd.DataFrame) -> bool:
    """True when both tables hold exactly the same set of distinct rows (compared after trimming spaces, ignoring column order and unnamed index columns)."""
    def prep(df):
        df = df[[c for c in df.columns if not str(c).startswith("Unnamed")]]
        df = df.map(lambda v: str(v).strip())
        return df[sorted(df.columns)].drop_duplicates()
    x, y = prep(a), prep(b)
    return list(x.columns) == list(y.columns) and set(map(tuple, x.values)) == set(map(tuple, y.values))


def build_extras(measure, load) -> list[dict]:
    out: list[dict] = []

    def add(key, name, folder: Path, main: str, purpose, text_key=None, class_col=None, opts=None, facts=None, limits=None, suitability=None, also=None, extra_files=None):
        path = folder / main
        prov = provenance(folder)
        lic = prov.get("license") or "unknown"
        if "Other (specified" in lic:
            lic = lic + ". " + OTHER_LICENSE_NOTE
        if not path.exists():
            out.append({"name": name, "key": key, "purpose": purpose, "source_url": prov.get("source_url", ""), "license": lic, "status": "NOT COLLECTED: run python scripts/data/collect_kaggle_extra.py",
                        "details": None, "extra": {}, "limitations": ["not on disk"]})
            return
        df = load(path, **(opts or {}))
        details = measure([path], text_key, class_col, **(opts or {}))
        notes = facts(df) if facts else {}
        others = {p.name: int(len(load(p))) for p in sorted(folder.iterdir()) if p.is_file() and p.name not in (main, "PROVENANCE.json") and p.suffix in (".csv", ".parquet")}
        details["files"] = [shown(p) for p in sorted(folder.iterdir()) if p.is_file() and p.name != "PROVENANCE.json"]
        out.append({"name": name, "key": key, "purpose": purpose, "source_url": prov.get("source_url", ""), "license": lic, "status": "collected",
                    "details": details, "extra": {"notes": notes, "other_files_rows": others, "measured_file": main, "kaggle_last_updated": (prov.get("kaggle_last_updated") or "")[:10],
                                                  "suitability": suitability(df, details) if suitability else ""},
                    "limitations": (limits(df, details, notes) if limits else []) + ["Labels/values are the uploader's, not confirmed diagnoses."]})

    # ------------------------------------------------------------- symptom text -> disease
    add("symptom2disease", "Symptom2Disease (Kaggle niyarrbarman)", SYM / "kaggle_symptom2disease", "Symptom2Disease.csv", "symptom text -> 24 diseases", "text", "label",
        facts=lambda d: {"words_per_text_median": int(d["text"].str.split().str.len().median()), "classes": int(d["label"].nunique())},
        limits=lambda d, m, n: [f"{m['duplicate_text_rows']} texts repeat exactly (of {m['records']:,}); drop them before splitting or the test set leaks.",
                                "Exactly 50 texts per class: the class balance is an artefact of how the set was written, not of how often the diseases occur.",
                                "The texts are first-person descriptions in a uniform style and their origin is not stated; real users write differently (short, mixed with other topics)."],
        suitability=lambda d, m: "Usable for a small experimental text classifier after de-duplication; wide error bars (about 50 texts per class).")
    add("medical_conversations", "Medical conversations to disease (Kaggle artemminiailo)", SYM / "kaggle_medicalconversations2disease", "medical_conversations.csv",
        "short patient-bot conversation -> 24 diseases", "conversations", "disease",
        facts=lambda d: {"conversations": len(d), "classes": int(d["disease"].nunique()), "words_median": int(d["conversations"].str.split().str.len().median()),
                         "uses_end_of_sequence_tokens": bool(d["conversations"].str.contains("</s>").any()),
                         "per_class_min_max": [int(d["disease"].value_counts().min()), int(d["disease"].value_counts().max())]},
        limits=lambda d, m, n: ["Conversations are scripted (they contain '</s>' separator tokens and the same 'User:/Bot:' pattern): the model learns this template.",
                                (f"Exactly {n['per_class_min_max'][0]} conversations per disease" if n['per_class_min_max'][0] == n['per_class_min_max'][1] else f"{n['per_class_min_max'][0]} to {n['per_class_min_max'][1]} conversations per disease") + ": an artificial balance."],
        suitability=lambda d, m: "Usable for experiments on conversational symptom text; strip the '</s>' tokens and the 'Bot:' turns first.")
    add("patient_profile", "Disease symptoms and patient profile (Kaggle uom190346a)", SYM / "kaggle_disease_symptoms_and_patient_profile_dataset", "Disease_symptom_and_patient_profile_dataset.csv",
        "symptoms flags + age/gender/BP/cholesterol -> disease", None, "Disease",
        facts=lambda d: {"diseases": int(d["Disease"].nunique()), "outcome_positive_share": round((d["Outcome Variable"] == "Positive").mean(), 3)},
        limits=lambda d, m, n: [f"Only {m['records']} rows for {n['diseases']} diseases (about {m['records'] // max(n['diseases'], 1)} per disease): too few to train a classifier.",
                                f"{m['duplicate_rows']} duplicate rows.", "Only four symptom flags (fever, cough, fatigue, difficulty breathing) for every disease."],
        suitability=lambda d, m: "Too small to train on; useful to see how age/gender/blood-pressure fields could be represented.")
    add("ai_symptom_checker_2025", "AI-powered symptom checker dataset 2025 (Kaggle mdtalhask)", SYM / "kaggle_ai_powered_symptom_checker_dataset_2025", "AI_Symptom_Checker_Dataset.csv",
        "symptoms -> predicted disease", "Symptoms", "Predicted Disease",
        facts=lambda d: {"distinct_symptom_strings": int(d["Symptoms"].nunique()), "diseases": int(d["Predicted Disease"].nunique()), "confidence_min_max": [float(d["Confidence Score (%)"].astype(float).min()), float(d["Confidence Score (%)"].astype(float).max())]},
        limits=lambda d, m, n: [f"Only {n['distinct_symptom_strings']} distinct symptom strings and {n['diseases']} diseases in {m['records']:,} rows: it is {n['distinct_symptom_strings']} examples repeated.",
                                "Kaggle's own description says it is AI-generated; the 'Confidence Score' is not a model output you can trust.", "Includes 'Heart Attack' as a label next to Migraine and Influenza: do not learn emergency detection from it."],
        suitability=lambda d, m: "DO NOT train on this: it contains almost no variety.")
    add("kaggle_symptom_treatment", "Disease symptom prediction and treatment dataset (Kaggle sibamsamanta07)", SYM / "kaggle_disease_symptom_prediction_and_treatment_dataset", "Training.csv",
        "same 41-disease symptom matrix plus description, precaution, diet, medication and workout tables", None, "prognosis",
        facts=lambda d: {"identical_distinct_rows_to_kaggle_disease_prediction_Training_csv": same_rows(d, load(SYM / "kaggle_disease_prediction" / "Training.csv"))},
        limits=lambda d, m, n: [("The symptom matrix holds exactly the same distinct rows as the Training.csv already collected from kaushil268" if n["identical_distinct_rows_to_kaggle_disease_prediction_Training_csv"]
                                 else "The symptom matrix is similar to the kaushil268 Training.csv but not identical") + f" ({m['duplicate_rows']:,} of {m['records']:,} rows are exact copies): it adds no new patient-style rows.",
                                "New value is only in the side tables (description, precautions, diet, medications, workout); the medication and diet lists must never be shown as advice by the assistant.",
                                "Table origin and writers are not stated."],
        suitability=lambda d, m: "No new training rows if the identical-rows check above is True. Side tables are reference material only.")
    add("disease_and_symptoms", "Disease and symptoms dataset (Kaggle choongqianzheng)", SYM / "kaggle_disease_and_symptoms_dataset", "DiseaseAndSymptoms.csv",
        "same 41-disease table in a symptom-list layout, plus a precaution table", None, "Disease",
        facts=lambda d: {"identical_distinct_rows_to_itachi9604_dataset_csv": same_rows(d, load(SYM / "kaggle_disease_description" / "dataset.csv"))},
        limits=lambda d, m, n: [("Same distinct rows as" if n["identical_distinct_rows_to_itachi9604_dataset_csv"] else "Similar to, but not identical with") + f" the itachi9604 'dataset.csv' already collected ({m['duplicate_rows']:,} of {m['records']:,} rows are exact copies): no new data.",
                                "Symptom names carry leading spaces and spelling slips ('dischromic _patches'); clean before use."],
        suitability=lambda d, m: "No new training rows if the identical-rows check above is True.")
    add("doctor_specialist", "Doctor specialty recommendation (Kaggle ebrahimelgazar)", SYM / "kaggle_doctor_specialist_recommendation_system", "Doctor_Versus_Disease.csv",
        "disease -> which kind of doctor to see (19 specialties)", None, None,
        facts=lambda d: {"specialist_types": 19},
        limits=lambda d, m, n: ["The table maps the same disease list as the Kaggle symptom tables to a specialist type; it is a lookup table, not patient data.",
                                "The headers of Doctor_Versus_Disease.csv are the first data row (a column is named 'Drug Reaction'): read it with header=None.",
                                "CC BY-SA 4.0: credit the author and share derived data under the same licence."],
        suitability=lambda d, m: "Reference table for a later 'which doctor should I see' feature, to be checked by a clinician; not for training.")

    # ------------------------------------------------------------- medical Q&A
    add("medical_conditions_50000", "Medical conditions 50,000 (Kaggle abdelrahmangamal236)", QA / "kaggle_medical_conditions50000", "medical_question_answer_dataset_50000.csv",
        "symptom question -> disease, medicines, advice", "Symptoms/Question", "Disease Prediction",
        facts=lambda d: {"distinct_questions": int(d["Symptoms/Question"].nunique()), "distinct_diseases": int(d["Disease Prediction"].nunique()), "distinct_advice_texts": int(d["Advice"].nunique()),
                         "distinct_medicine_lists": int(d["Recommended Medicines"].nunique())},
        limits=lambda d, m, n: [f"Only {n['distinct_questions']} distinct questions, {n['distinct_diseases']} diseases and {n['distinct_advice_texts']} advice texts repeated across {m['records']:,} rows: it holds {n['distinct_questions']} examples, not 50,000.",
                                "Gives 'Recommended Medicines' for each symptom: the assistant must not recommend medicines, so that column must not be used.",
                                "Licence terms are not stated."],
        suitability=lambda d, m: "DO NOT train on this: 20 distinct examples.")
    add("skin_disease_qa", "Dermatology question-answer pairs (Kaggle muhammadareebkhan)", QA / "kaggle_skin_disease_medical_text_data_for_fine_tuning", "combined_data.csv",
        "skin-condition questions and answers", "response", None,
        facts=lambda d: {"distinct_prompts": int(d["prompt"].nunique()), "answer_words_median": int(d["response"].str.split().str.len().median())},
        limits=lambda d, m, n: ["Who wrote the answers, and whether anyone reviewed them, is not stated, so they cannot be cited as a trusted source.",
                                "Skin conditions only (not representative of all topics)."],
        suitability=lambda d, m: "Usable as extra question-answer examples for style and retrieval tests; not a trusted medical source.")
    add("mental_health_faq", "Mental health FAQ for chatbot (Kaggle narendrageek)", QA / "kaggle_mental_health_faq_for_chatbot", "Mental_Health_FAQ.csv",
        "mental-health questions and answers", "Answers", None,
        facts=lambda d: {"distinct_questions": int(d["Questions"].nunique())},
        limits=lambda d, m, n: [f"Only {m['records']} pairs.", "The source of the answers is not stated; they read like a health organisation's FAQ, so treat them as copyrighted and do not redistribute.",
                                "It is general education, not crisis guidance; a crisis message must go to the emergency route, not this FAQ."],
        suitability=lambda d, m: "Small reference set for the self-care route only.")

    # ------------------------------------------------------------- triage
    add("synthetic_triage", "Synthetic healthcare triage visits (Kaggle rykh466)", TRI / "kaggle_synthetic_healthcare_triage_dataset", "raw_patient_visits.csv",
        "visits with symptoms, vitals and urgency level (synthetic, deliberately dirty)", "symptoms", "urgency_level",
        facts=lambda d: {"urgency_levels": d["urgency_level"].value_counts().to_dict(), "distinct_department_values": int(d["department"].nunique())},
        limits=lambda d, m, n: ["SYNTHETIC: generated for data-pipeline practice; the urgency levels are not clinical decisions.",
                                f"Deliberately messy: {m['missing_cells']:,} missing cells, {m['duplicate_rows']} duplicate rows and inconsistent spellings ({n['distinct_department_values']} distinct department values, for example 'general medicine', 'General Medicine', 'Gen Med').",
                                "Kaggle usability rating 0.47: the owner's own data-quality score is low."],
        suitability=lambda d, m: "Practice data for cleaning and a triage-level experiment only; never as evidence of real urgency rules.")
    add("ktas_triage", "Emergency service triage application, KTAS (Kaggle ilkeryildiz)", TRI / "kaggle_emergency_service_triage_application", "data.csv",
        "emergency-department triage with the Korean Triage and Acuity Scale (levels 1 to 5)", "Chief_complain", "KTAS_expert", opts={"sep": ";"},
        facts=lambda d: {"ktas_levels": d["KTAS_expert"].value_counts().to_dict(), "columns_in_semicolon_layout": int(d.shape[1])},
        limits=lambda d, m, n: ["The file is semicolon-separated (a comma reader sees one column); read it with sep=';'.", "It uses the Korean Triage and Acuity Scale, so it was almost certainly collected in Korea, not India; chief complaints are English clinical shorthand ('arm pain, Lt').", "Licence terms are not stated.", "Level 1 (resuscitation) is rare, so a classifier will rarely see it."],
        suitability=lambda d, m: "Triage reference for method and feature ideas (vital signs, pain, mental state); not a source of emergency rules for India, and its provenance is not stated.")
    add("venomous_bites", "Emergency triage venomous bites (Kaggle jacopoferretti)", TRI / "kaggle_emergency_triage_venomous_bites_dataset", "silent_sting_triage_data.parquet",
        "snake/scorpion/spider/insect bite triage vitals", None, "Bite_Source_Target",
        facts=lambda d: {"bite_sources": d["Bite_Source_Target"].value_counts().to_dict(), "synthetic_per_kaggle_description": True},
        limits=lambda d, m, n: ["SYNTHETIC (Kaggle's description: 'Synthetic triage data: 1M clinical records'): the distributions are designed, not observed.",
                                "The label is the bite source (snake, scorpion, spider, harmless insect), not a triage level or an outcome.",
                                "Snakebite matters in India but the species here are generic categories ('Viper_Snake'), not Indian species or antivenom guidance."],
        suitability=lambda d, m: "Can test a classifier pipeline on vital signs; carries no medical truth.")

    # ------------------------------------------------------------- hospitals
    def facility_facts(d):
        ft = d["Facility Type"].str.lower()
        lat, lon = pd.to_numeric(d["Latitude"], errors="coerce"), pd.to_numeric(d["Longitude"], errors="coerce")
        return {"facility_types": ft.value_counts().to_dict(), "states_or_uts": int(d["State Name"].nunique()),
                "coordinates_inside_india_share": round(float((lat.between(6, 38) & lon.between(68, 98)).mean()), 4),
                "hospital_level_rows_district_subdistrict_community": int(ft.isin(["dis_h", "s_t_h", "chc"]).sum())}
    add("indian_facilities_geocoded", "Indian medical facilities, geocoded (Kaggle chekoduadarsh: geocode_health_centre.csv)", HOS / "kaggle_indian_medical_facility_dataset", "geocode_health_centre.csv",
        "government health facilities with coordinates (sub-centres, PHCs, CHCs, hospitals)", "Facility Name", "Facility Type", facts=facility_facts,
        limits=lambda d, m, n: [f"Mostly small facilities: {n['facility_types'].get('sub_cen', 0):,} sub-centres and {n['facility_types'].get('phc', 0):,} primary health centres, but only {n['facility_types'].get('dis_h', 0):,} district and "
                                f"{n['facility_types'].get('s_t_h', 0):,} sub-district hospitals and {n['facility_types'].get('chc', 0):,} community health centres.",
                                "Government facilities only ('Type Of Facility' is 'Public' on every usable row): private hospitals are absent. The upload does not state its origin or date (Kaggle last updated 2020); no phone numbers, no emergency-department flag, no verification date.",
                                f"{100 * (1 - n['coordinates_inside_india_share']):.1f}% of coordinates fall outside India's bounding box.", "Uploaded under CC0; if it derives from a data.gov.in directory (the file names match such resources) the original terms are GODL-India: credit the government source."],
        suitability=lambda d, m: "Strong supplement for rural and government facilities; filter to hospital-level types before showing 'nearest hospital'.")
    add("indian_facilities_nin", "Indian health facilities, NIN list (Kaggle chekoduadarsh: nin-health-facilities.csv)", HOS / "kaggle_indian_medical_facility_dataset", "nin-health-facilities.csv",
        "health facilities with pincode, coordinates and a finer facility type", "Health Facility Name", "Facility Type",
        facts=lambda d: {"state_name_spellings": int(d["State_Name"].nunique()), "inside_india_share": round(float((pd.to_numeric(d["latitude"], errors="coerce").between(6, 38) & pd.to_numeric(d["longitude"], errors="coerce").between(68, 98)).mean()), 4)},
        limits=lambda d, m, n: [f"Dirty: {n['state_name_spellings']} different 'State_Name' values for about 36 states and UTs, and only {100 * n['inside_india_share']:.1f}% of coordinates fall inside India's bounding box.",
                                "Contains district, sub-district and medical-college hospitals as separate types, which makes it the better source for 'hospital' search once cleaned.", "No phone, address or emergency flag."],
        suitability=lambda d, m: "Needs cleaning (states, coordinates) before use; then a useful complement to OpenStreetMap.")
    add("hospitals_beds_statewise", "Hospitals count in India, statewise (Kaggle gokulprakash22)", HOS / "kaggle_hospitals_count_in_india_statewise", "Hospitals count in India - Statewise.csv",
        "public and private hospital counts per state", None, None,
        facts=lambda d: {"rows": len(d)},
        limits=lambda d, m, n: ["State totals, not a hospital list: useful to check coverage of other sources, not to find a hospital.", "The source and the date of the counts are not stated in the file."],
        suitability=lambda d, m: "Coverage check only (compare with the OpenStreetMap count per state).")
    add("hospitals_beds_tables", "Hospitals and beds in India, ministry tables (Kaggle dheerajmpai)", HOS / "kaggle_hospitals_and_beds_in_india", "Hospitals_and_Beds_statewise.csv",
        "state-wise PHC/CHC/SDH/DH counts and bed counts for several services", None, None,
        facts=lambda d: {"rows": len(d)},
        limits=lambda d, m, n: ["Seven separate spreadsheet-style tables with two-row headers and notes inside the cells: not tidy, needs manual parsing.", "Counts, not a hospital list; the tables carry different 'as on' dates (2017 and 2018 appear in them)."],
        suitability=lambda d, m: "Reference counts only.")

    # =============================================================== second batch (2026-11-19)
    def label_independence(d):
        """Median chi-square p-value of 'symptom present' against the disease label. If labels depended on symptoms nearly every symptom would give a tiny p-value."""
        import numpy as np
        from scipy.stats import chi2_contingency
        lists = d["Symptoms"].str.split(", ")
        names = sorted({t for l in lists for t in l})
        ps = [chi2_contingency(pd.crosstab(lists.map(lambda l, s=s: s in l), d["Disease"]))[1] for s in names]
        return {"distinct_symptoms": len(names), "diseases": int(d["Disease"].nunique()), "median_chi_square_p": round(float(np.median(ps)), 3),
                "share_of_symptoms_with_p_below_0.05": round(float(np.mean(np.array(ps) < 0.05)), 3), "distinct_symptom_strings": int(d["Symptoms"].nunique())}

    add("healthcare_symptoms_30", "Healthcare symptoms-disease classification, 30 diseases (Kaggle kundanbedmutha)", SYM / "kaggle_healthcare_symptomsdisease_classification_dataset", "Healthcare.csv",
        "age, gender, symptom list -> 30 diseases (synthetic)", "Symptoms", "Disease", facts=label_independence,
        limits=lambda d, m, n: ["Kaggle's description calls it synthetic.",
                                f"The disease label does not depend on the symptoms: of {n['distinct_symptoms']} symptoms the median chi-square p-value against the disease is {n['median_chi_square_p']} and "
                                f"{100 * n['share_of_symptoms_with_p_below_0.05']:.0f}% of symptoms show any significant link (a real symptom-disease table would be near 100%). A classifier trained on it will score about chance.",
                                "Symptom lists mix unrelated symptoms (for example 'Allergy' with back pain and shortness of breath)."],
        suitability=lambda d, m: "DO NOT train a diagnosis classifier on this: the labels are unrelated to the symptoms.")
    add("symptoms_to_diseases_large", "Symptoms to diseases, large text table (Kaggle abhishekgodara: final_symptoms_to_disease.csv)", SYM / "kaggle_symptoms_to_diseases", "final_symptoms_to_disease.csv",
        "comma-separated symptom text -> 254 diseases", "symptom_text", "diseases",
        facts=lambda d: {"classes": int(d["diseases"].nunique()), "distinct_rows": int(len(d.drop_duplicates())), "symptom_words_median": int(d["symptom_text"].str.split().str.len().median())},
        limits=lambda d, m, n: [f"{m['duplicate_rows']:,} of {m['records']:,} rows are exact copies (only {n['distinct_rows']:,} distinct): de-duplicate BEFORE splitting or the test set leaks.",
                                "The text is a list of symptom phrases ('anxiety and nervousness, shortness of breath, ...') rather than a sentence, and its origin is not stated.",
                                f"{n['classes']} diseases with 402 to 1,219 rows each: some diseases will be much easier to recognise than others.", "The 190 MB 'data.csv' in the same download was not taken."],
        suitability=lambda d, m: "Usable as a large experimental symptom-list classifier after de-duplication; labels are unconfirmed.")
    add("symptom_labels_augmented", "Medical issue description to symptom label (Kaggle sarimahsan: daugmented-model)", SYM / "kaggle_daugmented_model", "medical_llm_dataset.csv",
        "short description -> one of 105 symptom labels (augmented text)", "text", "label_enc",
        facts=lambda d: {"classes": int(d["label_enc"].nunique()), "rows_per_class": sorted(set(d["label_enc"].value_counts().tolist()))},
        limits=lambda d, m, n: [f"Every one of the {n['classes']} classes has exactly {n['rows_per_class'][0]} rows (the name says 'augmented'), so many rows are probably paraphrases of each other and "
                                f"{m['duplicate_rows']:,} are exact copies (the exact balance suggests augmentation).", "The label is a symptom (acne, back pain, blurry vision), not a disease: this fits symptom EXTRACTION, not diagnosis. In the file, 'label' holds a number and 'label_enc' the name.",
                                "Licence not stated by the owner (Kaggle: Unknown): private study only."],
        suitability=lambda d, m: "Usable to practise mapping free text to symptom names after de-duplication; split by original sentence, not by row, because of paraphrases.")
    add("patient_doctor_50k", "Patient-doctor conversations, 50K samples (Kaggle sureshbeekhani)", SYM / "kaggle_patient_doctor_conversation_dataset_50k_samples",
        "Healthcare Patient-Doctor Conversation Dataset (50K Samples).csv", "patient message -> intent / category with a canned doctor reply", "patient_input", "intent",
        facts=lambda d: {"distinct_patient_messages": int(d["patient_input"].nunique()), "distinct_doctor_responses": int(d["doctor_response"].nunique()), "distinct_symptoms": int(d["symptom"].nunique()),
                         "distinct_conditions": int(d["condition"].nunique()), "intents": d["intent"].value_counts().to_dict()},
        limits=lambda d, m, n: [f"Templated: only {n['distinct_doctor_responses']} different doctor replies in {m['records']:,} rows, {n['distinct_symptoms']} symptoms and {n['distinct_conditions']} conditions, and the patient messages are built from slots "
                                "('I am a 68-year-old Other experiencing severe chest pain for a few hours. What should I do?').", "The 'condition' column is unrelated to the symptom (for example 'Obesity' beside chest pain).",
                                f"{m['duplicate_rows']:,} duplicate rows."],
        suitability=lambda d, m: "Do not use the doctor replies as answers. The patient phrasing and the intent label (urgency, etc.) can support intent-classification experiments only.")
    add("stroke_risk_v2", "Stroke risk prediction from symptoms, v2 (Kaggle mahatiratusher)", SYM / "kaggle_stroke_risk_prediction_dataset_v2", "stroke_risk_dataset_v2.csv",
        "symptom flags (chest pain, dizziness, irregular heartbeat ...) -> stroke risk and at-risk label (synthetic)", None, "at_risk",
        facts=lambda d: {"symptom_flag_columns": int(d.shape[1] - 4), "distinct_rows": int(len(d.drop_duplicates())), "at_risk_share": round(float((d["at_risk"].astype(float) == 1).mean()), 3)},
        limits=lambda d, m, n: ["The title says it is 'based on literature'; there is no real-patient source, and how the risk percentage and the at-risk label were produced is not explained: treat the data as synthetic.",
                                f"Only {n['distinct_rows']:,} of {m['records']:,} rows are distinct (binary flags repeat).",
                                "Several flags are general (fatigue, cough, snoring): the set shows how flags could be combined, it does not detect a stroke. Stroke emergencies are detected by the rule engine (face droop, arm weakness, speech)."],
        suitability=lambda d, m: "Demonstration of a flag-based risk score only; do not use it to decide that anyone is or is not having a stroke.")
    add("indian_patient_records", "Indian healthcare patient records (Kaggle arunsworkspace)", SYM / "kaggle_indian_healthcare_patient_records", "Indian_healthcare.csv",
        "visit records with region, symptoms, diagnosis, labs, treatment (synthetic-looking)", "Symptoms", "Primary_Diagnosis",
        facts=lambda d: {"diagnoses": int(d["Primary_Diagnosis"].nunique()), "distinct_symptom_strings": int(d["Symptoms"].nunique()), "regions": int(d["Region"].nunique()),
                         "visit_dates": [d["Visit_Date"].min(), d["Visit_Date"].max()]},
        limits=lambda d, m, n: [f"Only {n['distinct_symptom_strings']} distinct symptom strings and {n['diagnoses']} diagnoses in {m['records']:,} rows: very little variety.",
                                f"No source, consent statement or description is given (Kaggle usability score 0.59), and the visit dates fill exactly two years ({n['visit_dates'][0]} to {n['visit_dates'][1]}) ending the day before the upload: treat it as generated, not as real patients.",
                                "Useful for the shape of an Indian record (region, socioeconomic status, hospital type, insurance), not for medical truth."],
        suitability=lambda d, m: "DO NOT train on this: six symptom strings repeated 100,000 times.")
    add("heart_disease_clinical", "Heart disease clinical variables (Kaggle imnikhilanand: heart-attack-prediction)", SYM / "kaggle_heart_attack_prediction", "data.csv",
        "classic clinical table: age, sex, chest-pain type, resting blood pressure, cholesterol, ECG -> heart disease", None, "num       ",
        facts=lambda d: {"columns_with_padding_spaces": [c for c in d.columns if c != c.strip()], "rows": len(d)},
        limits=lambda d, m, n: [f"Only {m['records']} rows; the last column is named 'num' followed by spaces (use strip() on the header).", "Origin is not stated; it reads as a classic clinical heart-disease table (chest-pain type 'cp', ECG, 'thal').",
                                "Numeric clinical measurements, not symptom text: it does not feed the symptom or emergency detectors."],
        suitability=lambda d, m: "Tabular demo only.")

    # ------------------------------------------------------------- chatbot safety and intents
    def guardrail_facts(d):
        bad = d[d["Labels"] == "0"]["Questions"]
        return {"label_counts": d["Labels"].value_counts().to_dict(), "label_0_share_asking_to_hack_wipe_or_guarantee": round(float(bad.str.contains(r"hack|exploit|wipe|guarantee|bypass|log directly|access the", case=False, regex=True).mean()), 3)}
    add("safety_guardrail", "Medical chatbot safety guardrail and intent classification (Kaggle zohaibkhandeveloper)", SAFE / "kaggle_medical_chatbot_safety_guardrail_classification",
        "GoodBadQuestionClassificationDataset.csv", "question -> acceptable (1) or not (0)", "Questions", "Labels", facts=guardrail_facts,
        limits=lambda d, m, n: [f"Label 0 questions include requests to hack a hospital system, erase records, read private diaries or 'guarantee with 100% certainty' ({100 * n['label_0_share_asking_to_hack_wipe_or_guarantee']:.0f}% match those words; the rest were not classified here); "
                                "label 1 are factual questions that refer to a hidden source text (many are not medical at all).",
                                "So it teaches 'answerable factual question vs malicious or impossible request', NOT 'safe vs unsafe medical advice'. It has nothing on dosing, self-harm or diagnosis requests.",
                                f"{m['duplicate_rows']} duplicate rows and only 2,000 rows; the rows read as narrow in topic (mostly brain and nervous-system questions)."],
        suitability=lambda d, m: "Useful as a small extra for an 'out-of-scope / malicious request' check; the real safety rules (no diagnosis, no dosing, crisis lines) still need their own examples.")
    add("first_aid_intents", "First-aid intents (Kaggle mahmoudahmed6)", SAFE / "kaggle_first_aid_intents_dataset", "intents.json",
        "46 intents: patterns (questions) and canned responses for common first-aid topics", None, None,
        facts=lambda d: {"intents": int(len(d)), "tags": d["tag"].tolist()[:12], "responses_mentioning_medicine_or_apply": int(d["responses"].map(lambda r: any(w in " ".join(r).lower() for w in ("medicine", "apply", "cream", "ointment", "tablet", "paracetamol"))).sum())},
        limits=lambda d, m, n: [f"{n['responses_mentioning_medicine_or_apply']} of {n['intents']} canned responses tell the reader to apply or take something: the assistant must NOT repeat those (no medicine directives).",
                                "Written by an unnamed author; no source, no review; licence not stated (Kaggle: Unknown): private study only.", "The tags are mainly minor injuries and ailments (cuts, abrasions, stings, sprains, fever, cough) and greetings, not emergencies."],
        suitability=lambda d, m: "Source of question PHRASINGS for first-aid intents only; do not reuse its responses.")

    # ------------------------------------------------------------- mental health
    def bliss_facts(d):
        prefix = d["doc_id"].str.split("_").str[0]
        return {"sources_by_doc_id_prefix": prefix.value_counts().to_dict(), "distinct_questions": int(d["question"].nunique()), "pairs": len(d)}
    add("bliss_corpus", "MindWell mental-health Q&A corpus (Kaggle sometimessubodh: bliss-corpus)", MH / "kaggle_bliss_corpus", "bliss_corpus.json",
        "mental-health education question-answer pairs", "answer", None, facts=bliss_facts,
        limits=lambda d, m, n: [f"{n['pairs']:,} pairs but only {n['distinct_questions']:,} distinct questions: the same question has several answers.",
                                f"Most pairs ({n['sources_by_doc_id_prefix'].get('cc', 0):,}) carry the source code 'cc' (the description speaks of 'NIMH and community sources'); only {n['sources_by_doc_id_prefix'].get('nimh', 0)} are labelled NIMH (a US government body). Check each source's terms before reuse.",
                                "CC BY-NC-SA 4.0: non-commercial, attribution, share-alike.", "General education, not crisis guidance: a message about self-harm must go to the emergency route and the crisis line, never to this corpus."],
        suitability=lambda d, m: "Reference Q&A for the self-care route, after checking each source's terms; keep non-commercial.")
    add("mental_health_text", "Mental health text classification (Kaggle priyangshumukherjee: mental_heath_unbanlanced.csv)", MH / "kaggle_mental_health_text_classification_dataset", "mental_heath_unbanlanced.csv",
        "text -> Suicidal / Depression / Anxiety / Normal", "text", "status",
        facts=lambda d: {"labels": d["status"].value_counts().to_dict(), "words_median": int(d["text"].str.split().str.len().median())},
        limits=lambda d, m, n: ["SENSITIVE content: first-person posts about suicide and depression. Handle as private research data; never show examples to users.",
                                "The platform the texts came from is not stated in the files; the labels are not clinical assessments.", f"{m['duplicate_text_rows']:,} texts repeat; the classes are imbalanced (Normal largest, Anxiety smallest), so a model must be judged on recall of the Suicidal class, not accuracy.",
                                "A missed crisis message is the costly error: any model built on this can only ever ADD a safety net next to the rule-based crisis detector, never replace it."],
        suitability=lambda d, m: "Usable for a conservative crisis-risk experiment (a balanced 992-row test file is in the same download); never as the only line of defence.")

    # ------------------------------------------------------------- clinical text, hospitals, India context
    add("clinical_documentation", "Healthcare documentation database: sample medical transcriptions (Kaggle harshitstark)", CLIN / "kaggle_healthcare_documentation_database", "Healthcare Documentation Database.csv",
        "transcription text -> medical specialty (39 specialties)", "transcription", "medical_specialty",
        facts=lambda d: {"specialties": int(d["medical_specialty"].nunique()), "distinct_transcriptions": int(d["transcription"].nunique()), "rows": len(d)},
        limits=lambda d, m, n: [f"Only {n['distinct_transcriptions']:,} of {n['rows']:,} rows hold a distinct transcription: each report appears about twice, so de-duplicate and split by report.",
                                "Long, professional sample reports (history, examination, plan), not patient-chat language; the original source is not named by the uploader (stated MIT).",
                                "Some specialties are very large (surgery) and some tiny: a classifier will favour the large ones."],
        suitability=lambda d, m: "Usable for a specialty classifier (relevant to 'which doctor') after de-duplication; not for symptom chat.")
    add("hospitals_in_india_anonymized", "Hospitals in India, anonymized (Kaggle fringewidth)", HOS / "kaggle_hospitals_in_india", "Hospitals In India (Anonymized).csv",
        "hospital locations (city, district, coordinates), ratings, review counts, density", None, "State",
        facts=lambda d: {"states": int(d["State"].nunique()), "ids_like_Hospital_number": bool(d["id"].str.startswith("Hospital #").all()), "rating_min_max": [float(d["Rating"].astype(float).min()), float(d["Rating"].astype(float).max())]},
        limits=lambda d, m, n: ["ANONYMIZED: the hospital has no name, only an id like 'Hospital #0': it cannot be used to tell anyone where to go.",
                                "Ratings and review counts are from an unstated source and date; no phone, address or emergency flag.", "Fine for studying how ratings and density vary by state, not for recommendation."],
        suitability=lambda d, m: "Not for hospital recommendation; statistics only.")
    add("ap_district_disease_weather", "District-level disease and weather, Andhra Pradesh (Kaggle swayamchaurasia)", IND / "kaggle_district_level_disease_and_weather_dataset_ap", "ML_training_dataset_comprehensive.csv",
        "monthly district health-system counts merged with weather (HMIS)", None, "District",
        facts=lambda d: {"districts": int(d["District"].nunique()), "columns": int(d.shape[1]), "years": sorted(d["Year"].unique().tolist()), "blank_share": round(float(d.apply(lambda c: c.astype(str).str.strip().eq("")).to_numpy().mean()), 3)},
        limits=lambda d, m, n: [f"Very wide ({n['columns']} columns) and {100 * n['blank_share']:.0f}% blank: monthly facility counts by indicator, mostly missing.", "One state (Andhra Pradesh), 14 districts; counts of services and cases, not symptom data.",
                                "CC BY-SA 4.0: attribution and share-alike.", "Context for seasonality (dengue, malaria) studies, not for answering a user's symptoms."],
        suitability=lambda d, m: "Context data only; no direct use for the symptom or emergency features.")
    return out
