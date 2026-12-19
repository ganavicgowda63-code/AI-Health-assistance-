"""Applies to every test folder listed in pytest.ini."""
import os

import pytest

HOSTED_MODEL_VARIABLES = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_MODEL", "ANTHROPIC_MAX_TOKENS",
                          "GEMINI_API_KEY", "GOOGLE_API_KEY", "GEMINI_MODEL", "GEMINI_MAX_TOKENS", "GEMINI_THINKING", "GOOGLE_GENAI_USE_VERTEXAI")

# Module-scoped fixtures and imports run before the per-test fixture below, and importing the settings loads .env. An empty value set here first stops .env
# from filling in a real key (load_dotenv never replaces a variable that already exists).
for _name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "GEMINI_API_KEY", "GOOGLE_API_KEY"):
    os.environ[_name] = ""
os.environ["ANTHROPIC_BASE_URL"] = os.environ["GOOGLE_GEMINI_BASE_URL"] = "http://127.0.0.1:9"
os.environ["LLM_PROVIDER"] = "ollama"


@pytest.fixture(autouse=True)
def no_real_hosted_model_calls(monkeypatch):
    """Routine tests never spend API credits or send anything outside. Whatever .env or the shell holds, a test sees no key, uses the local-model setting unless it
    chooses otherwise, and both SDKs are pointed at a closed port on this machine, so even a mistake cannot reach the real APIs."""
    for name in HOSTED_MODEL_VARIABLES:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "http://127.0.0.1:9")
    monkeypatch.setenv("GOOGLE_GEMINI_BASE_URL", "http://127.0.0.1:9")
    monkeypatch.setenv("LLM_PROVIDER", "ollama")
