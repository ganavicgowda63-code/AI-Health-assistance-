# Phase 2: data quality report

Generated on 2026-11-19 from `data/reports/preprocessing_*.json`. Machine-readable versions: `data/reports/*.json`, `class_distribution_*.csv`, `manual_review_*.csv`.

## Summary

| Dataset | Original | Cleaned | Duplicates removed | Records needing manual review |
|---|---|---|---|---|
| MedQuAD question-answer pairs | 47,441 | 16,359 | 48 | 3,410 |
| Kaggle symptom matrix (132 symptoms, 41 diseases) | 4,962 | 305 | 4,657 | 0 |
| Symptom text: gretelai_symptom_to_diagnosis | 1,065 | 1,060 | 5 | 0 |
| Symptom text: symptom2disease | 1,200 | 1,153 | 47 | 0 |
| Symptom text: medical_conversations | 960 | 960 | 0 | 0 |
| Symptom text: symptoms_to_diseases_large | 192,715 | 163,727 | 28,988 | 24,665 |
| Symptom text: symptom_labels_augmented | 77,175 | 74,649 | 2,526 | 76 |
| Emergency warning signs (NHS, MedlinePlus, CDC) | 182 | 168 | 14 | 118 |
| Hospitals (OpenStreetMap + Kaggle hospital-level) | 65,538 | 63,763 | 579 | 5,180 |
| Primary health centres and sub-centres (Kaggle) | 192,864 | 181,046 | 11,818 | 0 |

## MedQuAD

* Original 47,441; cleaned 16,359; duplicates removed 48; **set aside without answer 31,034** (no answer text in the source, none invented).
* Missing values in the cleaned file: {'missing_medical_focus': 14, 'missing_original_doc_id': 5, 'missing_question': 0, 'missing_answer': 0} (medical_focus empty for 14 rows; original doc id empty for 5). Invalid records: 0.
* Needs manual review: 3,410 rows in 1,396 groups share a question but have different answers (kept; list in `data/reports/manual_review_medquad.csv`).
* Categories: Genetics 5,430, Genetic and rare diseases 5,389, Diabetes, digestive and kidney diseases 1,144, Neurological disorders and stroke 1,088, General health topics (MedlinePlus) 981, Health of older adults 769, Cancer 729, Heart, lung and blood diseases 559, Public health and infectious disease (CDC) 270
* Question types: information 4,520, symptoms 2,747, treatment 2,440, inheritance 1,446, frequency 1,120, genetic changes 1,087, causes 708, exams and tests 650
* Answer length: median 138 words, maximum 4,281.
* Limitations:
  * Only about a third of MedQuAD has answer text; the rest (31,034 questions) could not be used and no answer was invented.
  * Answers are US NIH consumer pages (US spellings and drug names, emergency number 911): not India-specific, and a snapshot from when MedQuAD was built.
  * 'category' is the topic area of the NIH body that wrote the page, not a clinical specialty; 'question_type' is MedQuAD's own label.
  * The same question can appear with different answers from different NIH sources (flagged in duplicate_question_group); choose among them deliberately in later phases.

## Symptom matrix (Kaggle, 41 diseases)

* 4,962 rows -> 305 distinct; invalid rows (no symptom) 0; invalid cells 0; same symptoms with different diseases: 0.
* Class distribution after de-duplication: 5 to 10 distinct rows per disease (median 7); before de-duplication every disease had 121 to 122 rows (120 in Training.csv plus the test rows). Not imbalanced, but **far too few distinct rows per disease** to judge any classifier.
* Symptoms per record: {'min': 3, 'median': 7.0, 'max': 17}. Symptom without a severity weight: [].
* Symptom names flagged for manual review (not changed): {'extra_marital_contacts': 'a risk factor rather than a symptom', 'toxic_look_typhos': "unusual label ('toxic look (typhos)')", 'altered_sensorium': 'clinical term for altered mental state', 'dischromic_patches': "possibly 'dyschromic patches'", 'scurring': "possibly 'scarring'"}
* Limitations:
  * Only 305 distinct rows remain from 4,962: the Kaggle table is 94% exact copies and looks synthetic (every disease had exactly 120 rows in Training.csv).
  * After de-duplication each disease has only 5 to 10 distinct rows: far too few to estimate how reliable a classifier would be.
  * Labels are disease names given by the uploader, not confirmed diagnoses; the symptom list per disease is idealised, not from patients.
  * Severity weights are copied from another Kaggle table of unstated origin.

## Symptom text: gretelai_symptom_to_diagnosis

* 1,065 -> 1,060; duplicates removed 5; empty/invalid removed 0; texts changed by cleaning 16; labels standardised 0.
* **Manual review:** 0 distinct texts appear under more than one disease (the same symptoms fit several; kept and flagged).
* Classes (disease): 22; per class min 37, median 49.0, max 50, ratio 1.35; highly imbalanced (max/min >= 3): **False**; classes with under half the median size: 0.
* Text length: median 28 words, maximum 59. Train/test split: {'train': 849, 'test': 211}; train/test duplicates removed from test: 1.

