# Phase 12: known limitations

> **Update, 2026-12-19 (more emergency rules).** Item A1 below describes the rules before this date. Rules for seizure, poisoning and overdose, self-harm, serious injury and meningitis or sepsis were added, with more wording for chest pain and breathing, and "yes" to "is it happening now?" now raises the alert. On the 16 harder cases the rules now flag all 16, but they were written with those cases in view, so this is not a measure of real recall. They are still word patterns, not reviewed by a clinician, and they miss emergencies. The Tele-MANAS number 14416 was read through a web search of official sites; open the cited page and confirm it before launch.

> **Update, 2026-12-19 (Google Gemini).** The assistant can use Gemini ([gemini_integration.md](../assistant/gemini_integration.md)). Only a short connection check has been run against the real API; its answers have not been evaluated. In that mode questions, passages and recent turns are sent to Google, and names are not removed. Google's terms forbid using the service to provide medical advice, and on the free tier the content may be read by people. The specialist suggestions come from a table no clinician has reviewed, and there is no verified doctor or availability data.

> **Update, 2026-12-02.** The Recommendations and Availability features (hospital ordering, doctor and appointment availability and their pages, routes and database) were removed, and the hospital search now takes a typed location (an area, a city or a PIN code) instead of typed coordinates. The Phase 9 and Phase 10 documents were deleted. What this page says about those features is history.

> **Update, 2026-12-01 (cleanup).** The first version (`/api/chat`, `/api/emergency/check`, the top-level `emergency/`, `nlp/`, `ml/`, `rag/` and `data/` folders) was removed. `hospital_locator/` is now `backend/app/places/` and `backend/app/services/` is now `backend/app/llm/`. Data lives under `data/`, and the raw downloads moved out of the project (`RAW_DATA_DIR`). What this page says about those older parts is history.
> With it went the older emergency checker, which flagged 11 of 16 harder emergencies against 7 for the current one (item A1). The current checker is unchanged.

HealthAssist AI is an **educational prototype**. It is not a medical device, has not been clinically validated, does not replace a doctor and must not be used to decide whether to seek care. In an emergency, call your local emergency number (112 in India). This page lists what is known not to work, what is unverified, and what must be decided before anyone relies on any part of it. Ordered by importance; each item says where the evidence is.

> **Update, 2026-11-23 (frontend and backend integration).** Items A2 and B1 below describe the site as it was at the end of Phase 12. The web page now chats through `POST /api/assistant/message` and uses the Phase 3 to 11 modules, so it no longer names candidate diseases and no longer relies on the first-build emergency engine (A2 is resolved for the page; `/api/chat` is still served but unused). A1 now applies to the page: it relies on the Phase 3 engine, which flagged 7 of 16 harder emergencies against 11 for the first-build engine. See [frontend_backend_integration.md](../frontend/frontend_backend_integration.md). Everything else here is unchanged.

> **Update, 2026-11-28 (Claude API).** The assistant can now use the Claude API when configured ([claude_api_integration.md](../assistant/claude_api_integration.md)). It has not been run against the real API. In that mode: questions, retrieved passages and recent turns are sent to Anthropic; recent turns are held in server memory for follow-ups; the Phase 12 sentence-by-sentence meaning check does not run on Claude's answers (an answer needs a valid citation and passes the claim, dose and link checks, but individual sentences are not verified); and a real emergency that the rules miss (A1) is sent to Claude as an ordinary question. Model results in section D describe the local model only.

## A. Safety-critical limitations

1. **The emergency detectors are keyword-and-pattern rules and miss real emergencies.**
   - Measured on 16 real emergencies in wording the rules were not written from (written after the first 31-case set passed completely): the Phase 3 engine, used by every Phase 3 to 11 route, flagged **7 of 16**; the first-build engine, used by the web page's chat, flagged **11 of 16**; **4 were flagged by neither** ("My heart is hurting really bad and I am sweating a lot", "It feels like my chest is being squeezed", a snake bite, a burn) ([integration report](phase12_integration_test_report.md), section 2).
   - Phase 3 is deliberately limited to six categories and does not cover overdose, self-harm, seizure, poisoning, choking, burns or snake bite; for those it answers "no warning sign from this tool's small rule list was found ... can miss emergencies ... call ...", which carries the emergency numbers but is not an alert.
   - The labels and the 47 cases were written by one person with no clinician review. The 31-case pass rate shows the code does what its documentation says, not that it is safe.
   - **What to do before real use:** a clinician-reviewed rule set and a much larger, independently labelled test set; consider combining both engines so that either can raise an alert (the union flagged 12 of the 16); never present "no match" as reassurance (it is not, anywhere in the Phase 3 to 11 routes).
