# HealthAssist AI: an educational healthcare assistant

HealthAssist AI is an educational prototype that gives source-backed general health information, looks for emergency warning signs and helps find nearby hospitals.

> **Safety disclaimer.** This project provides general health information only. It is **not a medical device**, is **not clinically validated**, cannot diagnose and does not replace a doctor. Its emergency detection is a set of simple rules that **can miss emergencies**. If you or anyone near you may be in danger, **call your local emergency number immediately** (112 in India; 108 is an ambulance number in many but not all Indian states). Nothing here dispatches, books or tracks an ambulance, and no hospital, doctor or appointment availability is confirmed in real time.

## Features

- **Emergency detection first.** The rules read the original message before anything else and cover breathing, chest pain, stroke, unconsciousness, bleeding, allergic reaction, seizure, poisoning and overdose, self-harm, serious injury and meningitis or sepsis. An emergency is answered at once with the verified numbers, never waits for a search or a model, and a broken check is never an all-clear.
- **Source-backed answers.** WHO, NHS, MedlinePlus and NIH text (46,862 passages) in a local vector database. Answers cite the passages they came from; dose and diagnosis requests are refused. A local model (Ollama) writes them by default, or Google Gemini or the Claude API if you configure one.
- **Understanding what you write.** Rule-based symptom and intent processing, plus an experimental symptom-category model that abstains when unsure.
- **Hospitals.** 63,763 unverified records, nearest first, searched from your device location or from a location you type (an area, a city or a PIN code), and a live map search for pharmacies, clinics and labs.
- **Honestly empty.** No ambulance-provider data exists here, so the ambulance directory is empty.
- **One web site** in plain HTML, CSS and JavaScript, served by the same server, with light and dark modes and privacy, terms and disclaimer pages.

## What is not in this repository

Some files are left out because their licences do not allow redistribution or they are too large for GitHub: the knowledge base, the hospital and ambulance databases, the hospital, symptom and question-and-answer datasets, the trained symptom model and the data cleaning reports. `data/metadata/` records where each dataset came from and its licence.

A fresh clone therefore has the code, the emergency rules and their source sentences, but **no hospital search, no sourced answers and no symptom model** until the data is collected and built (see Installation), and several tests need that data. Data files keep their own licences; the repository's licence covers the code.

## Project structure

```text
backend/
  app/
    main.py             the web application
    api/                one file of routes per area
    core/  auth/        settings, rate limiting, optional accounts
    assistant/          the order of work for a chat message
    emergency/          emergency detection rules
    emergency_support/  emergency numbers, instructions, ambulance information
    nlp/  ml/  rag/     understanding, the experimental model, retrieval and cited answers
    llm/                Gemini, Claude and Ollama wrappers, instructions, answer checks
    hospitals/          the hospital directory
    places/             live map search
  tests/                Python tests; data_pipeline/ checks the datasets
frontend/               the web site (js/, css/, vendor/), its tests (test/) and browser checks (e2e/)
data/
  processed/            cleaned datasets
  medical_documents/    WHO, NHS and MedlinePlus pages
  metadata/  reports/   where each dataset came from, and the cleaning records
  knowledge_base/       the vector database (built locally)
  db/                   hospital and ambulance databases (built locally)
  models/               the trained symptom-category model
scripts/
  data/                 collecting and cleaning datasets
  evaluate/             evaluations, load test, live checks
  reports/              scripts that write documents
  tools/                setup, model downloads, accounts, test fixtures
evaluation/             labelled cases (cases/) and saved results (results/)
docs/                   documentation by topic: see docs/README.md
```

The original dataset downloads are not inside the project. `RAW_DATA_DIR` in `.env` says where they are; they are needed only to rebuild `data/processed/`.

## Installation

