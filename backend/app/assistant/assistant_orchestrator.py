"""Phase 7: the assistant orchestrator (educational prototype).

    from backend.app.assistant import process_message
    reply = process_message("I have had a headache and fever since yesterday", session_id="abc123")

The orchestrator COORDINATES the existing components; it contains no emergency rule, no NLP rule, no model and no retrieval of its own. Each is reached only through its existing interface:

    Phase 3  backend.app.emergency.emergency_detector.detect_emergency(message)        rule engine, always first
    Phase 5  backend.app.nlp.nlp_pipeline.process_user_message(message)                intent, symptoms, negation, duration, severity
    Phase 4  backend.app.ml.predict.predict_symptom_category(message)                  EXPERIMENTAL symptom-wording category, may abstain
    Phase 6  backend.app.rag.rag_pipeline.get_pipeline().ask(question)                 retrieval + the project's existing LLM wrappers, cited answer or "could not support"

ORDER (never changed by anything downstream)
  1. validate the input (type, empty, size)                     nothing medical is decided here
  2. the Phase 3 emergency engine on the ORIGINAL message       emergency -> answer NOW with the engine's own text and verified numbers; NLP, ML, RAG and the LLM are not called.
                                                                engine failed -> a safe "your message was NOT checked" reply; nothing else is attempted.
                                                                needs_clarification -> the engine's own question and safety line; nothing else is attempted.
  3. NLP on the same original message                           NLP failure -> a safe "please rephrase" reply (no retrieval on a message nobody could read).
  4. by intent: symptom_report -> (ML, only if suitable) + RAG general information about the symptoms; medical_question -> RAG;
                hospital_search / appointment_request / general_conversation / emergency_help / unknown -> fixed text, no retrieval, no model.
  5. the reply is assembled from fixed wording and the RAG result as it came back: sources are copied from RAG, never made up, and are checked against the chunks RAG says it retrieved.

NO component's output can lower an emergency result: `no_rule_matched` is reported as "no warning phrase found", never as "safe"; the ML category is wording, never a diagnosis; an answer is general information.
CARE NAVIGATION: who to see, what to tell the doctor and "is a doctor available" are answered from fixed tables (care.py). There are no doctor records, so no doctor is ever named.

CONTEXT: the symptom names, duration, severity and body parts picked out of a message are kept in memory (never the message), so a follow-up need not repeat them.

PRIVACY: the language model (through RAG) receives the user's question or the extracted symptom names plus retrieved passages, never the session or any identifier. The message text is never logged here. By default it
is not stored in the session either (see session_store.py). With the Claude API and follow-ups on, the last few answered knowledge turns are kept in memory and sent with a follow-up question.

FOLLOW-UPS (Claude API only): a short question that points back ("How is it treated?", "And in children?") is searched together with the earlier topic, and the model sees the earlier turns. The emergency engine
reads every such message first, on its own words, exactly like any other; a follow-up can never skip or soften it. Emergency turns are never remembered.
"""
from __future__ import annotations

import logging
import re
import threading
import time
from typing import Any, Callable

from . import care
from . import responses as R
from .session_store import Session, SessionStore

log = logging.getLogger("healthcare.assistant")

HARD_MAX_CHARS = 20_000          # above this nothing is processed at all (the API schema allows the same)
DEFAULT_MAX_CHARS = 2_000        # above this a message is not sent to NLP/RAG/LLM (emergency screening still ran first
KNOWLEDGE_QUESTION_LIMIT = 1_000  # the RAG pipeline's own question limit

SYMPTOM_ONLY_STATES = ("affirmed",)      # NLP `symptom_status` values for which a symptom is really being reported

FOLLOW_UP_INTENTS = ("medical_question", "unknown", "general_conversation")      # never an emergency, hospital, appointment or new symptom report
_POINTS_BACK = re.compile(r"^\s*(?:and|also|but|so|then|what about|how about|what if)\b|\b(?:it|its|that|this|they|them|their|those|these|the same|that one)\b", re.I)
# a question that only makes sense about something already discussed: "What precautions should I take?"
_ASKS_ABOUT_IT = re.compile(r"\b(?:precautions?|causes?|causing|treat\w*|prevent\w*|avoid|these symptoms|my symptoms|serious|worried|when should i|should i worry)\b", re.I)
_QUESTION = re.compile(r"\?\s*$|^\s*(?:what|how|why|when|where|who|which|is|are|can|could|does|do|will|would|should|and|also|tell me)\b", re.I)


def is_follow_up(message: str) -> bool:
    """A short question that refers to what was said before. Rule-based and deliberately narrow: anything else is treated as a new question."""
    text = message.strip()
    return len(text) <= 200 and bool(_POINTS_BACK.search(text)) and bool(_QUESTION.search(text))


