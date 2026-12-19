"""Minimal in-memory conversation state for the Phase 7 assistant.

The project has no chat database (the web page keeps the visible history itself), so none is created here. What this store keeps per session is deliberately small and
by default NEVER contains the user's words or any health detail: a turn counter, the last intent name, the last risk level, and one flag, "an emergency clarification question is waiting for an answer".
ONE EXCEPTION, only when the Claude API is configured and LLM_HISTORY_TURNS is above 0: the last few answered knowledge questions and their answers are kept (in memory, bounded, never written
to disk or logs) so that follow-up questions work, and they are sent to the model with such a follow-up. Emergency messages are never kept.
Nothing from one session is ever read for another, nothing else is sent to a language model, and a session disappears after `ttl_s` of silence or when the store is full (oldest first).

Session ids are chosen by the client; a missing or malformed id gets a fresh server-made one, so a broken client cannot join another conversation by sending odd text. Ids are random
(`s_` + 24 hex characters) and are not secrets: they only separate conversations on one server; the store is in the memory of one process and is lost on restart.
"""
from __future__ import annotations

import re
import threading
import time
import uuid
from collections import OrderedDict
from dataclasses import dataclass

SAFE_ID = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")


@dataclass
class Session:
    session_id: str
    created: float
    last_seen: float
    turns: int = 0
    last_intent: str | None = None
    last_risk_level: str | None = None
    awaiting_emergency_clarification: bool = False
    pending_rules: tuple = ()                  # ids of the emergency rules that asked the pending question (no message text)


class SessionStore:
    def __init__(self, max_sessions: int = 2000, ttl_s: float = 3600.0, clock=time.monotonic):
        self.max_sessions, self.ttl_s, self._clock = max(1, max_sessions), ttl_s, clock
        self._items: OrderedDict[str, Session] = OrderedDict()
        # message text, kept apart from the session record and ONLY when follow-ups are on: id -> ([(question, answer)], the last stand-alone question)
        self._memory: dict[str, tuple[list, str]] = {}
        # what was picked out of earlier messages (symptom names, duration, severity, body parts), so a follow-up need not repeat it. Never the message text.
        self._context: dict[str, dict] = {}
        self._lock = threading.Lock()

    def open(self, session_id) -> tuple[Session, str | None]:
        """(session, note). A usable id returns its own session (created on first use); a missing id or an unusable one returns a NEW session and, for the unusable one, a note."""
        note = None
        sid = session_id.strip() if isinstance(session_id, str) else None
        if sid is not None and sid != "" and not SAFE_ID.match(sid):
            sid, note = None, "invalid_session_id_replaced"
        if sid == "":
            sid = None
        if session_id is not None and not isinstance(session_id, str):
            note = "invalid_session_id_replaced"
        now = self._clock()
        with self._lock:
            self._expire(now)
            if sid is None:
                sid = "s_" + uuid.uuid4().hex[:24]
            s = self._items.get(sid)
            if s is None:
                s = Session(sid, now, now)
                self._items[sid] = s
                while len(self._items) > self.max_sessions:
                    old, _ = self._items.popitem(last=False)
                    self._memory.pop(old, None)
                    self._context.pop(old, None)
            s.last_seen = now
            self._items.move_to_end(sid)
            return s, note

    def update(self, session: Session, intent: str | None, risk_level: str | None, awaiting: bool, rules: tuple = ()) -> None:
        with self._lock:
            session.pending_rules = tuple(rules)
            session.turns += 1
            session.last_intent, session.last_risk_level = intent, risk_level
            session.awaiting_emergency_clarification = bool(awaiting)

    def remember(self, session: Session, question: str, answer: str, topic: str, keep: int) -> None:
        """Keeps the last `keep` question and answer pairs of one conversation, in memory only, so a follow-up question can be understood. Nothing is kept when keep is 0."""
        if keep <= 0:
            return
        with self._lock:
            if self._items.get(session.session_id) is not session:          # expired or pushed out while the answer was being written: keep nothing
                return
            history = self._memory.get(session.session_id, ([], ""))[0]
            self._memory[session.session_id] = ((history + [(question[:500], answer[:1500])])[-keep:], topic[:600])

    def note_context(self, session: Session, found: dict) -> None:
        """Keeps the latest symptom names and details picked out of a message (in memory only)."""
        with self._lock:
            if self._items.get(session.session_id) is session:
                self._context[session.session_id] = {k: list(v)[:8] for k, v in found.items()}

    def context(self, session: Session) -> dict:
        with self._lock:
            return {k: list(v) for k, v in self._context.get(session.session_id, {}).items()}

    def recall(self, session: Session) -> tuple[list, str | None]:
        """(earlier question and answer pairs, the last stand-alone question) of this conversation; ([], None) when nothing is kept."""
        with self._lock:
            history, topic = self._memory.get(session.session_id, ([], None))
            return list(history), topic

    def _expire(self, now: float) -> None:
        if self.ttl_s <= 0:
            return
        for k in [k for k, v in self._items.items() if now - v.last_seen > self.ttl_s]:
            del self._items[k]
            self._memory.pop(k, None)
            self._context.pop(k, None)

    def __len__(self) -> int:
        return len(self._items)

    def peek(self, session_id: str) -> Session | None:
        with self._lock:
            return self._items.get(session_id)
