# Phase 2 final validation

Run on 2026-11-19 02:44 by `python scripts/data/preprocessing/validate_phase2.py --with-tests`. Machine-readable results: `data/reports/phase2_final_validation.json`.

This is an **independent audit of the data pipeline**. The validator does not import the cleaning code: it re-implements each rule in the simplest way and re-derives its answers from the raw files, so a bug in the preprocessing code cannot approve itself. It reads data; it changed no raw, processed or frontend file.

## Result: 98 of 98 checks passed, 0 failed

| Requirement | Passed | Failed |
|---|---|---|
| 1. All four processed datasets exist and load | 12 | 0 |
| 2. Raw datasets are unchanged | 5 | 0 |
| 3. Every processed record has the expected schema | 10 | 0 |
| 4. Missing values are represented consistently | 10 | 0 |
| 5. Medical source URLs and original identifiers are preserved | 11 | 0 |
| 6. Hospital coordinates are valid | 6 | 0 |
| 7. Duplicate hospital groups are flagged, not merged | 9 | 0 |
| 8. All 168 emergency entries are still needs_review | 7 | 0 |
| 9. Symptom matrix: duplicate test rows and duplicated column are documented | 8 | 0 |
| 10. No synthetic medical or hospital records were introduced | 11 | 0 |
| 11. Scope: nothing outside the data area changed; tests pass | 9 | 0 |

## Validation checks performed

### 1. All four processed datasets exist and load

| Result | Check | Evidence |
|---|---|---|
| PASS | MedQuAD: every expected output file exists and is not empty | 4 files |
| PASS | MedQuAD: every file loads with pandas and has rows | loaded 4 files; rows e.g. medquad_csv=16,359, medquad_jsonl=16,359, medquad_unanswered=31,034, medquad_dups=48 |
| PASS | Symptoms: every expected output file exists and is not empty | 15 files |
| PASS | Symptoms: every file loads with pandas and has rows | loaded 15 files; rows e.g. matrix=305, symptom_name_map=131, symptom_catalog=131, label_map=470 |
| PASS | Emergency: every expected output file exists and is not empty | 3 files |
| PASS | Emergency: every file loads with pandas and has rows | loaded 3 files; rows e.g. emergency_json=168, emergency_jsonl=168, emergency_csv=168 |
| PASS | Hospitals: every expected output file exists and is not empty | 6 files |
| PASS | Hospitals: every file loads with pandas and has rows | loaded 6 files; rows e.g. hospitals_csv=63,763, hospitals_jsonl=63,763, health_centres=181,046, rejected=13,593 |
| PASS | the four per-dataset reports and the two Phase 2 documents exist | preprocessing_medquad.json, preprocessing_symptoms.json, preprocessing_emergency.json, preprocessing_hospitals.json, preprocessing_report.md, data_quality_report.md |
| PASS | the run record covers all four scripts and each finished 'ok' | {'symptoms': 'ok', 'medquad': 'ok', 'emergency': 'ok', 'hospitals': 'ok'} |
| PASS | row counts in the reports equal the rows actually in the files | MedQuAD clean rows: report 16,359 = file 16,359; emergency entries: report 168 = file 168; hospitals: report 63,763 = file 63,763; matrix rows: report 305 = file 305 |
| PASS | csv and jsonl copies hold the same number of rows | medquad 16,359/16,359; hospitals 63,763/63,763; emergency 168/168/168 |

### 2. Raw datasets are unchanged

| Result | Check | Evidence |
|---|---|---|
| PASS | sha256 of all 148 protected files equals the Phase 2 baseline manifest | all identical |
| PASS | raw files still match the sha256 that Phase 1 recorded at download time (independent of the Phase 2 manifest) | 62 files checked, mismatches: none |
| PASS | the Phase 1 MedQuAD output still matches the hash recorded in data/metadata/medquad.json | match |
| PASS | no protected raw file was modified after Phase 2 began (the first Phase 2 script was created) | newest raw file data/raw/symptoms/kaggle_disease_description/PROVENANCE.json at 2026-11-19 01:06; Phase 2 began at 2026-11-19 01:49 |
| PASS | no cleaned file was written inside a raw folder | none |

