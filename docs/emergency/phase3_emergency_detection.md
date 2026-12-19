# Phase 3: rule-based emergency detection

> **Educational prototype.** This engine matches words against a short list of rules written by the project author. It has **not** been clinically validated or reviewed by a clinician, it cannot
> diagnose, and it **can miss emergencies**. It is not a medical device and must not be used to decide whether to seek care. If anyone may be in danger, call emergency services.

This document explains what Phase 3 built, how it decides, what it cannot do, and how to run it. Companion documents:
[docs/emergency/emergency_rule_inventory.md](emergency_rule_inventory.md) (every rule and its source) and [docs/emergency/phase3_test_report.md](phase3_test_report.md) (tests and evaluation).

## 1. What was built

| Part | File |
|---|---|
| Rule engine, `detect_emergency(user_message) -> dict` | `backend/app/emergency/emergency_detector.py` |
| Rule definitions, the loader, the link to the Phase 2 dataset | `backend/app/emergency/emergency_rules.py` |
| Text preprocessing | `backend/app/emergency/text_preprocessor.py` |
| Negation and context handling | `backend/app/emergency/context_handler.py` |
| Response wording and result building | `backend/app/emergency/emergency_responses.py` |
| Emergency numbers for India (configuration) | `backend/app/emergency/emergency_contacts.json` |
| API: `POST /api/emergency/detect`, `GET /api/emergency/rules` | `backend/app/api/emergency_routes.py` (registered in `backend/app/main.py`) |
| Unit tests (213) | `backend/tests/test_emergency_detector.py` |
| Labelled messages, evaluation, report and inventory generators | `evaluation/cases/phase3_cases.py`, `scripts/evaluate/eval_phase3_emergency.py`, `scripts/reports/build_emergency_inventory.py` |

Not touched: the React frontend, the chatbot UI, `data/raw`, the Phase 1 and Phase 2 scripts and the Phase 2 outputs (the 168 entries are all still `needs_review`; a test checks this).

## 2. Priority: the emergency check comes first and nothing can override it

