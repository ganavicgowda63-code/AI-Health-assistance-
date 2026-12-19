"""Phase 5 endpoint: POST /api/nlp/process

    request   {"message": "I have severe headaches since yesterday"}
    response  {"success": true, "intent": "symptom_report", "symptoms": [...], "entities": {...}, ..., "emergency_check": {...}}

ORDER OF WORK (the emergency engine keeps priority)
  1. The ORIGINAL message, exactly as received, goes to the Phase 3 emergency engine FIRST. Nothing the NLP pipeline does can change what it sees (the NLP pipeline is not even involved yet).
  2. Then the NLP pipeline runs on the same original message.
  3. The response carries both. `emergency_check` is the Phase 3 result; it has priority over everything the NLP part says. A client must show an emergency alert whenever
     emergency_check.risk_level is "emergency", whatever the intent or symptoms say. The NLP result never edits, hides or softens it.
  If the emergency engine is unavailable the route answers 503 with the emergency engine's fail-safe text (never a result that looks checked).
  If the NLP pipeline cannot process the message, the emergency_check is still returned.
  An emergency result is never rate-limited (same rule as /api/emergency/detect).

The route does not touch the language model, retrieval, the ML model or hospital search. The message text is never logged.
"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from ..emergency import emergency_responses
from ..emergency.emergency_detector import detect_emergency
from ..nlp.nlp_pipeline import process_user_message

router = APIRouter(prefix="/api")

UNAVAILABLE_TEXT = ("The emergency check could not run, so your message was NOT checked. If this is an emergency, call your local emergency number now "
                    "(in India, 112 is the national emergency number).")
PRIORITY_NOTE = ("emergency_check is the independent rule-based emergency engine's answer for the original message. It has priority over every other field: show it first, and never use the "
                 "intent, symptoms or negations below to lower or hide it.")


class NlpProcessRequest(BaseModel):
    """`message` may be empty or whitespace: the pipeline answers that with success false and an error code. The size limit only protects the server."""
    model_config = ConfigDict(extra="forbid")
    message: str = Field(max_length=20_000)


def _compact_emergency(result: dict) -> dict:
    keep = ("risk_level", "emergency_detected", "requires_urgent_attention", "action", "message", "matched_rule_ids", "clarification_question", "emergency_contacts", "verification_status",
            "prototype_notice")
    out = {k: result.get(k) for k in keep}
    out.update(performed_by="phase3_rule_engine", applied_to="original_message", priority_note=PRIORITY_NOTE)
    return out


@router.post("/nlp/process")
def nlp_process(body: NlpProcessRequest, request: Request):
    emergency = detect_emergency(body.message)                      # FIRST, on the exact original text
    if emergency.get("engine_error"):
        request.state.log_extra = f"emergency_engine_error={emergency['engine_error']}"
        return JSONResponse(status_code=503, content={"success": False, "error": {"code": "emergency_engine_unavailable", "message": UNAVAILABLE_TEXT}, "emergency_check": _compact_emergency(emergency)})
    ip = request.client.host if request.client else "unknown"
    ok, wait = request.app.state.limiter.check(f"nlp-process:{ip}", 1)
    if not ok and emergency["risk_level"] != "emergency":
        raise HTTPException(429, "Too many requests. Please wait a moment and try again.", headers={"Retry-After": str(wait)})
    nlp = process_user_message(body.message)                        # the same original text; the pipeline never changes it
    safety_notice = None
    if nlp.get("intent") == "emergency_help" and emergency["risk_level"] != "emergency":
        contacts = emergency_responses.load_contacts()
        safety_notice = ("You asked for emergency help. " + emergency_responses._call_line(contacts) + " This tool cannot call anyone for you.")
    response = dict(nlp)
    response.update(emergency_check=_compact_emergency(emergency), priority=("emergency_alert" if emergency["emergency_detected"] else "emergency_engine_clarification" if emergency["risk_level"] == "needs_clarification" else "none"),
                    safety_notice=safety_notice)
    request.state.log_extra = f"intent={nlp.get('intent')} risk={emergency['risk_level']} ok={nlp.get('success')}" + (" rate_limit_bypassed=emergency" if not ok else "")
    return response
