"""Phase 6 endpoint: POST /api/rag/ask

    request   {"question": "What are the common symptoms of dengue?"}
    response  {"success": true, "answer": "...", "sources": [{"title", "organization", "url", ...}], "retrieval_status": "success", "disclaimer": "...", "emergency_check": {...}, ...}

ORDER OF WORK (the emergency engine keeps priority; the architecture of the task)
  1. The ORIGINAL question goes to the Phase 3 emergency engine FIRST, before any retrieval, language-model call or NLP. If it reports an emergency, the route answers with the emergency engine's own
     message and verified numbers and STOPS: no retrieval, no model, no waiting. A retrieved document or a generated answer can never override or delay it.
  2. Otherwise the Phase 5 NLP pipeline reads the same question for its INTENT. A message that is not a knowledge question (find a hospital, book an appointment, a request for emergency help, small talk)
     is not sent to retrieval: the answer says which part of the application handles it. Hospital search stays a separate component.
  3. Otherwise the RAG pipeline retrieves from the knowledge base and generates a cited answer, or says plainly that the knowledge base could not support one.
The response always carries `emergency_check` (the Phase 3 result) and `priority`. If the emergency engine itself is unavailable the route answers 503 with its fail-safe text (never a result that looks
checked). An emergency result is never rate-limited. The question text is never logged.
"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from ..emergency import emergency_responses
from ..emergency.emergency_detector import detect_emergency
from ..nlp.nlp_pipeline import process_user_message
from ..rag.rag_pipeline import get_pipeline
from ..rag.response_generator import DISCLAIMER
from .nlp_routes import UNAVAILABLE_TEXT, _compact_emergency

router = APIRouter(prefix="/api")

NOT_A_QUESTION = {
    "hospital_search": "That looks like a request to find a hospital or clinic. Hospital search is a separate part of this application (it needs your location); I answer health-information questions here.",
    "appointment_request": "Booking appointments is not something this application can do. I answer health-information questions here.",
    "general_conversation": "Hello! Ask me a health-information question, for example \"What are the common symptoms of dengue?\".",
    "emergency_help": "You asked for emergency help.",
}


class RagAskRequest(BaseModel):
    """`question` may be empty or whitespace: the pipeline answers that with success false. The size limit only protects the server."""
    model_config = ConfigDict(extra="forbid")
    question: str = Field(max_length=20_000)


def _base(question: str, emergency: dict, **kw) -> dict:
    out = {"success": True, "question": question, "answer": None, "sources": [], "retrieval_status": "skipped", "answered": False, "generation_status": "skipped", "disclaimer": DISCLAIMER,
           "emergency_check": _compact_emergency(emergency), "priority": "none", "notes": [], "warnings": [], "retrieval": None, "model": None}
    out.update(kw)
    return out


@router.post("/rag/ask")
def rag_ask(body: RagAskRequest, request: Request):
    emergency = detect_emergency(body.question)                       # 1. FIRST, on the exact original text
    if emergency.get("engine_error"):
        request.state.log_extra = f"emergency_engine_error={emergency['engine_error']}"
        return JSONResponse(status_code=503, content={"success": False, "error": {"code": "emergency_engine_unavailable", "message": UNAVAILABLE_TEXT}, "emergency_check": _compact_emergency(emergency)})
    ip = request.client.host if request.client else "unknown"
    ok, wait = request.app.state.limiter.check(f"rag-ask:{ip}", 1)
    if not ok and emergency["risk_level"] != "emergency":
        raise HTTPException(429, "Too many requests. Please wait a moment and try again.", headers={"Retry-After": str(wait)})
    bypass = " rate_limit_bypassed=emergency" if not ok else ""
    if emergency["emergency_detected"]:                               # the emergency path answers alone: nothing below can delay or override it
        request.state.log_extra = f"risk=emergency rag=skipped{bypass}"
        return _base(body.question, emergency, answer=emergency["message"], retrieval_status="skipped_emergency", generation_status="emergency_priority", priority="emergency_alert",
                     notes=["The emergency engine reported an emergency, so no retrieval or answer generation was done."])
    intent = process_user_message(body.question)                      # 2. the same original text; the NLP never changes it
    name = intent.get("intent") if intent.get("success") else None
    extra = {"nlp_intent": name}
    if name in NOT_A_QUESTION:
        text = NOT_A_QUESTION[name]
        if name == "emergency_help":
            text += " " + emergency_responses._call_line(emergency_responses.load_contacts()) + " This tool cannot call anyone for you."
        request.state.log_extra = f"intent={name} risk={emergency['risk_level']} rag=skipped{bypass}"
        return _base(body.question, emergency, answer=text, retrieval_status="not_applicable", generation_status="not_a_knowledge_question",
                     priority="emergency_engine_clarification" if emergency["risk_level"] == "needs_clarification" else "none", **extra)
    pipeline = getattr(request.app.state, "rag_pipeline", None) or get_pipeline()
    result = pipeline.ask(body.question)                              # 3. retrieval + cited answer
    status = 503 if result.get("retrieval_status") == "unavailable" else 200
    result.update(emergency_check=_compact_emergency(emergency), priority="emergency_engine_clarification" if emergency["risk_level"] == "needs_clarification" else "none", **extra)
    request.state.log_extra = f"risk={emergency['risk_level']} retrieval={result.get('retrieval_status')} generation={result.get('generation_status')}{bypass}"
    if status == 503:
        return JSONResponse(status_code=503, content=result)
    return result
