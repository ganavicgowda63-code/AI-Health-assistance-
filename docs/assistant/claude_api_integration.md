# Claude API integration

HealthAssist AI can use Anthropic's Claude API to write the AI Assistant's answers. The local model (Ollama) stays the default; Claude is used only when the server is configured for it.

**Status (2026-11-28).** Built and tested with a mocked client and with a stand-in API server on the same computer. **It has not been run against the real Anthropic API**, because no API key was available. Nothing here is clinically validated: this is an educational prototype, not a medical device.

## 1. Turn it on

All settings go in the `.env` file in the project root. `.env` is git-ignored. Never put the key in code, in `frontend/`, in `.env.example`, in a chat or in a screenshot.

1. Install the dependencies (this includes the official Anthropic Python SDK, `anthropic>=2.9,<3`; version 2.9.0 is pinned in `requirements.lock.txt`):

   ```powershell
   .\.venv\Scripts\python.exe -m pip install -r requirements.txt
   ```

2. Open `.env` and set:

   ```text
   LLM_PROVIDER=anthropic
   ANTHROPIC_API_KEY=your_api_key_here
   ANTHROPIC_MODEL=claude-opus-5-5
   ```

   Replace `your_api_key_here` with your own key from the Anthropic Console. `ANTHROPIC_MODEL` is optional. Set a monthly spend limit in the Console before the first use.

3. Restart the server:

   ```powershell
   .\.venv\Scripts\python.exe -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000 --no-access-log
   ```

4. Check <http://127.0.0.1:8000/api/health>. `components.language_model` should show `"provider": "anthropic"` and `"configured": true`. `configured` only means a key is present: it does not prove the key works, because the server makes no paid call at start-up. Ask one health question to confirm. The reply should include the line "Written by Claude (model name), from the sources above."

To switch back to the local model, set `LLM_PROVIDER=ollama` and restart.

### Settings

| Setting | Default | Meaning |
|---|---|---|
| `LLM_PROVIDER` | `ollama` | `anthropic` uses the Claude API |
| `ANTHROPIC_API_KEY` | none | your key; read from the environment by the SDK only |
| `ANTHROPIC_MODEL` | `claude-opus-5-5` | model name; `claude-sonnet-5-5` and `claude-haiku-5-5` cost less (the older name `LLM_MODEL` is still read) |
| `ANTHROPIC_MAX_TOKENS` | `8000` | ceiling for one answer, including the model's thinking (minimum 256) |
| `LLM_EFFORT` | `medium` | `low`, `medium`, `high`, `xhigh`, `max`; lower is cheaper and faster |
| `LLM_TIMEOUT_S` | `45` | seconds per attempt |
| `LLM_MAX_RETRIES` | `1` | SDK retries for connection errors, rate limits and server errors |
| `LLM_MAX_CALLS_PER_MIN` | `20` | calls per minute for the whole server process (`0` removes the limit) |
| `LLM_HISTORY_TURNS` | `3` | earlier question and answer pairs sent with a follow-up (`0` to `10`; `0` stores nothing) |
| `LLM_FALLBACK` | `none` | `ollama` lets the local model answer when Claude fails |
| `LLM_USE_FALLBACKS` | `1` | the API's server-side fallback for declined requests (section 7) |
| `LLM_CONCURRENCY` | `4` with Claude, `1` with Ollama | answers written at the same time |
| `LLM_WAIT_S` | `45` | how long a request waits for a free slot |

## 2. Architecture

The integration reuses the existing assistant. There is no second chatbot and no new endpoint: the page still calls `POST /api/assistant/message`.

| Part | File |
|---|---|
| Settings | `backend/app/core/config.py` |
| Claude wrapper: request, errors, call limit, cache, optional fallback | `backend/app/llm/claude.py` |
| Instructions given to the model | `backend/app/llm/prompts.py` (`CHAT_SYSTEM_PROMPT`) |
| Checks on the model's answer, user-facing error messages | `backend/app/rag/response_generator.py` |
| Retrieval (Phase 6), unchanged ranking and threshold | `backend/app/rag/` |
| Order of work, follow-ups | `backend/app/assistant/assistant_orchestrator.py`, `session_store.py` |
| Page: model attribution, status banner, privacy text | `frontend/js/components/`, `frontend/js/pages/info.js` |

The browser never talks to Anthropic. It sends the message and a session id to this server, and receives the reply.

