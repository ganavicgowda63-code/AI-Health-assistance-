"""A meaning-based check that a passage supports a sentence (Phase 12): "natural language inference".

The Phase 8 checker only compared words. That let a wrong sentence through when it reused the right words ("Drinking more alcohol
lowers blood pressure" shares nearly every word with a passage about lowering it) and threw a right sentence away when it used
different words ("fluid buildup ... raises pressure" for "fluid pressure inside the eye rises"). This model reads both and answers
three things: does the passage ENTAIL the sentence, CONTRADICT it, or say NOTHING about it?

    cross-encoder/nli-deberta-v3-xsmall  (Apache-2.0, 283 MB, runs on the CPU, about 0.1 s per comparison)

It is loaded once, on first use, from a folder on this machine (scripts/tools/fetch_nli_model.py puts it there). Nothing is sent anywhere.

What a sentence is compared with, for speed and for fairness to real answers:
  * the few windows of 1-3 consecutive passage sentences that share the most words with it, one window at a time; and
  * the best sentences from ALL the cited passages read together as one piece of evidence. A good answer often blends facts from two
    pages ("Psoriasis is a chronic skin disease [page 1] that causes itchy patches [page 2]"); comparing it with one window at a time
    wrongly threw such sentences away (measured: 25% kept). A sentence that blends a true fact with an invented one still fails.
"""
from __future__ import annotations

import logging
import re
import threading
from dataclasses import dataclass
from pathlib import Path

from .grounding import stems

log = logging.getLogger("healthcare.api")
_SENT = re.compile(r"(?<=[.!?])\s+")
_LINES = re.compile(r"\s*\n+\s*")
LONG_UNIT = 70           # words: a run-on longer than this (a list with no full stops) is split at its line breaks so it fits the model
TOP_WINDOWS = 4          # how many single passage windows a sentence is compared with
MAX_WINDOW = 3           # sentences per window
COMBINED_UNITS = 4       # how many sentences, from any of the passages, are read together as one piece of evidence


@dataclass(frozen=True)
class Support:
    entail: float          # 0..1: how strongly the best evidence implies the sentence
    contradict: float      # 0..1: how strongly that same evidence says the opposite
    passage: int           # index (in the list given) of the passage the strongest evidence mainly came from, or -1
    window: str            # the evidence text that was compared
    passages: tuple[int, ...] = ()      # every passage that contributed to it (several when facts from different pages were blended)


NO_SUPPORT = Support(0.0, 0.0, -1, "")


def sentences_of(text: str) -> list[str]:
    """Sentences, where a line break does NOT end one: the pages put list items on separate lines ("symptoms that last weeks:" / "jaundice" /
    "dark urine"), and a sentence that lists them needs them in one piece of evidence (measured: such sentences were wrongly dropped otherwise)."""
    out: list[str] = []
    for chunk in (c.strip() for c in _SENT.split(text)):
        if not chunk:
            continue
        if len(chunk.split()) > LONG_UNIT:
            out += [part.strip() for part in _LINES.split(chunk) if part.strip()]
        else:
            out.append(_LINES.sub(" ", chunk))
    return out


LIST_PIECE = 180         # words: how much of a bulleted list is read together


def lists_in(text: str) -> list[str]:
    """Long bulleted lists rejoined into readable pieces. `sentences_of` splits them into single items, so a true sentence that sums up the list
    ("signs include thirst, headache and dark pee") found no single piece of evidence for it."""
    out: list[str] = []
    for chunk in (c.strip() for c in _SENT.split(text)):
        if len(chunk.split()) <= LONG_UNIT:
            continue
        piece: list[str] = []
        for line in (part.strip() for part in _LINES.split(chunk) if part.strip()):
            if piece and len(" ".join(piece + [line]).split()) > LIST_PIECE:
                out.append(" ".join(piece))
                piece = []
            piece.append(line)
        if len(piece) > 1:
            out.append(" ".join(piece))
    return out


def windows(text: str) -> list[str]:
    sentences = sentences_of(text)
    out = []
    for i in range(len(sentences)):
        for w in range(1, MAX_WINDOW + 1):
            if i + w <= len(sentences):
                out.append(" ".join(sentences[i : i + w]))
    return out