> **Limit of this check.** The baseline manifest was created at the first FULL pipeline run (data/reports/raw_manifest.json), after the four scripts had been run individually once; those scripts only read raw data. The independent Phase 1 hashes (symptom, Kaggle facility files, MedQuAD output) and the modification times above cover that gap; the MedQuAD flat table, the OpenStreetMap JSON files and the Phase 1 emergency JSON have no hash from before Phase 2, only the modification-time evidence.

### 3. Every processed record has the expected schema

| Result | Check | Evidence |
|---|---|---|
| PASS | MedQuAD: every record has id, question, answer, source, source_url, category (non-empty text) | empty counts {'id': 0, 'question': 0, 'answer': 0, 'source': 0, 'source_url': 0, 'category': 0}; 16,359 records |
| PASS | MedQuAD: ids are unique and source_url is an http(s) link | unique ids True; urls ok True |
| PASS | MedQuAD: field types are text (no numbers or lists in the standard fields) | all str |
| PASS | symptom matrix: 131 symptom columns, all values 0 or 1, split is train/test, record ids unique | 131 symptom columns, values [np.int64(0), np.int64(1)], splits ['test', 'train'] |
| PASS | symptom matrix: names are standard lower_snake_case | all match [a-z0-9_]+ |
| PASS | symptom text sets: id, text, label, label_original, source_dataset, source_row present and ids unique (5 datasets) | all five ok |
| PASS | emergency: every entry has the standard keys; id, warning_sign, category, source, source_url, verification_status are never empty | 168 entries; null counts {'id': 0, 'warning_sign': 0, 'category': 0, 'source': 0, 'source_url': 0, 'verification_status': 0} |
| PASS | emergency: category values come from the documented list; ids unique | ['abdominal', 'allergy', 'breathing', 'burns', 'cardiac', 'dehydration_or_shock', 'diabetic', 'head_injury', 'mental_health_crisis', 'poisoning', 'seizure', 'sepsis_meningitis', 'severe_bleeding', 'stroke', 'unassigned', 'unconsciousness'] |
| PASS | hospitals: every one of the records has all 13 standard keys with the right types (JSONL, record by record) | 63,763 records; violations {'missing_key': 0, 'name_not_str': 0, 'type_not_in_enum': 0, 'lat_lon_not_float_or_null': 0, 'specialties_not_list_of_str': 0, 'phone_not_str_or_null': 0, 'status_not_unverified': 0, 'url_not_https': 0}; ids unique True |
| PASS | primary health centres file: id unique, name and source_url present, level is PHC or sub-centre | 181,046 rows |

### 4. Missing values are represented consistently

| Result | Check | Evidence |
|---|---|---|
| PASS | no placeholder text (NA, N/A, nan, None, null, nil, '-') is used for a missing value in any processed table (provenance *_original columns and names excepted) | none found in 20 tables |
| PASS | a hospital name that looks like a placeholder is flagged for a person to decide, never silently nulled or kept unflagged | 0 such names; all flagged |
| PASS | hospitals JSONL: a missing address/city/state/phone is null, never an empty string | empty-string counts {'address': 0, 'city': 0, 'state': 0, 'phone': 0, 'hospital_name': 0, 'hospital_type': 0} |
| PASS | MedQuAD JSONL: optional fields are null, not empty strings | empty-string counts {'medical_focus': 0, 'original_doc_id': 0, 'answer_original': 0, 'also_found_in': 0, 'duplicate_question_group': 0} |
| PASS | emergency JSON: guidance is null (not '') when the source gives none | empty strings: 0; null guidance: 0 |
| PASS | hospitals: the CSV and the JSONL agree on how many values are missing per column | JSONL {'phone': 59981, 'city': 60340, 'address': 16403, 'state': 45, 'latitude': 213} vs CSV {'phone': 59981, 'city': 60340, 'address': 16403, 'state': 45, 'latitude': 213} |
| PASS | MedQuAD: CSV and JSONL agree on missing medical_focus and original_doc_id | medical_focus missing 14, original_doc_id missing 5 |
| PASS | hospital_type 'Unknown' is an explicit status and always has a stated basis; unknown specialties have status 'unknown' | 52,410 Unknown types; specialties_status consistent with the list for 63,763 records |
| PASS | symptom matrix and text sets contain no empty cells in their data columns | 0 empty cells |
| PASS | missing emergency-service information stays null (it is not recorded as 'no') | 62,052 of 63,763 records have null; explicit values yes/no only where the source said exactly that |

