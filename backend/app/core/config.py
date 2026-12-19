"""Settings read from environment variables / the project's .env file (never commit .env)."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[3]
load_dotenv(ROOT / ".env")


def _flag(name: str, default: bool) -> bool:
    return os.getenv(name, "1" if default else "0").strip().lower() not in ("0", "false", "no", "off")


@dataclass(frozen=True)
class Settings:
    provider: str = "ollama"             # "ollama" (local, free), "gemini" (Google, needs a key) or "anthropic" (Claude API, needs a key)
    # --- local model through Ollama
    ollama_host: str = "http://localhost:11434"
    ollama_model: str = "qwen2.5:3b"     # fits a 4 GB GPU; bigger models (7-8B) are slower here
    ollama_num_ctx: int = 4096
    ollama_timeout_s: float = 60.0       # a normal answer takes 3-8 s; Ollama itself sometimes stalls ~2 min (GPU-discovery watchdog)
    ollama_keep_alive: str = "2h"        # keep the model in VRAM between questions (a cold start costs up to a minute)
    # --- Claude API (LLM_PROVIDER=anthropic). The API key is NOT a setting: the SDK reads ANTHROPIC_API_KEY from the environment (.env), so it never appears here, in logs or in a repr.
    model: str = "claude-opus-5-5"       # ANTHROPIC_MODEL; claude-sonnet-5-5 is cheaper, claude-haiku-5-5 cheapest
    effort: str = "medium"               # low | medium | high | xhigh | max ("low" costs less and is often enough for chat)
    max_tokens: int = 8000               # output ceiling per answer, thinking included (current models always think); actual use is usually far lower
    timeout_s: float = 45.0              # one attempt; with one retry the page's own 130 s limit is never reached
    llm_max_retries: int = 1             # the SDK retries connection errors, 429 and 5xx
    llm_calls_per_min: int = 20          # a ceiling on paid calls for the whole server (0 = off); above it the source passage is shown instead
    history_turns: int = 3               # earlier question and answer pairs sent with a follow-up question (0 = none)
    llm_fallback: str = "none"           # "ollama": if Claude fails, let the local model write the answer, and say so; "none": show the source passage
    use_fallbacks: bool = True           # server-side refusal fallback (beta server-side-fallback-2026-07-01)
    judge_model: str = "claude-opus-5-5"
    # --- Google Gemini (LLM_PROVIDER=gemini). The API key is NOT a setting: it is read from GEMINI_API_KEY when the client is made, so it never appears here, in logs or in a repr.
    gemini_model: str = "gemini-3.5-flash-lite"      # GEMINI_MODEL
    gemini_max_tokens: int = 2048        # ceiling for one answer, the model's thinking included
    gemini_thinking: str = "low"         # minimal | low | medium | high: less thinking is faster and cheaper
    # --- hospital search (Phase 9)
    maps_provider: str = "auto"          # auto = Google Places if a key is set, otherwise OpenStreetMap; or "google" / "osm"
    google_maps_api_key: str = field(default="", repr=False)    # never printed: repr=False keeps it out of logs and tracebacks
    maps_include_contact: bool = True    # phone / opening hours / rating: Google bills these at a higher tier
    maps_osm_fallback: bool = True       # try OpenStreetMap when the map API fails (it should: in an emergency every route counts)
    # --- web API (Phase 10)
    cors_origins: tuple = ("http://localhost:5173", "http://127.0.0.1:5173", "http://localhost:3000", "http://127.0.0.1:3000")
    rate_limit_per_min: int = 30         # requests per client address and route per minute (0 = off)
    max_message_chars: int = 2000
    warmup: bool = True                  # load the retriever and the language model in the background at start-up
    llm_concurrency: int = 1             # answers generated at the same time (one GPU); emergencies never wait for this
    llm_wait_s: float = 45.0             # how long a request waits for a free slot before showing the trusted text instead
    # --- sentence checking (Phase 12)
    grounding: str = "auto"              # "nli" = check meaning, "lexical" = check words only, "auto" = meaning if the model is on this machine
    nli_model_dir: str = ""              # empty = %LOCALAPPDATA%/healthcare-assistant/models/nli-deberta-v3-xsmall (scripts/tools/fetch_nli_model.py)
    nli_entail_min: float = 0.8          # how sure the model must be that a passage supports a sentence (chosen on the dev passages)
    # --- accounts (optional: nothing on the site requires one)
    auth_db: str = ""                    # SQLite file with the accounts; empty = %LOCALAPPDATA%/healthcare-assistant/users.sqlite3 (outside OneDrive)
    session_hours: int = 12              # how long a login lasts without "remember me" (and the cookie ends with the browser)
    remember_days: int = 30              # ... and with "remember me"
    auth_rate_limit_per_min: int = 10    # login / sign-up attempts per client address per minute (0 = off)
    cookie_secure: bool = False          # always mark the login cookie Secure; it is also set automatically on https pages

    @property
    def has_api_key(self) -> bool:
        # the Anthropic SDK also accepts ANTHROPIC_AUTH_TOKEN or an `ant auth login` profile
        return bool(os.getenv("ANTHROPIC_API_KEY") or os.getenv("ANTHROPIC_AUTH_TOKEN"))

    @property
    def has_gemini_key(self) -> bool:
        return bool(os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY"))

    @property
    def hosted(self) -> bool:
        """True when answers are written by an outside service (Gemini or Claude): what is sent leaves this computer."""
        return self.provider in ("anthropic", "gemini")

    @property
    def has_maps_key(self) -> bool:
        return bool(self.google_maps_api_key.strip())

    @property
    def accounts_path(self) -> Path:
        if self.auth_db:
            return Path(self.auth_db)
        base = os.getenv("LOCALAPPDATA") or str(Path.home() / ".local" / "share")
        return Path(base) / "healthcare-assistant" / "users.sqlite3"

    @property
    def nli_path(self) -> Path:
        if self.nli_model_dir:
            return Path(self.nli_model_dir)
        base = os.getenv("LOCALAPPDATA") or str(Path.home() / ".local" / "share")
        return Path(base) / "healthcare-assistant" / "models" / "nli-deberta-v3-xsmall"


def get_settings() -> Settings:
    d = Settings()
    return Settings(
        provider=os.getenv("LLM_PROVIDER", d.provider).lower(),
        ollama_host=os.getenv("OLLAMA_HOST", d.ollama_host).rstrip("/") if os.getenv("OLLAMA_HOST", "").startswith("http") else d.ollama_host,
        ollama_model=os.getenv("OLLAMA_MODEL", d.ollama_model),
        ollama_num_ctx=int(os.getenv("OLLAMA_NUM_CTX", d.ollama_num_ctx)),
        ollama_timeout_s=float(os.getenv("OLLAMA_TIMEOUT_S", d.ollama_timeout_s)),
        ollama_keep_alive=os.getenv("OLLAMA_KEEP_ALIVE", d.ollama_keep_alive),
        model=(os.getenv("ANTHROPIC_MODEL") or os.getenv("LLM_MODEL") or d.model).strip(),      # LLM_MODEL is the older name, still read
        effort=os.getenv("LLM_EFFORT", d.effort),
        max_tokens=max(256, int(os.getenv("ANTHROPIC_MAX_TOKENS") or os.getenv("LLM_MAX_TOKENS") or d.max_tokens)),
        timeout_s=float(os.getenv("LLM_TIMEOUT_S", d.timeout_s)),
        llm_max_retries=max(0, int(os.getenv("LLM_MAX_RETRIES", d.llm_max_retries))),
        llm_calls_per_min=max(0, int(os.getenv("LLM_MAX_CALLS_PER_MIN", d.llm_calls_per_min))),
        history_turns=min(10, max(0, int(os.getenv("LLM_HISTORY_TURNS", d.history_turns)))),
        llm_fallback=os.getenv("LLM_FALLBACK", d.llm_fallback).strip().lower(),
        use_fallbacks=_flag("LLM_USE_FALLBACKS", True),
        judge_model=os.getenv("LLM_JUDGE_MODEL", d.judge_model),
        gemini_model=(os.getenv("GEMINI_MODEL") or d.gemini_model).strip(),
        gemini_max_tokens=max(256, int(os.getenv("GEMINI_MAX_TOKENS") or d.gemini_max_tokens)),
        gemini_thinking=os.getenv("GEMINI_THINKING", d.gemini_thinking).strip().lower(),
        maps_provider=os.getenv("MAPS_PROVIDER", d.maps_provider).lower(),
        google_maps_api_key=(os.getenv("GOOGLE_MAPS_API_KEY") or os.getenv("GOOGLE_PLACES_API_KEY") or "").strip(),
        maps_include_contact=_flag("MAPS_INCLUDE_CONTACT", True),
        maps_osm_fallback=_flag("MAPS_OSM_FALLBACK", True),
        cors_origins=tuple(o.strip() for o in os.getenv("CORS_ORIGINS", ",".join(d.cors_origins)).split(",") if o.strip()),
        rate_limit_per_min=int(os.getenv("RATE_LIMIT_PER_MIN", d.rate_limit_per_min)),
        max_message_chars=int(os.getenv("MAX_MESSAGE_CHARS", d.max_message_chars)),
        warmup=_flag("WARMUP", True),
        # one local GPU handles one answer at a time; a hosted API can serve several
        llm_concurrency=max(1, int(os.getenv("LLM_CONCURRENCY") or (4 if os.getenv("LLM_PROVIDER", d.provider).lower() in ("anthropic", "gemini") else d.llm_concurrency))),
        llm_wait_s=float(os.getenv("LLM_WAIT_S", d.llm_wait_s)),
        grounding=os.getenv("GROUNDING", d.grounding).strip().lower(),
        nli_model_dir=os.getenv("NLI_MODEL_DIR", d.nli_model_dir).strip(),
        nli_entail_min=float(os.getenv("NLI_ENTAIL_MIN", d.nli_entail_min)),
        auth_db=os.getenv("AUTH_DB", d.auth_db).strip(),
        session_hours=max(1, int(os.getenv("SESSION_HOURS", d.session_hours))),
        remember_days=max(1, int(os.getenv("REMEMBER_DAYS", d.remember_days))),
        auth_rate_limit_per_min=int(os.getenv("AUTH_RATE_LIMIT_PER_MIN", d.auth_rate_limit_per_min)),
        cookie_secure=_flag("COOKIE_SECURE", False),
    )
