# Integration test report

> **Update, 2026-12-02.** The Recommendations and Availability features (hospital ordering, doctor and appointment availability and their pages, routes and database) were removed, and the hospital search now takes a typed location (an area, a city or a PIN code) instead of typed coordinates. The Phase 9 and Phase 10 documents were deleted. What this page says about those features is history.

Educational prototype. Not clinically validated. Run on 2026-11-23 on one Windows laptop. Passed, failed, skipped and not executed are kept apart. Design of the integration: [frontend_backend_integration.md](frontend_backend_integration.md).

## 1. Results

| Suite | Command | Result |
|---|---|---|
| **Backend, everything** (first-build packages, datasets, Phases 3 to 12 and the new integration tests) | `python -m pytest` | **1,921 passed, 0 failed, 0 skipped** (3 min 32 s). Before this work: 1,858. New: 63 |
| of which new | `python -m pytest backend/tests/test_frontend_integration.py` | **63 passed** (re-run after the last stylesheet change) |
| **Frontend, everything** (vitest, jsdom, 17 files) | `cd frontend && npm test` | **351 passed, 0 failed** (before: 267 in 11 files) |
| **Browser** (Playwright driving the installed Microsoft Edge 158 against the real server, the real local model and the real databases) | `node frontend/e2e/smoke.mjs` | **87 of 87 checks passed** in the final run. The first run of the new script had **2 failures, both mistakes in the script**: Playwright's `getByText` matches substrings case-insensitively, so "Unverified" also matched the sentence "Every record is unverified", and "Ambulance dispatch is not connected." also matched "Live ambulance dispatch is not connected." The matches were made exact; no site code changed for them. The second run passed all 87 |
| Colour contrast (WCAG AA, light and dark) | `npm run contrast` | all pairs pass (the pair for the removed purple badge was deleted from the script; five pairs for new components were added) |

**Not executed:** the browser test on Chrome, Firefox, WebKit or an emulated phone browser (the script supports them; one run in Edge at desktop size and a 390 px dark-mode phone viewport). A load test. Any test against a real hospital, doctor, appointment or ambulance system (none exists). `pip-audit` and `npm audit` were not re-run in this task (no dependency changed). The Google and GitHub sign-in against the real providers (not configured).

The browser test needs the server running with Ollama and a throw-away accounts database; it creates and discards one test account.

## 2. What the frontend tests cover (new or rewritten)

| File | Tests | Covers |
|---|---|---|
| `app.test.js` (rewritten) | 53 | the chat against `/api/assistant/message`: welcome, examples, Enter and Shift+Enter; answers with sources, dates and licences; no-source and no-support replies; reduced mode; dose refusal; hospital and appointment guidance; symptom reports with the experimental category, no disease names, no percentages; **emergency reply** shown first with verified numbers, sources, caveats, ambulance limits, instructions, no auto-search, no auto-call; **not decided by the page**; clarification; **failed emergency check never reads as an all-clear**; sessions; errors (429, network, 500, 422, stop, new chat, one request at a time); limits; status banner; region; the live "other places" panel; hostile data |
| `pages.test.js` (rewritten) | 27 | dashboard (title, description, emergency strip, nine tiles, only server-read figures, "could not be read" instead of numbers, no invented statistic), footer, navigation, page titles and focus, no call button in the navbar, region menu, narrow-screen menu, text pages including the **terms and conditions** page, no dashes, emoji or "made with" tag |
| `emergencyPage.test.js` | 21 | numbers with sources and dates, built-in fallback, message check (emergency, no warning sign, not checked), nearest hospitals (PIN code, device location only on press, blocked location, bad PIN, null phone, missing coordinates, empty, failure keeps the numbers), ambulance summary, no frontend emergency rules |
| `hospitals.test.js` | 24 | discovery by PIN code, coordinates and device location; radius and filters; card fields; unverified labelling; null phone; missing coordinates; empty result; errors 422, 503, 429, 500, network; hostile data; details page (unknown stays unknown, no booking control, 404) |
| `recommend.test.js` | 15 | the request, reasons and limitations visible, "order, not a score", matched / not listed / different / unknown / confirmed available / confirmed unavailable / unverified kept apart, no rating or "best", empty and error answers |
| `availability.test.js` | 14 | hospital picker, doctors and appointments empty states with the **exact required wording**, filters, fictional verified records shown with their source and time, unverified and expired records counted and never shown as slots, no booking control |
| `ambulance.test.js` | 7 | dispatch, booking and tracking "not connected", the 108 call link, empty directory, no control, what was investigated, a fictional listing shown as contact details only, unreachable server |
| `apiEndpoints.test.js` | 9 | each call's method, path and body; ids escaped; positions only in bodies; error kinds with codes; the 503 body kept; **no `/api/` string outside `api.js`**; no secret in the site's files |
| `api.test.js`, `text.test.js` | 18, 7 | request behaviour (re-pointed at the assistant route), text blocks and citations |
| unchanged | 156 | `auth`, `emergency`, `emergencySupport`, `facilityList`, `nearbyFlow`, `geolocation`, `format` |