The engine imports nothing from the language-model, retrieval (RAG), machine-learning or hospital code (a test parses every module's imports to prove it). It reads one local JSON file at start-up
and does a few regular-expression passes: under a millisecond per message on the development machine, no network, no model. Consequences:

```
user message
    |
    +--> POST /api/emergency/detect  --> rule engine only --> result in milliseconds
    |         (never calls the assistant, the language model, retrieval or hospital search;
    |          an emergency result is never rate-limited; if the engine itself fails -> 503 + safety text)
    |
    +--> (after, or alongside but never ahead of the alert)  POST /api/chat   --> language model + retrieval
    +--> (a separate step, only if the person wants it)       POST /api/hospitals/nearby
```

- **A client shows the alert as soon as `result.risk_level == "emergency"`**, without waiting for the chat reply, and does not let a chat reply replace it. Hospital search is a separate call.
- The route test replaces the assistant with an object that fails if touched, and the emergency route still answers: the chatbot cannot delay or override it.
- **What was NOT changed:** `/api/chat` and the React page. The chat already runs the older, broader engine (`emergency/`, 25 categories) *before* the language model, so a chat user is already
  protected. The new engine is an additional, narrower, auditable one with its own endpoint. Calling it from the chat path as a second, earlier check would be a change of a few lines in
  `backend/app/services` and is left for you to decide, because this phase was told not to alter the chatbot.

## 3. How detection works

`detect_emergency(message)` never raises. In order:

1. **Preprocess** (`text_preprocessor.prepare`). Check the input (None, not text, empty, longer than 5,000 characters, no letters: each returns a flagged result, never an error). Keep the original.
   Lower-case; normalise unicode spaces and curly quotes; expand contractions (`can't` -> `cannot`, `don't` -> `do not`); fix a **short list of unambiguous typos** (`unconcious`, `bleading`, ...; no
   guessing by similarity, because a wrong guess could change the medical meaning); normalise a few same-meaning variants (`difficulty in breathing` -> `difficulty breathing`). Medical words and
   negations (`not`, `no`, `cannot`) are never removed. Then split into **clauses**: sentences, the two halves of `X but Y`, and `X, I Y` / `X and I Y`.
2. **Match** every *enabled* rule's phrases against each clause (section 4).
3. **Read the context** of each match (section 5) and decide what to do with it.
4. **Combine.** The most serious decision anywhere in the message wins: any emergency -> `emergency`; otherwise any question -> `needs_clarification`; otherwise `no_rule_matched`.
5. **Build the answer** (section 7), with the matched rule ids, the source references and the verified emergency numbers.

## 4. How rules match

- A rule has: `rule_id`, `category`, `warning_sign`, phrases (regular expressions with a readable label), `source` / `source_url` / `source_guidance` (copied from the dataset, verbatim),
  `verification_status`, `rule_status`, `enabled`. See [the inventory](emergency_rule_inventory.md).
- Matching is by **phrase**, not by single keyword: `chest pain`, `cannot breathe`, `face drooping`, `will not stop bleeding`. The word `pain` or `blood` alone matches nothing.
- Each phrase has a **level**: `emergency` (can raise an emergency) or `clarify` (can only ask a question). For example `short of breath` and `I fainted` only ask, because they are common and not
  always urgent; `cannot breathe` and `unconscious` can alert.
- The six required categories are rules EMG001 to EMG006: breathing, chest pain, stroke, unconsciousness, severe bleeding, severe allergic reaction. AMB001 recognises vague statements
  (`I feel something is wrong`) so they are asked about instead of ignored; it can never raise an emergency.
- Each rule is **bound to the Phase 2 entries** it was derived from (for example EMG001 to `ews-0003`, `ews-0095` ...). When the rules load, the code checks that each entry exists and that its
  wording starts as the rule expects; if the dataset changes, loading **fails loudly** instead of quietly pointing at the wrong source.
- Three rules deserve a note. EMG005 (severe bleeding) has the **weakest source support** (one MedlinePlus sentence and one NHS nosebleed item), so it most needs clinician review. EMG002 treats
  *any current* chest pain as an emergency on purpose (over-triage), because a keyword engine cannot tell the described kinds apart. The phrases people type are the project's own wording, not
  the dataset's, and no clinician reviewed them.

### Decision for one match (first line that applies)

| Context found in the clause | Decision | Why |
|---|---|---|
| clear negation (`I do not have chest pain`) | set aside, **reported** in `set_aside_matches` | the person denied it; but this is never called safe |
| negation separated by `and` (`no fever and chest pain`) | ask | the "no" may not cover the second item |
| asks what to do (`what should I do if someone is unconscious`) | ask | may be a live situation |
| future worry (`worried about developing ...`, `risk of ...`) | set aside, reported | not a current symptom |
| general question (`What is chest pain?`) | set aside, reported | not a report |
| long ago (`5 years ago`, `history of`) | set aside, reported | history |
| recent or unspecified past, or resolved (`yesterday`, `had ...`, `went away`) | ask | is it happening now? |
| a `clarify`-level phrase (vague or less specific) | ask | |
| `slight` / `mild` directly before the phrase | ask | |
| anything else, **including another person's current symptom and uncertain wording** (`I think I am having a stroke`) | **emergency** | see below |

## 5. Negation and context handling

This is the part the task called extremely important, and the design principle is: **when the text is unclear, ask or alert; never conclude that someone is fine.**

- **A negation counts only if it is within 5 words before the phrase, in the same clause, with no `but`, `however`, `and I ...` between.** So `I do not have chest pain but I cannot breathe`
  is two clauses: the first is set aside, the second is an **emergency**. A negation in one clause can never suppress an emergency in another (tested with several sentences).
- `not sure`, `no longer`, `not only` are not negations. `no fever, no cough, no chest pain` is a list: each item is negated.
- **A negation is not proof of safety.** The reply to `I do not have chest pain` says the phrase was not treated as a warning sign, that this cannot be confirmed from text alone, and still shows the
  emergency-help line. The negated phrase is listed in `set_aside_matches` so nothing is silently dropped.
- **Who:** the nearest subject word decides (`my father`, `she`, `someone` -> another person). A third person's *current* symptom is an emergency; the wording changes to "the person you describe".
- **When:** `now`, `still`, `an hour ago`, `today` anywhere in the clause make it current. `yesterday`, `last week`, `had ...` make it a question (`is it happening now, or has it come back?`). Only
  clearly remote history (`5 years ago`, `used to`, `history of`) is set aside, and the time cue must sit next to the phrase.
- **Uncertain** (`I think I am having a stroke`, `could this be a heart attack?`) does **not** lower the response. The sources themselves say to call when you only suspect it (NHS stroke box,
  ews-0018; MedlinePlus heart attack, ews-0108: "even if you are not sure").
- **General questions** are recognised only when the sentence starts with a question word (`what`, `how`, `explain`, `tell me about`, ...) and no person is named between it and the phrase.
  `How do I know if I have a stroke?` contains `I have`, so it is treated as a report.

**Known limits** (also tested as documented behaviour, and listed in the test report): it is pattern matching on English text, not understanding. A negation *after* the phrase (`chest pain? no.`)
is not read, so it alerts; sarcasm, double negatives (`I can't say I don't have chest pain`), other languages, spelling beyond the typo list, and long run-on messages are not handled; figurative
use can ask a question (`I almost had a heart attack when I saw the bill`); a plain statement with no question word (`chest pain is a common symptom`) is treated as a current report.

## 6. What `no_rule_matched` means

It means **none of this tool's small rule list matched the message. It does not mean the person is fine.** The reply says so: *"This is not a check of your health: the tool looks for a few phrases only
and can miss emergencies. If you or someone near you seems seriously unwell, get emergency help,"* followed by the emergency numbers. A test scans every reply for reassuring phrases (`you are fine`,
`no emergency`, `do not need a doctor`, `wait and see` ...) and for medicine names, and fails if one appears. Real emergencies outside the six categories (poisoning, overdose, self-harm, seizure,
head injury, burns ...) are exactly what `no_rule_matched` will say about; the older engine in the chat covers many of them. That gap is measured in the test report, not hidden.