## Symptom text: symptom2disease

* 1,200 -> 1,153; duplicates removed 47; empty/invalid removed 0; texts changed by cleaning 44; labels standardised 18.
* **Manual review:** 0 distinct texts appear under more than one disease (the same symptoms fit several; kept and flagged).
* Classes (disease): 24; per class min 38, median 49.5, max 50, ratio 1.32; highly imbalanced (max/min >= 3): **False**; classes with under half the median size: 0.
* Text length: median 30 words, maximum 55.

## Symptom text: medical_conversations

* 960 -> 960; duplicates removed 0; empty/invalid removed 0; texts changed by cleaning 960; labels standardised 0.
* **Manual review:** 0 distinct texts appear under more than one disease (the same symptoms fit several; kept and flagged).
* Classes (disease): 24; per class min 40, median 40.0, max 40, ratio 1.0; highly imbalanced (max/min >= 3): **False**; classes with under half the median size: 0.
* Text length: median 94 words, maximum 212.

## Symptom text: symptoms_to_diseases_large

* 192,715 -> 163,727; duplicates removed 28,988; empty/invalid removed 0; texts changed by cleaning 191; labels standardised 0.
* **Manual review:** 10,179 distinct texts appear under more than one disease (the same symptoms fit several; kept and flagged).
* Classes (disease): 254; per class min 265, median 529.0, max 1,219, ratio 4.6; highly imbalanced (max/min >= 3): **True**; classes with under half the median size: 0.
* Text length: median 12 words, maximum 41.

## Symptom text: symptom_labels_augmented

* 77,175 -> 74,649; duplicates removed 2,526; empty/invalid removed 0; texts changed by cleaning 0; labels standardised 0.
* **Manual review:** 38 distinct texts appear under more than one symptom (the same symptoms fit several; kept and flagged).
* Classes (symptom): 105; per class min 702, median 711, max 726, ratio 1.03; highly imbalanced (max/min >= 3): **False**; classes with under half the median size: 0.
* Text length: median 15 words, maximum 28.

### Do the disease labels agree across datasets?

| Dataset | Diseases | Also in the matrix | Not in the matrix (examples) |
|---|---|---|---|
| gretelai_symptom_to_diagnosis | 22 | 22 | - |
| symptom2disease | 24 | 24 | - |
| medical_conversations | 24 | 24 | - |
| symptoms_to_diseases_large | 254 | 10 | abdominal hernia, actinic keratosis, acute bronchiolitis, acute bronchitis... |

After standardisation all diseases of the three small text sets appear in the matrix. The large symptom-list table has 254 diseases of which only 10 are in the matrix: label sets differ between datasets and must not be merged without a clinician.

## Emergency warning signs

* 182 source items -> 168 entries (14 duplicates merged); entry types {'warning_sign': 123, 'source_statement': 45}.
* **All 168 entries are `needs_review`** (no clinician review). Invalid/too short: 4; without guidance: 0; entries with a flag beyond the UK/US-number flag: 118 (list in `data/reports/manual_review_emergency.csv`).
* Categories: breathing 24, stroke 23, cardiac 21, sepsis_meningitis 16, unassigned 14, head_injury 11, dehydration_or_shock 11, unconsciousness 9, seizure 9, poisoning 8, severe_bleeding 7, allergy 6, burns 3, diabetic 3, mental_health_crisis 2, abdominal 1
* How the category was decided: {'page_topic': 83, 'sign_text': 71, 'unassigned': 14}
* Review flags: {'uk_specific_numbers_or_services': 106, 'category_from_page_topic': 83, 'sentence_not_a_discrete_sign': 45, 'us_specific_numbers': 26, 'category_unclear': 14, 'lower_urgency_than_call_emergency_number': 9, 'mentions_drug_device_or_dose_check_before_use': 5, 'very_short_or_unclear': 4, 'age_specific_child_or_baby': 3}
* Limitations:
  * No clinician has reviewed any entry: every entry is needs_review.
  * Coverage is uneven: heart, breathing and stroke have many entries; severe bleeding and unconsciousness come only from a few NHS emergency boxes and MedlinePlus sentences (the NHS first-aid pages are not reusable).
  * UK (999, 111, A&E) and US (911) numbers and services appear in the text: Indian numbers (112, 108) belong to a later phase.
  * Several entries are written from the reader's view ('you have chest pain') and some for a child or baby: they are kept as written and flagged.
  * Categories are keyword labels on the wording, not medical classifications; entries in category_from_page_topic or unassigned need a person to decide.

## Hospitals

