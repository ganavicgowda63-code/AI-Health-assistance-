# Phase 4: machine-learning model development (experimental)

> **Experimental research component. Not a diagnostic tool.** It matches a short symptom description to one of 105 symptom categories taken from one synthetic dataset, to study text
> classification. It does not diagnose, name diseases, give advice or assess risk, it is **not connected** to the chat, the API or the emergency engine, and nothing it says may be used
> to reassure anyone. On wording it has not seen, it agreed with the dataset's own labels **less than half the time** (47%). Details: [phase4_model_evaluation.md](phase4_model_evaluation.md).

Companion documents: [phase4_dataset_suitability.md](phase4_dataset_suitability.md) (why this dataset and task) and [phase4_model_evaluation.md](phase4_model_evaluation.md) (every metric, the
confusion analysis, abstention results). Raw results: `evaluation/results/ml/`.

## 1. The short version

| Question | Answer |
|---|---|
| Which dataset? | `symptom_labels_augmented` (Phase 2 clean file, read only): 74,573 usable texts, 105 symptom categories. |
| Which task? | Symptom-category classification of a short text. **Not** disease prediction: no disease-labelled dataset passed the suitability checks. |
| Was the data suitable? | Only for an *experimental baseline*. The 74,573 texts are 512 distinct (category, phrase) pairs in many sentence templates; 20 categories have a single phrase. |
| Which model performed best? | Linear SVM by development cross-validation (macro-F1 43.2%); Logistic Regression is level with it on the test phrases (47.1% vs 47.0% accuracy, macro-F1 42.8% vs 41.7%). Naive Bayes is clearly lower (32.9%). The two best are not distinguishable at this sample size. |
| Was the evaluation reliable? | Partly. Phrases were held out so the test is leak-free, but it contains only 92 independent phrases (85 categories scored), the labels are synthetic and unreviewed, and the templates are shared with training. It supports one narrow claim: *a word-matching model fails on unseen wording*. |
| What would a random split have said? | 98.9% accuracy, for the same model: that is the leak this phase was designed around. |
| Does it abstain? | Yes: invalid input, no known words, or a score below an experimental threshold. Even so, agreement among answered predictions is only 71.6% (it answers 36% of test texts). |
| Is the emergency engine independent? | Yes. The ML package imports nothing from it, nothing imports the ML package, `/api/chat` is unchanged, and tests enforce all of that. |

## 2. What was built

| Part | File (`backend/app/ml/`) |
|---|---|
| Text preprocessing (lower-case, spacing, punctuation, contractions, negation kept and tagged, missing values) | `text_preprocessing.py` |
| TF-IDF feature extraction (unigrams and bigrams, fit on training data only) | `feature_extraction.py` |
| Loading the Phase 2 data, de-duplication, phrase groups, leak-free splits | `data_preparation.py` |
| Training three separate pipelines, grouped cross-validation, threshold selection, saving | `train_model.py` |
| Metrics, confusion matrix, per-class table, cluster bootstrap, abstention curve | `evaluate_model.py` |
| Verified model loading (SHA-256 check before any pickle is read) | `model_loader.py` |
| Prediction with abstention | `predict.py` |
| Behaviour on input the model should not answer | `unsupported_input_probe.py` |
| Saved model files (about 28 MB) | `models/` |
| Tests (85) | `backend/tests/test_ml_model.py` |
| Reports | `scripts/reports/phase4_dataset_audit.py`, `scripts/reports/phase4_model_report.py` -> `docs/`, `evaluation/results/ml/` |