### 5. Medical source URLs and original identifiers are preserved

| Result | Check | Evidence |
|---|---|---|
| PASS | MedQuAD: source_url, source, original_id and original doc id equal the raw table for ALL 16,359 rows | url True, source True, qid True, doc_id True |
| PASS | MedQuAD: every source URL has a host and the hosts are the NIH/NLM sites the collections come from | 9 hosts: ghr.nlm.nih.gov, rarediseases.info.nih.gov, www.niddk.nih.gov, www.ninds.nih.gov, www.nlm.nih.gov, nihseniorhealth.gov |
| PASS | MedQuAD: set-aside and removed records keep their source URL and original id too | 16,359 kept + 31,034 unanswered + 48 duplicates = 47,441 = raw 47,441 |
| PASS | emergency: source, source_url, licence, date accessed and the Phase 1 record id equal the Phase 1 record for all 168 entries | all equal |
| PASS | emergency: every source URL is on a trusted medical domain (NHS, MedlinePlus, CDC) and every supporting source is too | domains ['medlineplus.gov', 'www.cdc.gov', 'www.nhs.uk'] |
| PASS | emergency: the original wording of every entry is found word for word in the raw page text saved in Phase 1 | 168 of 168 found |
| PASS | hospitals (OpenStreetMap, 54,526 records): the object exists in the raw Overpass files, the source URL points at that exact object, the original name and the coordinates are the raw ones | url mismatches 0, not in raw 0, name differs 0, coordinates differ 0 |
| PASS | hospitals (Kaggle lists, 9,237 records): the row id points at the raw row, whose original name and latitude equal the stored originals | mismatches 0 |
| PASS | hospitals: every record keeps its source name, a source URL and its licence | all present |
| PASS | symptom text sets: source_row, original label and (whitespace/quote-insensitive) text equal the raw row for every record of all 5 datasets | all equal |
| PASS | symptom matrix: the name map records every original column name next to its standard name | 131 names mapped |

### 6. Hospital coordinates are valid

| Result | Check | Evidence |
|---|---|---|
| PASS | all 63,550 hospital coordinates are valid latitude/longitude and inside India's bounding box | lat 7.961 to 35.000; lon 68.580 to 96.813 |
| PASS | no hospital has latitude/longitude 0, NaN, or only one of the two | ok |
| PASS | no valid coordinate was thrown away and no invalid one was kept (re-checked from the stored originals) | wrongly nulled 0, wrongly kept 0 |
| PASS | every record with no coordinate states why (location_status) and keeps its original value | 213 records without coordinates: {'outside_india': 187, 'not_numeric': 13, 'out_of_range': 7, 'possibly_swapped': 5, 'missing': 1} |
| PASS | primary health centres: all 180,444 coordinates are valid and inside India | 602 without coordinates |
| PASS | the CSV and the JSONL hold the same coordinates | identical |

### 7. Duplicate hospital groups are flagged, not merged

