> **Archived.** This page describes the first version of the project, which was removed on 2026-12-01. Paths, endpoints and commands here no longer exist.

# Phase 5: Naive Bayes vs rule-based baseline

Reproduce: `python -m ml.training.train` (writes `ml/artifacts/*.joblib`, `docs/archive/first_version/ml_metrics.json`, `docs/figures/*.png`).
Inference API: `ml/predict.py`. Tests: `python -m pytest`.

## Models compared

| | Structured symptoms (131 symptoms, 41 diseases) | Free text (22 diagnoses) |
|---|---|---|
| **Naive Bayes** | Present-only Multinomial NB (and Bernoulli NB for comparison) | TF-IDF (1-2 grams) + Multinomial NB |
| **Rule-based baseline** | Profile matching: a disease's profile is the symptoms in >= 20% of its rows; best Jaccard overlap wins (threshold fixed, not tuned) | Exact (stemmed) phrase lookup of symptom names, then the same profile matching |
| **Chance** | Majority class | Majority class |

Smoothing (`alpha`) and text settings were tuned on training data only, by log-loss (honest probabilities), not accuracy.

## A. Structured symptoms

Held-out test (61 rows): Naive Bayes 100%, rule baseline 100%, majority 3.3%. **This test is saturated and
cannot separate the models**, because every row lists a disease's full symptom set. The informative test simulates a
real user who reports only *k* symptoms. Results: repeated 5-fold stratified CV (15 folds), top-1 / top-3 accuracy %:

| Symptoms reported | 1 | 2 | 3 | 5 | 8 | all |
|---|---|---|---|---|---|---|
| **Naive Bayes (present-only)** | 40.1 / 67.2 | **79.6 / 95.7** | **92.9 / 99.0** | **99.1 / 99.9** | 100 / 100 | 100 / 100 |
| Rule-based profile matching | **45.0 / 70.4** | 69.7 / 89.4 | 84.9 / 97.4 | 95.0 / 99.8 | 99.3 / 100 | 100 / 100 |
| Naive Bayes (Bernoulli) | 19.3 / 31.3 | 41.0 / 51.8 | 54.7 / 63.1 | 77.1 / 86.2 | 95.6 / 98.9 | 99.8 / 100 |
| Majority class | 3.3 / 6.6 | 3.3 / 6.6 | 3.3 / 6.6 | 3.3 / 6.6 | 3.3 / 6.6 | 3.3 / 6.6 |

![robustness](figures/structured_robustness.png)

**Findings**
1. **Present-only Naive Bayes is the best model from 2 symptoms up** (+10 points top-1 at 2 symptoms, +8 at 3). The rule baseline is slightly better with a single symptom (45% vs 40%).
2. **Bernoulli NB is much worse with few symptoms.** It treats every unmentioned symptom as "patient does not have it", which is wrong in a chat where users mention only a few. This is why the app uses the present-only variant. The variant choice was made after seeing these CV results, so the numbers are slightly optimistic for it; the gap is large enough that it does not change the conclusion.
3. **Calibration.** The present-only model's confidence tracks accuracy: at 3 symptoms mean confidence 0.917 vs accuracy 0.929 (ECE 0.049); at 1 symptom 0.45 vs 0.40. The rule baseline's scores are not probabilities (mean confidence ~0.33 at 100% accuracy). So "low confidence" flags in the app are meaningful.
4. **Hardest diseases with 3 symptoms** (recall): Hepatitis D 57%, Hepatitis A 67%, Hepatitis E 70%, Common Cold 78%, Hepatitis B 78%. The hepatitis types share almost the same symptoms.
5. Chosen `alpha` = 0.0001 (edge of the search grid in every fold): the synthetic data wants almost no smoothing. Do not expect that on real data.

## B. Free-text symptoms (held-out test, n = 211, used once)

| Model | Top-1 (95% bootstrap CI) | Top-3 | Macro-F1 |
|---|---|---|---|
| **TF-IDF + Naive Bayes** | **93.8% (90.5 - 96.7)** | 100% | 0.94 |
| Rule-based phrase matching | 33.2% (26.5 - 39.8) | 46.0% | 0.30 |
| Majority class | 4.7% | 14.2% | 0.00 |

![text](figures/text_model_comparison.png)

- NB calibration: ECE 0.019 (mean confidence 0.951 vs accuracy 0.938).
- The rule baseline finds at least one known symptom phrase in only 63% of texts, and is right 50% of the time when it does. Patients rarely use exact symptom wording ("pain behind my eyes" vs `pain_behind_the_eyes`), which is the practical case for learning from text.
- Main confusions: peptic ulcer predicted as GERD (3), dengue as typhoid (2). Both pairs have overlapping symptoms.

![confusion](figures/text_confusion_matrix.png)

## How the app should use the models

- Show the top 3 possible conditions with probabilities, never a single "diagnosis".
- `low_confidence` is set when fewer than 3 symptoms are known or top probability < 0.60 (structured) / 0.50 (text). The UI should then ask for more symptoms. Example: "my head hurts" returns Common Cold 0.37, flagged low-confidence.
- Emergency detection (Phase 4) runs first and overrides the model.

## Limitations (state these in the report)

- **The data is synthetic-looking** (each disease had exactly 120 rows, 304 unique). The structured model learns each disease's symptom list, not real clinical patterns. Numbers show the method works, not clinical accuracy.
- **The text dataset is LLM-style generated patient language** (`gretelai/symptom_to_diagnosis`), cleaner than real messages. Expect lower accuracy on real users.
- **Dropout simulation uses random symptom subsets**, while real users report their most noticeable symptoms first (likely easier or harder, unknown).
- The models cover only 41 / 22 conditions. A person with any other condition will still get a match from those lists, so the "not a diagnosis" note and low-confidence flag are essential.
- Naive Bayes assumes symptoms are independent given the disease; this is false, but works for ranking.
