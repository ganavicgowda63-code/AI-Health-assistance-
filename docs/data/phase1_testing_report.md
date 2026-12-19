# Phase 1 testing report: dataset collection

Date: 2026-11-19. Tests: `python -m pytest backend/tests/data_pipeline` (reads the collected files, downloads nothing). Numbers come from the files on disk; the dataset-by-dataset
figures are in [dataset_inventory.md](dataset_inventory.md) and the sources and licences in [dataset_sources.md](dataset_sources.md).

## Result

**70 dataset tests, all passing** (`test_phase1_data.py` 17, `test_kaggle_extra.py` 25 for the first 16 extra datasets, `test_kaggle_batch2.py` 28 for the 14 added on 2026-11-19). The whole project suite
was run afterwards to confirm nothing else was disturbed (see the end).

## What the tests check

| Area | What is asserted |
|---|---|
| Structure | the requested folders, the six scripts (each compiles and has a docstring), and the documents exist |
| Secrets | no token, key or password-like string in scripts, metadata or the dataset docs |
| MedQuAD | every row has a question, answer, category, source URL and licence; `qa_uid` is unique; the manifest counts add up (47,441 = 16,407 answered + 31,034 without answers) |
| Trusted documents | every MedlinePlus / WHO / NHS record keeps URL, title, licence and retrieval date; dates are real (ISO format) or empty; the licences match each site's own terms |
| Symptoms | provenance, labels separate from features (22 labels in one set, 41 in another), a licence is recorded for every set and an unverified one says so |
| Emergency signs | every record has source, URL, licence, date accessed, a warning sign and guidance; **every copied excerpt is found word for word in its saved page**; the required topics (cardiac, breathing, stroke, unconsciousness, severe bleeding) have at least one record; gaps are declared |
| Hospitals | ids unique; every coordinate inside India's bounding box; source and ODbL licence on every row; phone is empty for most rows (so nothing was filled in); `emergency_department` is only yes, no or empty; `last_verified_date` only when a mapper wrote one |
| Doctors | no doctor or availability data file exists; the status file says 0 records; the investigation document exists |
| Extra Kaggle sets (30) | each has provenance with the Kaggle-stated licence and file hashes matching what is on disk; "Other" and unknown licences are marked all rights reserved / private study; the weak datasets are flagged by numbers recomputed from the raw files |
| Inventory | the record counts in the inventory equal the real counts in the files |

## Problems the testing found (and what was done)

1. **MedQuAD question ids are not unique.** The repository numbers questions separately in each of its 12 collections: 6,765 rows share 2,491 ids. A join on the id would have mixed
   unrelated questions. Fix: a unique `qa_uid` plus the original id kept as `original_qa_id`.
2. **OpenStreetMap's `emergency` tag is misused** (values such as `ambulance_station` and even a phone number). Fix: `emergency_department` keeps only an exact yes/no (1,428 yes, 309 no)
   and the raw value is kept in `emergency_tag_raw`.
3. **Four Kaggle downloads were not new data.** Three contain the same 41-disease table already collected, confirmed by comparing the distinct rows, and that table is 94% exact copies
   (4,616 of 4,920 rows), so a random train/test split would leak.
4. **Two Kaggle sets that look large are almost empty of variety**: "medical conditions 50,000" has 20 distinct questions; the "AI symptom checker" has 5 distinct symptom strings. Both are flagged "do not train".
5. **A reader trap:** the KTAS triage file is semicolon-separated; read with the default comma it shows 914 rows and 1 column instead of 1,267 rows and 24 columns.
6. **Public servers fail.** Three states (Gujarat, Haryana, Tripura) returned HTTP 502 on the first Overpass pass; the script keeps going, records the failure, and a re-run of only those states succeeded
   (5,205, 1,425 and 48 hospitals). No state is missing in the final data.
7. **NHS first-aid pages moved** to St John Ambulance, a charity whose text is copyrighted. They were not used, which leaves "severe uncontrolled bleeding" and "unconsciousness" thinly covered (see below).

## Second Kaggle batch: what testing and inspection found

14 datasets were added on 2026-11-19 (symptom lists, symptom-text, safety, intents, mental health, clinical text, hospitals, India context). Findings, each re-checked by a test:

