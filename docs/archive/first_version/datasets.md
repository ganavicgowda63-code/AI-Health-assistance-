> **Archived.** This page describes the first version of the project, which was removed on 2026-12-01. Paths, endpoints and commands here no longer exist.

# Phase 2: Dataset sources

| Folder / file in `data/` | Source | License | Role |
|---|---|---|---|
| `raw/MedQuAD_repo/`, `raw/medquad_raw.csv` | [MedQuAD](https://github.com/abachaa/MedQuAD) (NIH, 12 collections) | Per-source NIH/NLM terms; see repo | RAG question-answer corpus |
| `raw/kaggle_disease_prediction/` | Kaggle `kaushil268/disease-prediction-using-machine-learning` | See Kaggle page | Binary symptom matrix, 132 symptoms to 41 diseases (Naive Bayes) |
| `raw/kaggle_disease_description/` | Kaggle `itachi9604/disease-symptom-description-dataset` | See Kaggle page | Symptom severity weights, disease descriptions, precautions |
| `raw/symptom_to_diagnosis/` | Hugging Face `gretelai/symptom_to_diagnosis` | Apache-2.0 | Free-text symptom descriptions to 22 diagnoses (NLP + Naive Bayes) |
| `knowledge_base/who_nhs_pages.jsonl` | WHO fact sheets, NHS conditions pages | WHO: CC BY-NC-SA 3.0 IGO; NHS: Open Government Licence v3.0 | Trusted documents for RAG and source citations |

Scripts: `scripts/data/parse_medquad.py`, `scripts/download_kaggle.py`, `scripts/fetch_knowledge_base.py`.

## Known data issues (handled in Phase 3)

- **MedQuAD:** ~30,000 of 47,441 pairs have empty answers (ADAM, MPlusDrugs, MPlusHerbsSupplements text was removed for copyright). Drop them.
- **Kaggle disease Training.csv:** 4,920 rows but only 304 unique. Deduplicate before the train/test split, or accuracy is inflated by leakage. The data appears synthetic (every disease has exactly 120 rows), so results show the pipeline works, not real clinical performance.
- **NHS pages:** choking, fits-seizures and epilepsy failed to fetch; COVID-19 and jaundice are thin. Patch before RAG.

## Limitations to state in the final report

Symptom-to-disease models here are educational. They do not diagnose, and all output must carry a "see a doctor" disclaimer.