Requirements: Windows (tested on Windows 11 only), **Python 3.13**, and, for the frontend tests only, **Node 22 or newer** and Microsoft Edge. No GPU is required.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt           # exact tested versions: requirements.lock.txt
python scripts/tools/check_env.py
```

Large files are built locally (re-runnable):

```powershell
python -m backend.app.hospitals.build_hospital_db                # hospital directory
python -m backend.app.emergency_support.ambulance_import init    # EMPTY ambulance directory
python -m backend.app.rag.build_knowledge_base                   # knowledge base: minutes to about an hour on CPU
python -m backend.app.ml.train_model                             # only if data/models/ is missing (about 30 minutes)
python scripts/tools/fetch_nli_model.py                          # optional: 283 MB model for the sentence check
```

## Settings

Settings are read from `.env` in the project root (never commit it; `.env.example` lists every option). **Keep keys in `.env` only.**

| Setting | Meaning |
|---|---|
| `LLM_PROVIDER`, `OLLAMA_MODEL` | local model (default): [setup](docs/assistant/local_model.md) |
| `LLM_PROVIDER=gemini`, `GEMINI_API_KEY`, `GEMINI_MODEL` | Google Gemini writes the answers; read the terms and privacy notes first: [guide](docs/assistant/gemini_integration.md) |
| `LLM_PROVIDER=anthropic`, `ANTHROPIC_API_KEY`, `ANTHROPIC_MODEL` | the Claude API writes the answers, billed per use: [guide](docs/assistant/claude_api_integration.md) |
| `RAW_DATA_DIR` | where the original dataset downloads are |
| `COOKIE_SECURE` | set to `1` for any HTTPS deployment |
| `AUTH_DB` | location of the accounts database |
| `EMERGENCY_DISABLED_RULES` | operator control for emergency rules (can only reduce coverage) |
| `GOOGLE_MAPS_API_KEY` | optional, for the live map search |

## Run

```powershell
.\.venv\Scripts\python.exe -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000 --no-access-log
```

Open <http://127.0.0.1:8000/>. The server also serves the web site, so there is nothing to build. Use `127.0.0.1` or `localhost`: browsers only share a location with secure pages. Interactive API documentation is at <http://127.0.0.1:8000/docs>.

## Test

```powershell
python -m pytest                                     # all Python tests; no network or paid calls
cd frontend; npm install; npm test; cd ..            # web page tests
cd frontend; npm run contrast; cd ..                 # colour contrast of both themes
cd frontend; npm run e2e; cd ..                      # browser test: server running with LLM_PROVIDER=ollama and Ollama up, AUTH_DB set to a throw-away file
python scripts/tools/capture_integration_fixtures.py # re-record the server answers the page tests use
```

## Measured results

| Area | Result | Report |
|---|---|---|
| Emergency rules | the rules flag all 16 harder test cases (7 before), but they were written with those cases in view, so this says nothing about how many real emergencies they catch | [system test report](docs/system/phase12_integration_test_report.md) |
| Symptom-category model | held-out accuracy 47.0%, abstains on 64%; **not a diagnostic model** | [ML evaluation](docs/ml/phase12_ml_evaluation.md) |
| NLP | held-out 37 of 44 | [NLP evaluation](docs/nlp/phase12_nlp_evaluation.md) |
| Retrieval | right page in the top 5 for 91% of question-derived queries | [RAG evaluation](docs/rag/phase12_rag_evaluation.md) |
| Speed | emergency rules about 0.25 ms; a local-model answer about 6 s | [performance](docs/system/phase12_performance_report.md) |

## Known limitations

Read [the full list](docs/system/phase12_known_limitations.md) before relying on anything. Not clinically validated. The emergency rules miss real emergencies. Hospital data is unverified and incomplete. There is no ambulance-provider data, and nothing here confirms that a hospital is open or has space. The knowledge base has no India-specific guidance. The Claude API path has not been run against the real API. The Gemini path has had only a short connection check, not an evaluation of its answers, and Google's terms forbid using it to provide medical advice. Not done: a custom domain, deployment, and the operator's name, contact and governing law on the terms and privacy pages.

---

*Educational prototype. In an emergency, call your local emergency number (112 in India).*