* **A 25,000-row symptom table with no signal.** A chi-square test of each of its 28 symptoms against the disease label finds none significant (median p = 0.46): the labels are unrelated to the symptoms, so a classifier would score at chance.
* **100,000 "Indian patient records" from 6 symptom strings** and 10 diagnoses: not usable for training.
* **50,000 "patient-doctor conversations" with 6 canned doctor replies** and 10 symptoms: the replies cannot be used as answers.
* **The "safety guardrail" set is not a medical-safety set**: label 0 is mostly hacking or "guarantee" requests, label 1 factual questions about a hidden text.
* **First-aid intents**: 8 of 46 canned responses tell the reader to apply or take something, which the assistant must not repeat.
* **The hospital table is anonymized** (ids like "Hospital #0"): it cannot recommend a hospital.
* **A useful large table too**: 192,715 symptom-list texts over 254 diseases, with 28,988 exact copies that must be removed before splitting.
* **Test fix:** my first "no doctor records" test mistook the file name "Patient-Doctor Conversation Dataset" for a doctor list; it now looks for doctor listings and availability only.

## Collection results against the ten deliverables

| # | Deliverable | Status |
|---|---|---|
| 1 | Medical question-answer dataset | Done: 16,407 answered MedQuAD pairs with category, source, URL and licence (`data/processed/medquad_qa.csv`). Plus 1,460 dermatology Q&A and 98 mental-health FAQ pairs from Kaggle. |
| 2 | Trusted medical documents | Done: 1,017 MedlinePlus topics (public domain), 65 WHO fact sheets and NHS pages (all with a stated date), each with URL, title, licence. |
| 3 | Symptom classification dataset | Done: 1 Hugging Face set (Apache-2.0) and 16 Kaggle sets (2 from the earlier phase, 14 new), inspected for size, columns, missing values, duplicates and class balance. Of the Kaggle sets, the ones worth training on are Symptom2Disease, the medical-conversations set, the large symptom-list table (after de-duplication) and the 105-label description set; three are unusable for training (5, 6 or no-signal examples), two add no new rows (same table), and the rest are reference tables or templated. |
| 4 | Emergency warning-sign information | Done: 39 verbatim records (20 NHS, 18 MedlinePlus, 1 CDC) in JSON, date accessed on each, not clinically validated. Gaps declared. |
| 5 | Hospital dataset or acquisition method | Done: 55,741 OpenStreetMap hospitals from all 36 states and union territories, plus 200,438 geocoded government facilities from Kaggle. data.gov.in (needs login) and ABDM (partner access only) documented as not collected, with the way in. |
| 6 | Doctor availability investigation | Done: `doctor_availability.md`; no records created. |
| 7 | Scripts | Done: `download_medquad.py`, `collect_medical_data.py`, `collect_symptom_data.py`, `collect_emergency_data.py`, `collect_hospital_data.py`, `inspect_datasets.py`, plus `collect_kaggle_extra.py` and helpers. |
| 8 | Inventory report | Done: `docs/data/dataset_inventory.md`, generated from the files (28 entries). |
| 9 | Source documentation | Done: `docs/data/dataset_sources.md`. |
| 10 | Testing report | This document. |

## Known limits (not hidden)

* **Nothing here is clinically validated.** The symptom labels are uploaders' disease names, not diagnoses; several tables are synthetic.
* **Emergency signs:** NHS text uses UK numbers (999, 111) and the US sources use 911; mapping to Indian numbers is a later-phase task. Coverage of severe bleeding is a few NHS items (head injury, nosebleed) and one MedlinePlus sentence, and unconsciousness comes from the "passed out" items in NHS emergency boxes, not from a dedicated first-aid source.
* **Hospitals:** OpenStreetMap is volunteer data. Only 8% of rows have a phone, 3% an emergency flag, 2% a verification date; 1,190 have no name; 11,696 (21%) have no state tag. A listing does not mean a hospital is open or has a doctor. OSM counts are uneven (Maharashtra 8,190, Kerala 5,261, Tamil Nadu 5,833; some northeastern states under 70).
* **Licences:** Kaggle CC BY-SA 4.0 sets require attribution and share-alike if you republish; WHO is non-commercial; four Kaggle sets have no stated terms and are treated as private study only. The data.gov.in path (written from the platform's API pattern) was **not run**, because it needs your key.
* **Tests read the files, they do not re-download.** If a source changes (an NHS page reworded), the saved record stays as collected, with its date accessed; refresh by running the scripts again.
* **Not verified:** the origin of several Kaggle datasets (who wrote them, how) is not stated by their owners; the inventory says so for each.

## Whole-project check

After the Phase 1 changes (`backend/tests/data_pipeline` added to `pytest.ini`, `pyarrow` added to `requirements.txt` for the snakebite parquet file) the complete suite was run: **707 passed**, 0 failed (the earlier 637 project tests plus the 70 dataset tests). No existing data under `data/` or any frontend or chatbot file was modified.