## 7. The response

```json
{ "emergency_detected": true,
  "risk_level": "emergency",                      // emergency | needs_clarification | no_rule_matched
  "matched_signs": [ { "rule_id": "EMG002", "category": "chest_pain_emergency", "warning_sign": "Chest pain or pressure",
                       "matched_text": "chest pain", "who": "other", "timing": "current", "reason": "current_warning_sign_other_person",
                       "source": ["MedlinePlus", "NHS"], "source_url": "https://www.nhs.uk/conditions/heart-attack/",
                       "source_entry_ids": ["ews-0001", "..."], "source_guidance": [ { "text": "...", "source": "NHS", "jurisdiction": "UK (NHS): ..." } ],
                       "verification_status": "prototype_rule", "dataset_entry_status": { "ews-0001": "needs_review", "...": "..." } } ],
  "action": "seek_emergency_help_now",           // or ask_clarifying_question | no_emergency_rule_matched | no_message_to_check
  "message": "The person you describe may be having a medical emergency. ... Call 112 (national emergency number) or 108 (...) ...",
  "requires_urgent_attention": true,
  "verification_status": "prototype_rule",
  "matched_rule_ids": ["EMG002"],
  "clarification_question": null, "emergency_contacts": [ ... ], "set_aside_matches": [], "context_notes": ["reported about another person"],
  "input": { "valid": true, "problem": null, "characters": 31, "normalisation_steps": [] },
  "prototype_notice": "Educational prototype ... not clinically validated ...", "engine": { "...": "..." } }
```

- The message never diagnoses, names a medicine or a dose, gives first-aid steps, or says to wait. Source guidance is **carried unedited** in `matched_signs[].source_guidance` with its
  country label; it is not put into `message`, because it contains UK or US numbers.
- **Emergency numbers (India)** come from `emergency_contacts.json`, not from code. A number is shown **only** if it is marked `verified_official_source`, has an `https` official source, and
  `display` is true. Verified on 2026-11-19: **112** (national emergency number; Press Information Bureau, Ministry of Home Affairs, 19 Feb 2019 and 3 Dec 2019) and **108** (ambulance;
  PIB, Ministry of Health and Family Welfare, plus the Madhya Pradesh Police Dial-112 portal). Each carries its caveat: those releases are from 2015 and 2019, coverage differs by state, and 108 does not
  exist in every state. If the file is missing or nothing is verified, the reply says "Call your local emergency number now" and shows **no number**. Editing the file takes effect on the next
  request, with no restart. Numbers inside the dataset text (999, 911, NHS 111) are never shown as the user's numbers.

## 8. API

```
POST /api/emergency/detect          {"message": "I have severe chest pain."}   ->  {"success": true, "result": { ... }}
GET  /api/emergency/rules           summary + the 7 enabled rules      (?include_candidates=true adds the 168 disabled ones)
```