| Result | Check | Evidence |
|---|---|---|
| PASS | all 4,358 records of the 2,063 possible-duplicate groups are still in hospitals_clean (flagged, not removed) | all present |
| PASS | every group has at least two members | group sizes {2: 1876, 3: 152, 4: 29, 5: 3, 6: 2, 7: 1} |
| PASS | the possible_duplicate flag and group id in hospitals_clean match the groups file exactly | 4,358 flagged records |
| PASS | no possible-duplicate record appears in the rejected file (nothing was merged or dropped for being only 'possible') | no overlap |
| PASS | the only automatic removals are: no usable name, a broken source row, or an EXACT duplicate (same name and same place) | reasons {'exact duplicate (same name and same plac': 11965, 'no usable name (empty or a single charac': 1196, 'exact duplicate across sources (same nam': 430, 'misaligned source row (the columns of th': 2} |
| PASS | re-checked independently: every grouped record has a partner within 150 m with a similar name | 4,358 records checked; without a close similar partner: 0 |
| PASS | groups that span two sources keep BOTH records (each with its own source and URL) | 1,051 groups span 2+ sources; both kept |
| PASS | every exact duplicate that was removed has a surviving record with the same name and the same place (re-derived from the raw sources) | 430 removed copies checked, not truly identical: 0 |
| PASS | the survivor of each removed copy lists it in also_found_in, so no source is lost | 430 survivors |

### 8. All 168 emergency entries are still needs_review

| Result | Check | Evidence |
|---|---|---|
| PASS | emergency_warning_signs_clean.json: exactly 168 entries and every verification_status is 'needs_review' | 168 entries; statuses {'needs_review': 168} |
| PASS | emergency_warning_signs_clean.jsonl: exactly 168 entries and every verification_status is 'needs_review' | 168 entries; statuses {'needs_review': 168} |
| PASS | emergency_warning_signs_clean.csv: exactly 168 entries and every verification_status is 'needs_review' | 168 entries; statuses {'needs_review': 168} |
| PASS | the report states 168 entries, all needs_review | {'needs_review': 168} |
| PASS | the file says it is NOT clinically validated and creates no rule; no entry claims 'verified', 'validated', 'approved' or 'clinically reviewed' | ok |
| PASS | every entry still carries review flags or the standard reason, so a reviewer knows what to check | 167 entries have specific flags; the rest carry the default 'no clinician review yet' |
| PASS | no entry was silently dropped: 182 source items = 168 entries + 14 merged duplicates | 182 = 168 + 14 |

### 9. Symptom matrix: duplicate test rows and duplicated column are documented

| Result | Check | Evidence |
|---|---|---|
| PASS | independent count from the RAW files: test rows that are exact copies of a training row | raw files: 41 of 42 test rows; report says 41 |
| PASS | those duplicate test rows are listed in symptom_matrix_removed_duplicates.csv with split, source row and a reason | 41 test rows listed; 4,657 duplicates in total |
| PASS | the clean matrix keeps one copy of each distinct row (train preferred) and reports it: 305 rows, 1 of them from the test file | 305 rows; 1 from the test file |
| PASS | independent check of the raw header: the column 'fluid_overload' appears twice and the first copy is all zeros | header count 2; first copy sum 0; second copy 114 ones |
| PASS | the report documents the duplicated column and the dropped empty column | Training.csv: dropped 1 empty unnamed column(s) the source has the column 'fluid_overload' twice; the first copy is all zeros (115 ones in the second): kept the second as 'fluid_overload' |
| PASS | the clean 'fluid_overload' column equals the data-carrying second copy for every retained row | identical; exactly one column kept |
| PASS | both Phase 2 documents mention the 41 duplicate test rows and the duplicated 'fluid_overload' column | found in docs/data/preprocessing_report.md and docs/data/data_quality_report.md |
| PASS | the 4,616 duplicate rows of the training file are reported | 4,657 duplicates removed of 4,962 (4,616 inside Training.csv + 41 test rows) |

### 10. No synthetic medical or hospital records were introduced