Not touched: the raw and processed datasets (a test checks the input file's modification time), the emergency engine, `/api/chat`, the React frontend, the older top-level `ml/` package (the first
build's Naive Bayes models, which keep working as before; its reported accuracy was measured on the original, partly duplicated splits and should not be compared with the numbers here).

## 3. The pipeline, step by step

1. **Inspect** (`scripts/reports/phase4_dataset_audit.py`): every processed symptom file, its columns, classes, duplicates, label conflicts, and the Phase 2 problems re-verified from the files
   (41 of 42 Kaggle test rows copied from training; `fluid_overload` twice in the raw header; 5 to 10 distinct rows per disease; 10,179 symptom lists under several diseases).
2. **Preprocess** (`prepare_text`): lower-case; unicode and quotes; contractions expanded (`can't` -> `cannot`, `don't` -> `do not`); punctuation turned into spaces but kept as clause boundaries for one
   step. **Negation words are kept** (`no`, `not`, `never`, `without` stay in the text), and the next three words are tagged (`no fever` -> `no neg_fever`) so that a negated symptom does not
   vote for that symptom. No stop-word removal, no stemming, no spelling correction. Missing or unusable input is flagged, never raised.
   *The training data holds no negated symptom* (its negations are `not improved`, `not sure what`, `nothing seems to help`), so what the model does with negation is a behaviour of the code
   that tests check, not an accuracy that was measured.
3. **Features** (`feature_extraction.py`): `TfidfVectorizer`, unigrams and bigrams, `min_df=2`, `max_features=20000`, sublinear term frequency, L2 norm, no stop words. The vocabulary is small
   (708 words in the dataset, 15,931 words and pairs in the vectoriser), so the cap does not bind. **Fit on training rows only**, in every cross-validation fold and for the final model.
4. **Split without leaks** (`data_preparation.py`): texts that appear under two categories (76 rows) are dropped. A row's *group* is its category plus its symptom phrase (the words that belong
   to few categories; wrapper words such as `patient`, `severe`, `days` are ignored). Whole groups go to one side. About 20% of each category's groups (at least one) form the test set; categories
   with fewer than three groups, or only one phrase, are used for training only and are not scored. Seed 42. Result: 62,773 development texts (420 groups), 11,800 test texts (92 groups).
5. **Train three separate pipelines** (`train_model.py`): Multinomial Naive Bayes, Logistic Regression, Linear SVM. Hyper-parameters (NB `alpha`, LR and SVM `C`) are chosen by grouped
   5-fold cross-validation on the development set only, by pooled out-of-fold macro-F1. **No class weights** (classes are balanced, max/min 1.04) and **no oversampling** (the limit is the number of
   independent phrases, which synthetic rows cannot add).
6. **Evaluate once on the test phrases**: accuracy, macro precision, recall and F1, per-category table with false positives and false negatives, confusion matrices, most frequent mistakes, and
   95% intervals that resample phrases (not texts). The random-row split is also run, **only** to show how much it flatters the models.
7. **Choose an abstention threshold** on the cross-validated development predictions (section 5).
8. **Save** with Joblib: the vectoriser, the label encoder, the three classifiers, the configuration, the training metadata, a results summary and a SHA-256 manifest. The saved classifiers are the ones
   trained on the development set (not refit on everything), so the files are exactly what the numbers describe.

## 4. Why these algorithms

- **Multinomial Naive Bayes**: the classic fast baseline for word-count text; TF-IDF values are non-negative, which is all it needs. Assumes independent words.
- **Logistic Regression**: the standard strong linear baseline for TF-IDF; gives a probability-like score; L2 regularised.
- **Linear SVM**: the other standard linear text classifier; often the best on sparse TF-IDF; no probability, so its decision margin is the score.

All three are linear models on the same features: they are interpretable and cheap, and with so few independent phrases a more complex model would only memorise. The comparison is meant to show
whether the choice of algorithm matters here. It matters little (the two best are level); the data is the limit.

## 5. How a prediction is made

`predict_symptom_category(text)` (`predict.py`) never raises. It does this, in order, and stops at the first reason to abstain:

1. `prepare_text`: invalid (missing, not text, empty, no letters, over 2,000 characters) -> **abstain: `invalid_input`**.
2. Load the model, but only after every file matches its SHA-256 in `manifest.json` -> else **abstain: `model_unavailable`**.
3. Vectorise with the saved TF-IDF. No word or pair in the vocabulary -> **abstain: `no_recognised_words`**.
4. Score every category. The score is the **top-class probability** for Naive Bayes and Logistic Regression, and the **margin** (best minus second-best decision value) for the SVM.
5. Score below the experimental threshold -> **abstain: `low_confidence`**. Otherwise answer with the category, the score, the top three candidates and the model name.

```json
{ "predicted_category": "cough", "model_name": "linear_svm", "model_status": "experimental", "abstained": false, "abstain_reason": null,
  "confidence": 2.3189, "confidence_type": "margin", "confidence_meaning": "... NOT the probability that a person has any condition ...",
  "threshold": 0.6288, "decision_info": { "negation_detected": false, "words_in_vocabulary": 3, "words_total": 6, "top_categories": [ {"category": "cough", "score": 1.3449}, "..." ] },
  "supported_categories": 105, "explanation": "Best match among the supported symptom categories. It is a statement about the wording of the text, not about any person's health.",
  "limitations": [ "..." ], "intended_use": "Experimental research component ...", "not_medical_advice": true, "emergency_check_required_first": true }
```

An abstained result has `predicted_category: null`, `confidence: null`, and a plain-language `explanation`; it does not offer a best guess.

