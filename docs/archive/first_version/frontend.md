> **Archived.** This page describes the first version of the project, which was removed on 2026-12-01. Paths, endpoints and commands here no longer exist.

# Phase 11: the web site (plain HTML, CSS and JavaScript)

> **Superseded in part by the frontend and backend integration.** The chat now uses `POST /api/assistant/message` (the Phase 7 assistant), not `/api/chat`; the automatic location flow, the "add to my earlier message" follow-up, the disease "possible matches" wording and the landing page described below were replaced by the dashboard, an Emergency page (location only on a button press), Hospitals, Recommendations, Availability and Ambulance pages, and a terms and conditions page. The first-build live lookup remains as the "other places" panel. Current descriptions: [frontend_backend_integration.md](../../frontend/frontend_backend_integration.md), [frontend_api_mapping.md](../../frontend/frontend_api_mapping.md), [ui_component_mapping.md](../../frontend/ui_component_mapping.md), [integration_test_report.md](../../frontend/integration_test_report.md). Test counts and the page list in this file describe the earlier site.

Code: `frontend/`. No framework, no build step, nothing to install to run it: `index.html`, `css/styles.css` and ES modules in `js/`. The FastAPI
server serves it, so the site and the API share one address. Node is only used for the tests.
Tests: `cd frontend && npm test` (248 tests), `npm run e2e` (44 checks in a real browser), `npm run contrast` (WCAG AA colour check).
Accounts (log in, sign up, Google and GitHub): [docs/system/accounts.md](../../system/accounts.md).
Server changes for this phase: [docs/archive/first_version/backend_api.md](backend_api.md).

## Run it

With Ollama running, start the server from the project folder and open it. That is all:

```powershell
.\.venv\Scripts\python.exe -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000 --no-access-log
# then open  http://127.0.0.1:8000/
```

`127.0.0.1` and `localhost` both work for the location prompt (browsers treat them as secure); a plain `http://` address on a network does not.
Edit a file in `frontend/` and reload the page: there is nothing to rebuild.

| Command (in `frontend/`, needs Node 22+ and a one-time `npm install`) | What it does |
|---|---|
| `npm test` | 248 unit and page tests in a simulated browser, no network, about 40 s |
| `npm run e2e` | drives the real site in Edge against the real API and model; screenshots go to `e2e/out/` |
| `npm run contrast` | checks every text/background colour pair in both themes against WCAG AA |

## The site

Nine pages, switched by the address (`#/assistant` etc.), with the back button working:

| Page | What it is |
|---|---|
| Home | the landing page: hero, features, how it works (laid out like the design mock-up) |
| AI Assistant | the chat |
| Find Hospitals | hospitals, clinics, pharmacies, dentists, labs, blood banks near you |
| About, Help, Privacy, Disclaimer | plain text pages, written to match what the system really does |
| Log in, Sign up | optional accounts, laid out like the supplied mock-ups (see [accounts.md](../../system/accounts.md)) |