| Result | Check | Evidence |
|---|---|---|
| PASS | MedQuAD: every clean record maps to a distinct raw row, and its question and answer equal the raw text apart from whitespace/quote style (all rows) | 16,359 records checked |
| PASS | MedQuAD: no record has an empty answer (an answer was never written for a question that had none) | all answers come from non-empty raw answers |
| PASS | symptom matrix: all 305 clean rows are copies of real raw rows (every symptom value equal), none was generated | rows with a differing value: 0 |
| PASS | symptom matrix: no disease label exists that is not a raw label (apart from the 4 documented spelling/acronym corrections) | 41 diseases; corrected labels ['(vertigo) paroxysmal positional vertigo', 'dimorphic hemorrhoids', 'gastroesophageal reflux disease', 'peptic ulcer disease'] |
| PASS | symptom text sets: every text row was verified against its raw row in check 5, so no text was written by the pipeline | 241,549 rows in 5 datasets; all traced to raw rows |
| PASS | emergency: no guidance sentence was written by the pipeline: every word of every guidance text appears in its source record | 168 entries; with words not in the source: 0 |
| PASS | hospitals: every id is a real source identifier (an OpenStreetMap object or a row of a Kaggle file); there are no generated hospital ids | 63,763 ids checked |
| PASS | hospitals: every standardised phone number's digits appear in the source phone text (no digit was invented or guessed) | 3,782 numbers checked; not found in source: 0 |
| PASS | hospitals: no hospital type, specialty, address or emergency flag exists that the source did not state (re-derived from the raw tags for every OpenStreetMap record) | type without a source statement 0, specialties not in source 0, address without source tags 0, emergency flag differing from source 0 |
| PASS | no dataset has more records after cleaning than the raw source had (cleaning only removes) | MedQuAD: 16,359 <= 47,441; emergency: 168 <= 182; hospitals: 63,763 <= 65,538 |
| PASS | no processed table carries a flag or column saying 'synthetic', 'generated' or 'simulated' | none |

### 11. Scope: nothing outside the data area changed; tests pass

| Result | Check | Evidence |
|---|---|---|
| PASS | frontend/ was not modified after Phase 2 began | newest file frontend/e2e/smoke.mjs 2026-11-18 00:53 |
| PASS | backend/ was not modified after Phase 2 began | newest file backend/tests/test_emergency_about.py 2026-11-18 00:46 |
| PASS | data/ was not modified after Phase 2 began | newest file data/processed/preprocessing_stats.json 2026-11-16 20:42 |
| PASS | emergency/ was not modified after Phase 2 began | newest file emergency/info.py 2026-11-18 00:43 |
| PASS | hospital_locator/ was not modified after Phase 2 began | newest file hospital_locator/tests/test_locator.py 2026-11-17 13:02 |
| PASS | nlp/ was not modified after Phase 2 began | newest file nlp/tests/test_nlp.py 2026-11-17 02:05 |
| PASS | rag/ was not modified after Phase 2 began | newest file rag/index/chunks.pkl 2026-11-17 01:17 |
| PASS | ml/ was not modified after Phase 2 began | newest file ml/artifacts/nlp_resources.joblib 2026-11-16 21:34 |
| PASS | the Phase 2 pytest file passes | 91 passed in 19.14s |

## What the first validation run found (history, kept for honesty)

The first run of this validation failed 8 of 98 checks. They were investigated one by one before anything was changed:

**Two were real problems in the Phase 2 output, now fixed and the pipeline re-run:**

1. The run record `data/reports/preprocessing_run.json` listed only `symptoms`, because a partial re-run had overwritten the record of the other three scripts. The runner now merges partial runs into the record.
2. A hospital `website` value of `NIL` (a placeholder in the OpenStreetMap data) had been kept as a value, and one facility named `Nan` was not flagged. Placeholder text (NA, N/A, nan, none, null, nil, -, ?) is now a missing value in the address, city, district, website and opening-hours fields, and a placeholder-like facility NAME is kept but flagged `name_looks_like_placeholder` for a person to decide (it may be a real place name). Two new tests cover both fixes.

**Six were mistakes in this validator, corrected after confirming the data was right:** an empty `*_removed` file was treated as a load failure (the conversations set had no duplicates); the MedQuAD host list missed `nihseniorhealth.gov`; the conversation text was compared without allowing for the ` | ` that replaces `</s>`; two specialty spellings (`orthopedic`, `pediatrics`) were missing from the check's own spelling table; a sentence beginning `It` was compared case-sensitively; and two comparisons were aligned to the rule the preprocessing script documents: possible duplicates are judged on name keys (filler words ignored) at 150 m with ratio >= 88, and 'same place' for removed exact duplicates is judged within 2 m (the rule rounds coordinates to 5 decimals, about 1 m; two removed copies differed by 4 millimetres and my first check rounded them to different cells). With the documented rule, 0 of 4,358 grouped records lacked a close similar partner. No check was deleted, and no data problem was relaxed away.

