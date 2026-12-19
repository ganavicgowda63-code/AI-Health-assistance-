# Frontend and backend integration

> **Update, 2026-12-02.** The Recommendations and Availability features (hospital ordering, doctor and appointment availability and their pages, routes and database) were removed, and the hospital search now takes a typed location (an area, a city or a PIN code) instead of typed coordinates. The Phase 9 and Phase 10 documents were deleted. What this page says about those features is history.

Educational prototype. Not a medical device, not clinically validated. This document says what was inspected, what was changed to join the web site to the Phase 3 to 11 backend, and what was deliberately left alone. Addresses and fields: [frontend_api_mapping.md](frontend_api_mapping.md). Pages and components: [ui_component_mapping.md](ui_component_mapping.md). Results: [integration_test_report.md](integration_test_report.md).

## 1. What was found

**Frontend.** Plain HTML, CSS and JavaScript (ES modules, hash routing, no framework, no build step), served by the API server. Tests: vitest with jsdom, and a Playwright script that drives the installed Edge. The site was built for the first-build backend: its chat called `POST /api/chat`.

**Backend.** One FastAPI application with two stacks side by side (see [phase12_system_architecture.md](../system/phase12_system_architecture.md)). Stack A (first build) served the web page. Stack B (Phases 3 to 11) was reachable only through its own endpoints, which no page called: the web page showed none of the emergency contacts with sources, the hospital directory, recommendations, availability or ambulance information.

**The gap, and why it mattered.** `POST /api/chat` names candidate diseases for a symptom report, which the project's own Phase 4 analysis found the data cannot support, and it uses a different, broader emergency engine than the one the later phases verified. The web page therefore did not reflect the safer, more honest behaviour of Phases 3 to 11. Phase 12 listed this as its main unresolved limitation. This integration resolves it.

## 2. What changed

| Area | Before | After |
|---|---|---|
| Chat | `/api/chat` (first build) | `/api/assistant/message` (Phase 7 orchestrator). The emergency engine reads every message first, on the server; the page never classifies |
| Symptom reports | candidate diseases with probabilities | what was understood, plus an **experimental symptom category** or an honest "no category", never a disease or a percentage |
| Emergency | numbers from a copy in the page and an auto-started location search | the verified contacts with sources, dates and caveats; the extra instructions from `/api/emergency/assistance`; a separate Emergency page; the location is asked for **only when a button is pressed** |
| Failed emergency check | n/a (first-build flow) | the 503 body is shown as a reply: "could not be checked", "not an all-clear", numbers |
| Hospitals | live OpenStreetMap lookup | the Phase 8 directory (location on a button press, coordinates or PIN code, radius, filters), details page, optional map; the live lookup stays as a folded panel for pharmacies, clinics, dentists, labs and blood banks |
| Recommendations | none | Phase 10 page with the reasons and limits shown for every position and no score |
| Doctors, appointments, ambulance | none | Phase 9 and 11 pages that show exactly what the server returns (today: nothing is available, and the pages say so) |
| Home | marketing landing page | dashboard: emergency numbers, nine feature links, a status table read from the server |
| Footer | privacy, disclaimer | privacy policy, **terms and conditions**, disclaimer |

Backend changes are small: framework-level errors (404, 405, 429, framework 422, 500) now carry `"success": false`, like the Phase 8 to 11 services (`backend/app/main.py`). **No route, schema, business rule, emergency rule, model or dataset was changed**, and no endpoint was added or duplicated.

## 3. Decisions and their reasons