## 3. What the backend tests cover (`test_frontend_integration.py`, 63)

1. every call in `frontend/js/api.js` is a route the application registers, with the right method, and the sixteen Phase 7 to 11 routes the pages need are all called;
2. each of 21 recorded answers the frontend tests use has **exactly the shape the live server produces now** (keys and kinds), so server drift fails here;
3. 14 error cases (422, 404, 405 on every Phase 8 to 11 route family) answer JSON with `success: false` and a readable `error.message`, no paths and no exception text; a malformed date, odd ids and a rate-limited request behave; the failed-emergency-check body has the fields the page shows;
4. the numbers in every emergency answer are the verified contacts; the page's ambulance statements match `/api/ambulance/status` and fail if the server ever reports dispatch, booking or tracking; the shipped availability and ambulance databases are empty (read-only check);
5. the site's files are served, every module it imports exists, nothing is loaded from another site, no inline script;
6. the design and launch rules: no gradient, purple or pill shape; small corner radii; only the spinner and the typing dots animate; no scroll or cursor handlers; no emoji or em or en dashes in any site file; no "made with" tag, counters, reviews or testimonials; a favicon; routes and footer links for the privacy policy, terms and conditions and disclaimer; no secret.

## 4. The task's required checks

| Required | Result |
|---|---|
| Emergency detection remains the first priority | the server runs it first (Phase 12 tests, unchanged and passing); the page shows its answer first and holds back every optional request; a test scans every site file for emergency keywords: none |
| The frontend displays backend emergency responses correctly | emergency, needs-clarification and **emergency-check-failed** replies each tested in jsdom and the browser |
| The recommendation UI displays ranking reasons | tested (jsdom and browser) |
| Unknown availability remains unknown | tested on cards, details page, doctors, appointments and the dashboard |
| No fake doctor, appointment, ambulance booking or dispatch confirmation | tests assert none appear and that no control exists; fictional records appear only inside tests, in the server's field names |
| Null phone, missing coordinates, empty results, backend unavailable, emergency detection failure | each tested |
| Existing Phase 8 to 11 APIs continue working | their own suites pass unchanged (1,921 total) |
| Playwright | executed in Edge (not Chrome, Firefox or WebKit) |

## 5. Tests that were changed, and why

The task said not to modify tests to make them pass. These changes are not that: the behaviour they pinned was replaced on purpose, and each is listed.

| Change | Reason |
|---|---|
| `reply.test.js` deleted (19 tests of the first-build reply parser) | the page no longer parses the first-build `/api/chat` text; the helpers it still uses (`toBlocks`, `tokenizeInline`) are tested in `text.test.js` with the same cases |
| `app.test.js` rewritten | the chat now uses `/api/assistant/message`. Tests of removed behaviour were dropped: automatic location on an emergency, "add to my earlier message", disease "possible matches", pharmacy-in-chat. Every cross-cutting behaviour (errors, limits, server status, region, privacy, hostile data, accessibility, the live panel) was kept and re-pointed at the new route |
| `pages.test.js` rewritten | the landing page became the dashboard; the navbar has seven page links instead of five; the earlier rule "no Emergency link in the navbar" became "no call button, call link or pop-up in the navbar" (an Emergency page link was added because the task asks for an Emergency page; the numbers are still in every footer) |
| `api.test.js` | re-pointed at the assistant route (the same assertions) |
| `auth.test.js` | not changed; one failure of mine (an original privacy sentence I had shortened) was fixed in the page text, not in the test |
| nine first-build `chat_*.json` fixtures deleted | no test uses them any more |
| `smoke.mjs` rewritten, `check-contrast.mjs` updated | they described the old pages |
| backend tests | **none modified** |

## 6. Defects found and fixed while integrating

| # | Finding | Fix |
|---|---|---|
| 1 | The dashboard's "could not be read right now" element was one DOM node placed in three table rows, so it showed in only one (found by a test) | a new element per row |
| 2 | The assistant's plain-text "Sources:" paragraph would have been shown beside the structured sources | removed only when it is exactly that list and the structured sources came with it |
| 3 | The emergency panel did not carry the "Emergency guidance" category label the task asks for (found by a test) | label added |
| 4 | Framework-level errors (404, 405, 429, framework 422, 500) lacked `success: false` that the Phase 8 to 11 services use | added in `backend/app/main.py` (a field added, none removed; all 1,921 tests pass) |
| 5 | Layout problems seen in screenshots, which tests cannot catch: dashboard sections narrower than the hero, the navbar wrapping its account buttons with seven links | grid item widths and the navbar breakpoint changed in the stylesheet |
| 6 | Corner radii of 22 to 28 px on the message box, send button and sign-in card (round, "pill-like") | reduced to 10 to 14 px |
| 7 | The OAuth start address was hard-coded in a page, outside the API service | moved into `api.js` |