Everywhere: a navy bar with the five pages and **Log in** / **Sign up** (or the person's name and **Log out**), and a footer with quick links, outside
resources (WHO, NHS, MedlinePlus), the notices, the privacy and disclaimer links, and a line "In an emergency call 112 · 108" (tap-to-call, for the
chosen region). There is deliberately **no emergency button in the navbar and no emergency strip under it**. The numbers are in the footer of every
page and on every emergency reply (the red box with call buttons). The **Region** menu that decides them, and the chat's emergency wording, is in
the heading of the assistant and hospital pages.

Behaviour (unchanged by the move from React; it is the same logic):

- **Chat:** laid out like a messaging app (the design for this page is a second mock-up): the assistant's robot avatar and soft bubble on the left, your message in a blue bubble with your avatar on the right, a time under every message, a "Source References" list with a link icon, and a rounded input bar with a round send button. Example questions, source links with the supporting passage one click away, `[1]` markers that link to their source, and a plain
  statement of who wrote each reply (an AI model with its name, or fixed safety text). The conversation survives a visit to another page.
- **Emergency first:** a red box with the call buttons comes above the explanation and first-aid steps.
- **Automatic location:** when a reply contains a `request_location` action (an emergency, or "where is the nearest pharmacy?"), the page asks the
  browser for the position by itself and shows the nearest places inside the same message. The browser's one-time "Allow?" prompt cannot be skipped by
  any website. If it is refused, unavailable, slow or not HTTPS, the person gets the reason, "Try again", a Google Maps "near me" link, the emergency
  number and a typed-area search. Mental-health-only emergencies do not trigger a location request.
- **Follow-up:** the server has no memory between messages, so after "tell me more" the next message offers a ticked box "Add this to my earlier message".
- **Map:** optional. "Show on map" loads Leaflet (a file in `vendor/`, not a CDN) and OpenStreetMap pictures on demand, and is not offered for
  Google-sourced places (Google's terms forbid drawing its data on another map).
- **Errors** are explained in plain words with the emergency number beside anything that matters: server unreachable, slow, rate-limited,
  location refused, lookup failed, message too long. A status banner reports starting up, AI model not running, index missing.
- Light and dark themes, a phone layout (the links go behind a menu button), keyboard use, landmarks, reduced-motion support.

The design follows the supplied mock-up. Two differences, on purpose: the doctor photo is an illustration (an image file can be dropped in later),
and the main button says "Ask a Health Question" instead of "Start Consultation", because this is not a consultation with a doctor. The mock-up's
"Terms of Use" link is left out: legal terms are not something to invent.

### The automatic-location flow

```
user sends a message ──► POST /api/chat ──► reply
                                              │ client_actions contains request_location?
                                              ▼ yes
  alert + first aid are already on screen (never held back by what follows)
  page: "Finding hospitals near you... allow location when your browser asks"  (+ a typed-area box, so nothing blocks)
        navigator.geolocation.getCurrentPosition(high accuracy for emergencies, the server's timeout)
           │ allowed                                   │ denied / unavailable / timeout / not HTTPS
           ▼                                           ▼
  POST /api/hospitals/nearby                  message saying why and how to fix it, "Try again",
  {location, kind, emergency, limit}          a Google Maps "near me" link, the emergency number again,
           │                                  and a typed-area search that still works
           ▼
  cards in the message + attribution + optional map
```

## How it is built

```
frontend/
  index.html            the page shell; loads css/styles.css and js/main.js
  css/styles.css        all styling: colour variables (light and dark), then one section per part of the site
  js/
    main.js, app.js     start-up; builds the header, footer and the page the address asks for
    router.js, dom.js   the #/ router; h() for building elements and a tiny observable store
    api.js              the only code that calls the server (JSON, no cookies, no caching, deadlines, cancel, typed errors)
    state/              chat.js (conversation + automatic location search), health.js (server status), region.js
    lib/                reply.js, nearbyFlow.js, geolocation.js, format.js, messages.js, emergency.js: logic with no DOM
    components/         siteHeader, siteFooter, messageView, facilityList, flowView, composer, nearbyPanel, nearbyMap, ...
    pages/              home, assistantPage, hospitalsPage, info (About, Help, Privacy, Disclaimer)
    data/               emergencyNumbers.js (generated)
  vendor/leaflet/       the map library, copied into the site
  test/                 the tests, helpers (a fake server behind fetch, a fake GPS) and fixtures recorded from the real server
  e2e/                  smoke.mjs (real browser) and check-contrast.mjs
```

Size: 32 small modules, 90 KB (37 KB gzipped) of JavaScript, 26 KB (6 KB gzipped) of CSS, and Leaflet's 45 KB gzipped only when the map is opened.
The browser loads the modules directly (`<script type="module">`), so the first load makes about 30 small requests: fine on this machine, and the
point at which a bundler would be worth adding for a public deployment (Phase 12).

### Decisions worth knowing

- **One server, one address.** `backend/app/main.py` serves `/` and only the `css`, `js` and `vendor` folders (never tests, scripts or
  `node_modules`; tested, including path-traversal attempts). No CORS, no proxy, no Node at run time.
- **A Content-Security-Policy** on every page: scripts, styles and connections only from the site itself, map pictures only from
  `tile.openstreetmap.org`, no framing, no plugins. It is the second line of defence behind the rule below, and the browser test shows it does
  not break the page or the map.
- **Untrusted data is never HTML.** Facility names, addresses and websites come from OpenStreetMap, which anyone can edit. Everything is added as
  text nodes or element properties (`js/dom.js`); icons are fixed strings; the map only gets numbers and DOM text. The server keeps only `http(s)`
  websites, and the page checks every link again (`safeHref`, `telHref`). Tests feed it `javascript:` links and markup in names and in replies.
- **The page parses the server's `text`.** The server composes it from prose, a `Sources:` paragraph, a hospital block and the disclaimer. The page
  shows sources and hospitals as structured data, so it removes those paragraphs and draws cards where the block was. This is coupled to the
  wording, so `backend/tests/test_frontend_contract.py` pins every pattern. If a pattern stops matching, nothing is removed: the page shows a
  fact twice rather than losing a safety line. Page tests run against replies recorded from the live server
  (`python scripts/capture_frontend_fixtures.py` records them again).
- **The emergency numbers are copied into the page** (`js/data/emergencyNumbers.js`, made by `scripts/export_frontend_data.py`) so they show when the
  API is down. A backend test fails if the copy differs from `emergency/rules.py`.
- **The conversation is never stored.** It lives in memory. The browser keeps the region choice (`localStorage`) and, only while someone is logged
  in, the login cookie, which page scripts cannot read. A test checks that no message, position or password reaches storage, cookies or any URL.
  Only the account calls send cookies; chat, nearby and health requests send none (a real-browser run found that sending none on the account calls
  as well made the browser discard the login: tested now).
- **Pages are rebuilt only when the route changes**, so a hash change to the page already shown (the same link clicked twice) does not wipe what
  someone is typing. Messages are redrawn one by one, so an open "Show the passage" survives other messages arriving.
- **Colours were measured, not assumed:** `npm run contrast` checks 28 pairs in both themes against WCAG AA. It once found two dark-mode failures,
  fixed by separating "red as text" from "red as a fill".

## Testing

| What | File | Tests |
|---|---|---|
| Reply parser (against real server replies), links, distances, emergency numbers, geolocation, API client, search flow | `test/reply`, `format`, `emergency`, `geolocation`, `api`, `nearbyFlow` | 123 |
| The whole chat with a fake server and fake GPS: answers, the automatic-location flow and every way it can fail, follow-up, errors, limits, status banners, region, Find Hospitals, privacy, hostile data | `test/app.test.js` | 49 |
| Landing page, navbar, emergency numbers (strip and footer), mobile menu, routing, focus, text pages | `test/pages.test.js` | 20 |
| Log in and sign up pages, the navbar's account options, Google/GitHub buttons, privacy of the forms | `test/auth.test.js` | 38 |
| Cards and the map rules | `test/facilityList.test.js` | 18 |
| Real Edge against the real API and model (fake GPS at a public landmark), including the policy: home, answer, emergency with hospitals and map, permission refused, Find Hospitals, phone layout in dark mode | `e2e/smoke.mjs` | 44 checks |
| What the site relies on from the server, and what the server serves | `backend/tests/test_frontend_contract.py`, `test_api.py` | 22 |
| Accounts on the server | `backend/tests/test_auth.py` | 57 |

The unit tests use the DOM simulator `jsdom` with `@testing-library/dom` (which works with any plain-JavaScript page) and Vitest.

## Known issues and limitations

Found while building this phase and not fixed by it:

1. **An answer can start mid-thought.** The grounding check is lexical and sometimes drops a sentence that is actually supported (for "What causes
   glaucoma?" it drops "Glaucoma is caused by fluid buildup..., which raises pressure", 4 times out of 4). The next sentence then begins "This pressure
   damages the optic nerve...". Dropping the dependent sentence too would turn the answer into "not covered", which is worse. The proper fix is a
   semantic check (an NLI model), planned for Phase 12. The welcome examples avoid this question.
2. **The urgent-warning wording** says "very high fever" for "a headache and a fever for two days": the rule label (Phase 4) is broader than the words.
3. **"Stop" only stops waiting.** The server cannot cancel a generation already running.
4. **No type checking.** Plain JavaScript means the editor and Node catch syntax errors but not wrong shapes of data; the tests and the contract
   tests are what catch those. (The first version, in React and TypeScript, had a type checker.)
5. **Tested in Edge (real) and jsdom (simulated), not on real phones, Safari or Firefox.** ES modules, `AbortController`, `replaceChildren` and the
   Geolocation API are supported by all current browsers, but this was not run on them.
6. **Google Places is still untested live** (no key): its display rules (attribution, no map) are covered by unit tests only.
7. **Not ready to be put on the internet as it is** (Phase 12): HTTPS (geolocation needs it), real client addresses through the proxy so the rate
   limiter means something, a bundle (or HTTP/2) for the many small files, and a map tile provider (the public OpenStreetMap tile servers are for
   light use).
8. **English only**, and `tel:` links on a computer open whatever calling app is set up, if any. On a phone they dial.

## Versions

Run time: none (the browser, and Python for the server). Leaflet 1.9.4 is copied into `vendor/leaflet/` with its licence.
Tests only: Vitest 4.1.12, jsdom 30.1.3, @testing-library/dom 10.4.2, user-event 14.6.12, jest-dom 6.9.1, playwright-core 1.64.1 (uses the installed
Edge, downloads no browser). Exact versions in `package.json` and `package-lock.json`.
