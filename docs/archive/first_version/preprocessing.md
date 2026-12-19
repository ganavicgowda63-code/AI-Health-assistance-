> **Archived.** This page describes the first version of the project, which was removed on 2026-12-01. Paths, endpoints and commands here no longer exist.

# Phase 3: Data preprocessing

Run: `python scripts/preprocess.py` (reads `data/raw/`, writes `data/processed/`). Raw files are never modified.

| Dataset | Before | After | What was done |
|---|---|---|---|
| MedQuAD | 47,441 pairs | **15,779** | Dropped 31,034 empty answers (copyright-removed text), 31 short/no-question rows, 48 duplicate Q+A, 549 repeated answers. HTML entities, control characters and whitespace normalised. |
| Symptom matrix (Kaggle) | 4,920 rows | **304 unique** (243 train / 61 test) | Dropped junk `Unnamed` column, removed 4,616 duplicate rows, fixed column and disease-name typos and spacing, repaired the duplicated `fluid_overload` column, stratified 80/20 split (seed 42). No missing values, no conflicting labels. |
| Severity and disease info | 133 / 41 rows | 131 symptoms / 41 diseases | Fixed `foul_smell_ofurine`, removed stray `prognosis` row, disease names now join cleanly with the matrix. |
| Free-text symptoms (HF) | 853 / 212 | 849 / 211 | Normalised text, removed 4 duplicates and 1 test text that also appeared in train. 22 labels, all present in train and test. |
| WHO/NHS knowledge base | 54 pages | **65 pages** | Added epilepsy, DVT, stroke symptoms/causes, heart failure, angina, heatstroke, poisoning and others. Choking and seizure first-aid will be handled by the Phase 4 rules. |

## Decisions that affect results

- **Deduplicate before splitting.** Splitting 4,920 rows with 94% duplicates would put identical rows in both train and test and give near-100% accuracy that means nothing.
- **Small test set.** 61 rows (1-2 per disease): report accuracy with cross-validation as well, not a single number.
- **Synthetic-looking data.** Each disease had exactly 120 rows, so the structured data demonstrates the method, not clinical accuracy. The free-text dataset is the more realistic benchmark for the NLP side.
- **Remaining MedQuAD sources.** MedlinePlus ADAM, Drugs and Herbs are gone (no answer text). The remaining 9 sources cover diseases, genetics, cancer, heart, kidney, neurology, seniors and CDC.

`data/processed/preprocessing_stats.json` holds the exact counts.
