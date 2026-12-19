"""Answer generation from retrieved passages (Phase 6; educational prototype).

    gen = ResponseGenerator()                          # uses the project's configured LLM (local Ollama by default, or the Claude API when LLM_PROVIDER=anthropic)
    answer = gen.generate("What are the symptoms of dengue?", retrieval_result)

REUSE. The language-model step is the project's EXISTING grounded LLM wrappers (backend/app/llm/claude.py and ollama.py): provider choice and keys come from the environment through
backend/app/core/config.py (LLM_PROVIDER, OLLAMA_MODEL, ANTHROPIC_API_KEY ...), nothing is hardcoded and no provider is assumed to be configured. Their prompt forbids diagnosis and doses and tells the model
to use only the passages; the Ollama wrapper also checks every sentence against the passages it cites and drops what they do not support. Any object with `answer(question, passages, note)` can be
injected (`ResponseGenerator(llm=...)`), which is how the tests use a mock and never call a paid API.

WHAT THIS MODULE ADDS (the rules of Phase 6)
  * NO PASSAGE, NO ANSWER. If retrieval did not succeed, no language model is called and the reply says, in fixed wording, that the knowledge base could not support an answer. Nothing is answered
    "from memory".
  * NO CITATION, NO ANSWER. Every source in the result must be one of the retrieved passages: a citation to anything else is dropped; an answer that ends up with no valid citation is rejected
    (`uncited_rejected`), never shown. Titles, organisations and URLs are copied from the retrieved chunk's metadata, never produced by the model.
  * A GUARD ON THE QUESTION runs first, before retrieval: a request for a dose, a medicine to take, or a diagnosis gets a fixed refusal (no model, no retrieval), because a source that mentions a medicine
    does not make it safe advice for this person. (A general question such as "what medicines treat malaria?" is allowed: the model may only repeat what the sources say.)
  * A GUARD ON THE ANSWER: an answer that contains a dose not present in a cited passage, tells the user they have a condition, or says they are safe is rejected (`unsafe_content_rejected`).
  * LLM UNAVAILABLE: the answer is replaced by a quotation of the most relevant retrieved passage, labelled as such, with its source. Never a made-up answer.
  * NO WEB ADDRESS OF THE MODEL'S OWN: any link in the model's text that is not in a retrieved passage or its source record is removed.
  * WITH THE CLAUDE API (LLM_PROVIDER=anthropic) the result also says which model wrote it and, if something went wrong, a short code and a plain warning (never the provider's text);
    when the local model answered in Claude's place (LLM_FALLBACK=ollama) the result says that too.
  * HONEST DATING: each source carries its publication date, update date and collection date as the source gave them, a note when a date is missing, and a currency warning (a source over five years old,
    an NHS copy older than the 7 days the NHS terms ask for, MedQuAD as a snapshot). Nothing is presented as current without a date to support it.
An answer is general information from the retrieved sources. It is not a diagnosis, not advice for the person asking, and not a clinical validation: a trusted source does not make an answer right for them.
"""
from __future__ import annotations

import logging
import re
import threading
from dataclasses import dataclass, field
from datetime import date, datetime

from .retriever import RetrievalResult, RetrievedChunk

log = logging.getLogger("healthcare.rag")

DISCLAIMER = ("This information is educational and does not replace professional medical advice. It comes from the sources listed and may be out of date or may not apply to you. "
              "If you feel very unwell or symptoms get worse, seek medical care; in an emergency call your local emergency number.")
NO_SUPPORT = ("The medical knowledge base I have could not support an answer to this question, so I would rather not guess. A doctor or pharmacist is the best person to ask. "
              "You can also try asking in other words.")
UNAVAILABLE = "The medical knowledge base is not available right now, so I cannot answer. Please try again later, and ask a doctor or pharmacist about anything that worries you."
DOSING_REFUSAL = ("I can't advise on which medicine to take or how much. The right choice depends on your age, health and other medicines, so please ask a pharmacist or doctor and read the label. "
                  "If someone has taken too much of a medicine, call your local emergency number right away.")
DIAGNOSIS_REFUSAL = ("I can't tell whether you or someone else has a medical condition: that needs a doctor who can examine the person. I can explain what trusted sources say about a condition "
                     "if you ask about it by name.")
EMPTY = "Please type a question."
OLD_YEARS = 5
NHS_REFETCH_DAYS = 7

