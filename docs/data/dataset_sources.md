# Dataset sources (Phase 1)

Where every dataset came from, under what licence, how it was collected, and what you must do to reuse it. Counts and quality figures are in
[dataset_inventory.md](dataset_inventory.md) (generated). Re-run everything with the scripts in `scripts/`; each writes a status file to `data/metadata/`.

Folder layout (`data/`): `raw/` (as downloaded), `processed/` (cleaned tables and JSON), `medical_documents/` (trusted texts, one JSON object per line),
`metadata/` (provenance and honest collection status). The 72 MB MedQuAD repository collected in an earlier phase stays in `data/raw/MedQuAD_repo/` and is
referenced, not copied; the two Kaggle tables were copied (2 MB) because they are small.

| # | Data | Source | Licence (checked on the source's own page) | Script | Result |
|---|---|---|---|---|---|
| 1 | Medical question answering | [MedQuAD](https://github.com/abachaa/MedQuAD) (NIH websites) | CC BY 4.0 (the repository's `LICENSE.txt`) | `download_medquad.py` | `processed/medquad_qa.csv` |
| 2a | Trusted documents | [MedlinePlus health topics](https://medlineplus.gov/xml.html) (official XML download) | Public domain: "Summaries on health topic pages" are US government works ([terms](https://medlineplus.gov/about/using/usingcontent/)) | `collect_medical_data.py` | `medical_documents/medlineplus_topics.jsonl` |
| 2b | Trusted documents | [WHO fact sheets](https://www.who.int/news-room/fact-sheets) | CC BY-NC-SA 3.0 IGO: attribution, **non-commercial**, share-alike ([policy](https://www.who.int/about/policies/publishing/copyright)) | `collect_medical_data.py` | `medical_documents/who_nhs_pages.jsonl` |
| 2c | Trusted documents | [NHS conditions](https://www.nhs.uk/conditions/) | Open Government Licence v3.0 ([terms](https://www.nhs.uk/our-policies/terms-and-conditions/)) | `collect_medical_data.py` | same file |
| 3a | Symptom text classification | [Hugging Face gretelai/symptom_to_diagnosis](https://huggingface.co/datasets/gretelai/symptom_to_diagnosis) | Apache-2.0 (read from the Hugging Face API) | `collect_symptom_data.py` | `raw/symptoms/symptom_to_diagnosis/` |
| 3b | Symptom classification (binary features) | Kaggle [kaushil268/disease-prediction-using-machine-learning](https://www.kaggle.com/datasets/kaushil268/disease-prediction-using-machine-learning) | "Database: Open Database, Contents: Database Contents" (ODbL), read from the Kaggle API | `collect_symptom_data.py` | `raw/symptoms/kaggle_disease_prediction/` |
| 3c | Symptom vocabulary, severity, descriptions | Kaggle [itachi9604/disease-symptom-description-dataset](https://www.kaggle.com/datasets/itachi9604/disease-symptom-description-dataset) | CC BY-SA 4.0 (attribution, share-alike), read from the Kaggle API | `collect_symptom_data.py` | `raw/symptoms/kaggle_disease_description/` |
| 4 | Emergency warning signs | NHS pages (emergency boxes), MedlinePlus topics, [CDC stroke signs](https://www.cdc.gov/stroke/signs-symptoms/index.html) | OGL v3.0 / public domain / public domain | `collect_emergency_data.py` | `processed/emergency_warning_signs.json` |
| 5a | Hospitals (India) | [OpenStreetMap](https://www.openstreetmap.org/) through the [Overpass API](https://overpass-api.de/) | ODbL 1.0, attribution "(c) OpenStreetMap contributors", share-alike for derived databases | `collect_hospital_data.py` | `processed/hospitals_osm_india.csv` |
| 5b | Hospitals (India) | [data.gov.in Hospital Directory (National Health Portal)](https://data.gov.in/catalog/hospital-directory-national-health-portal) | Government Open Data License - India (stated on the portal) | `collect_hospital_data.py --source datagov` | **not collected** (login needed) |
| 5c | Hospitals (India) | [ABDM Health Facility Registry](https://facility.abdm.gov.in/) | ABDM terms for approved partners | `collect_hospital_data.py --source abdm` | **not collected** (no public bulk access) |
| 6 | Doctors and availability | see [doctor_availability.md](doctor_availability.md) | n/a | none | **not collected, nothing invented** |

## Extra Kaggle datasets (`scripts/data/collect_kaggle_extra.py`)

Thirty more datasets were taken from Kaggle in two batches (16 on 2026-11-18, 14 on 2026-11-19) for the symptom, Q&A, triage, safety, mental-health and hospital parts of the project. The licence of each is the one **Kaggle states** (read from
the Kaggle API on the day of download and written in its `PROVENANCE.json`); four say only "Other (specified in description)" and the description gives no terms, so they
are treated as all rights reserved (private study of the method, no redistribution, ask the owner before publishing anything built on them).
Quality, measured with pandas, is in [dataset_inventory.md](dataset_inventory.md); the short version:

| Folder under `data/raw/` | Kaggle dataset | Licence (Kaggle) | Verdict from the measurements |
|---|---|---|---|
| `symptoms/kaggle_symptom2disease` | niyarrbarman/symptom2disease | CC0 | **Usable**: 1,200 symptom texts, 24 diseases (47 repeated texts) |
| `symptoms/kaggle_medicalconversations2disease` | artemminiailo/medicalconversations2disease | Apache 2.0 | **Usable** after stripping the template tokens: 960 conversations, 24 diseases |
| `symptoms/kaggle_disease_symptoms_and_patient_profile_dataset` | uom190346a/... | MIT | Too small: 349 rows, 116 diseases |
| `symptoms/kaggle_ai_powered_symptom_checker_dataset_2025` | mdtalhask/... | CC BY-SA 4.0 | **Do not train**: 5 distinct symptom strings in 1,000 rows, AI-generated |
| `symptoms/kaggle_disease_symptom_prediction_and_treatment_dataset` | sibamsamanta07/... | Apache 2.0 | No new rows (the symptom table is the same as one we have); precaution, diet, medication and workout tables are reference only |
| `symptoms/kaggle_disease_and_symptoms_dataset` | choongqianzheng/... | Other (unspecified) | No new rows (same table again) |
| `symptoms/kaggle_doctor_specialist_recommendation_system` | ebrahimelgazar/... | CC BY-SA 4.0 | Lookup table disease to kind of specialist, for a later feature |
| `medical_qa/kaggle_medical_conditions50000` | abdelrahmangamal236/... | Other (unspecified) | **Do not train**: 20 distinct questions repeated across 50,000 rows; it also lists medicines |
| `medical_qa/kaggle_skin_disease_medical_text_data_for_fine_tuning` | muhammadareebkhan/... | Apache 2.0 | Usable extra Q&A (1,460 pairs, skin only); authorship not stated |
| `medical_qa/kaggle_mental_health_faq_for_chatbot` | narendrageek/... | Other (unspecified) | 98 pairs; self-care route only |
| `emergency/triage/kaggle_synthetic_healthcare_triage_dataset` | rykh466/... | CC BY-SA 4.0 | Synthetic and deliberately messy: practice only |
| `emergency/triage/kaggle_emergency_service_triage_application` | ilkeryildiz/... | Other (unspecified) | 1,267 triage records with the Korean KTAS scale (levels 1 to 5); semicolon-separated; method reference |
| `emergency/triage/kaggle_emergency_triage_venomous_bites_dataset` | jacopoferretti/... | CC0 | Synthetic 1M rows; label is the bite source, not a triage level |
| `hospitals/kaggle_indian_medical_facility_dataset` | chekoduadarsh/... | CC0 | **Useful**: 200,438 geocoded government facilities (mostly sub-centres and PHCs) and a second list needing cleaning |
| `hospitals/kaggle_hospitals_count_in_india_statewise` | gokulprakash22/... | CC0 | State totals for coverage checks |
| `hospitals/kaggle_hospitals_and_beds_in_india` | dheerajmpai/... | CC0 | Untidy ministry tables, counts only |

### Second batch (14 more, 2026-11-19)

| Folder under `data/raw/` | Kaggle dataset | Licence (Kaggle) | Verdict from the measurements |
|---|---|---|---|
| `symptoms/kaggle_healthcare_symptomsdisease_classification_dataset` | kundanbedmutha/... | CC BY 4.0 | **Do not train a diagnosis model**: 25,000 synthetic rows whose disease label is statistically unrelated to the symptoms (0 of 28 symptoms significant) |
| `symptoms/kaggle_symptoms_to_diseases` | abhishekgodara/symptoms-to-diseases | Open Database (ODbL) | **Usable**: 192,715 symptom-list texts, 254 diseases; 28,988 exact copies, de-duplicate first |
| `symptoms/kaggle_daugmented_model` | sarimahsan/daugmented-model | Unknown (private study only) | Usable for symptom *extraction*: 77,175 short texts, 105 symptom labels, exactly 735 each (augmented) |
| `symptoms/kaggle_patient_doctor_conversation_dataset_50k_samples` | sureshbeekhani/... | MIT | Templated: 6 canned doctor replies; only the patient phrasing and intent labels are of any use |
| `symptoms/kaggle_stroke_risk_prediction_dataset_v2` | mahatiratusher/... | MIT | Synthetic flag table (15 symptom flags); demonstration only, never to decide a stroke |
| `symptoms/kaggle_indian_healthcare_patient_records` | arunsworkspace/... | MIT | **Do not train**: 100,000 rows built from 6 symptom strings; looks generated |
| `symptoms/kaggle_heart_attack_prediction` | imnikhilanand/... | CC0 | 294-row clinical table; tabular demo |
| `chatbot/kaggle_medical_chatbot_safety_guardrail_classification` | zohaibkhandeveloper/... | MIT | 2,000 questions: answerable-from-text vs hacking/"guarantee" requests; not a medical-safety set |
| `chatbot/kaggle_first_aid_intents_dataset` | mahmoudahmed6/... | Unknown (private study only) | 46 first-aid intents; use the question phrasings only, 8 responses tell people to apply or take something |
| `mental_health/kaggle_bliss_corpus` | sometimessubodh/bliss-corpus | CC BY-NC-SA 4.0 (non-commercial) | 2,964 Q&A pairs (1,269 distinct questions) for the self-care route |
| `mental_health/kaggle_mental_health_text_classification_dataset` | priyangshumukherjee/... | CC BY 4.0 | **Sensitive**: 49,612 labelled posts (suicidal, depression, anxiety, normal) for a conservative crisis-risk experiment only |
| `clinical_text/kaggle_healthcare_documentation_database` | harshitstark/... | MIT | Sample medical transcriptions, 39 specialties; each report appears about twice; for a "which specialty" classifier |
| `hospitals/kaggle_hospitals_in_india` | fringewidth/hospitals-in-india | CC BY 4.0 | Anonymized (no names): statistics only, cannot recommend a hospital |
| `india_health/kaggle_district_level_disease_and_weather_dataset_ap` | swayamchaurasia/... | CC BY-SA 4.0 | Andhra Pradesh district health counts + weather: context only |

**Considered and not taken in the second batch:** drugs.com and 1mg medicine lists (scraped from commercial sites, so the uploader's licence may not cover the text; and the assistant must not recommend
medicines), Practo doctor listings (scraped, real people's names, no availability), a 63 MB Reddit suicide corpus (platform terms, sensitive), 200 MB and 198 MB general medical corpora, the Hindi
doctor-patient set (audio files only), copies of MedQuAD (pythonafroz, gvaldenebro), and datasets whose Kaggle licence is "Data files (c) Original Author".

**Considered and not taken in the first batch** (reasons in the script's docstring): a 291 MB symptom set (too large), two 267 MB patient/doctor forum chat sets (scraped from a commercial site, so the
uploader's "Apache 2.0" may not cover the text; noisy), MedMCQA (150 MB of exam multiple-choice questions, not conversational Q&A; can be added later), a hospital triage `.rdata` file with an unknown
licence, and a Turkish triage set. Kaggle's CC BY-SA sets require attribution and share-alike if you redistribute anything derived from them.

## What each source taught us, and the rules we follow

**MedQuAD.** 47,441 question-answer pairs, but the authors removed the answer text of three collections (ADAM, MPlusDrugs, MPlusHerbsSupplements) for MedlinePlus
copyright reasons, so only the answered pairs (16,407) are in the processed table. Cite: Ben Abacha and Demner-Fushman, "A Question-Entailment Approach to Question
Answering", BMC Bioinformatics, 2019. Credit the NIH source named in each row.

**MedlinePlus.** Collected through NLM's official bulk XML (one request, no crawling). English topics only (1,017). It gives a creation date per topic but no
"last updated" date, so `date_updated` is empty rather than guessed.

**WHO.** Non-commercial licence: fine for this coursework, not for a paid product without WHO permission. WHO logos may not be used. Each record carries
`datePublished` / `dateModified` as stated in the page's own metadata.

**NHS.** OGL v3.0. If NHS text is republished you must show "Information from the NHS website is licensed under the Open Government Licence v3.0" and keep it
up to date (the terms ask for a refresh at least every 7 days). Each record has `date_reviewed` and `next_review_due` from the page. NHS numbers are UK numbers.

**Emergency warning signs.** The NHS marks its emergency box in the page markup ("Immediate action required: Call 999 if: ..."): the list items are copied as warning
signs and the information box that follows as the safety guidance. MedlinePlus and CDC give sentences, copied the same way. A check re-reads each saved page and
confirms every excerpt occurs word for word (`verbatim_verified`). Gaps are written in the file's `coverage_by_topic` and in the inventory.
The NHS first-aid pages (bleeding, CPR, unconscious person) now redirect to St John Ambulance, a charity whose text is copyrighted, so they were **not** used.

**Hospitals.** OpenStreetMap has the most complete open, queryable list for India. One Overpass request per state or union territory (area query on the ISO 3166-2 code),
20 seconds apart; set `OVERPASS_URL` to use your own mirror. data.gov.in's hospital directory (published 2015, last updated 12/01/2018 on the catalogue) needs a free login to
download and its API is per resource: put your key in `DATA_GOV_IN_API_KEY` (an environment variable, never in code) and pass `--resource`. That path was not run.
The ABDM registry is for approved partners; the way in is the ABDM sandbox and partner onboarding, not scraping.

**Symptom data.** The labels are disease names attached by the dataset authors. They are not confirmed diagnoses, and the Kaggle table looks synthetic (most rows are exact
copies). Use them only to experiment with a classifier. The two Kaggle licences could not be read without a login: check the dataset pages before publishing anything derived.

## Manual download instructions (where a script cannot do it)

* **Kaggle sets**: with a Kaggle API token in `~/.kaggle/` (or `KAGGLE_USERNAME` and `KAGGLE_KEY`), run `python scripts/data/collect_symptom_data.py` and `python scripts/data/collect_kaggle_extra.py`
  (`--list` shows what it would fetch with each licence). Without a token: sign in to Kaggle, open each dataset page, press Download, unzip the files into the folder shown in the table above, then run the script again.
* **data.gov.in directory**: register at data.gov.in, open the catalogue entry, download the CSV (the "Zip Download" button needs a login), save it in `data/raw/hospitals/datagov/`, and record its licence from the page.
* **ABDM**: see [doctor_availability.md](doctor_availability.md) section "Integration routes".
* **MedQuAD** if `git` is unavailable: download the zip from the repository page and unzip it to `data/raw/MedQuAD_repo/`, then run `python scripts/data/download_medquad.py`.

## Credentials

No secret is stored in the repository. Optional environment variables: `KAGGLE_USERNAME`, `KAGGLE_KEY` (Kaggle), `DATA_GOV_IN_API_KEY` (data.gov.in), `OVERPASS_URL`
(your own Overpass mirror). Put them in `.env` (ignored by git) or your shell, never in chat or code.
