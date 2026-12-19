"""Phase 7 endpoint: POST /api/assistant/message

    request   {"message": "I have a headache and fever", "session_id": "session_123"}          (session_id is optional)
    response  {"success": true, "response": "...", "intent": "symptom_report", "emergency_detected": false, "risk_level": "no_rule_matched", "sources": [...], "requires_clarification": false, ...}

The route is a thin adapter: all coordination is in backend/app/assistant/assistant_orchestrator.py (emergency engine first, then NLP, optional ML, RAG, the existing LLM wrappers).
  * An emergency is never rate-limited: when the limit is hit, the cheap rule engine screens the message and only a non-emergency is refused with 429.
  * Empty / non-text / over-long input -> 422 in the project's error format (the message is never echoed back).
  * The emergency engine unavailable -> 503 with the safe "NOT checked" text and nothing else attempted.
  * Everything else is 200, including "could not support an answer", refusals and degraded answers (`degraded: true`), so the page can show the text.
The message text is never logged: only the status, intent and risk level.
"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from ..assistant import get_orchestrator

router = APIRouter(prefix="/api")


class AssistantMessageRequest(BaseModel):
    """`message` may be empty or whitespace: the orchestrator rejects that itself (422). The size limit only protects the server."""
    model_config = ConfigDict(extra="forbid")
    message: str = Field(max_length=20_000)
    session_id: str | None = Field(default=None, max_length=200)


@router.post("/assistant/message")
def assistant_message(body: AssistantMessageRequest, request: Request):
    orch = getattr(request.app.state, "assistant_orchestrator", None) or get_orchestrator()
    ip = request.client.host if request.client else "unknown"
    ok, wait = request.app.state.limiter.check(f"assistant:{ip}", 1)
    bypass = ""
    if not ok:
        screened = orch.screen(body.message)                         # cheap, local, no model: an emergency must never be refused because somebody else shares the address
        if not (screened and (screened.get("emergency_detected") or screened.get("risk_level") == "emergency")):
            raise HTTPException(429, "Too many requests. Please wait a moment and try again.", headers={"Retry-After": str(wait)})
        bypass = " rate_limit_bypassed=emergency"
    result = orch.process_message(body.message, body.session_id)
    request.state.log_extra = f"status={result['status']} intent={result['intent']} risk={result['risk_level']}{bypass}"
    if result["status"] == "emergency_check_unavailable":
        return JSONResponse(status_code=503, content=result)
    if result["status"] == "rejected":
        err = result.get("error", {})
        return JSONResponse(status_code=422, content={**result, "error": {"code": err.get("code", "invalid_request"), "message": err.get("message", "The message is not valid.")}})
    return result
