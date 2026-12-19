> **Archived.** This page describes the first version of the project, which was removed on 2026-12-01. Paths, endpoints and commands here no longer exist.

# Phase 10: FastAPI backend

Code: `backend/app/main.py` (app factory, middleware, error handlers), `backend/app/api/routes.py` (endpoints), `backend/app/api/schemas.py`
(request/response models), `backend/app/core/limiter.py` (rate limiter), `backend/app/core/config.py` (settings).
Tests: `python -m pytest backend/tests/test_api.py` (33 tests, in-process, no network, no model).

## Run it

```powershell
.\.venv\Scripts\python.exe -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000 --no-access-log
```

- The web site (Phase 11) is served from the same address: <http://127.0.0.1:8000/>. Only `frontend/css`, `js` and `vendor` are public. Every page
  carries a Content-Security-Policy; the API's own answers are `Cache-Control: no-store`, the site's files `no-cache`.
- Accounts (optional log in and sign up, Google and GitHub): `/api/auth/*`, described in [docs/system/accounts.md](../../system/accounts.md).
- Interactive docs: <http://127.0.0.1:8000/docs>. Machine-readable schema: `/openapi.json` (Phase 11 is built against it).
- Ollama must be running with the model from Phase 8. At start-up a background thread loads the retrieval index and runs one question so the model is in
  memory; `GET /api/health` shows `"ready": false` until that finishes (about 20-40 s on this laptop). Emergency replies never wait for it.
- `--no-access-log` is deliberate: access logs record URLs and client addresses. The app writes its own one-line log per request
  (`POST /api/chat -> 200 in 4904ms id=3f9a... kind=answer emergency=none`), which never contains the message, a position, or an answer.
- `127.0.0.1` keeps the API on this machine. Only change it after reading the "Before deploying" section (Phase 12).

## Endpoints

| Method and path | Purpose |
|---|---|
| `POST /api/chat` | the assistant: question or symptoms in, grounded answer / emergency alert / hospital list out |
| `POST /api/hospitals/nearby` | facilities near a position or a typed place (what the page calls with a retry) |
| `POST /api/emergency/check` | only the rule-based emergency detector: instant, no model, no map lookup |
| `GET /api/health` | what is ready: language model, retrieval index, map providers (no secrets), and `limits.max_message_chars` for the page's character counter |

Positions are only accepted in POST bodies. They are never put in URLs, because URLs end up in logs and browser history.

### `POST /api/chat`

```json
{ "message": "What is glaucoma?", "region": "IN", "location": {"lat": 12.9716, "lon": 77.5946, "accuracy_m": 25} }
```

`region` (`ANY`, `IN`, `US`, `CA`, `GB`, `EU`, `AU`, case-insensitive) picks the emergency numbers. `location` is optional: send it when the previous
response asked for it. Response (fields the page needs; the full list is in `/docs`):

| Field | Meaning |
|---|---|
| `text` | the reply to show, already containing the disclaimer, citations markers and (in emergencies) the hospital list |
| `kind` | `emergency`, `answer`, `assessment`, `clarify`, `not_covered`, `medication`, `hospital`, `smalltalk`, `out_of_scope`, `unavailable` |
| `emergency_level` | `emergency`, `urgent`, `info`, `none` (show a red banner for `emergency`) |
| `sources` | cited passages: `n`, `title`, `source`, `url`, `cited_text` |
| `facilities`, `location_source` | nearby places, nearest first, and the attribution text that **must** be displayed next to them |
| `client_actions` | things the page must do: `[{"type": "request_location", "reason": "emergency", "high_accuracy": true, "timeout_ms": 8000}]` |
| `fallback_links` | a "hospitals near me" maps link that works even when every lookup failed |
| `degraded` | `true` when the language model was unavailable or busy and trusted text is shown instead |
| `llm` | only `{"used": bool, "model": str}`: drafts, usage and internal errors stay on the server |
| `request_id`, `elapsed_ms` | for support questions and timing; the id is also the `X-Request-ID` header |

### The automatic-location flow (what Phase 11 must do)

1. Send the message. In an emergency without a position the response has `client_actions[0].type == "request_location"`, and the alert and first aid
   are already in `text`: show them at once.
2. The page calls `navigator.geolocation.getCurrentPosition` by itself (no button; the browser's one-time permission prompt cannot be skipped, and the page
   must be served over HTTPS or from `localhost`). The React page does exactly this: see [docs/archive/first_version/frontend.md](frontend.md).