# ------------------------------------------------------------------ default component interfaces (resolved lazily so importing this module stays cheap and tests can inject fakes)
def _default_emergency() -> Callable[[str], dict]:
    from ..emergency.emergency_detector import detect_emergency
    return detect_emergency


def _default_confirm() -> Callable[[str, tuple], Any]:
    from ..emergency.emergency_detector import confirm_pending
    return confirm_pending


def _default_nlp() -> Callable[[str], dict]:
    from ..nlp.nlp_pipeline import process_user_message
    return process_user_message


def _default_ml() -> Callable[[str], dict]:
    from ..ml.predict import predict_symptom_category
    return predict_symptom_category


def _default_rag() -> Callable[[str], dict]:
    from ..rag.rag_pipeline import get_pipeline
    return lambda question, **extra: get_pipeline().ask(question, **extra)


def _default_guard() -> Callable[[str], Any]:
    from ..rag.response_generator import question_guard
    return question_guard


def contact_line() -> str:
    """'Call 112 (national emergency number) or 108 (...).' from the emergency engine's own verified contact file; a generic line if that file cannot be read."""
    try:
        from ..emergency import emergency_responses as er
        contacts = er.load_contacts()
        return f"Call {er.contact_phrase(contacts)}." if contacts.get("contacts") else str(contacts.get("fallback_text") or "Call your local emergency number.")
    except Exception:                                                        # noqa: BLE001
        return "Call your local emergency number."


def sources_block(sources: list[dict]) -> str:
    """The retrieved sources as plain text under the answer, with the dates the source really has (or 'no date recorded': a missing date is never filled in)."""
    if not sources:
        return ""
    lines = []
    for s in sources:
        when = (f"updated {s['last_updated']}" if s.get("last_updated") else f"published {s['publication_date']}" if s.get("publication_date") else "no date recorded")
        lines.append(f"[{s.get('n', '?')}] {s.get('title')}, {s.get('organization') or s.get('source') or 'unknown organisation'} ({when}): {s.get('url')}")
    return "Sources:\n" + "\n".join(lines)


def compact_emergency(e: dict | None) -> dict | None:
    if not isinstance(e, dict):
        return None
    keep = ("risk_level", "emergency_detected", "requires_urgent_attention", "action", "message", "matched_rule_ids", "clarification_question", "emergency_contacts", "verification_status", "prototype_notice")
    out = {k: e.get(k) for k in keep}
    signs = [m.get("warning_sign") for m in e.get("matched_signs") or [] if isinstance(m, dict) and m.get("warning_sign")]
    if signs:
        out["warning_signs"] = list(dict.fromkeys(signs))              # the category shown to the person, in plain words
    if e.get("crisis"):
        out["crisis"] = True
    out.update(performed_by="phase3_rule_engine", applied_to="original_message")
    return out