* Hospital-level records read 65,538 -> cleaned 63,763; rejected 1,775 (no usable name, a broken source row, or an exact duplicate); duplicates removed 579 (of which 430 were the same hospital in two sources).
* Per source: osm: 55,741 read, 54,526 kept; kaggle_geocode_hospital_level: 7,574 read, 7,465 kept; kaggle_nin_hospital_level: 2,223 read, 2,202 kept. Primary health centres/sub-centres: 192,864 read, 181,046 kept (separate file).
* Missing in the cleaned hospitals (count of 63,763): {'address': 16403, 'city': 60340, 'district': 10464, 'state': 45, 'pincode': 16474, 'phone': 59981, 'website': 61875, 'opening_hours': 62541, 'latitude': 213}. Specialties unknown for 61,550.
* Invalid location (coordinates set to null): 213; statuses {'valid': 63550, 'outside_india': 187, 'not_numeric': 13, 'out_of_range': 7, 'possibly_swapped': 5, 'missing': 1}.
* Phones: {'records_with_a_phone_in_source': 4173, 'standardised_valid': 3782, 'incomplete_not_repaired': 390, 'records_with_several_numbers': 276}
* Hospital type (only from what the source states): {'Unknown': 52410, 'Government': 9155, 'Private': 2169, 'Other': 29}
* Emergency service stated by the source: {'unknown': 62052, 'yes': 1412, 'no': 299} (a listing does not prove an emergency department).
* State: Maharashtra 8,864, Tamil Nadu 6,622, Gujarat 5,609, Kerala 5,343, Andhra Pradesh 4,647, Uttar Pradesh 4,429, Karnataka 4,102, Rajasthan 3,523, Punjab 3,293, Telangana 2,965; basis {'osm_boundary_query': 54526, 'source_state_field': 9192, 'unresolved': 45}.
* Quality flags: {'possible_duplicate': 4358, 'phone_incomplete': 390, 'location_not_valid': 213, 'generic_name': 113, 'name_in_non_latin_script': 105, 'conflicting_facility_tags': 80, 'state_unresolved': 45, 'state_tag_disagrees_with_boundary': 40, 'postcode_invalid': 30}
* Needs manual review: 5,180 (list in `data/reports/manual_review_hospitals.csv`); possible duplicate groups 2,063 (4,358 records, flagged not merged).
* Limitations:
  * OpenStreetMap is volunteer data: coverage and accuracy differ between states, some objects tagged as hospitals are clinics, dentists or pharmacies (flagged conflicting_facility_tags).
  * Most records have no phone, no specialty list, no hospital type and no opening hours in the source; they are null/unknown, not 'none'. A listing says nothing about emergency services or doctors being available.
  * 'hospital_type' is known only where the source states an operator; for most records it is Unknown.
  * The Kaggle lists are government facilities only (no private hospitals), have no phone or emergency flag, give a facility name that is often just the locality, and part of their coordinates were invalid and are null.
  * Possible duplicates are flagged, not merged: the same hospital can appear as a point and as a building, or in two sources (OSM and Kaggle).
  * 'Andhra Pradesh Old' in the Kaggle geocoded list is the pre-2014 undivided state; those records have no resolvable state.

## Datasets that still need manual verification

1. **Emergency warning signs**: every entry (168) needs clinician review before any use; the 118 entries with a flag beyond the UK/US-number flag come first (category from the page topic, unclear category, drug/dose mentions, statements that are not a discrete sign, lower-urgency 'go to A&E' entries): `data/reports/manual_review_emergency.csv`.
2. **Disease labels and symptom names**: the corrected disease labels, the spelling-fixed symptom names, and the symptom names flagged but not changed (`scurring`, `dischromic_patches`, ...): `data/reports/manual_review_symptoms.csv`, `disease_label_map.csv`, `symptom_name_map.csv`.
3. **Texts under several diseases** (symptoms_to_diseases_large: 10,179, symptom_labels_augmented: 38): decide how Phase 3 should treat them (keep as multi-label, or drop).
4. **MedQuAD questions with different answers** (3,410 rows): choose the preferred source per question before building retrieval.
5. **Hospitals**: 5,180 flagged records (`data/reports/manual_review_hospitals.csv`), especially possible duplicates (2,063 groups, of which 1,051 span two or more sources), generic names, conflicting facility tags, incomplete phones and records whose coordinates were invalid. Hospital type, phone and specialties are unknown for most records and must be confirmed by calling or by an official registry; nothing here confirms that a hospital offers emergency care or has a doctor available.

## Ready for Phase 3?

* **MedQuAD**: yes. Clean, lossless, provenance kept. Use only the answered pairs; decide how to treat questions that have several answers.
* **Symptom text sets and matrix**: yes for experiments, with the limits above (the matrix has only 5 to 10 distinct rows per disease; text sets have synthetic origins; labels are not diagnoses; keep split-by-text to avoid leakage).
* **Emergency warning signs**: the data is organised, but it is **not clinically validated**: Phase 3 may use it to *design* rules only with clinician review.
* **Hospitals**: usable for location search. Missing phone/type/specialty/emergency information is unknown, not negative.
