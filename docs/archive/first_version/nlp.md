> **Archived.** This page describes the first version of the project, which was removed on 2026-12-01. Paths, endpoints and commands here no longer exist.

# Phase 6: NLP

Code: `nlp/` (`text.py`, `lexicon.py`, `symptoms.py`, `keywords.py`, `intent.py`, `pipeline.py`).
Evaluate: `python scripts/eval_nlp.py` (writes `docs/archive/first_version/nlp_metrics.json`). Tests: `python -m pytest`.

```python
from nlp import analyze
r = analyze("I have had a fever and cough for 3 days, where is the nearest clinic in Mysore?", region="IN")
r.intent.primary     # 'symptom_report'      r.intent.secondary -> ['find_hospital', ...]
r.route              # 'assess_symptoms'     which module handles it next
r.symptoms.present   # ['cough', 'high_fever', 'mild_fever']   r.symptoms.duration -> 'for 3 days'
r.keywords, r.conditions, r.location_hint ('Mysore'), r.emergency (Phase 4 result), r.to_dict()
```

## Components

| Step | What it does |
|---|---|
| Preprocessing (`text.py`) | Lower-case, contraction expansion ("can't" -> "cannot"), symbol/emoji removal, regex tokenisation with character offsets, WordNet lemmatisation (stop-words left alone), NLTK stop-words |
| Symptom extraction (`symptoms.py`, `lexicon.py`) | Lexicon of 124 of the 131 dataset symptoms with everyday phrasings ("tummy ache", "throwing up", "pee burns"). Phrase matching on lemmas, tolerant of filler words ("pain in my chest", "very high fever"), reversed order only with a preposition. Fuzzy typo repair ("vomitting", "diarhea") applies only to tokens that are not real English words, so "ahead" never becomes "head". Negation / history / resolved handling is shared with the emergency detector. Also extracts duration ("for 3 days") and fever level from numbers ("39.5 C") |
| Keywords (`keywords.py`) | TF-IDF with IDF learned from 14k MedQuAD questions; phrases only from adjacent words ("high blood pressure", not "pressure treat") |
| Condition linking | Longest-match lookup of ~4,700 condition terms (MedQuAD focus terms, the 41 dataset diseases, WHO/NHS page titles) plus aliases ("high blood pressure" -> Hypertension). Phase 7 uses these to filter retrieval |
| Intent (`intent.py`) | Transparent cue scoring: `symptom_report`, `health_question`, `find_hospital`, `medication_question`, `smalltalk`, `other`. Several intents can fire (`secondary`) |
| Pipeline (`pipeline.py`) | Runs the Phase 4 emergency detector first; an emergency always overrides, but the best other intent is kept (e.g. "chest pain, nearest hospital?" -> emergency + find_hospital). Picks a `route` |

Routes: `emergency_alert`, `assess_symptoms` (>= 3 symptoms found), `ask_more_symptoms`, `answer_with_rag`, `hospital_locator`, `medication_safety_reply` (no dosing advice is given), `small_talk`, `out_of_scope`.

## Evaluation

**Intent, on real data** (no hand labelling needed):

| Test | Result |
|---|---|
| MedQuAD questions (4,000 sampled) | 99.9% classified `health_question` |
| Patient descriptions (1,060) | 98.9% `symptom_report` or `emergency` (172 of those are emergencies; 11 `other`) |
| 68 hand-written cases across all intents | 100%, but the cases are not independent: three failures were fixed after seeing them. Treat as a regression suite, not an accuracy estimate |

**Symptom extraction**, scored end to end: text -> extracted symptoms -> Phase 5 structured Naive Bayes, restricted to the 22 diagnoses of the free-text dataset. The structured model never saw this text. The lexicon was edited while looking at the *train* split only; the test split was not used for tuning.

| | Train (849) | Test (211) |
|---|---|---|
| Texts with at least one symptom found | 97.8% | 97.2% |
| Mean symptoms extracted per text | 3.5 | 3.3 |
| Top-1 / Top-3 diagnosis | 58.9% / 76.1% | **57.8% / 75.8%** |

Compare (test split): Phase 5 exact-phrase rule baseline 33%, TF-IDF Naive Bayes on the raw text **93.8%**.

- With >= 3 symptoms extracted (61% of texts) the chain reaches 70% top-1; with fewer, 39%. This confirms the 3-symptom gate used for the route.
- **Extraction + structured model is much weaker than the text model**, mostly because patients mention things outside the 131-symptom vocabulary (cloudy urine, tremors, trouble sleeping) and several diagnoses share symptoms (dengue/typhoid, ulcer/GERD).
- **Fusing both models gives no real gain:** weight chosen by cross-validation on train (0.1); test 93.8% -> 94.8% (2 of 211 texts, within noise). Not worth the added complexity.

**Design decision:** the text model ranks conditions. Extracted symptoms are used to show the user what was understood ("I understood: fever, cough for 3 days. Is that right?"), to ask for missing symptoms, and to feed a checklist UI through the structured model.

## Limitations (state these in the report)

- English only; lexicon is hand-written, so phrasing outside it is missed. Seven history/risk-factor columns (`family_history`, `coma`, `history_of_alcohol_consumption` ...) are deliberately not extracted.
- Plain "fever" is mapped to both `high_fever` and `mild_fever` (the dataset distinguishes them; patients rarely do). Numeric temperatures resolve it.
- Intent detection is rule-based, not learned. It is transparent and testable but will miss unusual wording. Sarcasm, multi-sentence mixed requests and non-health topics containing health words ("my head is in the clouds") are weak spots.
- Negation, history and typo handling are heuristics. Typo repair needs >= 5 letters and a close match to a lexicon word.
- Place extraction expects a capitalised name or a 6-digit PIN; lower-case "near koramangala" is missed. Phase 9 should geocode `location_hint` or use browser location.
