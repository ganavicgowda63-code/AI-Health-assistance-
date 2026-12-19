> **Archived.** This page describes the first version of the project, which was removed on 2026-12-01. Paths, endpoints and commands here no longer exist.

# Phase 4: Emergency detection

Code: `emergency/rules.py` (patterns + first-aid guidance), `emergency/detector.py` (engine), `emergency/tests/`.

```python
from emergency import detect
r = detect("My dad has crushing chest pain", region="IN")
r.level          # "emergency" | "urgent" | "info" | "none"
r.message        # text to show first, before any AI answer
r.actions        # brief first-aid steps
r.to_dict()      # JSON for the API (Phase 10)
```

## Levels

| Level | Meaning | App behaviour (Phase 8/10) |
|---|---|---|
| emergency | Call emergency services now | Show alert and first-aid steps; skip the LLM; show the hospital locator |
| urgent | See a doctor the same day | Show the warning above the answer |
| info | Emergency topic mentioned in an educational question | Normal answer plus a short safety note |
| none | Nothing detected | Normal flow |

## Coverage (44 rules, 25 categories)

Cardiac, stroke, breathing, choking, severe bleeding, unconsciousness / not breathing, seizure, anaphylaxis,
suicide / self-harm, poisoning / overdose, major trauma, drowning / electric shock, severe burns, head injury,
meningitis / sepsis, heatstroke, baby danger signs, pregnancy warning signs, diabetic emergencies, plus
urgent-level rules (high fever, severe abdominal pain, dehydration, blood in stool/urine, fainting, possible blood clot, and others).

## Context handling

| Input | Result | Why |
|---|---|---|
| "no chest pain", "denies fever, cough or chest pain" | none | negation, including lists |
| "no fever but severe chest pain" | emergency | negation does not carry across *but*/*and* |
| "I am not sure if it is chest pain" | emergency | uncertainty is not denial |
| "heart attack 10 years ago", "family history of stroke" | none | history |
| "chest pain went away" / "chest pain last night" | urgent | one level lower, never ignored |
| "What are the symptoms of a stroke?" | info | educational question without a personal marker |
| "What should I do? My father has chest pain right now" | emergency | personal marker overrides |

## Evaluation

- **Unit tests:** 114 tests (54 emergency, 13 urgent, 28 should-be-quiet, 7 informational, plus context rules): all pass. These were written by the author, so they show intended behaviour, not independent accuracy.
- **MedQuAD questions (14,433):** 0 emergency/urgent flags, 268 `info`. No false alarms on educational questions.
- **Patient-style descriptions (1,060, symptom_to_diagnosis):** 21.4% flagged (172 emergency, 55 urgent), mainly "trouble breathing" and "chest pain" in pneumonia, asthma, hypertension and GERD descriptions. These are legitimate flags for a safety layer, but the system is deliberately **high-recall, lower-precision**.
- Review of flags on this data led to removing four sources of noise (`fitting into shoes`, `feel like I'm drowning`, `face swollen` alone, bare `high fever`).

Run: `python -m pytest` and `python scripts/eval_emergency.py`.

## Limitations (state in the final report)

- English only; keyword rules miss unusual phrasing, heavy misspellings and non-English text. Phase 6 NLP can add fuzzy matching, but never lower the safety net below the rules.
- Negation and history handling is heuristic and fails safe (leaves the alert on) when unsure.
- Emergency and crisis numbers (India 112/108, Tele-MANAS 14416, US 911/988, UK 999 / Samaritans 116 123, AU 000) are in `EMERGENCY_NUMBERS` / `CRISIS_LINES`; verify them for your deployment region.
- First-aid text is brief, general and follows common NHS / Red Cross advice. It has not been reviewed by a clinician.

## Emergency reply order (added after Phase 12)

An emergency reply in the chat now reads, top to bottom:

1. **About your symptoms**: what the page picked up from the message and a short plain-language explanation of why it can be serious (for example
   chest pain with sweating can be a sign of a heart attack), ending with "this is general information, not a diagnosis". At most two topics, most urgent first.
2. **The red alert** with one-tap call buttons (for India: 112 national emergency and 108 ambulance) and "While you wait for help" steps.
3. **The nearest hospitals** from the device location. The browser is asked for it automatically; if Location is off or blocked, the page says to turn on
   Location (GPS) in the phone or computer settings and allow it for the site, offers "Try again", a typed area or PIN code, and a Google Maps link.

The symptom explanations are fixed text in `emergency/info.py`, keyed by rule category, not model output: an emergency reply stays instant and cannot be
altered by a model or a prompt. Wording follows public guidance (NHS, Red Cross style) and has **not been reviewed by a clinician**. A crisis-line
(self-harm) message gets no symptom section, only the crisis line and the offer to look up a hospital. Tests: `backend/tests/test_emergency_about.py`.