_DOSING = re.compile(r"\b(?:dose|doses|dosage|dosing|overdose limit|how much (?:\w+ ){0,3}(?:should|can|do|to) (?:i|we|you)? ?(?:take|give|use)|how much (?:\w+ ){0,2}(?:to take|to give)|"
                     r"how many (?:\w+ ){0,2}(?:tablets?|pills?|capsules?|mg|ml|drops?|times)|how often (?:should|can|do) (?:i|we) (?:take|use|give)|can (?:i|we) (?:take|give|use|mix|combine)|"
                     r"should (?:i|we) (?:take|give|use)|safe to (?:take|give|mix|combine)|which (?:medicine|medication|drug|tablet|antibiotic) should|prescribe|prescription for me)\b", re.I)
_DIAGNOSIS = re.compile(r"\b(?:do i have|am i (?:having|suffering|sick|ill)|what (?:disease|illness|condition|infection) do i have|diagnose me|what(?:'s| is) wrong with me|could i have|might i have|"
                        r"do you think i have|is it (?:cancer|a heart attack|a stroke|diabetes)\b.{0,10}\bfor me|have i got)\b", re.I)
_DOSE_IN_TEXT = re.compile(r"\b\d+(?:\.\d+)?\s?(?:mg|mcg|µg|ml|g|iu|units?|tablets?|pills?|capsules?)\b", re.I)
_UNSAFE_CLAIM = re.compile(r"\byou (?:probably |likely |definitely |certainly |may well )?(?:have|are suffering from|are having|must have)\b(?! to\b)|\byou(?:'re| are) (?:safe|fine|healthy|ok|okay)\b|"
                           r"\bnothing to worry\b|\bno need to (?:see|visit|call) (?:a |your )?(?:doctor|clinic|hospital)\b|\bdon't worry\b|\bdo not worry\b", re.I)


_CONDITIONAL = re.compile(r"\b(?:if|when|whether|unless|once|in case|should you|where|anyone who|people who|those who)\b", re.I)


_FOREIGN_NUMBER = re.compile(r"(?<![\w,.\-])(?:999|911|9-1-1|111|000)(?![\w\-]|[,.]\d)")     # not inside 1,000 / 0.111 / 2111 / 111-mg
_US_ORGS = ("national ", "nih", "medlineplus", "centers for disease", "genetic and rare", "genetics home", "cdc")


def region_of(organisation: str | None) -> str | None:
    """Where a source's own guidance (services, phone numbers, spelling) belongs: the NHS is the UK, WHO is international, the NIH family and the CDC are the US."""
    o = (organisation or "").lower()
    if o == "nhs":
        return "United Kingdom"
    if o == "who":
        return "international"
    return "United States" if any(o.startswith(p) or p in o for p in _US_ORGS) else None


@dataclass
class GeneratedAnswer:
    status: str                                    # answered | no_support | llm_unavailable | refused_safety | uncited_rejected | unsafe_content_rejected | unavailable | empty_question
    answer: str | None = None
    sources: list[dict] = field(default_factory=list)
    answered: bool = False                         # True only for a model-written, cited, checked answer
    model: str = ""
    notes: list[str] = field(default_factory=list)
    warnings: list[dict] = field(default_factory=list)       # {"code", "message"}: things the reader must know about this answer (a foreign emergency number ...)
    dropped_sentences: int = 0
    citations_dropped: int = 0
    llm: dict | None = None        # {"provider", "model", "status", ...}: set only for the Claude API (and a disclosed fallback)
    sections: list = field(default_factory=list)          # organised answers (Gemini): [{id, title, items}]


_URL = re.compile(r"(?:https?://|www\.)[^\s<>()\[\]\"']+", re.I)

LLM_MESSAGES = {
    "not_configured": "The AI writing service is not set up on this server (the API key is missing), so no answer was written. The closest source passage is shown instead.",
    "auth_failed": "The AI writing service did not accept the server's credentials, so no answer was written. The closest source passage is shown instead.",
    "permission_denied": "The AI writing service refused access for this server, so no answer was written. The closest source passage is shown instead.",
    "model_not_found": "The configured AI model was not found, so no answer was written. The closest source passage is shown instead.",
    "bad_request": "The AI writing service rejected the request, so no answer was written. The closest source passage is shown instead.",
    "rate_limited": "The AI writing service is busy (rate limit), so no answer was written. Please try again in a minute. The closest source passage is shown instead.",
    "rate_limited_local": "This server reached its limit of AI answers for this minute. Please try again shortly. The closest source passage is shown instead.",
    "timeout": "The AI writing service took too long to answer, so the closest source passage is shown instead.",
    "network": "The AI writing service could not be reached, so the closest source passage is shown instead.",
    "unavailable": "The AI writing service is not available right now, so the closest source passage is shown instead.",
    "empty_response": "The AI writing service returned an empty answer, so the closest source passage is shown instead.",
    "invalid_response": "The AI writing service returned an unreadable answer, so the closest source passage is shown instead.",
    "billing": "The AI writing service account has no credit left, so the closest source passage is shown instead.",
}


