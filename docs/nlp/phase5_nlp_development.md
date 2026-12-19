# Phase 5: natural language processing

> **Educational prototype.** The NLP pipeline turns a user's message into a structured, explainable representation (intent, symptoms with negation, entities, what could not be understood). It is rule-based,
> does not diagnose, advise or assess risk, and is **independent of the Phase 3 emergency engine, which always reads the original message first and keeps priority.** Nothing here has been reviewed by a clinician.

Companion document: [phase5_nlp_evaluation.md](phase5_nlp_evaluation.md) (tests, labelled sets, data-labelled checks, limits). Raw results: `evaluation/results/nlp/`.

## 1. What was built

| Part | File (`backend/app/nlp/` unless stated) |
|---|---|
| Preprocessing: normalise, tokenise with offsets, lemmatise, selective stop-words, spelling variants | `text_preprocessing.py` |
| Symptom and condition vocabulary from the Phase 2 data (read-only) | `vocabulary.py` |
| Author-written word lists (body parts, severity words, complaint cues, hedges, spelling variants) | `lexicons.py` |
| Symptom phrase extraction | `symptom_extractor.py` |
| Negation detection (separate module) | `negation_detector.py` |
| Entity extraction: severity, duration, body parts, age, location | `entity_extractor.py` |
| Intent classification (rules, explainable) | `intent_classifier.py` |
| The pipeline: `process_user_message(message) -> dict` | `nlp_pipeline.py` |
| API: `POST /api/nlp/process` (registered in `backend/app/main.py`, which also warms the vocabulary at start-up) | `backend/app/api/nlp_routes.py` |
| Tests (167) | `backend/tests/test_nlp_pipeline.py` |
| Evaluation and its report | `scripts/evaluate/eval_phase5_nlp.py`, `evaluation/cases/phase5_nlp_cases.py` -> `docs/nlp/phase5_nlp_evaluation.md`, `evaluation/results/nlp/` |

The route lives in `backend/app/api/` (where `routes.py` and `emergency_routes.py` already are) rather than a new `routes/` folder, to follow the existing structure.

**Not touched:** the React frontend and chatbot UI, `/api/chat`, the Phase 3 emergency rules, the Phase 4 trained models (a test verifies their SHA-256 manifest still matches), the raw and processed datasets (a test checks that reading the vocabulary leaves their files unchanged), and the older top-level `nlp/` package.

### Reuse of what already existed

The project already has a first-build `nlp/` package (lexicon of 124 hand-written symptom phrasings, keyword extraction, six intents), used by `/api/chat` through `backend/app/services/assistant.py`.
I inspected it and **did not import it**, for three reasons: it imports the older emergency detector's private functions and tries to download NLTK data at import time (so it cannot be independent of the emergency
code, which Phase 5 requires), its vocabulary is the first build's own lexicon rather than the Phase 2 data, and it has different intents. What is shared is the dependency (NLTK's WordNet lemmatiser, which the project already
uses) and the same overall approach. The Phase 5 preprocessing downloads nothing and falls back to deterministic rules if the WordNet data is missing. The old package keeps serving the chat unchanged; consolidating the
two is a separate decision (section 9).

## 2. How the system understands a message

```
original message ──────────────────────────────────────────► Phase 3 emergency engine (reads the ORIGINAL text, first, always)
      │
      └─► prepare_message ─► extract_symptoms ─► detect_negation ─► extract_entities ─► classify_intent ─► structured dict
          (tokens + offsets)   (Phase 2 vocabulary)  (per phrase)        (severity, duration,     (readable rules)
                                                                           body parts, age, place)
```

1. **Validate and preserve.** `None`, non-text, empty, over 5,000 characters, or no letters/digits give `success: false` and an error code, never an exception. The original text is kept exactly and every token carries
   character offsets into it, so any matched phrase can be quoted as the user wrote it.
2. **Normalise and tokenise.** Lower-case, contractions expanded (`don't` -> `do not`, `can't` -> `cannot`), apostrophes and spacing regularised, punctuation kept as tokens (negation scope needs it), a short list of
   unambiguous spelling variants (`vomitting`, `diarhea` ...), lemmas (`headaches` -> `headache`, `hurting` -> `hurt`). **Stop-words are flagged, not deleted**, and a protected set is never treated as droppable:
   negations (`no`, `not`, `never`, `without`, `neither`, `nor`, `none`, `nothing`, `cannot`), degree and quantity words, and the prepositions that place or time a symptom (`in`, `behind`, `since`, `for`).
3. **Find symptoms** (section 3), 4. **decide negation** (section 4), 5. **extract entities** (section 5), 6. **classify intent** (section 6), 7. **assemble the output** (section 7) with everything that was not understood.

