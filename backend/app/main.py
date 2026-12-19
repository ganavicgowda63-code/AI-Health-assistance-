"""The FastAPI application (Phase 10).

Run it (not as admin, only on this machine unless you know what you are doing):

    python -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000 --no-access-log

and open http://127.0.0.1:8000/ : the same server also serves the web site (frontend/: plain HTML, CSS and JavaScript), so the page and
the API share one address and no CORS is involved.

`--no-access-log` matters: access logs record every URL, and this API treats what people ask about their health as private.
The application itself logs only a request id, route, status, time and the kind of answer, never the message or any location.
"""
from __future__ import annotations

import logging
import mimetypes
import re
import threading
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from .api.assistant_routes import router as assistant_router
from .api.emergency_routes import router as emergency_router
from .api.emergency_support_routes import router as emergency_support_router
from .api.hospital_routes import router as hospital_router
from .api.nlp_routes import router as nlp_router
from .api.health_routes import router as health_router
from .api.rag_routes import router as rag_router
from .auth.routes import router as auth_router
from .core.config import Settings, get_settings
from .core.limiter import RateLimiter

log = logging.getLogger("healthcare.api")
if not log.handlers:                                     # uvicorn only configures its own loggers: without this the request lines never show
    _h = logging.StreamHandler()
    _h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    log.addHandler(_h)
    log.setLevel(logging.INFO)
SITE_DIR = Path(__file__).resolve().parents[2] / "frontend"
SITE_FOLDERS = ("css", "js", "vendor")          # the only parts of frontend/ that are public: not tests, scripts or node_modules
# Windows can map .js to text/plain, and browsers refuse module scripts with that type
mimetypes.add_type("text/javascript", ".js")
mimetypes.add_type("text/css", ".css")
# The page builds everything from text nodes, and this is the second line of defence against injected script. Map pictures come
# from OpenStreetMap; the API is the same origin. (The interactive /docs page loads its own scripts from a CDN, so it is exempt.)
CSP = ("default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data: https://tile.openstreetmap.org; connect-src 'self'; "
       "font-src 'self'; object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'")
MAX_BODY_BYTES = 32 * 1024
_SAFE_ID = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")
INTERNAL_ERROR = "Something went wrong on our side. If this is an emergency, call your local emergency number now."


def _risky_range(value: str) -> bool:
    """A Range header with several ranges (the quadratic-time case of the Starlette advisory) or an absurd length. A single range, which is all a browser or media player needs, passes."""
    return "," in value or len(value) > 120


def _error(status: int, code: str, message: str, headers: dict | None = None, **extra) -> JSONResponse:
    # `success: false` matches the Phase 8 to 11 services, which answer every error as {"success": false, "error": {code, message}}; clients can test either key
    return JSONResponse({"success": False, "error": {"code": code, "message": message, **extra}}, status_code=status, headers=headers)