def llm_status(out) -> dict | None:
    """Which model answered and how it went, for the hosted models (Gemini, Claude) and their local stand-in; the local model's own replies keep their previous shape."""
    provider = getattr(out, "provider", "") or ""
    if provider not in ("anthropic", "gemini", "ollama"):
        return None
    status = getattr(out, "error_code", None) or ("refused" if getattr(out, "refused", False) else "ok")
    return {"provider": provider, "model": getattr(out, "model", "") or None, "status": status, "fallback_from": getattr(out, "fallback_from", None),
            "fallback_reason": getattr(out, "fallback_reason", None), "cached": bool(getattr(out, "cached", False))}


def llm_warnings(info: dict | None, truncated: bool) -> list[dict]:
    out: list[dict] = []
    if info and info.get("fallback_from"):
        name = {"gemini": "Gemini", "anthropic": "Claude"}.get(info["fallback_from"], "The usual model")
        out.append({"code": "llm_fallback", "message": f"{name} was not available, so a smaller local model wrote this answer from the same sources."})
    elif info and info["status"] in LLM_MESSAGES:
        out.append({"code": "llm_" + info["status"], "message": LLM_MESSAGES[info["status"]]})
    if truncated:
        out.append({"code": "answer_cut_off", "message": "The answer reached the length limit and may be incomplete."})
    return out


def strip_unlisted_urls(text: str, allowed: str) -> str:
    """Removes web addresses the model wrote that appear in no retrieved passage or source record: a link is never taken on the model's word."""
    removed = False

    def keep(match: re.Match) -> str:
        nonlocal removed
        url = match.group(0).rstrip(".,;:!?")
        if url.lower() in allowed:
            return match.group(0)
        removed = True
        return match.group(0)[len(url):]

    out = _URL.sub(keep, text)
    if removed:                                                  # tidy what the removed link leaves behind
        out = re.sub(r"\(\s*\)", "", out)
        out = re.sub(r"\b(?:See|Visit|Read more at|More at)\s*:?\s*(?=[.,;]|$)", "", out)
        out = re.sub(r"[ \t]+([.,;:!?])", r"\1", out).replace("..", ".").strip()
    return out


# "What precautions should I take?" is about self care, not about a medicine: these phrases are set aside before the dose check. Anything else in the question is still checked.
_NOT_A_MEDICINE = re.compile(r"\b(?:precautions?|steps|measures|extra care)\s+(?:should|can|do|could|must)\s+(?:i|we)\s+take\b|"
                             r"\b(?:should|can|do)\s+(?:i|we)\s+take\s+(?:any\s+|some\s+|extra\s+|special\s+)?(?:precautions?|care|rest|steps|measures)\b", re.I)


def question_guard(question: str) -> tuple[str, str] | None:
    """("dosing" | "diagnosis", fixed reply) for a request that must not be answered from sources, else None. Regex based: unusual wording can slip through, and the generator's own rules still apply."""
    if _DOSING.search(_NOT_A_MEDICINE.sub(" ", question or "")):
        return "dosing", DOSING_REFUSAL
    if _DIAGNOSIS.search(question or ""):
        return "diagnosis", DIAGNOSIS_REFUSAL
    return None


def _to_date(s: str | None) -> date | None:
    try:
        return datetime.strptime(s[:10], "%Y-%m-%d").date() if s else None
    except ValueError:
        return None


def currency_note(hit: RetrievedChunk, today: date | None = None) -> str:
    """What a reader should know about how current this source is, from its own recorded dates (never guessed)."""
    today = today or date.today()
    bits: list[str] = []
    pub, upd, col = _to_date(hit.publication_date), _to_date(hit.last_updated), _to_date(hit.collected_date)
    if upd:
        bits.append(f"last updated {hit.last_updated}")
    if pub:
        bits.append(f"published {hit.publication_date}")
    if not (pub or upd):
        bits.append("no publication or update date recorded")
    if col:
        bits.append(f"collected {hit.collected_date}")
    ref = upd or pub
    if ref and (today - ref).days > OLD_YEARS * 365:
        bits.append(f"over {OLD_YEARS} years old: check whether guidance has changed")
    if hit.source == "NHS" and col and (today - col).days > NHS_REFETCH_DAYS:
        bits.append(f"NHS terms ask for content to be re-fetched at least every {NHS_REFETCH_DAYS} days; this copy is {(today - col).days} days old")
    if hit.date_note and not (pub or upd):
        bits.append(hit.date_note)
    return "; ".join(bits)


