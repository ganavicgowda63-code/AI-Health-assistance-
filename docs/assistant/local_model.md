# The local language model (Ollama)

The default way answers are written: free, and nothing leaves this computer. To use the Claude API instead, see [claude_api_integration.md](claude_api_integration.md).

## Setup on this machine

The laptop has an RTX 3050 with 4 GB of VRAM, so a 3-4B model fits entirely on the GPU; 7-8B models would spill into slow system memory.

1. Ollama is installed and running (`ollama serve`).
2. Get the model. `ollama pull qwen2.5:3b` kept failing here (the large file comes from a separate storage host whose DNS lookup fails
   intermittently on this network: `no such host`, `connection aborted`). The workaround that worked is
   `python scripts/tools/fetch_local_model.py`: it downloads the same model from Hugging Face over plain HTTP (resumable, SHA-256 checked, saved outside
   the OneDrive project folder under `%LOCALAPPDATA%\healthcare-assistant\models`) and registers it with Ollama as `qwen2.5-3b-local`.
3. `.env` (see `.env.example`): `OLLAMA_MODEL=qwen2.5-3b-local`.
4. Start the server and ask a health question.

| Setting | Default | Notes |
|---|---|---|
| `LLM_PROVIDER` | `ollama` | `anthropic` switches to the Claude API (needs `ANTHROPIC_API_KEY`, billed per use) |
| `OLLAMA_MODEL` | `qwen2.5:3b` | any chat model installed in Ollama |
| `OLLAMA_HOST` | `http://localhost:11434` | |
| `OLLAMA_NUM_CTX` | `4096` | prompt window; 4 passages use about 1,500 tokens |
| `OLLAMA_TIMEOUT_S` | `60` | after this the assistant falls back to showing the trusted passage |
| `OLLAMA_KEEP_ALIVE` | `2h` | how long the model stays in VRAM between questions |

**Reliability note.** Across the evaluation runs (about 150 model requests) three requests took 18-133 s although the model itself needs about 2.5 s.
For the 133 s one the Ollama server log shows the model's own compute took 2.5 s, so the delay came before processing started, inside Ollama. The log also
records a "GPU discovery watchdog timed out" warning (a roughly 2-minute stall) around one earlier stall; I could not find a logged cause for the others.
The 60 s timeout bounds the wait: the user then gets the trusted passage text instead of a generated answer. The server loads the model at start-up.

**Licence note.** Qwen2.5-3B is released under the Qwen Research License (non-commercial research use). Fine for coursework; for a commercial
product choose a permissively licensed model (for example Phi-3.5-mini, MIT).
