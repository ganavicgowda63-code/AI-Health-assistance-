"""GET /api/health: what is ready (language model, knowledge base, sentence checker, map providers). No secrets, and no paid or slow call."""
from __future__ import annotations

import requests
from fastapi import APIRouter, Request

from ..rag.config import get_rag_settings

router = APIRouter(prefix="/api")


@router.get("/health")
def health(request: Request):
    state, cfg = request.app.state, request.app.state.settings
    comp: dict = {}
    if cfg.provider == "ollama":
        info = {"provider": "ollama", "model": cfg.ollama_model, "reachable": None, "model_installed": None}
        if state.probe_ollama:
            try:
                tags = requests.get(f"{cfg.ollama_host}/api/tags", timeout=2).json().get("models", [])
                names = {m.get("name", "") for m in tags}
                info.update(reachable=True, model_installed=cfg.ollama_model in names or f"{cfg.ollama_model}:latest" in names)
            except (requests.exceptions.RequestException, ValueError):
                info.update(reachable=False, model_installed=False)
        comp["language_model"] = info
    else:
        model, configured = (cfg.gemini_model, cfg.has_gemini_key) if cfg.provider == "gemini" else (cfg.model, cfg.has_api_key)
        comp["language_model"] = {"provider": cfg.provider, "model": model, "configured": configured,      # yes or no only: never the key
                                  "fallback": "ollama" if cfg.llm_fallback == "ollama" else None}
    comp["retrieval_index"] = {"present": (get_rag_settings().chroma_dir / "chroma.sqlite3").is_file()}      # a file check only
    order = (["google"] if cfg.has_maps_key and cfg.maps_provider in ("auto", "google") else [])
    order += ["nominatim", "overpass"] if (not order or cfg.maps_osm_fallback) else []
    model_files = (cfg.nli_path / "model.safetensors").is_file()          # a file check only: the health page must stay instant
    comp["sentence_checker"] = {"mode": cfg.grounding, "meaning_model_on_disk": model_files,
                                "in_use": "meaning-based" if cfg.grounding != "lexical" and model_files else "word-based"}
    comp["maps"] = {"providers_in_order": order, "google_key_configured": cfg.has_maps_key}
    llm_ok = all(comp["language_model"].get(k) in (True, None) for k in ("reachable", "model_installed", "configured"))
    return {"status": "ok" if comp["retrieval_index"]["present"] and llm_ok else "degraded",
            "ready": bool(state.ready or state.warmup_skipped), "warmup_error": state.warmup_error, "components": comp,
            "limits": {"max_message_chars": cfg.max_message_chars},       # the page uses this for its character counter
            "emergency_detection": "always available"}
