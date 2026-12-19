# Phase 12: machine-learning evaluation

**What the model is.** The Phase 4 model (`backend/app/ml/`) is an **experimental symptom-category text classifier**: it matches a short symptom description to one of 105 symptom categories taken from one templated, synthetic dataset, and it **abstains** when it is not confident. It is **not a disease diagnosis model**, not a triage tool, and not clinically validated. Nothing below is real-world medical accuracy: every number is agreement with the dataset's own labels on unseen wording of the same templated kind.

**Nothing was retrained and no test data was used for any decision in Phase 12.** The evaluation re-checks the saved model against the held-out set it was designed with (`python -m backend.app.ml.evaluate_model`, run on 2026-11-20), and reads the saved evaluation record (`evaluation/results/ml/results.json`, created 2026-11-19 by the Phase 4 training run; the model files are verified against SHA-256 hashes in `manifest.json` before loading).

## 1. Method (the existing, leakage-controlled one)

- **Data:** `data/processed/symptoms/text_symptom_labels_augmented_clean.csv`: 74,573 rows after dropping 76 whose identical text appeared under several labels; 105 categories; but only **512 distinct symptom phrases** (a "group" is a category plus a phrase), repeated in many sentence templates.
- **Split by group, not by row:** seed 42, 20% of the groups held out for testing: 62,773 development rows and **11,800 test rows from 92 groups**. No phrase group in the test set appears in training (measured: 0.0% overlap; a random row split would put 100% of test rows' groups in training: `leakage_check` in the results).
- **Model selection** used cross-validation inside the development rows only (groups kept together); the abstention threshold was chosen on the cross-validated development predictions, never on the test set.
- Only the **85 categories that have at least one held-out phrase** are scored; the other 20 (one phrase each, for example "ear ache", "knee pain") cannot be evaluated and are listed as not scoreable.

## 2. Held-out results (linear SVM, the selected model; `C = 0.1`)

Re-computed on 2026-11-20 from the saved model: identical to the saved results (`match: true`).

| Metric (11,800 rows, 85 scored categories) | Value | 95% interval (cluster bootstrap over the 92 phrase groups, 500 resamples) |
|---|---|---|
| **Accuracy** | **46.96%** | 36.6% to 56.9% |
| Macro precision | 0.408 | |
| Macro recall | 0.464 | |
| **Macro-F1** | **0.417** | 0.350 to 0.504 |

The intervals are wide on purpose: rows that share a phrase are not independent, so the real size of the evidence is about 92 phrases, not 11,800 sentences. Other models on the same split: logistic regression accuracy 47.05%; multinomial Naive Bayes 32.90% (macro-F1 0.323, interval 0.279 to 0.392). The SVM and logistic regression are not distinguishable at this sample size.

**Chance reference:** with 105 categories the chance level is below 1%, so the model learns something about wording; but a model that is right 47% of the time on unseen phrasings is not reliable evidence about any person.

### The number that must NOT be quoted

A random split of rows (the "leaky" protocol, recorded as `protocol_a_random_rows_LEAKY`) gives **97.4% (NB), 98.9% (logistic regression), 98.9% (SVM)** accuracy. These measure how well each model recognises phrases it has already seen; they are reported only to show the leakage effect and are **never** the performance of the model. Training accuracy is not reported as performance anywhere.

### Per-category behaviour (SVM)

| | Count (of 85 scored) |
|---|---|
| Categories with F1 of at least 0.9 | 27 |
| Categories with **zero recall** (never correctly recognised) | **34** |

Zero-recall categories include `depression`, `seizure`, `fainting`, `shortness of breath`, `dehydration`, `confusion`, `concussion`, `food poisoning`, `numbness`, `hives` and `weakness in limbs`. Best categories (F1 about 1.0) include `chest tightness`, `cough`, `elbow pain`, `dry skin` and `wrist pain`. 494 test predictions went into categories that have no held-out phrase (unscored).

**Confusion matrix** (full matrix: `evaluation/results/ml/confusion_matrix_linear_svm.csv`; picture: `evaluation/results/ml/figures/confusion_most_confused.png`). The most frequent mistakes, by number of test rows:

| True category | Predicted | Rows |
|---|---|---|
| food poisoning | stomach ache | 155 |
| runny nose | diarrhea | 154 |
| weakness in limbs | arm pain | 154 |
| tingling sensation | numbness | 153 |
| hemorrhoids | rectal bleeding | 145 |

Some confusions are near-synonyms in the dataset's own category list; "runny nose" to "diarrhea" is not, and is a plain error. The categories are the dataset's labels, not a clinical classification.

## 3. Coverage and abstention

The model returns `abstained: true` instead of a category when its margin is below 0.6288 (selected on development data: highest accuracy among answered predictions while at least 10% of inputs are answered; a reference accuracy of 90% **was not reachable** at any threshold with that coverage).

| | Development (cross-validated) | Held-out test (information only: it did not influence the threshold) |
|---|---|---|
| Accuracy if every input is answered | 42.2% | 47.0% |
| **Coverage at the threshold** (share answered) | 26.3% | **35.9%** (4,236 of 11,800) |
| **Abstention rate** | 73.7% | **64.1%** |
| **Accuracy among the answered** | 71.5% | **71.6%** |

So even when it answers, about three in ten answers disagree with the dataset's label, and it answers only a third of the held-out inputs. The Phase 7 assistant therefore treats the result as an optional note: the category is described as "closest to the symptom category ..." (wording, not health), never as a diagnosis, and an abstention is passed on unchanged.

## 4. Out-of-distribution behaviour (`unsupported_input_probe`)

The model matches words, not meaning, and its abstention rule is a confidence rule, not an out-of-scope detector.

| Input type | Inputs | Abstained | Answered anyway (examples) |
|---|---|---|---|
| Non-medical sentences | 20 | 18 (90%) | "I want to book a flight to Delhi next week" -> `hard to breath`; "what time does the library open" -> `open wound` |
| Conditions named instead of symptoms | 15 | 11 (73%) | "what is hypertension" -> `blood pressure issues`; "my cholesterol is high" -> `high blood sugar`; "I had surgery on my knee" -> `knee pain` |
| Differently written symptom text (a second data source) | 150 | 107 (71%) | answers include `rash`, `cough`, `chest tightness` for long multi-symptom paragraphs |

In the integrated flow the model is only called for messages in which the NLP stage found an affirmed symptom (not for questions or greetings), so the non-medical cases above are filtered before it. The live check on "I have a headache and fever since yesterday" abstained (`low_confidence`).

## 5. The web page's older model (first build)

`POST /api/chat` (what the website uses) calls a different, first-build model (`ml/artifacts`): a Naive Bayes classifier over 41 **diseases** trained on a structured symptom table (131 symptoms). Its own report (`docs/archive/first_version/ml_results.md`) shows 100% on a saturated held-out set and 40% / 80% / 93% top-1 accuracy at 1 / 2 / 3 reported symptoms in cross-validation. Phase 4 later found that the data behind disease prediction cannot support it: **5 to 10 distinct rows per disease, 15.1% of the large table's symptom lists appear under several diseases, accuracy of 36.2% to 98.1% when a model trained on one dataset is tested on another, and the labels were never clinically reviewed** (`docs/ml/phase4_dataset_suitability.md`). Those percentages therefore measure agreement with a small synthetic table, not whether a person has a disease. Phase 12 did **not** re-evaluate or change this model; its use in the website's chat is listed as an unresolved limitation in [phase12_known_limitations.md](../system/phase12_known_limitations.md), because the page shows disease names from it.

## 6. What was not evaluated

- Any real patient text, any real-world outcome, or calibration against real prevalence (the data are templated and synthetic).
- Fairness across languages, ages or dialects (English only; one templated register).
- The model on messages with negation: it does not interpret negation (the NLP stage does, and the orchestrator only calls the model for affirmed symptoms).
- Retraining or re-tuning: deliberately not done.

## 7. Reproduce

```bash
python -m backend.app.ml.evaluate_model            # recomputes the held-out metrics from the saved model and compares them with the saved record
python scripts/reports/phase4_model_report.py              # regenerates the Phase 4 report from the saved record (no retraining)
python -m pytest backend/tests/test_ml_model.py    # 85 tests: integrity check, abstention, input validation, no imports from other phases
```
Retraining (`python -m backend.app.ml.train_model`, about 30 minutes) is **not** part of Phase 12.