**The threshold is experimental and was chosen like this:** on the *cross-validated development predictions* (phrases the model had not seen), take the threshold with the highest accuracy among answered
predictions **subject to answering at least 10% of inputs**. Without a coverage floor the "best" threshold would be a model that practically never answers. The 10% floor is the project author's
choice, not a clinical value, and the whole accuracy-versus-coverage curve is saved (`evaluation/results/ml/selective_curve_*.csv`). The test set did not influence it. Result for the saved SVM:
threshold 0.6288; on the test phrases it answers 36% of texts and agrees with the label for 71.6% of them (47.0% over all texts). A 90% agreement was not reachable at any threshold.
The score is **not** the probability that a person has a condition, and it is not calibrated.

## 6. How the emergency engine stays independent

Priority, always: **1. emergency safety engine -> 2. ML classification -> 3. general assistant and retrieval.**

- `backend/app/ml/` imports nothing from `backend/app/emergency`, the services (language model, retrieval), the API, hospital search or the web framework (an AST test parses every module).
- Nothing in `backend/app/emergency`, `backend/app/api`, `backend/app/services` or `main.py` imports the new `backend/app/ml` package (a test checks; the assistant's own import of the older top-level `ml/` package is a different package and is unchanged), so `/api/chat` and the emergency endpoint cannot be affected by it
  and are not modified. The emergency engine returns the same answers while the ML model runs (a test).
- Every ML result carries `emergency_check_required_first: true` and a limitation saying the result must never reassure anyone or suppress an alert.
- The model's categories include some that sound urgent (for example breathing, bleeding, fainting). A good score on them means the model recognised the dataset's wording; it is **not** emergency recognition,
  and the model was not evaluated for that. No emergency message is used anywhere to demonstrate the model.

**How it could be integrated later (not done in this phase, not recommended until the conditions below hold):**
1. The caller runs `detect_emergency(message)` first; if the risk is `emergency` or `needs_clarification`, the emergency path alone answers and the ML model is **not consulted** for that decision.
2. Only when the emergency engine returns `no_rule_matched` may the ML category be used, and only as a *non-diagnostic hint* (for example to pick which general-information page to retrieve), never shown as a finding about the person and never used to say nothing is wrong.
3. An abstained ML result must change nothing.
4. Before any of that: real, independently labelled symptom text; a clinician-reviewed category list; a re-run of this evaluation on that data; and a licence that permits the model's use.

## 7. Limitations and recommendations

**Limitations (all measured or verified, none hidden):**
- One synthetic dataset, 512 independent phrases; weak on new wording (47% on held-out phrases; 34 of 85 categories not recognised at all, 36 recognised almost fully); no real patient messages were available.
- Single label per text; no real negation understanding; English only; no spelling correction; `headache` and `head ache` are different features.
- Abstention is a confidence rule, not a detector of out-of-scope text: 6 of 35 non-medical or non-category probe sentences were answered (for example `what time does the library open` -> `open wound`).
- 20 categories cannot be scored on unseen wording; the label set overlaps (several breathing, pain, stomach and cold categories) and was not reviewed by a clinician.
- Source licence unstated (private study only): do not redistribute the data or the model files.
- Single seed and single test split; intervals are wide (macro-F1 35% to 50%).

**Recommendations:**
1. Do not connect this model to anything user-facing. Use it to learn the method.
2. Collect real, consented symptom descriptions with clinician-reviewed category labels; build the split by *person or conversation*, not by row.
3. Re-run `python -m backend.app.ml.train_model` and the report on that data; keep the phrase-held-out evaluation as the headline.
4. Add negated and multi-symptom examples to the labelled data before claiming anything about them.
5. Consider meaning-based features (sentence embeddings) only after the data exists; with 512 phrases they would also memorise.
6. Treat the older Phase 5 numbers (93.8% on 22 diseases) as unreliable for the same reasons given in the suitability document.

## 8. Reproduce

```bash
python scripts/reports/phase4_dataset_audit.py                 # suitability audit -> docs/ml/phase4_dataset_suitability.md (about 2 minutes)
python -m backend.app.ml.train_model                   # train, evaluate, save (about 30 minutes; --quick for a smoke test)
python -m backend.app.ml.evaluate_model                # reload the saved model and check it reproduces the saved test numbers
python scripts/reports/phase4_model_report.py                  # -> docs/ml/phase4_model_evaluation.md and figures
python -m pytest backend/tests/test_ml_model.py        # 85 tests
```

```python
from backend.app.ml.predict import predict_symptom_category
predict_symptom_category("I have been coughing a lot")["predicted_category"]     # 'cough'  (a statement about wording, not about a person)
```
