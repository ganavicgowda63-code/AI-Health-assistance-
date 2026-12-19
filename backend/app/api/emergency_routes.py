"""Phase 3 endpoint of the rule-based emergency engine.

    POST /api/emergency/detect   {"message": "..."}  ->  {"success": true, "result": {...}}
    GET  /api/emergency/rules    the rule inventory (enabled rules in full; the 168 disabled candidates on request)

PRIORITY: this route calls the rule engine only. It never touches the language model, retrieval, a machine-learning model or hospital search, so it answers in milliseconds even when
all of them are down or busy, and a chatbot answer can never be returned in its place. A client that wants "emergency first" calls this endpoint BEFORE (or in parallel with, but ahead
of the display of) the chat reply, and shows the alert whenever result.risk_level is "emergency". Hospital search is a separate call (POST /api/hospitals/nearby) made afterwards.
"""
from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from ..emergency.emergency_detector import detect_emergency, get_engine

log = logging.getLogger("healthcare.api")
router = APIRouter(prefix="/api")

UNAVAILABLE_TEXT = ("The emergency check could not run, so your message was NOT checked. If this is an emergency, call your local emergency number now "
                    "(in India, 112 is the national emergency number).")


class EmergencyDetectRequest(BaseModel):
    """`message` may be empty or whitespace: the engine answers that safely (it is reported as 'no message', never as 'nothing wrong'). The size limit only protects the server."""
    model_config = ConfigDict(extra="forbid")
    message: str = Field(max_length=20_000)


@router.post("/emergency/detect")
def emergency_detect(body: EmergencyDetectRequest, request: Request):
    result = detect_emergency(body.message)                      # cheap and local; it runs even when the rate limit is hit, because an emergency must never be refused
    if result.get("engine_error"):
        request.state.log_extra = f"emergency_engine_error={result['engine_error']}"
        public = {k: v for k, v in result.items() if k != "engine_error"}       # Phase 12: the exception's class name is logged (above), not sent to the client
        return JSONResponse(status_code=503, content={"success": False, "error": {"code": "emergency_engine_unavailable", "message": UNAVAILABLE_TEXT}, "result": public})
    ip = request.client.host if request.client else "unknown"
    ok, wait = request.app.state.limiter.check(f"emergency-detect:{ip}", 1)
    if not ok and result["risk_level"] != "emergency":           # only an emergency result bypasses the limit (shared addresses: someone else's flood must not block an alert)
        raise HTTPException(429, "Too many requests. Please wait a moment and try again.", headers={"Retry-After": str(wait)})
    request.state.log_extra = f"risk={result['risk_level']} rules={','.join(result['matched_rule_ids']) or '-'}" + (" rate_limit_bypassed=emergency" if not ok else "")
    return {"success": True, "result": result}


@router.get("/emergency/rules")
def emergency_rules(include_candidates: bool = Query(False, description="also list the disabled candidate rules, one per Phase 2 entry")):
    try:
        engine = get_engine()
    except Exception as exc:                                     # noqa: BLE001
        log.error("emergency rule set unavailable error=%s", type(exc).__name__)
        raise HTTPException(503, "The emergency rule set could not be loaded.") from exc
    rs = engine.ruleset
    body = {"success": True, "summary": rs.summary(), "enabled_rules": [r.to_dict() for r in rs.enabled],
            "note": "Prototype rules are project-written and not clinically verified. Candidate rules are the Phase 2 entries (all needs_review) and have no phrases, so they cannot match."}
    if include_candidates:
        body["candidate_rules"] = [r.to_dict() for r in rs.candidates]
    return body
