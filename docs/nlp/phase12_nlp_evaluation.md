# Phase 12: NLP evaluation

The Phase 5 pipeline (`backend/app/nlp/`) is **rule-based** (lexicons, patterns, a WordNet lemmatiser, a rule-based intent classifier); nothing is learned. It reads the **original** message (the emergency engine has already read the same text first) and reports symptoms with their status (affirmed, negated, uncertain), duration, severity, body parts, entities and an intent, or says it did not understand. Nothing here is clinical accuracy.

Two things are reported separately: (1) the **earlier Phase 5 evaluation**, which this phase did not repeat; (2) **Phase 12 probes**, written before they were run (`evaluation/cases/phase12_cases.py`) and run once by `python scripts/eval_phase12.py nlp` on 2026-11-20. Failures are reported; the expectations were not changed after the run and the pipeline was not changed to pass them.

## 1. Earlier evidence (Phase 5, kept as it was)

| Evidence | Result | Caveat |
|---|---|---|
| Unit tests | 167 passed (and still passing in the Phase 12 full run) | test the code, not language coverage |
| Labelled set (130 messages), written by the same person as the rules | 130 of 130 after fixes; **122 of 130 on the first run** (the first-run record is kept in `evaluation/results/nlp/`) | not independent: the labels were corrected after seeing results |
| **Held-out set (44 messages), written after the rules and run once** | **37 of 44 (84%)**; the failures were deliberately **not** fixed | the honest estimate; one author, small |
| MedQuAD questions (14,979), the data supplies the label | 86.4% judged as `medical_question`, 13.6% `unknown` (2,033), 0.95 ms per message | measures coverage of question wording, not meaning |
| Robustness inputs (510) | 0 exceptions; 6 reported as unprocessable | |

The 7 held-out failures show where the rules end: "No vomiting or diarrhoea, just nausea." (negation list with "just"), "I feel dizzy when I stand up.", "Why is my urine dark?", "I have dark urine and yellowish skin.", "I am worried about my heart." (body part), "My vision is blurry.", and "Do you know how to treat a burn?".

## 2. Phase 12 probes (21)

**19 passed, 2 failed.**

| Probe | Message (abbreviated) | Result |
|---|---|---|
| Normalisation (case, spacing, punctuation) | `I HAVE   A   HEADACHE!!!` | pass: headache affirmed |
| Tokenisation / inflection | `I'm having headaches and I keep coughing.` | pass: headache, cough |
| Multiple symptoms and a duration | `... a headache, fever, sore throat and a cough for 3 days.` | pass: 4 symptoms and the duration |
| Negation of one of two symptoms | `I have a fever but no cough.` | pass: fever affirmed, cough negated |
| Negation of the only symptom | `I don't have a headache.` | pass: headache negated, nothing affirmed (so no symptom report is acted on) |
| Severity entity | `I have a severe headache.` | pass |
| Duration entity | `I have had a cough since yesterday.` | pass |
| **Misspelling** | `I have a hedache and a feever.` | **FAIL**: headache found; **fever missed** ("feever") |
| **Misspelling** | `I have a coff and sore throte.` | **FAIL**: **nothing found** |
| Intents (6) | medical question, symptom report, hospital search, appointment, greeting, emergency-help request | pass: all six correct |
| Unknown input | `asdf qwer zxcv` | pass: `unknown`, asks for clarification |
| Non-English input | Hindi: "I have a headache" | pass: no crash; `unknown` (English only, as documented) |
| Empty input; whitespace only | `""`, `"   \n\t "` | pass: reported as an error (`empty`), no crash |
| Very long input | the same sentence repeated, 57,000 characters | pass: refused with the error `too_long` (the limit is 5,000 characters), no crash, in under 3 s; not processed further |
| Control characters | `I have a headache\x00\x01\x02 and fever` | pass: headache and fever found |

## 3. What the failures mean

- **Misspellings are only handled for a short list of known variants** (`vomitting`, `diarhea`, ...). "hedache" worked (it is one of the listed variants); "feever", "fevar", "coff" and "throte" did not. This is by design: guessing at unknown words risks turning a harmless word into a symptom. The consequence is **under-detection**, not false detection: a misspelt symptom is absent from the symptom list, and it is **not always reported either**: in the probes only "sore throte" (a phrase after a complaint cue word, "sore") appeared in `unmatched_phrases`; "feever" and "coff" left no trace. The message may then be answered with a request for clarification. **This never affects emergency detection**, which reads the original text with its own normalisation (the Phase 3 engine handles its own spelling variants; its paraphrase gaps are measured in the emergency section of the integration report).
- **A message with only a misspelt symptom** is therefore treated as having no symptom; the orchestrator then asks the person to say more (it does not call the ML model or retrieval for it).

## 4. Limits

- English only; no semantic understanding; negation by patterns within a window of words; hedges and uncertainty by word lists.
- Symptom vocabulary: 208 symptom entries and 277 condition names from the Phase 2 data, so symptoms outside the vocabulary are not extracted.
- The probes are 21 sentences by one author. They show specific behaviours, not a rate.
- Performance: 0.27 ms median per message (300 runs; see the performance report).

## 5. Reproduce

```bash
python -m pytest backend/tests/test_nlp_pipeline.py        # 167 tests
python scripts/eval_phase12.py nlp                         # the 21 probes; results in evaluation/results/system/phase12_results.json
python scripts/evaluate/eval_phase5_nlp.py                          # regenerates docs/nlp/phase5_nlp_evaluation.md (it OVERWRITES that Phase 5 document; not run in Phase 12)
```