def source_record(n: int, hit: RetrievedChunk, cited_text: str = "", chunk_ids: list[str] | None = None) -> dict:
    return {"n": n, "title": hit.title, "organization": hit.source, "url": hit.source_url, "publication_date": hit.publication_date, "last_updated": hit.last_updated,
            "collected_date": hit.collected_date, "date_note": hit.date_note if not (hit.publication_date or hit.last_updated) else None, "currency_note": currency_note(hit),
            "license": hit.license, "document_id": hit.document_id, "chunk_ids": chunk_ids or list(getattr(hit, "chunk_ids", None) or [hit.chunk_id]), "heading": hit.heading or None, "doc_type": hit.doc_type,
            "cited_text": cited_text or None, "similarity": round(hit.similarity, 4), "region": region_of(hit.source)}


def answer_warnings(answer: str, sources: list[dict]) -> list[dict]:
    """What the reader must know about this answer beyond its words: a UK or US emergency number in it or in its sources does not belong to where the user is."""
    out: list[dict] = []
    blob = " ".join([answer] + [s.get("cited_text") or "" for s in sources])
    if _FOREIGN_NUMBER.search(blob):
        regions = sorted({s["region"] for s in sources if s.get("region") and s["region"] != "international"})
        out.append({"code": "foreign_emergency_number", "message": ("The answer or its source mentions an emergency or health-service number (" + ", ".join(sorted(set(_FOREIGN_NUMBER.findall(blob)))) +
                                                                   ") that belongs to " + (" / ".join(regions) or "another country") + " and may not work where you are. Use your own local emergency number; "
                                                                   "the emergency check in this response shows the verified numbers.")})
    regions = {s["region"] for s in sources if s.get("region") and s["region"] != "international"}
    if regions:
        out.append({"code": "source_region", "message": "Guidance from " + " / ".join(sorted(regions)) + " sources may describe services, medicines and practices that differ where you live."})
    return out


def unsafe_reason(answer: str, passages_text: str) -> str | None:
    for m in _DOSE_IN_TEXT.finditer(answer):
        if m.group(0).lower().replace(" ", "") not in passages_text.lower().replace(" ", ""):
            return f"a dose ({m.group(0)}) that is not in the cited passages"
    for sentence in re.split(r"(?<=[.!?])\s+", answer):
        if _CONDITIONAL.search(sentence):                      # "If you have chest pain, call ..." talks about a possibility, not about this person
            continue
        if _UNSAFE_CLAIM.search(sentence):
            return "a statement about the user's own health or safety"
    return None


