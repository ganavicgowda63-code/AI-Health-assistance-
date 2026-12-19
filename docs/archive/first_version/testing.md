> **Archived.** This page describes the first version of the project, which was removed on 2026-12-01. Paths, endpoints and commands here no longer exist.

# Phase 12: browsers, phones, load, and live checks

What was run, what it showed, and what only you can do. Numbers are from one Windows laptop (4 GB GPU, local model), so read them as "does it
hold up", not as a capacity plan for a real service.

## 1. Browsers and phones

`frontend/e2e/smoke.mjs` drives the real site against the real server in a real browser: landing page, a health question with sources, an
emergency (alert, automatic nearest hospitals, map, directions), a refused location, sign-up / cookie / log out / log in / wrong password, and the
phone layout (menu, dark mode). 44 checks per run.

```
# terminal 1:  $env:AUTH_DB="$env:TEMP\e2e_users.sqlite3"; python -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000 --no-access-log
# terminal 2 (from frontend/):
node e2e/smoke.mjs                                                   # Edge on this PC (set E2E_BROWSER=chrome for Chrome)
$env:E2E_ENGINE="firefox"; node e2e/smoke.mjs                        # Firefox
$env:E2E_ENGINE="webkit";  node e2e/smoke.mjs                        # WebKit: the engine of Safari
$env:E2E_ENGINE="webkit";   $env:E2E_DEVICE="iPhone 13"; node e2e/smoke.mjs   # a phone: size, touch, phone user agent
$env:E2E_ENGINE="chromium"; $env:E2E_DEVICE="Pixel 7";   node e2e/smoke.mjs
```

