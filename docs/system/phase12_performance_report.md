# Phase 12: performance report

Measured on 2026-11-20 on the development laptop (Windows, CPU for these measurements; the 3-billion-parameter language model runs through Ollama on the same machine), by `python scripts/eval_phase12.py perf`. Raw numbers: `evaluation/results/system/phase12_results.json` (section `perf`) and `perf_run.log`. **These are single-machine, single-user, warm-cache measurements, not a capacity plan.** No load test was run (nothing was done that could corrupt a database; the databases were only read).

**Method.** `time.perf_counter`, 3 warm-up calls discarded, then N timed runs, all in one process. Inputs vary where noted (the 31 emergency-scenario messages in rotation for the engine and NLP; one fixed symptom sentence for the ML model; fixed positions in Bengaluru and Mumbai for hospital search). The 95th percentile is the value at rank ceil(0.95 N); with N = 5 to 15 it is close to the maximum and should be read as "the slow end", not a statistic. "API round trip" is an in-process `TestClient` request: routing, middleware (request id, size limit, headers), validation, the handler and JSON encoding, but **no network and no browser**; it has a floor of about 9 ms on this machine for even the cheapest route.

## 1. Components (milliseconds)

| Component | Runs | Mean | Median | p95 | Max |
|---|---|---|---|---|---|
| **Emergency detection** (Phase 3, rules) | 2,000 | 0.272 | **0.249** | 0.437 | 0.963 |
| NLP processing (Phase 5) | 300 | 0.283 | **0.267** | 0.450 | 1.400 |
| ML inference (Phase 4, linear SVM) | 500 | 0.982 | **0.874** | 1.513 | 3.406 |
| Hospital search, 10 km radius, 20 results (Phase 8) | 100 | 24.6 | **21.9** | 30.1 | 201.2 |
| Hospital search, 50 km radius (Mumbai, about 1,800 candidates) | 50 | 59.1 | **55.2** | 78.8 | 211.2 |
| Recommendation, 10 km, specialty filter, 10 results (Phase 10) | 30 | 49.3 | **45.1** | 67.4 | 67.5 |
| Recommendation, 25 km Mumbai (about 1,300 candidates) | 15 | 102.2 | **88.7** | 257.7 | 257.7 |
| RAG retrieval only (Phase 6: embed the question, search ChromaDB, gate) | 40 | 27.3 | **27.3** | 31.1 | 32.8 |
| RAG full answer: retrieval plus generation by the local 3B model | 5 | 7,566 | **6,334** | 12,348 | 12,348 |

First RAG call in a process (loads the embedding model and the vector database): **11,975 ms** (the API starts a background warm-up so the first user does not wait for it). The full-answer figure is dominated by the language model on this laptop; with a faster or hosted model it would differ.

## 2. API round trips (milliseconds, in-process, 100 runs each; 30 for the chat route)

| Route | Mean | Median | p95 | Max |
|---|---|---|---|---|
| `GET /api/health` | 9.2 | 8.1 | 9.9 | 56.4 |
| `POST /api/emergency/detect` | 9.3 | **9.1** | 11.4 | 14.5 |
| `POST /api/emergency/assistance` (emergency message) | 9.6 | **9.4** | 11.2 | 12.8 |
| `GET /api/emergency/contacts` | 9.3 | 8.5 | 10.7 | 52.5 |
| `POST /api/nlp/process` | 9.9 | 9.6 | 12.5 | 16.0 |
| `POST /api/assistant/message` (emergency message) | 9.1 | **8.9** | 12.0 | 14.4 |
| `POST /api/chat` (emergency message; the web page's route) | 10.1 | **10.0** | 11.5 | 18.0 |
| `GET /api/hospitals/{id}/availability` | 12.8 | 12.7 | 16.7 | 19.9 |
| `GET /api/ambulance/status` | 10.9 | 10.5 | 15.5 | 17.6 |
| `POST /api/hospitals/nearby` (10 km, 10 results) | 71.4 | 66.9 | 91.1 | 134.9 |
| `POST /api/emergency/nearby-hospitals` (5 results) | 79.3 | 69.4 | 108.1 | 533.2 |
| `POST /api/hospitals/recommend` (cardiology, 10 km) | 148.9 | 144.0 | 172.2 | 681.0 |

## 3. Findings

- **The emergency path is the fastest thing in the system**: about 0.25 ms for the rules and about 9 to 10 ms for a full API round trip on all three emergency routes (Phase 3 detect, the Phase 11 assistance answer, the Phase 7 assistant, and the web page's chat route), because none of them waits for NLP, ML, retrieval, a model, a hospital search or a database.
- **A slow optional service cannot delay it.** With the hospital search made to take 2 seconds, the emergency assistance answer took **7.7 ms** and the search was never called; another test makes a 5-second search or retrieval and checks the emergency answer returns in under a second (`test_slow_or_broken_optional_services_cannot_delay_or_remove_an_emergency_answer`).
- **Hospital discovery** is tens of milliseconds in the database (median 22 ms) and about 70 ms through the API for 10 results. The difference (response building, validation, the test client) was not separately measured. **Recommendation** is about 45 ms in the engine and about 145 ms through the API, because it evaluates and explains **every** candidate in the radius (hundreds to thousands) before choosing the top results; around Mumbai at 25 km the engine takes about 90 ms (p95 258 ms) and a 100 km radius would take longer.
- **Retrieval** (27 ms) is not the bottleneck; **answer generation by the local model** (about 6 s median, up to 12 s in 5 runs) is. Both retrieval and generation happen only for knowledge questions after the emergency check has passed.
- Outliers: occasional max values (for example 533 ms for one `nearby-hospitals` call, 681 ms for one `recommend` call) are single slow calls, probably from the operating system or the database file cache; with 100 runs they do not move the median or the p95.
- Concurrency was not measured; the language model is limited to one concurrent answer by design (`LLM_CONCURRENCY`, default 1) and emergencies never wait for that slot.

## 4. Reproduce

```bash
python scripts/eval_phase12.py perf       # about 3 minutes; the language-model figure needs Ollama running
python scripts/eval_phase12.py emergency  # includes the "slow hospital search" delay test
```