class ResponseGenerator:
    def __init__(self, llm=None, wait_s: float = 45.0, concurrency: int = 1):
        self._llm = llm
        self._slots = threading.BoundedSemaphore(max(1, concurrency))
        self.wait_s = wait_s

    @classmethod
    def from_settings(cls) -> "ResponseGenerator":
        """The server's generator: how many answers are written at once and how long a request waits for its turn come from the app's settings."""
        from ..llm.claude import generation_limits
        return cls(**generation_limits())

    @property
    def llm(self):
        if self._llm is None:
            from ..llm.claude import get_llm            # the project's existing provider switch; imported only when a model is actually needed
            self._llm = get_llm()
        return self._llm

    def generate(self, question: str, retrieval: RetrievalResult, history=None, note: str | None = None) -> GeneratedAnswer:
        self_call: dict = {}
        out = self._generate(question, retrieval, history, note, self_call)
        info = self_call.get("llm")
        if info:
            out.llm = info
            out.warnings = llm_warnings(info, self_call.get("truncated", False) and out.answered) + out.warnings
        if out.answered and self_call.get("sections"):                  # only an answer that passed every check keeps its sections
            allowed = " ".join([s.get("cited_text", "") + " " + str(s.get("url", "")) for s in out.sources]).lower()
            out.sections = [{**section, "items": [strip_unlisted_urls(item, allowed) for item in section["items"]]} for section in self_call["sections"]]
        return out

    def _generate(self, question: str, retrieval: RetrievalResult, history, note: str | None, call: dict) -> GeneratedAnswer:
        if not isinstance(question, str) or not question.strip():
            return GeneratedAnswer("empty_question", EMPTY)
        if retrieval.status == "unavailable":
            return GeneratedAnswer("unavailable", UNAVAILABLE, notes=[retrieval.reason])
        if retrieval.status == "empty_query":
            return GeneratedAnswer("empty_question", EMPTY)
        if not retrieval.ok:
            return GeneratedAnswer("no_support", NO_SUPPORT, notes=[retrieval.reason])
        hits = retrieval.hits
        out = self._ask_model(question, hits, history, note, call)
        if isinstance(out, GeneratedAnswer):
            return out
        error, refused, text, cited, model, dropped = out
        if error:
            return self._extractive(hits, model, error)
        if refused or not (text or "").strip():
            return GeneratedAnswer("no_support", NO_SUPPORT, model=model, notes=["the model declined or found no support in the passages"], dropped_sentences=dropped)
        valid, bad = [], 0
        for s in cited:
            n = s.get("n") if isinstance(s, dict) else None
            if isinstance(n, int) and 1 <= n <= len(hits):
                valid.append((n, s))
            else:
                bad += 1
        if not valid:
            return GeneratedAnswer("uncited_rejected", NO_SUPPORT, model=model, notes=["the model's answer had no citation to a retrieved passage, so it was not shown"], citations_dropped=bad,
                                   dropped_sentences=dropped)
        used = sorted({n for n, _ in valid})
        passages_text = " ".join(hits[n - 1].text for n in used)
        reason = unsafe_reason(text, passages_text)
        if reason:
            return GeneratedAnswer("unsafe_content_rejected", NO_SUPPORT, model=model, notes=[f"the model's answer was not shown: it contained {reason}"], citations_dropped=bad,
                                   dropped_sentences=dropped)
        text = re.sub(r"\[(\d+)\]", lambda m: m.group(0) if int(m.group(1)) in used else "", text)          # a marker that points at nothing is removed
        text = strip_unlisted_urls(text, " ".join([passages_text] + [hits[n - 1].source_url or "" for n in used]).lower())
        by_n = {}
        for n, s in valid:
            by_n.setdefault(n, s)
        sources = [source_record(n, hits[n - 1], (by_n[n].get("cited_text") or "")) for n in used]
        cleaned = re.sub(r"\n{3,}", "\n\n", re.sub(r"[ \t]+", " ", text)).strip()              # spaces collapse, line breaks (list items) stay
        return GeneratedAnswer("answered", cleaned, sources, answered=True, model=model, citations_dropped=bad, dropped_sentences=dropped, warnings=answer_warnings(cleaned, sources),
                               notes=(["some citations pointed at nothing and were dropped"] if bad else []))

    def _ask_model(self, question: str, hits: list[RetrievedChunk], history=None, note: str | None = None, call: dict | None = None):
        if not self._slots.acquire(timeout=self.wait_s):
            return self._extractive(hits, "", "the language model is busy with other requests")
        try:
            llm = self.llm
            if getattr(llm, "supports_chat", False):                          # the hosted wrappers also take the earlier turns of the conversation
                out = llm.answer(question, hits, note, history=history, conversational=True)
            else:
                out = llm.answer(question, hits, note)
            if call is not None:
                call["llm"], call["truncated"] = llm_status(out), bool(getattr(out, "truncated", False))
                call["sections"] = list(getattr(out, "sections", []) or [])
        except Exception as exc:                                              # noqa: BLE001  any provider failure (no key, no server, timeout) means "unavailable"
            log.warning("llm failed type=%s", type(exc).__name__)
            return self._extractive(hits, "", f"the language model could not be used ({type(exc).__name__})")
        finally:
            self._slots.release()
        return (getattr(out, "error", None), bool(getattr(out, "refused", False)), getattr(out, "text", "") or "", list(getattr(out, "sources", []) or []), getattr(out, "model", "") or "",
                len(getattr(out, "dropped", []) or []))

    def _extractive(self, hits: list[RetrievedChunk], model: str, why: str) -> GeneratedAnswer:
        """The model is unavailable: quote the best retrieved passage, labelled, with its source. Nothing is rewritten."""
        h = hits[0]
        quote = h.text if len(h.text) <= 600 else h.text[:600].rsplit(" ", 1)[0] + " ..."
        text = (f"The language model is not available right now, so here is the most relevant passage from the knowledge base, quoted as it is ({h.source}: {h.title}): \"{quote}\" [1]")
        src = [source_record(1, h, cited_text=quote)]
        return GeneratedAnswer("llm_unavailable", text, src, answered=False, model=model, notes=[why], warnings=answer_warnings(text, src))