- A wrong JSON shape (missing or non-string `message`, extra fields, over 20,000 characters) gives `422` in the app's usual error format. An **empty** message gives a normal `200` result with
  `action: no_message_to_check` (never "nothing wrong"); a message over 5,000 characters or with no letters gives `needs_clarification`.
- If the engine cannot load or fails, the route returns **503** with `{"success": false, "error": {...}, "result": {...}}` where the text says the message was **not** checked and shows the
  emergency-help line. It never returns an all-clear.
- The normal per-address rate limit applies, **except** that a result of `emergency` is always returned (many phones share one public address; someone else's flood must not block an alert).
- The message text is never logged (a test checks this).

## 9. Which rules are enabled and which stay disabled

- **Enabled (7):** EMG001 breathing, EMG002 chest pain, EMG003 stroke, EMG004 unconsciousness, EMG005 severe bleeding, EMG006 severe allergic reaction (all `prototype_rule`, not clinician
  verified) and AMB001 vague statements (question only).
- **Disabled (168 candidates):** one per Phase 2 entry, all still `needs_review`, no phrases, so they cannot match anything. The six enabled rules are *derived from* 39 of those entries; the other 129 have
  no rule: these dataset categories have **no enabled rule at all**: sepsis/meningitis, head injury, dehydration and shock, seizure, poisoning, burns, diabetic, mental-health crisis, abdominal, and the 14 `unassigned` entries.
- `EMERGENCY_DISABLED_RULES=EMG005,...` can switch a prototype rule **off**. Nothing can switch a candidate on: that requires writing phrases, clinician review, and a code change (steps in
  the inventory).

## 10. Safety limitations (read before relying on anything here)

1. Not clinically validated. The rules, phrases, context logic and the expected answers in the tests were written by one person, an AI assistant working for the project author. No clinician has reviewed them.
2. It can miss emergencies, including ones in its own six categories (documented examples: `pain in my jaw and left arm and a cold sweat`, `I suddenly can't see properly`; see the test report).
3. It knows only six categories. Poisoning, overdose, self-harm, seizure, head injury, burns, bites, pregnancy emergencies, meningitis signs and others have no rule here.
4. English only, and not other languages or transliterated Hindi.
5. Source support is uneven: severe bleeding rests on two source sentences; guidance in the dataset is from the UK and US, not India.
6. Over-alerting is deliberate for current symptoms (any current chest pain; an unqualified `difficulty breathing`; another person's symptom). This will annoy some people. It is the cautious direction.
7. Passing tests show the code follows its rules, not that the rules are right. The evaluation numbers are agreement with the author's labels, and no precision / recall / F1 headline is given
   because those labels cannot support one.
8. Emergency numbers rest on 2015 and 2019 government releases and an official state portal; coverage differs by state. Re-check them before any real use.
9. The engine is a lightweight screen in front of a chat, not triage.

## 11. Running it

```bash
# backend (from the project root, with the project's virtual environment)
.venv/Scripts/python.exe -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000 --no-access-log

# try the endpoint (second terminal)
curl -s -X POST http://127.0.0.1:8000/api/emergency/detect -H "Content-Type: application/json" -d '{"message": "I have severe chest pain."}'

# the Phase 3 tests, and the whole suite
.venv/Scripts/python.exe -m pytest backend/tests/test_emergency_detector.py
.venv/Scripts/python.exe -m pytest

# regenerate the evaluation, the test report and the rule inventory
.venv/Scripts/python.exe scripts/evaluate/eval_phase3_emergency.py
.venv/Scripts/python.exe scripts/reports/build_emergency_inventory.py
```

```python
from backend.app.emergency.emergency_detector import detect_emergency
detect_emergency("My father is having chest pain.")["risk_level"]    # 'emergency'
```

## 12. Adding or changing a rule (what a clinician-reviewed version would need)

1. Review the Phase 2 entry and its source page; record the decision in the dataset's review file (outside this phase).
2. Add a definition to `PROTOTYPE_DEFINITIONS` in `emergency_rules.py`: `links` (entry id plus the start of its wording), phrases with levels, and the clarification question.
3. Add tests for the phrase and for its negated, third-person, past and hypothetical forms, then re-run `scripts/evaluate/eval_phase3_emergency.py`.
4. Only then change the rule's status wording from `prototype_rule`, and only when a named clinician has reviewed it.