class NLIChecker:
    def __init__(self, model_dir: Path | str):
        import torch
        from transformers import AutoModelForSequenceClassification, AutoTokenizer

        self._torch = torch
        self._tok = AutoTokenizer.from_pretrained(str(model_dir))
        self._model = AutoModelForSequenceClassification.from_pretrained(str(model_dir)).eval()
        labels = {int(i): str(name).lower() for i, name in self._model.config.id2label.items()}      # the model says its own label order
        self._ent = next(i for i, n in labels.items() if n.startswith("entail"))
        self._con = next(i for i, n in labels.items() if n.startswith("contra"))
        self._lock = threading.Lock()

    def probabilities(self, pairs: list[tuple[str, str]]) -> list[tuple[float, float]]:
        """(premise, hypothesis) -> (entailment, contradiction), one pair per entry."""
        if not pairs:
            return []
        torch = self._torch
        with self._lock, torch.no_grad():
            batch = self._tok([p for p, _ in pairs], [h for _, h in pairs], return_tensors="pt", padding=True, truncation="only_first", max_length=384)
            probs = torch.softmax(self._model(**batch).logits, dim=-1)
        return [(float(r[self._ent]), float(r[self._con])) for r in probs]

    def best_support(self, sentence: str, passages: list[str]) -> Support:
        """The evidence in `passages` that best supports `sentence`: the best single window, or the best sentences of all passages together."""
        target = stems(sentence)

        def overlap(text: str) -> float:
            return len(target & stems(text)) / len(target) if target else 0.0

        windows_found: list[tuple[float, int, str]] = []
        units: list[tuple[float, int, int, str]] = []                      # (overlap, passage index, position, sentence)
        for index, text in enumerate(passages):
            for w in windows(text):
                windows_found.append((overlap(w) - 0.01 * len(w) / 1000, index, w))       # more shared words first; shorter wins a tie
            for pos, s in enumerate(sentences_of(text)):
                units.append((overlap(s), index, pos, s))
        top = sorted(windows_found, key=lambda c: c[0], reverse=True)[:TOP_WINDOWS]
        if not top:
            return NO_SUPPORT

        candidates: list[tuple[str, int, tuple[int, ...]]] = [(w, index, (index,)) for _, index, w in top]
        best_units = [u for u in sorted(units, key=lambda u: (-u[0], u[1], u[2]))[:COMBINED_UNITS] if u[0] > 0]
        if len(best_units) >= 2:
            ordered = sorted(best_units, key=lambda u: (u[1], u[2]))      # in the order the passages give them
            candidates.append((" ".join(u[3] for u in ordered), best_units[0][1], tuple(sorted({u[1] for u in ordered}))))

        listed = sorted(((overlap(piece), index, piece) for index, text in enumerate(passages) for piece in lists_in(text)), key=lambda c: c[0], reverse=True)[:2]
        candidates += [(piece, index, (index,)) for score, index, piece in listed if score >= 0.6]      # only a list that shares most of the sentence's words

        scores = self.probabilities([(text, sentence) for text, _, _ in candidates])
        i = max(range(len(candidates)), key=lambda k: scores[k][0])
        text, main, contributing = candidates[i]
        return Support(scores[i][0], scores[i][1], main, text, contributing)


_checker: NLIChecker | None = None
_checker_for: str = ""
_failed: set[str] = set()
_guard = threading.Lock()


def get_checker(model_dir: Path | str) -> NLIChecker | None:
    """The shared checker, or None if the model files are missing or will not load (the caller then uses the word-based check)."""
    global _checker, _checker_for
    key = str(model_dir)
    with _guard:
        if _checker is not None and _checker_for == key:
            return _checker
        if key in _failed or not (Path(model_dir) / "model.safetensors").is_file():
            return None
        try:
            _checker, _checker_for = NLIChecker(model_dir), key
        except Exception as e:                                             # noqa: BLE001  a broken model must not take the assistant down
            log.warning("meaning-based checker could not be loaded: %s", type(e).__name__)
            _failed.add(key)
            return None
        return _checker