## Dataset paths

| Dataset | Folder | Main files |
|---|---|---|
| Medical Q&A | `data/processed/medquad/` | medquad_clean.csv / .jsonl, medquad_unanswered.csv, medquad_removed_duplicates.csv |
| Symptoms | `data/processed/symptoms/` | symptom_matrix_clean.csv, symptom_catalog.csv, symptom_name_map.csv, disease_label_map.csv, text_*_clean.csv (5), *_removed.csv |
| Emergency warning signs | `data/processed/emergency/` | emergency_warning_signs_clean.json / .jsonl / .csv, emergency_removed_duplicates.csv |
| Hospitals | `data/processed/hospitals/` | hospitals_clean.csv / .jsonl, health_centres_clean.csv.gz, hospitals_rejected.csv, hospitals_possible_duplicates.csv, hospitals_manual_review.csv |
| Reports | `data/reports/` | preprocessing_*.json, manual_review_*.csv, class_distribution_*.csv, raw_manifest.json, phase2_final_validation.json |
| Documents | `docs/` | preprocessing_report.md, data_quality_report.md, phase2_final_validation.md |

## Remaining manual-review requirements

These are not failures: the data is as the sources gave it, and a person must decide before the data is used for anything that affects a patient.

1. **Emergency warning signs (168 entries, all `needs_review`).** A clinician must review every entry before any rule is derived from it. 118 entries carry flags beyond the UK/US-number flag (category taken from the page topic: 83; unclear category: 14; sentences that are not a discrete sign: 45; drug/device/dose mentions: 5): `data/reports/manual_review_emergency.csv`. UK (999/111/A&E) and US (911) numbers must be replaced by India's numbers in a later phase.
2. **Symptom data.** The 4 corrected disease labels, 2 spelling-fixed and 5 flagged symptom names (`data/reports/manual_review_symptoms.csv`); 10,179 texts that appear under several diseases in the large set. The matrix holds only 5 to 10 distinct rows per disease and looks synthetic at source.
3. **Medical Q&A.** 3,410 rows in 1,396 groups share a question but have different answers (`data/reports/manual_review_medquad.csv`); choose the preferred source per question.
4. **Hospitals.** 5,180 flagged records (`data/reports/manual_review_hospitals.csv`): possible duplicates (2,063 groups, 1,051 across sources), generic names, conflicting tags, incomplete phones. Hospital type is Unknown for 52,410 of 63,763 records, and phone, specialties and emergency services are unknown for most: they must be confirmed by calling the hospital or an official registry. A listing does not mean the hospital has an emergency department or any doctor available.

## Is Phase 2 ready for Phase 3?

**Yes, as a data-preparation baseline.** All checks passed: the four cleaned datasets load, have the expected structure, trace back to their sources, leave the raw data untouched, flag (not merge) possible duplicate hospitals, keep all 168 emergency entries at `needs_review`, document the matrix's duplicate test rows and duplicated column, and contain no records that did not exist in the sources.

**What this does NOT show.** Passing these checks says the *pipeline* behaved as designed. It does not mean:

* that any medical content is **clinically validated**: no clinician has reviewed the emergency signs, the symptom labels (uploader-assigned disease names, not diagnoses) or the NHS/NIH/WHO wording as used here;
* that any **model will work**: the symptom matrix has only 305 distinct rows, the text sets are small or synthetic at source, labels sets differ between datasets, and nothing has been trained or evaluated;
* that a **hospital offers emergency care or has a doctor available**: the hospital data is volunteer-edited or from old government lists, mostly unverified (`verification_status: unverified` on every record);
* that the data is **representative or current**: MedQuAD is a US NIH snapshot, NHS text is UK guidance, and the Kaggle facility lists are government-only and years old.

Before any Phase 3 step that touches patients' safety (emergency rules, hospital recommendation), the manual-review items above need a person with the right expertise.