3. On success, send the same message again with `location`, or call `/api/hospitals/nearby` directly with `{"location": ..., "emergency": true}`. On
   failure or denial, show `fallback_links.maps_search` and the emergency number.

### `POST /api/hospitals/nearby`

`{"location": {...} | "place": "Koramangala" , "kind": "hospital", "limit": 5, "emergency": false, "region": "IN"}`: exactly one of `location` or `place`.
`kind` is `hospital`, `clinic`, `pharmacy`, `dentist`, `laboratory` or `blood_bank`. The response is the locator result (`ok`, `facilities`, `source`,
`fallback`, ...). `error` is always a code: empty on success, `place_not_found` or `lookup_failed` on failure. Which provider failed, and why, is never
returned (a successful search can carry the note of a failed wider-radius pass internally; that is dropped too). Facility `website` values are
`http(s)` links only: OpenStreetMap tags can be edited by anyone, so `javascript:` and similar values are removed on the server.

## Errors

Every error has the same shape: `{"error": {"code": "...", "message": "..."}}`.

| Status | `code` | When |
|---|---|---|
| 413 | `payload_too_large` | body over 32 KB, refused from the headers before it is read |
| 422 | `invalid_request` | bad JSON fields; `error.fields` lists field names and reasons, **never the submitted values** |
| 429 | `rate_limited` | too many requests; the `Retry-After` header says how many seconds |
| 500 | `internal_error` | anything unexpected; no stack trace or exception text |

If the assistant itself crashes while the message is an emergency, the endpoint still returns the emergency alert from the plain rule-based detector
(with `degraded: true`) instead of an error. An ordinary question gets the 500.

## Settings (environment variables or `.env`)

| Variable | Default | Meaning |
|---|---|---|
| `CORS_ORIGINS` | `http://localhost:5173,http://127.0.0.1:5173,http://localhost:3000,http://127.0.0.1:3000` | browser origins allowed to call the API (comma-separated). Other origins get no CORS headers |
| `RATE_LIMIT_PER_MIN` | `30` | per client address, per route; `0` turns it off |
| `MAX_MESSAGE_CHARS` | `2000` | longest accepted message |
| `WARMUP` | `1` | load the index and model at start-up in a background thread |
| `LLM_CONCURRENCY` | `1` | simultaneous language-model calls (a 4 GB GPU runs one at a time) |
| `LLM_WAIT_S` | `45` | how long a request waits for its turn before it gets the trusted-text fallback |

## Design decisions

- **Emergencies never wait for the model.** They are answered by rules and the locator. The model semaphore is only taken in the grounded-answer path, so
  a long queue of health questions cannot delay an emergency alert. Tested (`test_a_busy_model_falls_back_to_trusted_text_and_never_blocks_an_emergency`).
- **One model call at a time by default.** Ollama on a 4 GB GPU queues requests anyway; a visible, bounded queue with a fallback beats every request
  timing out together.
- **Private by construction.** No message, position, answer or exception text is logged (tested with a sentinel string and real coordinates through every
  route, including the crash paths). Validation errors do not echo input. All responses carry `Cache-Control: no-store`, `Referrer-Policy: no-referrer`.
- **The assistant is created on first use, and warm-up is optional**, so importing the app and running the tests costs nothing.

## Limitations

- The rate limiter and the model queue are **per process and in memory**. Run one worker (the default). A multi-worker deployment needs a shared store.
- The client address is the socket address. Behind a reverse proxy every user would look like one client; Phase 12 must pass the real address through
  (`--proxy-headers` with a trusted proxy) before the limiter means anything there.
- The 32 KB cap checks the declared `Content-Length`; a chunked body without one is still bounded by the field limits (message 10,000 characters).
- No authentication. That is fine on `127.0.0.1`; a public deployment needs at least the rate limit tuned, HTTPS, and a decision on who may call it.
- Only the Google Places path would send a position to a third party that is not OpenStreetMap, and only when `GOOGLE_MAPS_API_KEY` is set. With no key,
  the coordinates (blurred to 3 decimals, about 100 m) go to Nominatim/Overpass.

## Before deploying (Phase 12 checklist)

HTTPS in front of the API, `CORS_ORIGINS` set to the real page only, proxy headers configured, one worker, the log level checked, and the disclaimer and
map attributions visible in the UI.