## 3. Request flow

```text
message
  -> input checks (empty, not text, too long)
  -> emergency rule engine (Phase 3), on the original words
       emergency            -> fixed emergency reply. Stop. Claude is not called.
       needs clarification  -> the engine's question. Stop. Claude is not called.
       engine failed        -> fail-safe "NOT checked" reply. Stop. Claude is not called.
  -> NLP (Phase 5): symptoms and intent
  -> intent
       greeting, hospital search, appointment, unclear -> fixed reply, no call
       dose or diagnosis request                       -> fixed refusal, no call
       symptom report      -> experimental ML category (may abstain) + retrieval
       health question     -> retrieval
       follow-up question  -> retrieval using the earlier topic and the new words
  -> retrieval (Phase 6)
       nothing close enough -> "could not support an answer", no call
  -> Claude, with the retrieved passages as citable documents
  -> checks on the answer
  -> reply with sources
```

### Emergency priority

- The rule engine runs before anything else, on every message, including follow-ups.
- Claude is never asked whether something is an emergency and cannot change the engine's result.
- When the engine reports an emergency, asks for clarification or fails, Claude is not called, and neither is the local fallback.
- Emergency messages are never added to the conversation memory.
- The model is told never to say a person is safe, and an answer containing such a claim is rejected by a pattern check.

**What this does not protect against.** The Phase 3 rules cover a small list of warning signs and miss real emergencies (see [phase12_known_limitations.md](../system/phase12_known_limitations.md), A1). A missed emergency continues as an ordinary question and can be sent to Claude. Every such reply still says that it is not a check of the person's health and tells them to get emergency help if someone seems seriously unwell.

## 4. Grounding and sources

Claude receives only: the question (for a symptom report, a general question built from the symptom names, plus a note listing them and any duration), up to the configured number of earlier turns, and the retrieved passages. The experimental ML category is not sent: the application adds its own labelled sentence about it, and only when the model did not abstain.

After Claude answers:

| Check | Result when it fails |
|---|---|
| The answer cites at least one retrieved passage (native citations) | answer not shown |
| No claim about the person's own health or safety | answer not shown |
| Every dose figure appears in a cited passage | answer not shown |
| Web addresses must appear in a cited passage or its source record | the address is removed |
| Citations must point at a retrieved passage | the citation is dropped |

The sources list under a reply is built by the application from the retrieved passages' own records (title, organisation, link, dates, licence). The model cannot add a source to it.

**Limit of these checks.** They do not verify each sentence. An answer that has one valid citation may still contain other sentences that the passages do not support. The sentence-by-sentence meaning check built in Phase 12 runs only for the local model. Evaluate real Claude answers before relying on them.

The instructions also forbid diagnoses, doses, test results, and invented hospitals, doctors or appointment times, and ask for simple English, short paragraphs and optional plain section labels, at most 220 words. Instructions guide a model; they do not guarantee its behaviour.

## 5. Follow-up questions and privacy

With Claude only, a short question that points back ("How is it treated?", "And in children?") is searched together with the earlier topic, and the last few answered turns are sent with it.

- Detection is rule-based and deliberately narrow. A follow-up it does not recognise is treated as a new question.
- The server keeps those turns in memory only: never on disk or in logs. A session expires after an hour without a message and is cleared at the server's next chat request after that. Turns are also dropped when the server restarts or the session store is full. "New chat" starts a new session; the old turns remain in memory until they expire.
- Only the last `LLM_HISTORY_TURNS` turns are kept and sent, each shortened (500 characters of the question, 1,500 of the answer).
- With the local model, no message text is kept, as before.
- Anthropic receives what is listed in section 4. Read Anthropic's current terms on data use and retention before real users send health information. The site's privacy page describes this mode; review it with whoever is responsible for privacy before launch.

## 6. Errors

A failure never breaks the chat. The reply shows the closest source passage, marked "Reduced mode", with its link and a plain reason. A declined request is the exception: the reply says that no supported answer could be given. Provider error text is never shown or logged by the application. Do not set `ANTHROPIC_LOG=debug` on a server with real users: the SDK would then write request contents to the log.