def create_app(locator=None, settings: Settings | None = None, warmup: bool | None = None, probe_ollama: bool = True, geocoder=None) -> FastAPI:
    """locator / geocoder / warmup / probe_ollama exist so tests can run the real app with fakes and no network."""
    cfg = settings or get_settings()

    def warm_nlp() -> None:
        """Phase 5: read the Phase 2 vocabulary and load the lemmatiser now, so the first /api/nlp/process call is not slow. Independent of the assistant."""
        try:
            from .nlp.nlp_pipeline import process_user_message
            process_user_message("I have a headache")
        except Exception as exc:                                    # noqa: BLE001
            log.warning("nlp warm-up failed: %s", type(exc).__name__)

    def warm_orchestrator(app: FastAPI) -> None:
        """Load NLP, the ML model and the retriever, then (local model only) put the language model in memory, so the first real question is not slow.
        A hosted model needs no warm-up, and asking it anything here would be a paid call at every start."""
        try:
            if cfg.provider == "anthropic" and not cfg.has_api_key:
                log.error("configuration: LLM_PROVIDER=anthropic but ANTHROPIC_API_KEY is not set (add it to the .env file); answers will show source passages until it is")
            if cfg.provider == "gemini" and not cfg.has_gemini_key:
                log.error("configuration: LLM_PROVIDER=gemini but GEMINI_API_KEY is not set (add it to the .env file); answers will show source passages until it is")
            if cfg.provider == "gemini":
                log.warning("gemini: what people type is sent to Google. On the free tier Google may use it and people may read it: use a billed project for real users (docs/assistant/gemini_integration.md)")
            from .assistant import get_orchestrator
            log.info("assistant orchestrator warm-up: %s", get_orchestrator().warm())
            if cfg.provider == "ollama":
                from .llm.ollama import load_model
                load_model(cfg)
        except Exception as exc:                                    # noqa: BLE001
            app.state.warmup_error = type(exc).__name__
            log.warning("warm-up failed: %s", type(exc).__name__)
        finally:
            app.state.ready = True

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if cfg.warmup if warmup is None else warmup:
            threading.Thread(target=warm_nlp, daemon=True).start()
            threading.Thread(target=warm_orchestrator, args=(app,), daemon=True).start()
        yield

    app = FastAPI(title="AI Healthcare Assistant API", version="1.0",
                  description="General health information only: not a diagnosis and not a substitute for a doctor.", lifespan=lifespan)
    app.state.settings, app.state.locator, app.state.geocoder, app.state.lock = cfg, locator, geocoder, threading.Lock()
    app.state.limiter, app.state.probe_ollama = RateLimiter(cfg.rate_limit_per_min), probe_ollama
    app.state.ready, app.state.warmup_error = False, None
    # accounts: the database is opened at the first login or sign-up, not at start-up
    app.state.auth_store = None
    app.state.auth_limiter = RateLimiter(cfg.auth_rate_limit_per_min)
    app.state.auth_email_limiter = RateLimiter(0 if cfg.auth_rate_limit_per_min <= 0 else 8, window_s=900)
    app.state.warmup_skipped = not (cfg.warmup if warmup is None else warmup)

    app.add_middleware(CORSMiddleware, allow_origins=list(cfg.cors_origins), allow_methods=["GET", "POST", "OPTIONS"],
                       allow_headers=["Content-Type", "X-Request-ID"], expose_headers=["X-Request-ID", "Retry-After"], max_age=600)

    @app.middleware("http")
    async def guard(request: Request, call_next):
        sent = request.headers.get("x-request-id", "")
        rid = sent if _SAFE_ID.match(sent) else uuid.uuid4().hex[:12]
        request.state.request_id, request.state.log_extra = rid, ""
        t0 = time.perf_counter()
        try:
            if int(request.headers.get("content-length") or 0) > MAX_BODY_BYTES:
                response = _error(413, "payload_too_large", "The request is too large.")
            elif _risky_range(request.headers.get("range", "")):
                response = _error(416, "range_not_supported", "Only a single byte range is supported.")      # Phase 12: Starlette < 0.49.1 CPU-exhaustion advisory (CVE-2025-62727), kept as a second line after the upgrade
            elif "\\" in request.scope.get("path", "") or b"\\" in request.scope.get("raw_path", b"") or b"%5c" in request.scope.get("raw_path", b"").lower():
                response = _error(400, "bad_request", "Invalid request.")                                      # Phase 12: a backslash can only be a Windows UNC path for StaticFiles (advisory CVE-2026-48818, fixed only in Starlette 1.1)
            else:
                response = await call_next(request)
        except ValueError:                                           # a non-numeric Content-Length header
            response = _error(400, "bad_request", "Invalid request.")
        response.headers["X-Request-ID"] = rid
        path = request.url.path
        # health questions and positions must not sit in any cache; the site's own files may be kept but must be re-checked
        response.headers["Cache-Control"] = "no-store" if path.startswith("/api") else "no-cache"
        if not path.startswith(("/docs", "/redoc")):
            response.headers["Content-Security-Policy"] = CSP
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        log.info("%s %s -> %s in %dms id=%s %s", request.method, request.url.path, response.status_code,
                 (time.perf_counter() - t0) * 1000, rid, request.state.log_extra)
        return response

    @app.exception_handler(RequestValidationError)
    async def invalid(request: Request, exc: RequestValidationError):
        # field names and reasons only: pydantic's default error echoes the submitted value, i.e. the user's message or position
        fields = [{"field": ".".join(str(p) for p in e["loc"][1:]) or "body", "message": e["msg"]} for e in exc.errors()]
        return _error(422, "invalid_request", "The request is not valid.", fields=fields)

    @app.exception_handler(StarletteHTTPException)             # also covers FastAPI's HTTPException and the router's own 404 / 405
    async def http_error(request: Request, exc: StarletteHTTPException):
        code = {404: "not_found", 405: "method_not_allowed", 422: "invalid_request", 429: "rate_limited"}.get(exc.status_code, "error")
        return _error(exc.status_code, code, str(exc.detail), headers=getattr(exc, "headers", None))

    @app.exception_handler(Exception)
    async def crash(request: Request, exc: Exception):
        log.error("unhandled error id=%s type=%s", getattr(request.state, "request_id", "-"), type(exc).__name__)
        return _error(500, "internal_error", INTERNAL_ERROR)

    app.include_router(health_router)
    app.include_router(emergency_router)          # Phase 3 rule engine: POST /api/emergency/detect, GET /api/emergency/rules
    app.include_router(emergency_support_router)  # Phase 11 emergency assistance (information only; no ambulance dispatch): /api/emergency/contacts|assistance|assistance-status|nearby-hospitals, /api/ambulance/status|providers
    app.include_router(nlp_router)                # Phase 5 NLP: POST /api/nlp/process (emergency engine runs first)
    app.include_router(rag_router)                # Phase 6 RAG: POST /api/rag/ask (emergency engine runs first)
    app.include_router(assistant_router)          # Phase 7 orchestrated assistant: POST /api/assistant/message (emergency engine first)
    app.include_router(hospital_router)           # Phase 8 hospital database: POST /api/hospitals/nearby (also the page's existing request), GET /api/hospitals/search, GET /api/hospitals/{id}
    app.include_router(auth_router)

    if (SITE_DIR / "index.html").is_file():
        @app.get("/", include_in_schema=False)
        def site_index():
            return FileResponse(SITE_DIR / "index.html", media_type="text/html")

        @app.get("/favicon.svg", include_in_schema=False)
        def site_icon():
            return FileResponse(SITE_DIR / "favicon.svg", media_type="image/svg+xml")

        for folder in SITE_FOLDERS:
            if (SITE_DIR / folder).is_dir():
                app.mount(f"/{folder}", StaticFiles(directory=SITE_DIR / folder), name=f"site-{folder}")
    return app


app = create_app()
