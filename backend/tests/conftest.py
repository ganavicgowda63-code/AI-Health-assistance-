"""Unit tests must not depend on what happens to be installed on the machine that runs them: the meaning-based sentence checker
(a 283 MB model fetched by scripts/tools/fetch_nli_model.py) is switched off for every test unless a test asks for it by name."""
import pytest

from backend.app.llm import ollama as llm_ollama


@pytest.fixture(autouse=True)
def no_meaning_model_unless_asked(monkeypatch, request):
    if "real_nli" not in request.keywords:
        monkeypatch.setattr(llm_ollama, "get_checker", lambda *_a, **_k: None)