The pipeline answers in about a millisecond per message after a one-off start-up of about 1.5 seconds (the vocabulary and the lemmatiser load; the app does this in the background at start-up).

## 3. How symptoms are extracted

**The vocabulary is the Phase 2 data and nothing else** (`vocabulary.py`): the 131 symptom names of the Kaggle catalogue (122 used) and the 105 symptom labels of the augmented set, merged where they name the same thing
(208 symptom entries, 19 in both sources), plus 277 disease names from the Phase 2 disease-labelled sets, which are reported separately as `conditions_mentioned` and **never as symptoms**.
Nine catalogue names are **not used**, each with its reason recorded: `extra_marital_contacts` (a risk factor, per the Phase 2 review note), `family_history`, `history_of_alcohol_consumption`, `receiving_blood_transfusion`,
`receiving_unsterile_injections` (history items), `coma` (a clinical state), and `toxic_look_typhos`, `dischromic_patches`, `scurring` (labels Phase 2 flagged as unclear). The ~500 synonym phrases found inside the augmented texts
(for example "rhinovirus" for "cold symptoms") are **not** used as aliases: they are a generator's equivalences, not verified ones (a test checks this).

Matching (`symptom_extractor.py`), in this order:
1. **Exact vocabulary match on lemmas, longest first**, in two passes (names of two or more words, then single words, with the patterns between them): `sore throat` is one match, `headaches`, `Head ache` and `headache`
   are the same entry, and **different symptoms are never merged** (`fever and cough` is two; `stomach pain`, `stomach ache`, `belly pain` and `abdominal pain` stay four separate entries).
2. **Four transparent patterns**, used only when the result is an entry that exists in the vocabulary, and labelled as patterns (`match_type`, `exact_wording: false`):
   `my stomach has been hurting` -> `stomach pain` (alternatives listed: `stomach ache`); `pain in my chest` -> `chest pain`; `my legs are swollen` -> `swollen legs`; `my eyes are red` -> `red eyes`.
   They say nothing about whether "hurting" and "pain" mean the same thing medically; they only connect wording to an entry that is there.
3. **Derived forms** from a short list (`nauseous` -> `nausea`, `dizzy` -> `dizziness`), flagged `derived_form`.

The **original phrase** is the user's own words, cut from the original message. **Uncertain** statements (`maybe`, `I think`, `not sure if`) are kept and flagged `uncertain`.
**What cannot be matched is reported, not forced:** a complaint word with no vocabulary entry (`my toe hurts`, `trouble sleeping`, `I feel weak`, `short of breath`, `throwing up`) goes to `unmatched_phrases`, and a vague complaint
with no symptom named (`I feel unwell`, `something is wrong`, `I'm not feeling well`) is reported as `vague_complaint`. Neither becomes a symptom. **Coverage limits are documented**
(`phase5_nlp_evaluation.md`, section 4): in the patient-style texts of the Phase 2 sets the most frequent unmatched phrases are `weak`, `pain`, `tired`, `exhausted`, `painful`, `trouble breathing`, `feeling really sick`, so in those texts the pipeline asks for clarification about 70% of the time (2,211 of 3,173), because real wording outruns the Phase 2 vocabulary.

## 4. How negation is handled

`negation_detector.py` is separate and tested on its own. It describes which extracted phrases the user said they do **not** have; it never decides anything about emergencies.

- **Cues:** `no`, `not` (also from `don't`, `haven't`), `never`, `without`, `neither`, `nor`, `none`, `nothing`, `denies`, `free of`, `absence of`, `lack of`. **Not cues:** `cannot` and `unable` (an inability such as
  "cannot sleep" is the symptom), `no` before a comma or at the end ("No, I have a headache"), `no one / no matter`, `not sure`, `not only`, `not bad / severe / serious`, and `not` before know, understand, remember, think
  ("I do not know why I have a headache" negates the knowing).
- **Scope:** from the cue to the first terminator: a sentence or clause mark, a contrast word (`but`, `however`, `although`), a new clause (`and I have`, `, she has`), a new verb of having (`and have a cough`), or ten tokens.
  `I have fever but no cough` -> fever affirmed, cough negated. `I do not have a fever and I have a cough` -> fever negated, cough affirmed.
- **Lists:** `or`, `nor` and commas carry the negation (`No headache, fever or chills`: all three negated; `I have no fever, cough and headache`: all three). A **bare `and`** (`no fever and cough`) is **ambiguous**:
  the second item gets `status: "ambiguous"`, `negated: false` (the cautious reading), and clarification is requested. Double negation (`not without fever`) is ambiguous too.
- **Result per phrase:** `{"negated": true, "negation": {"cue": "not", "original_phrase": "do not have a headache", ...}}`, with the user's words from the auxiliary (`do not have a headache`) or the cue (`never experienced fever`,
  `without chest pain`) to the end of the phrase.