| engine | version | result |
|---|---|---|
| Microsoft Edge (Chromium) | 157 | 44 / 44 |
| Firefox | 157 | 44 / 44 |
| WebKit (Safari's engine) | 27.2 | 44 / 44 |
| WebKit emulating iPhone 13 | 27.2 | 44 / 44 |
| Chromium emulating Pixel 7 | Edge 157 | 44 / 44 |
| Firefox with a Pixel 7 sized window | 157 | 44 / 44 |

What the runs found:

* **Nothing wrong with the site in any engine.** The first Edge run failed once because the public OpenStreetMap server was busy for the
  typed-area search; the same request worked seconds later and the re-run passed. The hospital steps depend on that outside service, so a single
  failure there is worth one retry before suspecting the site.
* **Two false alarms in the test itself on WebKit, now handled and explained in the script:** Playwright's WebKit puts a `<style>` tag in the page when it
  takes a screenshot and the site's strict security policy (`style-src 'self'`) rightly refuses it (proved by screenshotting an otherwise silent page);
  and it reports a `SameSite=lax` cookie as "None" although the server header says `lax` (the header is checked in the Python tests).
* On a phone the name chip and "Log out" sit inside the folded menu; the script now opens the menu first, as a person would.

**What this is not.** These are real browser *engines* with phone-sized screens, touch and phone user agents, not real phones. It did not test:
real Safari on an iPhone (its location prompt, its address bar resizing, the notch, the on-screen keyboard covering the message box), Chrome on a
cheap Android phone with a slow network, or the phone's own call button opening the dialler. Do those by hand, see the checklist below.

### Manual checklist for real phones (about 15 minutes)

Run the site so the phone can reach it (same Wi-Fi: `python -m uvicorn backend.app.main:app --host 0.0.0.0 --port 8000`, open
`http://<your PC's address>:8000`; note that browsers only offer location on `https` or `localhost`, so over plain Wi-Fi the "use my location"
step will correctly fall back to "search by area": test location itself once the site is on https).

1. Landing page: no sideways scrolling, text readable without zoom, the menu button opens and closes, the footer shows the emergency numbers.
2. Chat: type a question; the keyboard must not hide the message box or the Send button; the answer and its sources are readable.
3. Type `my father has crushing chest pain and is sweating`: the red alert appears at once; tap the **Call** button: the dialler opens with the number.
4. (https only) Allow location: nearest hospitals appear on their own; Deny location: the search-by-area box and the maps link appear.
5. Directions link opens Google Maps (or its app) with the route; the optional map shows pins and can be panned with one finger.
6. Sign up, close the browser fully, reopen: still logged in; log out; log in with a wrong password: the error says nothing about which part was wrong.
7. Turn on dark mode and rotate to landscape: still readable.
8. Repeat 1 to 3 on: iPhone Safari, Android Chrome, and one older/cheap phone if you can.

## 2. Load test

`scripts/evaluate/load_test.py` floods your own server (nothing external is called). Two phases:

```
python -m uvicorn backend.app.main:app --port 8000 --no-access-log           # default limits
python scripts/evaluate/load_test.py --phase protection

$env:RATE_LIMIT_PER_MIN="0"; $env:AUTH_RATE_LIMIT_PER_MIN="0"; $env:AUTH_DB="$env:TEMP\load_users.sqlite3"   # limits off, throw-away accounts
python -m uvicorn backend.app.main:app --port 8000 --no-access-log
python scripts/evaluate/load_test.py --phase capacity --with-accounts
```

Results (`evaluation/results/system/load_test_*.json`):

| what | load | result |
|---|---|---|
| static files and health | 400 requests, 40 at once | 60 / s; median 53 ms, p95 2.1 s (health asks the language model's server each time, which is slow while it is busy) |
| emergency check (rules only) | 600 requests, 40 at once | 120 / s; p95 0.9 s; every one answered |
| emergency chat (full reply) | 300 requests, 30 at once | 161 / s; p95 0.22 s; every reply was an emergency reply |
| **health questions, model saturated** | 14 at once (the model answers one at a time) | 8 answered by the model, 6 got the trusted-text fallback after the 45 s wait; none failed |
| **emergency chats during that** | 40 meanwhile | **p95 81 ms**, all answered (the model queue does not touch emergencies) |
| sign-up (slow password hashing) | 24, 8 at once | 17 / s, p95 0.65 s, all created |
| rate limit | 60 harmless requests in 0.4 s from one address | 30 accepted, 30 refused with 429 and `Retry-After: 60` |

**One real defect found and fixed.** The per-address limit also applied to emergency messages. Many phones share one public address (mobile
carriers, a campus, a household), so a flood from somebody else could get a real emergency refused, and the page then showed "Slow down a
little" with no emergency number. Now a message the rule engine classes as an emergency is never rate-limited on `/api/chat` or
`/api/emergency/check` (the rule engine calls no model and no outside service, so it costs milliseconds), and the "slow down" message carries the
emergency numbers anyway. Tests: `test_an_emergency_message_is_never_rate_limited...` and a new frontend test. The load test now sends an
emergency in the middle of a flood and checks it is still answered.

**What it does not cover:** one machine, one user at a time scripted by one process; no long soak test; the map-service routes (they call
OpenStreetMap and Google, which we must not flood); a deployed server behind a proxy (where the client address must come from a trusted header,
or every visitor will share one rate-limit bucket: part of deployment, not done here).

## 3. Live checks that need your keys

Cannot be run for you: `.env` has no Google key or sign-in app, and putting secrets in chat would expose them. When you have them, put them in
`.env` (see `.env.example`), start the server, and run:

```
python scripts/evaluate/live_check.py              # or --only places
python scripts/evaluate/eval_locator.py            # the fuller Phase 9 evaluation, now with Google first
```

* **Google Places** (`GOOGLE_MAPS_API_KEY`; enable "Places API (New)" and billing; restrict the key to that API). The script asks Google *only* (no
  OpenStreetMap backup, so you know the answer is Google's) for hospitals around AIIMS Delhi, Victoria Hospital Bengaluru and KEM Mumbai, and checks
  the right one is among the nearest, phones are present and distances are sensible. A handful of requests, cents at most.
Until then, e-mail and password accounts are tested by `backend/tests/test_auth.py` (39 tests; the Google and GitHub sign-in was removed) and Google Places only against recorded
replies and the OpenStreetMap routes.