No backend defect was found in input validation, error handling, read-only database use, CORS or logging when probing about 50 unusual inputs (negative, zero and huge limits and radii, non-numeric and boolean coordinates, both a position and a PIN code, an all-zero PIN code, odd ids, long filters): every one is a specific 422 or 404, none a server error.

## 7. Unresolved

1. No custom domain, no deployment, and the terms and privacy pages do not name an operator, contact or governing law: they must be completed and reviewed before a public launch.
2. The emergency rules miss real emergencies (Phase 12 measurement: 7 of 16 harder cases for the Phase 3 engine). The page now relies on that one engine and says so.
3. The status table's "AI model" and "Emergency check" rows depend on the server's health answer, which can take a few seconds while the models load: the row says "Checking…" until it arrives.
4. Hospital data is unverified and incomplete; there is no availability, doctor, appointment or ambulance data source.

## 8. Later changes: status section, ambulance page, sign-in options, light and dark mode (2026-11-23)

| Suite | Result |
|---|---|
| Backend, everything (`python -m pytest`) **1,906 tests: 1,905 passed in the last complete run (4 min 11 s) and 1 failed**; the one failure was the Phase 3 test `test_numbers_come_from_the_contacts_file_and_only_when_verified`, a known intermittent test (it failed 2 of 3 runs on its own too). Its cause was a test-isolation bug, not a product bug: it rewrote one contacts file six times in a row and the loader correctly caches by path and modification time, so two writes in one timestamp tick read stale data. The test now writes a new file per case (same assertions); it passed 6 of 6 repeat runs, but the complete suite was **not** re-run after that one-line fix. 0 skipped. (Before this round: 1,921; 18 OAuth tests removed with the feature, 5 theme and design tests added, 3 earlier tests for removed endpoints adjusted.) |
| Frontend (`npm test`) | **366 passed in 18 files, 0 failed** (344 before the theme tests; 22 new in `theme.test.js`) |
| Browser (`node frontend/e2e/smoke.mjs`, Edge, real server, real local model) | **119 of 119 checks passed** in the final run (87 before). Two earlier runs of the new script failed on mistakes in the script itself (a colour read in the middle of the 0.18 s fade, hospital search by browser location in a context with no location permission, and a measurement taken after the chat message had been re-drawn); no site code changed for them |
| Colour contrast (`npm run contrast`) | all 40 colour pairs meet WCAG AA in both themes (80 checks). It found one real failure while the theme was built: white text on the dark-mode hover blue (4.2:1), fixed by darkening that colour |
| In the browser, per theme | every visible piece of text on 15 pages is measured against the colour behind it (4.5:1, 3:1 for large text): none below, in light or dark |

**New or changed tests.** `theme.test.js` (22): the toggle (sun, moon, labels, keyboard, every page), the saved choice (written, restored, survives navigation, blocked storage, junk value), the first visit (dark system, light system, no system setting, follows the system until a choice is saved, listener removed), and the pre-paint script run as the browser runs it. `test_frontend_integration.py` (+5, now 66): the script is served and runs before the stylesheet with no inline script; both themes define the same tokens; the requested palette values are present; **no colour is written outside the tokens**; the toggle and theme code follow the design rules. `auth.test.js` (the Google and GitHub tests were replaced by tests that none exists: no button, icon, separator, text or request), `ambulance.test.js` (rewritten for the reduced page, with tests that every removed section and sentence is absent), `pages.test.js` (the status tests became tests that the dashboard has no Status section and asks the server for nothing extra), `apiEndpoints.test.js` (two calls removed). Backend: `test_auth.py` lost its 18 OAuth tests (39 remain: sign-up, login, logout, validation, rate limits, cookies, privacy), and the OAuth path was removed from one fuzz list.

**Defects found and fixed:** the login and sign-up side illustration lost its styling when the old landing styles were removed (a large unstyled icon and stray "+" signs), now a flat tile; form fields in a row stretched to the tallest one (a dropdown twice as tall as its neighbours); the navbar wrapped its toggle onto a second row at 1280 px with seven links (spacing tightened, folded menu below 1260 px); a leftover sentence offering Google or GitHub in the "Forgot Password?" note and in the help text; two vague side-panel headlines on the login and sign-up pages ("Intelligent Healthcare Assistant") replaced with concrete ones.

**Not executed:** Chrome, Firefox and WebKit; a real device; the theme on an actual phone's address bar colour (the meta tag is set and tested, the effect is the browser's).