- **Limits:** no sarcasm, no negated questions, no ellipsis (`I do not, but my mother does`), no denial after the phrase except a few forms (`headache is absent`). A negation also removes a severity word inside the negated phrase
  from `entities.severity` (`I do not have severe pain`), keeping it in `entity_details`.

**Relation to Phase 3:** the emergency engine has its own, independent negation and context handling, and **that is the only one that counts for emergency decisions.** Example (tested): for `I do not have chest pain but I cannot breathe`
the NLP part reports `chest pain` negated, and the emergency engine, reading the same original text with its own rules, returns an emergency for the breathing problem. Neither changes the other.

## 5. Entities

`severity` (as written: `severe`, `mild`, `unbearable`; never converted to a number; `not bad` is not reported; a question such as `Is a headache serious?` asks, it does not state), `duration` (`two days`, `since yesterday`,
`the past week`, `two days ago`, `all night`; parsed value only when the quantity is a number or number word, `a few days` is approximate and has none), `body_parts` (from the text when a determiner, modifier or complaint word is
beside it, so "come back" is not a body part, and from a symptom's own name: `headache` -> `head`), `age` (only an explicit statement: `25 years old`, `age 34`, `I'm 25 and ...`; 0 to 120; the **age of another person**
(`my 5 year old son`) stays in `entity_details.age` with `refers_to: "other"` and is not reported as the user's `age`; months or weeks are not years), and `location` (`near me`, a 6-digit postal code beside `pin` or a place word, and
place names from the Phase 2 hospital data after a place word, so `in mysore` works without a capital letter).

**Nothing is inferred:** a missing age, duration, severity or place stays empty. **Not extracted, by design:** names, phone numbers, e-mail addresses, street addresses, gender, occupation, identity numbers (a test feeds a message full of them).

## 6. How intent is identified

Seven intents: `symptom_report`, `medical_question`, `hospital_search`, `emergency_help`, `appointment_request`, `general_conversation`, `unknown`. **No model and no training data**: the project has no labelled intent dataset and none
was invented. Readable rules (`intent_classifier.py`) look at each clause for cues; the message's intent is chosen by a fixed precedence,
`emergency_help > appointment_request > hospital_search > symptom_report > medical_question > general_conversation`, and the other nominated intents are listed as `secondary_intents`. Every result carries its `evidence` (the cues).

- `emergency_help` is **an explicit request** ("call an ambulance", "I need emergency help now", "this is an emergency"), not a question about emergencies ("what is an emergency?" is not a request).
- `symptom_report` is a **statement** with a symptom, an unmatched complaint or a vague complaint. A negated symptom is still a report (`symptom_status: "only_negated"`). A symptom inside a question is flagged `in_question`.
- `medical_question` is a question or information request about a health topic (a symptom, condition, general health word, or a health question frame such as "symptoms of", "outlook for", "side effects of").
- A **weak cue** (a bare `help`, `doctor`) gives `unknown` with `ambiguous: true` and the candidates listed; nothing is forced. `unknown` always sets `requires_clarification`.
- **`confidence` is always `null`.** Nothing here is calibrated, and none is invented.

## 7. The structured output

```json
{ "success": true, "original_text": "I have fever but no cough, and my stomach has been hurting for two days.",
  "intent": "symptom_report", "intent_details": {"secondary_intents": [], "ambiguous": false, "candidates": [], "method": "rule_based", "reason": "cue found", "evidence": ["..."]},
  "symptoms": [
    {"name": "fever",  "original_phrase": "fever", "negated": false, "status": "affirmed", "negation": null, "uncertain": false, "match_type": "vocabulary"},
    {"name": "cough",  "original_phrase": "cough", "negated": true,  "status": "negated",
     "negation": {"cue": "no", "original_phrase": "no cough", "reason": null}, "uncertain": false, "match_type": "vocabulary"},
    {"name": "stomach pain", "original_phrase": "stomach has been hurting", "negated": false, "status": "affirmed", "match_type": "body_part_pattern"} ],
  "conditions_mentioned": [], "unmatched_phrases": [],
  "entities": {"severity": [], "duration": ["two days"], "body_parts": ["stomach"], "age": null, "location": [], "negated_symptoms": ["cough"]},
  "entity_details": {"...": "offsets, parsed values, who an age refers to"},
  "symptom_status": "affirmed", "confidence": null, "requires_clarification": false, "clarification_reasons": [], "clarification_prompt": null,
  "emergency_note": "This is not an emergency assessment. ...", "warnings": [], "pipeline_version": "phase5-0.1" }
```

`requires_clarification` is true when the intent is `unknown`, a non-negated phrase could not be matched, a complaint is vague, or a negation is ambiguous; `clarification_reasons` says which and `clarification_prompt` is a
short neutral question (never advice). A failed message returns the same keys, empty, with `success: false` and `error: {code, message}`.

## 8. How emergency detection keeps priority

1. **Order.** The ORIGINAL message goes to the Phase 3 engine first (`message_for_emergency_engine()` returns it unchanged, and a test pins that, including for odd spacing, case and curly quotes). Only then does the NLP run.
2. **Independence.** `backend/app/nlp` imports nothing from the emergency engine, the ML package, the services (language model, retrieval), hospital search or the web framework (an AST test parses every module). Nothing in
   `backend/app/emergency`, `backend/app/ml`, the services, `/api/chat` or `schemas.py` imports it. The NLP cannot call, alter, suppress or soften the emergency engine.
3. **The route** (`POST /api/nlp/process`) composes them in that order and returns **both**: the NLP fields, and `emergency_check` (the Phase 3 result: `risk_level`, `emergency_detected`, `message`, the verified emergency
   numbers ...) plus `priority`. A client must show an alert whenever `emergency_check.risk_level == "emergency"`, whatever the intent or symptoms say. Tests: NLP negation does not override the engine; an intent such as a
   greeting or a hospital search does not suppress an alert; the engine's answer is identical before and after the NLP runs; the emergency result is still returned if the NLP fails; if the engine itself is down the route
   answers **503** with the engine's fail-safe text; an emergency result is never rate-limited; the message text is never logged.
4. **`emergency_help` is not an emergency decision.** It only records that the user *asked* for help. The route then adds a `safety_notice` with the verified emergency numbers from the Phase 3 contact file; it never says
   the NLP can call anyone.
5. **ML output** (Phase 4) is not used here at all and can never suppress an alert.

### How it would be integrated into `/api/chat` later (not done: this phase was told not to change it)

1. `detect_emergency(original)`. If `emergency` -> the emergency path alone answers. If `needs_clarification` -> ask its question. Only on `no_rule_matched` go on.
2. `process_user_message(original)`; then by intent: `symptom_report` -> (optionally) the Phase 4 model as a non-diagnostic hint when it does not abstain, and retrieval for general information; `medical_question` -> retrieval;
   `hospital_search` -> the locator using `entities.location`; `appointment_request` -> say that booking is not supported; `emergency_help` -> show the verified numbers; `general_conversation` -> small talk; `unknown` ->
   `clarification_prompt`.
3. The existing `nlp/` package is what the chat uses today. Replacing it means re-running the chat and frontend-contract tests against the new structure, so it needs its own approval and plan.

## 9. Limitations (full list and numbers in the evaluation)

- English only; the vocabulary is the Phase 2 data, so everyday wording outside it is missed or reported as unmatched (`tired`, `weak`, `tummy ache`, `hard to breathe`, `I have a cold`). Patterns only reach entries that exist.
- One entry per phrase; elliptical lists are handled for one pattern only; word-order variants the patterns do not cover (`my urine is dark`) are missed; two vocabulary entries can cover one idea (`feeling dizzy` and `dizziness`) and are never merged.
- Negation: no sarcasm, negated questions or ellipsis; a negation continues across a comma and a word like `just` (`no vomiting or diarrhoea, just nausea` -> nausea ambiguous); `no fever and cough` is ambiguous by design.
- Intent: keyword and phrase rules; unusual wording, sarcasm and mixed requests in one sentence can be missed; a statement with a health word but no symptom (`my blood pressure is high`) is `unknown`; an unmatched complaint word
  inside a question still asks for clarification.
- The evaluation labels are single-author and small. The held-out set agreed fully for 37 of 44 messages (the first run of the main set: 122 of 130, before fixes). No precision, recall or F1 is claimed, and nothing here is clinical accuracy.
- Names, phone numbers and addresses are deliberately not extracted, so they are also not redacted from `original_text` and `normalized_text`, which are returned as given: do not store them without deciding how.

## 10. Run it

```bash
# backend (project root, with the project's virtual environment)
.venv/Scripts/python.exe -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000 --no-access-log

# try the endpoint
curl -s -X POST http://127.0.0.1:8000/api/nlp/process -H "Content-Type: application/json" -d '{"message": "I have severe headaches since yesterday"}'

# Phase 5 tests, the neighbouring phases, and the whole suite
.venv/Scripts/python.exe -m pytest backend/tests/test_nlp_pipeline.py
.venv/Scripts/python.exe -m pytest

# regenerate the evaluation and docs/nlp/phase5_nlp_evaluation.md
.venv/Scripts/python.exe scripts/evaluate/eval_phase5_nlp.py
```

```python
from backend.app.nlp.nlp_pipeline import process_user_message
process_user_message("I have fever but no cough")["symptoms"]
```