| Situation | Code in `llm.status` |
|---|---|
| Key missing (checked before any request; also logged at start-up) | `not_configured` |
| Key rejected | `auth_failed` |
| Key not allowed to use the model | `permission_denied` |
| Model name unknown | `model_not_found` |
| Request rejected | `bad_request` |
| Anthropic rate limit | `rate_limited` |
| This server's own call limit | `rate_limited_local` |
| No answer in time | `timeout` |
| Connection failed | `network` |
| Server error or overload | `unavailable` |
| Answer with no text | `empty_response` |
| Answer that cannot be read | `invalid_response` |
| Model declined (not a failure: no fallback) | `refused` |

Replies that went through the model carry an extra field; replies from the local model without fallback keep their previous shape.

```json
"llm": {"provider": "anthropic", "model": "claude-opus-5-5", "status": "ok", "fallback_from": null, "fallback_reason": null, "cached": false}
```

## 7. Two kinds of fallback

**Server-side refusal fallback (on by default).** For `claude-opus-5-5` and `claude-sonnet-5-5` the request includes Anthropic's `server-side-fallback-2026-07-01` beta with `fallbacks: "default"`. If the model declines a request, the API may have another Claude model answer it. The reply's `llm.model` shows the model that answered. Turn it off with `LLM_USE_FALLBACKS=0`. It is not sent for `claude-haiku-5-5`, which does not support it.

**Local fallback (off by default).** With `LLM_FALLBACK=ollama`, if the Claude call fails, the local Ollama model writes the answer from the same passages. The reply says so, `llm.fallback_from` is `anthropic`, `llm.fallback_reason` holds the code, and the server logs it. The same answer checks apply, plus the local model's sentence check. A refusal by Claude is never passed to the local model, and the emergency and dose or diagnosis rules still run first.

## 8. Cost

The API is billed per use. List prices known when this was written, in US dollars per million tokens (input / output): Opus 5.5 $4 / $20, Sonnet 5.5 $2 / $10, Haiku 5.5 $0.10 / $0.50. Check the current pricing page.

**Rough estimate, not measured:** one answer sends about 2,000 to 4,000 input tokens (instructions, passages, any history). With Opus 5.5 that suggests about 1 to 4 US cents per answer, depending mostly on how much the model thinks. The upper bound is higher: 8,000 output tokens is $0.16 per answer on Opus 5.5.

Controls already in place:

- no call for emergencies, refusals, greetings, hospital or appointment requests, unclear messages, or when retrieval finds nothing;
- no call at server start-up;
- an identical chat request within 10 minutes is answered from memory (up to 100 entries);
- at most `LLM_MAX_CALLS_PER_MIN` calls per minute per server process (retries made by the SDK are not counted);
- at most `RATE_LIMIT_PER_MIN` messages per client address per minute;
- a message length limit (`MAX_MESSAGE_CHARS`), an answer length ceiling, and short history.

These limits are per process and reset on restart. They are not a budget. Set a spend limit in the Anthropic Console. To spend less, try `LLM_EFFORT=low` or a cheaper model, and compare the answers first.

## 9. Security

- The key exists only in `.env` or the server's environment. It is not a field of the settings object, so it cannot appear in a printout of the settings.
- `.gitignore` excludes `.env` and `.env.*`; `.env.example` holds placeholders only.
- The health page reports only whether a key is present.
- Logs record the model, stop reason, token counts and error codes: no question, answer or key.
- The chat endpoint rejects unknown fields, so a browser cannot supply a key or choose a model.
- The server has no authentication on the chat endpoint. Anyone who can reach it can spend your credit within the limits above. Do not expose it publicly without access control, HTTPS and a spend limit.
- If a key is ever shown or committed, revoke it in the Console and create a new one.

## 10. Tests

No test makes a real API call. The root `conftest.py` removes any key from the test environment and points the SDK at a closed local port.

```powershell
# the Claude integration only
.\.venv\Scripts\python.exe -m pytest backend/tests/test_claude_integration.py -q
# everything in Python
.\.venv\Scripts\python.exe -m pytest -q
# the web page
cd frontend; npm test
```

### First run with a real key (not done yet)

1. Complete section 1.
2. Ask: "What are the symptoms of asthma?" Check the sources and the "Written by Claude" line.
3. Ask: "How is it treated?" Check that the answer is about asthma.
4. Ask: "I have severe chest pain". Check for the emergency reply.
5. Ask: "What dose of paracetamol should I take?" Check for the refusal.
6. Read the server log for `claude answer` lines and note the token counts to correct the cost estimate.
