# Google Gemini integration

With `LLM_PROVIDER=gemini`, Google Gemini writes the health-information answers of the chat assistant. It writes only from passages retrieved from the project's library, and every sentence is checked before it is shown. It uses the official Google Gen AI SDK for Python (`google-genai`).

## Read this before using it with other people

These points come from Google's Gemini API Additional Terms (effective 23 March 2026) as read on 19 December 2026. Check the [current terms](https://ai.google.dev/gemini-api/terms) yourself.

- The services may not be used in clinical practice, to provide medical advice, or in a manner overseen by a medical device regulator.
- They are for professional or business purposes, not consumer use.
- API users must be 18 or older, and an application must not be directed at, or likely to be used by, people under 18.
- On the **free tier**, Google may use what is sent to improve its products, and human reviewers may read it. Google says not to send sensitive or personal information. Health questions are sensitive.
- On the **paid tier** (a billed Google Cloud project) content is not used to improve products. Applications offered to users in the EEA, Switzerland or the UK must use the paid tier.

In short: use the free tier only with made-up test questions, and take legal advice before offering this to the public.

## Setup

1. Create a key in [Google AI Studio](https://aistudio.google.com/apikey).
2. Add these lines to `.env` in the project root. Never put the key in `.env.example`, in code or in the frontend.

   ```text
   LLM_PROVIDER=gemini
   GEMINI_API_KEY=your_gemini_api_key_here
   GEMINI_MODEL=gemini-3.5-flash-lite
   ```

3. Restart the server. Settings are read at start-up.

   ```powershell
   .\.venv\Scripts\python.exe -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000 --no-access-log
   ```

4. `GET /api/health` should show `"provider": "gemini"` and `"configured": true`. It never shows the key.

A new key can take a minute to start working. To go back to the local model, set `LLM_PROVIDER=ollama`.

This folder is inside OneDrive, so `.env` is copied to your OneDrive account. `.gitignore` keeps it out of Git, not out of cloud sync.

## Settings

| Setting | Default | Meaning |
|---|---|---|
| `GEMINI_API_KEY` | none | The key. `GOOGLE_API_KEY` is also accepted. |
| `GEMINI_MODEL` | `gemini-3.5-flash-lite` | Any text model your key can use. |
| `GEMINI_MAX_TOKENS` | 2048 | Output ceiling for one answer, thinking included. |
| `GEMINI_THINKING` | `low` | `minimal`, `low`, `medium` or `high`. |
| `LLM_TIMEOUT_S` | 45 | Time limit for one attempt. |
| `LLM_MAX_RETRIES` | 1 | Retries for network and server errors. A rate limit (429) is not retried. |
| `LLM_MAX_CALLS_PER_MIN` | 20 | Ceiling for the whole server. |
| `LLM_HISTORY_TURNS` | 3 | Earlier turns sent with a follow-up. |
| `LLM_FALLBACK` | `none` | `ollama` lets the local model answer if Gemini fails, and the reply says so. |

## Order of work for a message

1. **Emergency rules.** They read the original message first. If they match, the reply is sent at once with the warning category, instructions and verified numbers. Gemini, retrieval, the model and hospital search are not waited for.
2. If the rule engine fails, the chat stops with a fail-safe message. A failed check is never an all-clear.
3. **NLP** extracts symptoms, duration, severity and body parts.
4. Questions about doctors, appointments or visit preparation are answered from fixed text (no model).
5. **Retrieval** finds passages, keeps the pages whose title is about the asked topic, prefers NHS, WHO and MedlinePlus pages over the older MedQuAD copy, and gives one numbered source per page. If nothing is close enough, the reply says the library does not cover it and Gemini is not called.
6. **Gemini** writes sections from those passages only.
7. **Sentence check.** Each sentence must be supported by a passage it cites; unsupported sentences and medicine directions are removed.
8. The page shows the reply under headings: health information, symptoms and possible causes, emergency assessment, recommended next steps, nearby hospitals, relevant doctors, sources. Add `?debug=1` to the address (before the `#`) to see the model name and how the reply was made.

Gemini never decides whether something is an emergency and cannot change the result of the rules. It has no tools: it cannot search the web or look up hospitals or doctors. "No rule matched" does not mean someone is safe.

## Doctors and hospitals

- Hospitals come from the project's directory, nearest first, from the device location or a typed area, city or PIN code. The records are unverified and nothing confirms that a hospital is open or accepting patients.
- There is no verified doctor or availability data. The chat suggests a kind of specialist from a fixed table (not reviewed by a clinician) and says: "Currently, verified doctor information is unavailable. Please contact the hospital directly to confirm the appropriate specialist."
- Gemini is never asked for doctor names.

## When something goes wrong

The reply shows the source passage instead of a written answer, with a plain warning. Provider error text is never shown.

| Code | Cause |
|---|---|
| `not_configured` | No key. Nothing is sent. |
| `auth_failed` | Wrong or revoked key. |
| `permission_denied` | The key may not use this model. |
| `model_not_found` | `GEMINI_MODEL` is wrong. |
| `rate_limited`, `rate_limited_local` | Google's limit, or this server's. |
| `billing` | No credit on the account. |
| `timeout`, `network`, `unavailable` | The service could not be reached in time. |
| `bad_request` | The request was rejected: check the model and settings. |
| `empty_response`, `invalid_response` | The reply could not be used. |

A reply blocked by Google's safety filters is treated as a refusal. Emergency detection and hospital search work without Gemini.

## What is sent and kept

- Sent to Google: the question, retrieved passages, names of symptoms mentioned earlier, and recent turns. E-mail addresses and long digit runs are removed. **Names are not removed.**
- Requests ask Google not to log them (`store=False`). This does not change the terms above.
- The server logs token counts and error codes, never message text or the key.
- Recent turns and symptom names stay in server memory for about an hour, for follow-ups.
- Messages and passages are passed to the model as data. The system instructions tell it to ignore instructions inside them, and the sentence check applies whatever the model returns.

## Cost

Google's paid price for `gemini-3.5-flash-lite` was about $0.30 per million input tokens and $2.50 per million output tokens when checked in December 2026. Test calls used about 1,000 to 1,700 input and 40 to 460 output tokens, so roughly $0.001 to $0.002 per answer. Check the [pricing page](https://ai.google.dev/gemini-api/docs/pricing). Free-tier limits are shown in AI Studio.

## Tests

`backend/tests/test_gemini_integration.py` and `frontend/test/gemini.test.js` use stand-ins and make no real calls. `conftest.py` hides real keys from the Python tests.

Scripts that use the configured provider (`scripts/evaluate/live_check.py`, `eval_phase6_rag.py`, and the browser test against a running server) use Gemini while `.env` says so, which counts against your quota.

## Live check, 19 December 2026

Made-up questions through the running application with `gemini-3.5-flash-lite`:

- Headache with two follow-ups, dehydration, dizziness, the common cold, and fever with cough returned cited sections.
- "Severe chest pain and I cannot breathe" returned the emergency reply in 0.4 s without calling Gemini.
- A dose request was refused without calling Gemini.
- One fever-and-cough request out of about a dozen calls came back empty; the same question answered on the next attempt. After a wording change to the instructions, 16 of 16 symptom reports were answered. The sample is small, so the change is not proven to have removed the cause.

This shows that the connection works. It is not a clinical evaluation of the answers.
