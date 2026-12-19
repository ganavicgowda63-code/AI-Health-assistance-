"""The sentence check for models that have no built-in citations (the local model and Gemini): every sentence must be supported by a retrieved passage.

A sentence that no passage supports is dropped, a sentence that tells the reader which medicine to take is dropped, a sentence whose citation is wrong is moved to the passage that
really supports it, and a repeated sentence is shown once. General safety advice ("see a doctor if ...") may stay without a marker, but never counts as a citation.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .grounding import best_quote, check_sentence, directs_medication, find_support, is_generic_safety, near_duplicate, stems

_SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(])")
_NON_WORD = re.compile(r"\W+")


@dataclass
class Checked:
    groups: list = field(default_factory=list)        # [(section, [sentences], (passage numbers))], in the model's order
    sources: list = field(default_factory=list)       # one record per cited passage
    dropped: list = field(default_factory=list)
    repaired: int = 0

    def text_of(self, section=None) -> list[str]:
        """The accepted text, one string per group, with its [n] markers; only one section's when `section` is given."""
        return [" ".join(parts) + "".join(f" [{n}]" for n in use) for name, parts, use in self.groups if section is None or name == section]


def check_items(items, passages: list, nli, entail_min: float) -> Checked:
    """items: [(section or None, text, [passage numbers the model claims])]."""
    out = Checked()
    passage_texts = [p.text for p in passages]
    seen: set[str] = set()
    kept_stems: list = []
    accepted: list[tuple] = []
    for section, text, claimed in items:
        text = str(text or "").strip()
        if not text:
            continue
        nums = tuple(n for n in dict.fromkeys(claimed or []) if isinstance(n, int) and 1 <= n <= len(passages))
        cited_texts = [passage_texts[n - 1] for n in nums]
        # a model often packs several sentences into one item with one citation: check each sentence on its own
        for part in (p.strip() for p in _SENTENCE.split(text) if p.strip()):
            key = _NON_WORD.sub(" ", part.lower()).strip()
            part_stems = stems(part)
            if key in seen or near_duplicate(part_stems, kept_stems):
                continue                                   # the model repeated itself
            if directs_medication(part):                   # a hard rule, enforced here because a model can ignore it
                out.dropped.append(f"{part}  (tells the reader which medicine to take or give; a doctor or pharmacist must decide)")
                seen.add(key)
                continue
            verdict = check_sentence(part, cited_texts, nli, entail_min)
            if is_generic_safety(part):
                use = ()                                   # advice, not a fact from the sources: shown without a marker
            elif verdict.ok:
                use = nums
            else:
                # the model may have cited the wrong passage: keep the sentence only if some passage really supports it
                use = tuple(find_support(part, passage_texts, nli=nli, entail_min=entail_min))
                if not use:
                    out.dropped.append(f"{part}  ({verdict.reason})")
                    seen.add(key)                          # a repeated invention counts once
                    continue
                out.repaired += 1
            seen.add(key)
            kept_stems.append(part_stems)
            accepted.append((section, part, use))
    # merge neighbouring sentences that rest on the same passages, so markers are not repeated after every sentence
    for section, part, use in accepted:
        if out.groups and out.groups[-1][0] == section and out.groups[-1][2] == use:
            out.groups[-1][1].append(part)
        else:
            out.groups.append((section, [part], use))
    cited: dict[int, dict] = {}
    for _section, parts, use in out.groups:
        group_text = " ".join(parts)
        for n in use:
            p = passages[n - 1]
            cited.setdefault(n, {"n": n, "title": p.title, "source": p.source, "url": getattr(p, "url", None) or getattr(p, "source_url", ""),
                                 "license": getattr(p, "license", ""), "cited_text": best_quote(group_text, p.text)})
    out.sources = [cited[n] for n in sorted(cited)]
    return out