2. **The web page's chat names candidate diseases.** For a symptom report, `POST /api/chat` (the only chat the site uses) shows "Possible matches to discuss with a doctor (not a diagnosis): Typhoid, Dengue ..." from the first-build model, and its JSON carries the probabilities (e.g. Typhoid 0.58). That model was trained on a small synthetic table (41 diseases, 5 to 10 distinct rows each, labels never reviewed); the project's own Phase 4 analysis concluded that disease prediction is **not supportable** from this data and replaced it, in the Phase 4 to 11 stack, by an experimental symptom-category classifier that abstains. **Phase 12 did not change this**: it is a product decision (disable the branch, route the page through the Phase 7 assistant, or have the output clinically reviewed) that also changes first-build tests and the page's behaviour. Recommended: route symptom reports through the Phase 7 flow or turn the assessment branch off.
3. **"Not an emergency" is never a finding.** All replies say so, but a person may still read a calm answer as reassurance; the interface should keep the numbers visible (the page's footer and call-out do).
4. **Emergency numbers are for India only** (the Phase 3 contact file: 112 national, 108 ambulance in many states but **not all**, verified 2026-11-19 from official pages). Another region's numbers exist only in the first-build page copy. A number may not connect where you are.
5. **No ambulance dispatch, booking or tracking exists**, and none is simulated. The assistant says so. The only ambulance fact is the configured 108 number and its caveat.

## B. Integration limitations

1. **Two stacks side by side** ([architecture](phase12_system_architecture.md)). The website uses the first-build stack only. The Phase 3 to 11 modules are reachable only through their own endpoints (`/api/assistant/message`, `/api/rag/ask`, `/api/hospitals/*`, `/api/emergency/*`, `/api/ambulance/*`), none of which the page calls. Everything in this report about Phase 3 to 11 therefore describes the API, not the website, except where it says "the web page".
2. The Phase 10 recommendation engine is not used by either assistant (the Phase 7 assistant gives a pointer only).
3. The first-build stack's hospital search is live (OpenStreetMap / Google) and needs the network; the Phase 8 directory is offline. Their results differ.
4. The assistant's session memory is in-process and lost on restart.

## C. Data limitations

- **Hospitals** (63,763 records, OpenStreetMap and two survey lists, collected November 2026): **every record is unverified**; 82% have no recorded type, 94% no phone, 96.5% no specialty list, 97% no emergency information; city is recorded for 5%; coverage is uneven (a 5 km circle in central Delhi holds 66 records, Bengaluru 266); some records are not hospitals; duplicates not flagged by the cleaning can appear twice. Straight-line distance only.
- **Availability and ambulance directories are empty.** No doctor, schedule, appointment slot, bed, ICU or ambulance data exists; no authorised integration (ABDM UHI / HPR / HFR, hospital systems, state ambulance services) is available to the project. The system answers `unknown`.
- **Medical knowledge base**: WHO (26 pages), NHS (39), MedlinePlus (1,017) and MedQuAD (about 15,700 undated NIH answer sections, mostly rare-disease text); UK and US sources; **no India-specific guidance**; no drug or dosing information by design; NHS copies are dated 2026-11-18 and the NHS asks that they be re-fetched weekly; no clinician reviewed any passage.

## D. Model limitations

- **ML (Phase 4)**: held-out accuracy **47.0%** (95% interval 36.6% to 56.9%), macro-F1 0.417, **34 of 85 scored categories never recognised**, abstains on 64% of held-out inputs and is right on 71.6% of the rest; trained on templated synthetic text (512 distinct phrases); not a disease model ([ML evaluation](../ml/phase12_ml_evaluation.md)).
- **NLP (Phase 5)**: rules; English only; held-out 37 of 44; **misspelt symptoms are mostly missed** (19 of 21 Phase 12 probes passed; both failures were misspellings) ([NLP evaluation](../nlp/phase12_nlp_evaluation.md)).
- **RAG (Phase 6)**: retrieval is on the right topic for 91% of MedQuAD-derived questions but only 8 of 15 casually worded questions clear the 0.75 gate; answers come from a **3-billion-parameter local model** and can be fragments or refusals; common myths are refused rather than corrected; the last defence for some off-topic or invented-condition questions is the small model's willingness to decline ([RAG evaluation](../rag/phase12_rag_evaluation.md)).

## E. Security and operations

- Two groups of advisories remain (Starlette 1.x fixes, ChromaDB server advisories) and are explained in the [security report](phase12_security_report.md): not applicable or mitigated here, but a public deployment needs a framework upgrade when FastAPI supports Starlette 1.x, `PUBLIC_URL`, `COOKIE_SECURE`, TLS and a reverse-proxy review.
- No authentication on the information endpoints; in-memory rate limiting per address.
- Requires Ollama with the local model (or a configured Claude API key) for generated answers; the embedding model and the knowledge base must be built (`python -m backend.app.rag.build_knowledge_base`, several minutes to an hour on CPU) and the hospital database built (`python -m backend.app.hospitals.build_hospital_db`). Deployment has not been started.
- Tested on one Windows laptop; no load test; performance numbers are single-user.

## F. Evaluation limitations

All evaluation sets were written by the project author. There is no clinician review, no real user data, no independent test set for the emergency rules, and no measurement of harm. Pass counts show the code behaves as documented on those examples. The browser smoke test ran in Edge only; the first-build chat and its language-model steps were exercised by earlier phases' tests with fake and real models and by the Phase 12 browser run (one question answered and one emergency handled), not by a new quantitative evaluation.

## G. Suggested next steps (none done; each needs a decision or outside help)

1. Decide the chat's symptom-report behaviour (limitation A2).
2. Have a clinician review and extend the emergency rules and build an independent, larger test set; evaluate recall by category (A1).
3. Move the website to the Phase 7 assistant (or port its guards to `/api/chat`) so that one flow serves users.
4. Obtain a legitimate data source for availability and ambulances (ABDM sandbox, a hospital partnership) and keep answering `unknown` until then.
5. Upgrade the framework when FastAPI supports Starlette 1.x; add a CI job running `pip-audit` and `npm audit`.
6. Add India-specific, reviewed health content to the knowledge base and re-evaluate retrieval on real user questions.