class AssistantOrchestrator:
    def __init__(self, emergency: Callable[[str], dict] | None = None, nlp: Callable[[str], dict] | None = None, ml: Callable[[str], dict] | None = None,
                 rag: Callable[[str], dict] | None = None, guard: Callable[[str], Any] | None = None, sessions: SessionStore | None = None,
                 max_chars: int = DEFAULT_MAX_CHARS, llm_concurrency: int = 1, llm_wait_s: float = 45.0, conversational: bool = False, remember_turns: int = 0):
        # the "_impl" suffix matters: a bare `self._emergency` would shadow the method of that name below (found by the first smoke run, where a real emergency crashed into the error path)
        self._emergency_impl, self._nlp_impl, self._ml_impl, self._rag_impl, self._guard_impl = emergency, nlp, ml, rag, guard
        self.sessions = sessions or SessionStore()
        self.max_chars = max_chars
        self.llm_wait_s = llm_wait_s
        self.conversational = conversational          # a hosted chat model (the Claude API): it may be given the symptom names and earlier turns
        self.remember_turns = max(0, remember_turns)  # earlier knowledge turns kept per conversation for follow-ups; 0 = keep nothing (the default)
        self._slots = threading.BoundedSemaphore(max(1, llm_concurrency))       # one GPU: only LLM-using requests queue here; emergencies never do

    # -------------------------------------------------------------- component access
    def emergency_fn(self):
        if self._emergency_impl is None:
            self._emergency_impl = _default_emergency()
        return self._emergency_impl

    def nlp_fn(self):
        if self._nlp_impl is None:
            self._nlp_impl = _default_nlp()
        return self._nlp_impl

    def ml_fn(self):
        if self._ml_impl is None:
            self._ml_impl = _default_ml()
        return self._ml_impl

    def rag_fn(self):
        if self._rag_impl is None:
            self._rag_impl = _default_rag()
        return self._rag_impl

    def guard_fn(self):
        if self._guard_impl is None:
            self._guard_impl = _default_guard()
        return self._guard_impl

    # -------------------------------------------------------------- public
    def warm(self) -> dict:
        """Load the slow parts now (NLP vocabulary, the ML model, the embedding model and the vector database) so the first real message is not slow. No language-model call is made. Never raises."""
        def warm_rag():
            if self._rag_impl is None:                                       # only the default pipeline needs loading; an injected one is the caller's business
                from ..rag.rag_pipeline import get_pipeline
                get_pipeline().retriever.retrieve("What is glaucoma?")

        done = {}
        for name, fn in (("nlp", lambda: self.nlp_fn()("I have a headache")), ("ml", lambda: self.ml_fn()("I have a headache")), ("rag", warm_rag)):
            try:
                fn()
                done[name] = "ready"
            except Exception as exc:                                         # noqa: BLE001
                done[name] = f"failed:{type(exc).__name__}"
        return done

    def screen(self, message) -> dict | None:
        """The emergency engine alone (used by the API route's rate limiter to let an emergency through). None when the message is not text or the engine failed."""
        if not isinstance(message, str):
            return None
        try:
            e = self.emergency_fn()(message)
        except Exception:                                                    # noqa: BLE001
            return None
        return e if isinstance(e, dict) and not e.get("engine_error") else None

    def process_message(self, message, session_id: str | None = None) -> dict:
        t0 = time.perf_counter()
        session, session_note = self.sessions.open(session_id)
        try:
            reply = self._process(message, session)
        except Exception as exc:                                             # noqa: BLE001  never an exception to the caller, never an all-clear
            log.error("assistant failed type=%s", type(exc).__name__)
            reply = self._crash_reply(session, message)                      # an emergency in the message still gets its alert
            if reply is None:
                reply = self._base(session, success=False, status="error", response="Something went wrong while processing your message, so I cannot answer it reliably. " + R.NOT_A_CHECK + " " + contact_line(),
                                   error={"code": "internal_error", "message": "The message could not be processed."}, degraded=True)
                reply["components"]["orchestrator"] = "failed"
        if session_note:
            reply["notes"].append(session_note)
        reply["elapsed_ms"] = int((time.perf_counter() - t0) * 1000)
        log.info("assistant turn status=%s intent=%s risk=%s emergency=%s turns=%d", reply["status"], reply["intent"], reply["risk_level"], reply["emergency_detected"], session.turns)
        return reply

    def _crash_reply(self, session: Session, message) -> dict | None:
        """If something unexpected broke while a message was handled, an emergency in it must still get its alert: screen once more with the rule engine alone."""
        e = self.screen(message)
        if e and (e.get("emergency_detected") or e.get("risk_level") == "emergency"):
            reply = self._emergency(session, e)
            reply["components"]["orchestrator"] = "failed_after_emergency_screening"
            return reply
        return None

    # -------------------------------------------------------------- the pipeline
    def _process(self, message, session: Session) -> dict:
        # 1. validate -------------------------------------------------------------------------------------------------------------------------------
        if not isinstance(message, str):
            return self._rejected(session, "not_text", R.NOT_TEXT)
        if not message.strip():
            return self._rejected(session, "empty_message", R.EMPTY_MESSAGE)
        if len(message) > HARD_MAX_CHARS:
            return self._rejected(session, "too_long", R.TOO_LONG + R.TOO_LONG_SAFETY + " " + contact_line())
        # 2. emergency detection FIRST, on the original message -------------------------------------------------------------------------------------------
        try:
            emergency = self.emergency_fn()(message)
        except Exception as exc:                                             # noqa: BLE001
            log.error("emergency engine raised type=%s", type(exc).__name__)
            emergency = None
        if not isinstance(emergency, dict) or emergency.get("engine_error"):
            return self._emergency_unavailable(session, emergency if isinstance(emergency, dict) else None)
        if emergency.get("emergency_detected") or emergency.get("risk_level") == "emergency":
            return self._emergency(session, emergency)
        if session.awaiting_emergency_clarification and session.pending_rules:      # "yes" to "is this happening now?" is an emergency
            confirmed = _default_confirm()(message, session.pending_rules)
            if confirmed:
                return self._emergency(session, confirmed)
        if emergency.get("risk_level") == "needs_clarification":
            return self._emergency_clarification(session, emergency)
        # the engine found no warning phrase: that is NOT proof of safety, and every reply below says so in its own fixed wording
        if len(message) > self.max_chars:
            return self._rejected(session, "too_long", R.TOO_LONG + R.TOO_LONG_SAFETY + " " + contact_line(), emergency=emergency)
        follow_up = R.FOLLOW_UP_SAFETY.format(call=contact_line()) if session.awaiting_emergency_clarification else ""
        # 3. NLP ------------------------------------------------------------------------------------------------------------------------------------------
        nlp = self._run_nlp(message)
        if nlp is None:
            return self._finish(session, emergency, self._base(session, status="nlp_unavailable", response=R.NLP_FAILED, degraded=True, components={"nlp": "failed"}), follow_up)
        intent = nlp.get("intent")
        understood = self._understood(nlp)
        base = dict(intent=intent, understood=understood)
        # 4. route by intent ------------------------------------------------------------------------------------------------------------------------------
        context = self.sessions.context(session)
        asked = care.care_question(message)
        points_back = (intent in FOLLOW_UP_INTENTS and not self._affirmed_names(nlp) and bool(context.get("symptoms")) and bool(_QUESTION.search(message.strip()))
                       and bool(_ASKS_ABOUT_IT.search(message) or is_follow_up(message)))
        if asked and intent != "symptom_report":
            reply = self._care(session, message, asked, context, base)
        elif points_back or (self.remember_turns and intent in FOLLOW_UP_INTENTS and is_follow_up(message) and self.sessions.recall(session)[1]):
            base["intent"] = "medical_question"
            reply = self._follow_up(session, message, base, context)
        elif intent == "symptom_report":
            reply = self._symptom_report(session, message, nlp, base)
        elif intent == "medical_question":
            reply = self._medical_question(session, message, nlp, base)
        elif intent == "hospital_search":
            # a pointer and a form to fill: this assistant never names or ranks a hospital itself
            reply = self._base(session, status="not_a_knowledge_question", response=R.HOSPITAL, next_step=self._hospital_step(message, care.named_specialty(message)), **base)
        elif intent == "appointment_request":
            reply = self._base(session, status="not_a_knowledge_question", response=R.APPOINTMENT, care=care.doctors_block(self._specialties(context)), **base)
        elif intent == "general_conversation":
            reply = self._base(session, status="not_a_knowledge_question", response=R.GREETING, **base)
        elif intent == "emergency_help":
            reply = self._base(session, status="not_a_knowledge_question", response=R.EMERGENCY_HELP.format(call=contact_line()), **base)
        else:                                                                # unknown, or a clarification the NLP itself asked for
            refused = self._guard_refusal(message)                           # "can I take X with Y" may not read as a knowledge question, but must never get a vague reply
            q = nlp.get("clarification_prompt") if nlp.get("requires_clarification") else None
            reply = (self._base(session, status="refused_safety", response=refused, **base) if refused else
                     self._base(session, status="clarification", response=(q or R.UNKNOWN_INTENT), requires_clarification=True, clarification_question=q or R.UNKNOWN_INTENT, **base))
        reply["components"]["nlp"] = "used"
        return self._finish(session, emergency, reply, follow_up)

    # -------------------------------------------------------------- intents
    def _symptom_report(self, session: Session, message: str, nlp: dict, base: dict) -> dict:
        names = self._affirmed_names(nlp)
        if nlp.get("symptom_status") not in SYMPTOM_ONLY_STATES or not names or nlp.get("requires_clarification"):
            q = nlp.get("clarification_prompt") or R.CLARIFY_SYMPTOMS
            return self._base(session, status="clarification", response=q, requires_clarification=True, clarification_question=q, components={"ml": "skipped", "rag": "skipped"}, **base)
        refused = self._guard_refusal(message)                                # a request for a dose / medicine / diagnosis inside a symptom report
        if refused:
            return self._base(session, status="refused_safety", response=refused, components={"ml": "skipped", "rag": "skipped"}, **base)
        entities = nlp.get("entities") or {}
        self.sessions.note_context(session, {"symptoms": names, "duration": entities.get("duration") or [], "severity": entities.get("severity") or [], "body_parts": entities.get("body_parts") or []})
        ml = self._run_ml(message)
        duration = entities.get("duration") or []
        dur = f" ({duration[0]})" if duration else ""
        symptoms_text = ", ".join(names)
        question = f"What should I know about {' and '.join(names)}? General information about what it is, common causes and when to get medical care."
        note = (f"The person reports these symptoms: {symptoms_text}{'; duration: ' + duration[0] if duration else ''}. Give general information about them. Do not say or suggest what the person has."
                if self.conversational else None)
        rag = self._run_rag(question, note=note)
        self._remember(session, message, rag, topic=question)
        parts, kw = [], {}
        if rag["status"] in ("answered", "llm_unavailable"):
            parts += [R.SYMPTOM_INTRO.format(symptoms=symptoms_text, duration=dur), rag["answer"]]
            kw = rag["fields"]
        else:
            parts.append(R.SYMPTOM_NO_INFO.format(symptoms=symptoms_text, duration=dur))
            kw = rag["fields"]
        if ml.get("category"):
            parts.append(R.ML_NOTE.format(category=ml["category"]))
        if kw.get("sources"):
            parts.append(sources_block(kw["sources"]))
        parts.append(R.SEEK_CARE)
        status = {"answered": "answered", "llm_unavailable": "degraded_llm_unavailable", "unavailable": "knowledge_base_unavailable", "busy": "busy"}.get(rag["status"], "no_support")
        specialties = care.suggest_specialties(names, entities.get("body_parts"))
        if kw.get("sections"):                  # an organised answer: what was understood goes first, the fixed advice to seek care goes last
            intro = R.SYMPTOM_INTRO.format(symptoms=symptoms_text, duration=dur)
            sections = [{"id": "understanding", "title": "Understanding your symptoms", "items": [intro]}, *kw["sections"]]
            closing = next((s for s in sections if s["id"] == "see_doctor"), None)
            if closing is None:
                sections.append({"id": "see_doctor", "title": "When to get medical care", "items": [R.SEEK_CARE]})
            else:
                sections[sections.index(closing)] = {**closing, "items": [*closing["items"], R.SEEK_CARE]}
            kw = {**kw, "sections": sections}
        return self._base(session, status=status, response="\n\n".join(parts), ml_classification=ml, components={"ml": ml["status"], "rag": rag["status"], "llm": rag["llm"]}, degraded=rag["status"] in ("llm_unavailable", "unavailable", "busy"),
                          answered=rag["status"] == "answered", care=care.doctors_block(specialties), next_step=self._hospital_step(message, None, offer=True), **self._llm_field(rag), **kw, **base)

    def _medical_question(self, session: Session, message: str, nlp: dict, base: dict) -> dict:
        if nlp.get("requires_clarification"):
            q = nlp.get("clarification_prompt") or R.UNKNOWN_INTENT
            return self._base(session, status="clarification", response=q, requires_clarification=True, clarification_question=q, components={"rag": "skipped"}, **base)
        refused = self._guard_refusal(message)
        if refused:
            return self._base(session, status="refused_safety", response=refused, components={"rag": "skipped"}, **base)
        rag = self._run_rag(message.strip()[:KNOWLEDGE_QUESTION_LIMIT])
        self._remember(session, message, rag, topic=message.strip())
        return self._knowledge_reply(session, rag, base)

    def _follow_up(self, session: Session, message: str, base: dict, context: dict | None = None) -> dict:
        """A question that points back to the conversation: searched together with the earlier topic; the model also sees the earlier turns."""
        refused = self._guard_refusal(message)
        if refused:
            return self._base(session, status="refused_safety", response=refused, components={"rag": "skipped"}, **base)
        question = message.strip()[:KNOWLEDGE_QUESTION_LIMIT]
        history, topic = self.sessions.recall(session)
        symptoms = (context or {}).get("symptoms") or []
        note = f"Earlier in this conversation the person mentioned these symptoms: {', '.join(symptoms)}. Do not say or suggest what the person has." if symptoms else None
        earlier = topic or " and ".join(symptoms)
        rag = self._run_rag(question, history=history, note=note, retrieval_question=f"{earlier} {question}".strip()[-KNOWLEDGE_QUESTION_LIMIT:])
        self._remember(session, message, rag, topic=topic or question)
        reply = self._knowledge_reply(session, rag, base)
        reply["notes"].append("follow_up")
        return reply

    # -------------------------------------------------------------- care navigation: fixed text and tables, no model
    @staticmethod
    def _specialties(context: dict) -> list[dict]:
        return care.suggest_specialties(context.get("symptoms") or [], context.get("body_parts")) if context.get("symptoms") else []

    @staticmethod
    def _hospital_step(message: str, specialty: tuple | None, offer: bool = False) -> dict:
        """What the page needs to show the hospital search inside the chat. `offer`: show it only when asked for."""
        step = {"type": "hospital_search", "endpoint": "/api/hospitals/nearby", "separate_component": True}
        if specialty:
            step["specialty"] = {"name": specialty[0], "directory_word": specialty[1]}
        place = care.place_in(message)
        if place and not offer:
            step["place"] = place
        if offer:
            step["optional"] = True
        return step

    def _care(self, session: Session, message: str, asked: str, context: dict, base: dict) -> dict:
        refused = self._guard_refusal(message)
        if refused:
            return self._base(session, status="refused_safety", response=refused, components={"rag": "skipped"}, **base)
        skipped = {"ml": "skipped", "rag": "skipped"}
        if asked == "prepare":
            base["intent"] = "visit_preparation"
            text = care.visit_checklist(context.get("symptoms") or [], context.get("duration") or [], context.get("severity") or [])
            return self._base(session, status="care_navigation", response=text, components=skipped, **base)
        named = care.named_specialty(message)
        specialties = [{"name": named[0], "directory_word": named[1], "because": None}] if named else self._specialties(context) or care.suggest_specialties([])
        base["intent"] = "doctor_availability" if asked == "availability" else "specialist_question"
        if named:
            text = R.ASKED_FOR_SPECIALIST.format(specialty=named[0])
        elif context.get("symptoms"):
            text = R.WHO_TO_SEE.format(symptoms=", ".join(context["symptoms"]), specialties=" or ".join(s["name"] for s in specialties))
        else:
            text = R.WHO_TO_SEE_UNKNOWN
        return self._base(session, status="care_navigation", response=text, components=skipped, care=care.doctors_block(specialties),
                          next_step=self._hospital_step(message, named), **base)

    def _knowledge_reply(self, session: Session, rag: dict, base: dict) -> dict:
        status = {"answered": "answered", "llm_unavailable": "degraded_llm_unavailable", "unavailable": "knowledge_base_unavailable", "busy": "busy"}.get(rag["status"], "no_support")
        text = rag["answer"] if rag["status"] in ("answered", "llm_unavailable", "no_support") and rag["answer"] else (R.KB_UNAVAILABLE if rag["status"] == "unavailable" else R.BUSY if rag["status"] == "busy" else R.NO_SUPPORT_NOTE)
        if rag["fields"].get("sources"):
            text += "\n\n" + sources_block(rag["fields"]["sources"])
        return self._base(session, status=status, response=text, components={"ml": "skipped", "rag": rag["status"], "llm": rag["llm"]}, degraded=rag["status"] in ("llm_unavailable", "unavailable", "busy"),
                          answered=rag["status"] == "answered", **self._llm_field(rag), **rag["fields"], **base)

    # -------------------------------------------------------------- components
    def _run_nlp(self, message: str) -> dict | None:
        try:
            out = self.nlp_fn()(message)
        except Exception as exc:                                             # noqa: BLE001
            log.error("nlp failed type=%s", type(exc).__name__)
            return None
        return out if isinstance(out, dict) and out.get("success") else None

    def _run_ml(self, message: str) -> dict:
        """Only the documented experimental task: a symptom-wording category for a message in which a symptom is really reported. Abstention is kept as it is; a failure is a note, never an error."""
        try:
            r = self.ml_fn()(message)
        except Exception as exc:                                             # noqa: BLE001
            log.error("ml failed type=%s", type(exc).__name__)
            return {"status": "failed", "used": False, "category": None, "abstained": None, "reason": "ml_error", "experimental": True}
        if not isinstance(r, dict):
            return {"status": "failed", "used": False, "category": None, "abstained": None, "reason": "ml_error", "experimental": True}
        if r.get("abstain_reason") == "model_unavailable":
            return {"status": "unavailable", "used": False, "category": None, "abstained": True, "reason": "model_unavailable", "experimental": True}
        if r.get("abstained") or not r.get("predicted_category"):             # NEVER forced into a prediction
            return {"status": "abstained", "used": True, "category": None, "abstained": True, "reason": r.get("abstain_reason") or "abstained", "experimental": True}
        return {"status": "used", "used": True, "category": r["predicted_category"], "abstained": False, "reason": None, "experimental": True, "model": r.get("model_name"),
                "score": r.get("confidence"), "score_meaning": r.get("confidence_meaning"), "not_a_diagnosis": True}

    def _guard_refusal(self, text: str) -> str | None:
        try:
            g = self.guard_fn()(text)
        except Exception:                                                    # noqa: BLE001  the RAG pipeline applies the same guard again
            return None
        return g[1] if g else None

    def _remember(self, session: Session, message: str, rag: dict, topic: str) -> None:
        """Keeps an answered knowledge turn for follow-ups (only when remembering is on). Citation markers are removed: they point at passages the next request will not have."""
        if self.remember_turns and rag["status"] == "answered" and rag["answer"]:
            self.sessions.remember(session, message.strip(), re.sub(r"\s*\[\d+\]", "", rag["answer"]), topic, self.remember_turns)

    @staticmethod
    def _llm_field(rag: dict) -> dict:
        """Which model wrote the reply and how it went: present only for the Claude API, so local-model replies keep their shape."""
        return {"llm": rag["llm_info"]} if rag.get("llm_info") else {}

    def _run_rag(self, question: str, **extra) -> dict:
        """Call RAG once and normalise: {status, answer, fields(sources, retrieval_status, warnings, ...), llm}. Sources are checked against the chunks RAG says it retrieved.
        `extra` (history, retrieval_question, note) is passed only when it has a value."""
        empty_fields = {"sources": [], "retrieval_status": "not_run", "warnings": []}
        if not self._slots.acquire(timeout=self.llm_wait_s):
            return {"status": "busy", "answer": None, "fields": empty_fields, "llm": "busy"}
        try:
            options = {k: v for k, v in extra.items() if v}
            result = self.rag_fn()(question, **options)
        except Exception as exc:                                             # noqa: BLE001  includes timeouts
            log.error("rag failed type=%s", type(exc).__name__)
            return {"status": "unavailable", "answer": None, "fields": {**empty_fields, "retrieval_status": "unavailable"}, "llm": "unknown"}
        finally:
            self._slots.release()
        if not isinstance(result, dict):
            return {"status": "unavailable", "answer": None, "fields": {**empty_fields, "retrieval_status": "unavailable"}, "llm": "unknown"}
        info = result.get("llm") if isinstance(result.get("llm"), dict) else None
        return {**self._normalise(result), **({"llm_info": info} if info else {})}

    def _normalise(self, result: dict) -> dict:
        retrieval_status = result.get("retrieval_status") or "not_run"
        gen = result.get("generation_status")
        sources, dropped = self._verified_sources(result)
        fields = {"sources": sources, "retrieval_status": retrieval_status, "warnings": list(result.get("warnings") or []), "retrieval": result.get("retrieval")}
        sections = result.get("sections") if isinstance(result.get("sections"), list) else None
        kept_all = len(sources) == len(result.get("sources") or [])          # if a source was thrown out, markers may point at nothing: show the plain answer
        if sections and kept_all and result.get("answered"):
            fields["sections"] = sections
        if dropped:
            fields["warnings"].append({"code": "unverified_source_dropped", "message": f"{dropped} source(s) were removed because they were not among the retrieved passages."})
        if retrieval_status == "unavailable" or result.get("error", {}).get("code") == "rag_error":
            return {"status": "unavailable", "answer": None, "fields": fields, "llm": "unknown"}
        answer = result.get("answer") if isinstance(result.get("answer"), str) else None
        if result.get("answered") and answer:
            if not sources:                                                  # an answer whose every citation is unverifiable is not shown as an answer
                fields["warnings"].append({"code": "answer_withheld_no_verified_source", "message": "The answer could not be traced to a retrieved source, so it was withheld."})
                return {"status": "no_support", "answer": R.NO_SUPPORT_NOTE, "fields": {**fields, "sources": []}, "llm": "used"}
            return {"status": "answered", "answer": answer, "fields": fields, "llm": "used"}
        if gen == "llm_unavailable" and answer and sources:
            return {"status": "llm_unavailable", "answer": answer, "fields": fields, "llm": "unavailable"}
        return {"status": "no_support", "answer": answer or R.NO_SUPPORT_NOTE, "fields": {**fields, "sources": []}, "llm": "not_called" if gen in ("no_support", "refused_safety") else "used"}

    @staticmethod
    def _verified_sources(result: dict) -> tuple[list[dict], int]:
        """A source is kept only if it names a retrieved chunk. If RAG reported which chunks it retrieved, every source must be among them; without that report nothing can be verified, so only a
        successful retrieval's sources are kept. The orchestrator never adds a source of its own."""
        raw = [s for s in (result.get("sources") or []) if isinstance(s, dict)]
        ids = (result.get("retrieval") or {}).get("chunk_ids")
        kept = []
        for s in raw:
            if not (s.get("title") and s.get("url")):
                continue
            if ids is not None:
                cited = s.get("chunk_ids") or []
                if not cited or not set(cited) <= set(ids):
                    continue
            elif result.get("retrieval_status") != "success":
                continue
            kept.append(dict(s))
        return kept, len(raw) - len(kept)

    # -------------------------------------------------------------- emergency replies (fixed or engine text only)
    def _emergency(self, session: Session, e: dict) -> dict:
        self.sessions.update(session, None, "emergency", False)
        return self._base(session, status="emergency", response=e.get("message") or R.EMERGENCY_CHECK_UNAVAILABLE, emergency_detected=True, risk_level="emergency", requires_urgent_attention=True,
                          emergency_check=compact_emergency(e), disclaimer=R.DISCLAIMER, components={"emergency": "used", "nlp": "skipped", "ml": "skipped", "rag": "skipped", "llm": "skipped"},
                          next_step={"type": "hospital_search", "endpoint": "/api/hospitals/nearby", "separate_component": True, "note": "Hospital search is separate and never delays this alert."})

    def _emergency_clarification(self, session: Session, e: dict) -> dict:
        self.sessions.update(session, None, "needs_clarification", True, tuple(e.get("matched_rule_ids") or ()))
        return self._base(session, status="emergency_clarification", response=e.get("message") or R.EMERGENCY_CHECK_UNAVAILABLE, risk_level="needs_clarification", requires_clarification=True,
                          clarification_question=e.get("clarification_question"), emergency_check=compact_emergency(e), disclaimer=R.DISCLAIMER,
                          components={"emergency": "used", "nlp": "skipped", "ml": "skipped", "rag": "skipped", "llm": "skipped"})

    def _emergency_unavailable(self, session: Session, e: dict | None) -> dict:
        text = (e or {}).get("message") or (R.EMERGENCY_CHECK_UNAVAILABLE + " " + contact_line())
        return self._base(session, success=False, status="emergency_check_unavailable", response=text, risk_level="unchecked", requires_clarification=False, emergency_check_failed=True,
                          emergency_check=compact_emergency(e), error={"code": "emergency_engine_unavailable", "message": R.EMERGENCY_CHECK_UNAVAILABLE}, degraded=True, disclaimer=R.DISCLAIMER,
                          components={"emergency": "failed", "nlp": "skipped", "ml": "skipped", "rag": "skipped", "llm": "skipped"})

    # -------------------------------------------------------------- assembly
    def _rejected(self, session: Session, code: str, text: str, emergency: dict | None = None) -> dict:
        return self._base(session, success=False, status="rejected", response=text, error={"code": code, "message": text}, emergency_check=compact_emergency(emergency),
                          risk_level=(emergency or {}).get("risk_level", "unchecked"), components={"emergency": "used" if emergency else "skipped"}, disclaimer=R.DISCLAIMER)

    def _finish(self, session: Session, emergency: dict, reply: dict, follow_up: str) -> dict:
        """Attach what every normal (non-emergency) reply must carry: the emergency engine's verdict, a plain statement that 'no warning phrase' is not a health check, and a pending follow-up note."""
        if follow_up:
            filler = reply.get("intent") in (None, "unknown", "general_conversation") and reply.get("status") in ("clarification", "not_a_knowledge_question")
            reply["response"] = follow_up + "\n\n" + (R.FOLLOW_UP_ASK if filler else reply["response"])
            if filler:
                reply.update(requires_clarification=True, clarification_question=R.FOLLOW_UP_ASK)
        reply["emergency_check"] = compact_emergency(emergency)
        reply["risk_level"] = emergency.get("risk_level", "no_rule_matched")
        reply["safety_notice"] = R.NOT_A_CHECK
        reply["components"]["emergency"] = "used"
        reply.setdefault("disclaimer", R.DISCLAIMER)
        self.sessions.update(session, reply.get("intent"), reply["risk_level"], False)
        reply["turn"] = session.turns
        return reply

    def _base(self, session: Session, **kw) -> dict:
        components = {"emergency": "not_run", "nlp": "not_run", "ml": "not_run", "rag": "not_run", "llm": "not_run"}
        components.update(kw.pop("components", {}))
        out = {"success": True, "response": "", "status": "answered", "intent": None, "understood": None, "emergency_detected": False, "risk_level": "no_rule_matched", "requires_urgent_attention": False,
               "requires_clarification": False, "clarification_question": None, "answered": False, "sources": [], "retrieval_status": "not_run", "ml_classification": None, "warnings": [],
               "emergency_check": None, "safety_notice": None, "disclaimer": R.DISCLAIMER, "degraded": False, "next_step": None, "components": components, "notes": [], "session_id": session.session_id,
               "turn": session.turns}
        out.update(kw)
        out["components"] = components
        return out

    # -------------------------------------------------------------- NLP result -> what the reply may say about the message
    @staticmethod
    def _affirmed_names(nlp: dict) -> list[str]:
        seen, names = set(), []
        for s in nlp.get("symptoms") or []:
            if s.get("status") == "affirmed" and not s.get("uncertain") and s.get("name") and s["name"] not in seen:
                seen.add(s["name"])
                names.append(s["name"])
        return names[:5]

    @staticmethod
    def _understood(nlp: dict) -> dict:
        ent = nlp.get("entities") or {}
        return {"symptoms": [{"name": s.get("name"), "status": s.get("status"), "negated": s.get("negated"), "uncertain": s.get("uncertain"), "subject": s.get("subject")} for s in (nlp.get("symptoms") or [])],
                "duration": ent.get("duration") or [], "severity": ent.get("severity") or [], "body_parts": ent.get("body_parts") or [], "negated_symptoms": ent.get("negated_symptoms") or [],
                "symptom_status": nlp.get("symptom_status")}


_orchestrator: AssistantOrchestrator | None = None
_lock = threading.Lock()


def get_orchestrator() -> AssistantOrchestrator:
    global _orchestrator
    with _lock:
        if _orchestrator is None:
            try:
                from ..core.config import get_settings
                cfg = get_settings()
                _orchestrator = AssistantOrchestrator(max_chars=cfg.max_message_chars, llm_concurrency=cfg.llm_concurrency, llm_wait_s=cfg.llm_wait_s,
                                                      conversational=cfg.hosted, remember_turns=cfg.history_turns if cfg.hosted else 0)
            except Exception:                                                # noqa: BLE001
                _orchestrator = AssistantOrchestrator()
        return _orchestrator


def process_message(message: str, session_id: str | None = None) -> dict:
    """The central entry point: one user message in, one structured chatbot reply out. Never raises."""
    return get_orchestrator().process_message(message, session_id)