1. **The page uses `/api/assistant/message`.** It is "the existing Phase 7 chatbot", it keeps conversation context with a session id the server hands back (held in memory only), and it is the flow that runs the verified emergency engine first. `/api/chat` and `/api/emergency/check` stay registered, tested and unchanged, but the page no longer calls them.
2. **Emergency detection stays on the server.** The page's code contains no emergency keyword or rule (a test scans every file). It reacts only to the server's `status`/`emergency_detected`. A message the server does not flag is not flagged by the page, and a message the server cannot check is shown as unchecked.
3. **Nothing is requested before a button press.** Browser location, hospital search and call links all wait for the person. Nothing ever places a call: a `tel:` link opens the phone's own dialler.
4. **Unknown stays unknown.** Missing values read "Not recorded" or "Unknown"; only a verified, current record can show "Confirmed available" or "Confirmed unavailable"; every hospital record is labelled Unverified; distances are labelled straight-line.
5. **Empty is a valid answer.** The availability and ambulance databases hold 0 rows, so doctors, appointments and providers are empty states with the exact wording the task required. No sample doctor, slot, provider or statistic exists anywhere in the page code; tests that need records build clearly fictional ones in the server's field names.
6. **The legacy "other places" panel was kept**, inside a folded section, because removing it would drop pharmacy, clinic, dentist, lab and blood-bank search, which the Phase 8 directory does not cover.

## 4. Safety properties kept (and tested)

- Emergency first and alone: an emergency reply shows the numbers before anything else, and no hospital search, position request or booking control appears with it.
- A failed emergency check is never an all-clear (chat, Emergency page).
- No ambulance dispatch, booking or tracking control or wording anywhere; the page's statements are tied to `/api/ambulance/status` by a backend test, which fails if the server ever reports otherwise.
- No fake doctors, appointments, providers or counters; the dashboard shows only figures read from the server when it opens (and "Could not be read right now" when they cannot be).
- Location is not stored, not logged and not put in a link. The privacy policy says so and the tests check the requests.

## 5. Design and launch rules applied

No gradients, purple, pill-shaped buttons, emoji, em or en dashes, scroll or cursor animation, stock photos, counters, reviews or "made with" tag; a favicon, a privacy policy page and a terms and conditions page exist (these rules are tests: `test_frontend_integration.py`, section 6, and the browser test).

**Not done, and not possible from inside the project:** connecting a custom domain and deploying. Before launch, also: put the operator's name, contact details and governing law into the terms and privacy pages (they currently describe the service without naming anyone), and have both reviewed by a qualified person. Set `COOKIE_SECURE=1`, TLS and a reverse-proxy review as described in the [security report](../system/phase12_security_report.md).

## 6. Known limitations

- The emergency engine is a small rule set and can miss real emergencies ([phase12_known_limitations.md](../system/phase12_known_limitations.md), A1). The Emergency page and the chat both say so. The first-build engine (11 of 16 harder emergencies detected, against 7 for the Phase 3 engine) is no longer used by the page: this is a trade of broader keyword coverage for verified contacts, honest limits and a single authoritative engine. Combining the two engines needs a clinician-reviewed decision and was not done.
- Hospital data is unverified and incomplete; availability, doctors, appointments and ambulances have no data source.
- The experimental symptom model abstains on about two thirds of inputs.
- Answers come from a small local model and can be fragments or refusals; a first answer can take about a minute.
- The conversation is lost on reload by design.
- The browser test ran in Microsoft Edge only.

## 7. Later changes (2026-11-23)

1. **Dashboard:** the "Status" section (hospital, doctor, ambulance, AI model and emergency-check rows) was removed from the Home page, together with the frontend code that fetched it (`api.availabilityStatus`) and its styles. The page now asks the server for nothing beyond the status check and login check every page shares. The backend routes are unchanged.
2. **Ambulance page:** reduced to the title, the one-line statement that nothing is connected, and the call panel (the ambulance number with its source, date and limit). The sections "What this site can and cannot do", the integration status facts, the ambulance providers, "What was looked into" and "Next steps" were removed, with `api.ambulanceProviders` and `integrationStatusLine`. The Ambulance navigation item and the backend routes stay.
3. **Accounts:** Google and GitHub sign-in were removed from the login and sign-up pages and from the backend (routes, `oauth.py`, client settings, `PUBLIC_URL`, the `providers` field of `/api/auth/me`). E-mail and password accounts, sessions, logout and the accounts database are untouched. See [accounts.md](../system/accounts.md).
4. **Light and dark mode:** a toggle in the navbar, a saved choice, the system setting on a first visit, one token system for both themes. See [ui_component_mapping.md](ui_component_mapping.md), section 6.
