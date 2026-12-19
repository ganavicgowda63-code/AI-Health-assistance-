"""Phase 12: compare the old word-based sentence checker with the meaning-based one (evaluation/cases/support_cases.py).

    python scripts/evaluate/eval_grounding.py              # needs the model: python scripts/tools/fetch_nli_model.py

For every (passage(s), sentence) pair the old checker (words in common) and the new one (do the passages entail the sentence?) decide
"supported" or "not". Two numbers matter:
    kept      of the sentences that ARE supported, how many survive      (low = good facts thrown away, answers cut short)
    caught    of the sentences that are NOT supported, how many are removed   (low = invented or reversed facts reach the reader)
Two sets: "single" (the facts are in one passage) and "composite" (a sentence that blends two passages, as real answers often do).
The new checker's threshold is chosen on the dev items only, then reported on the held-out test items.
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from backend.app.core.config import get_settings  # noqa: E402
from backend.app.llm.grounding import check_sentence  # noqa: E402
from backend.app.llm.nli import get_checker  # noqa: E402
from evaluation.cases.support_cases import COMPOSITE, PAIRS, PASSAGES  # noqa: E402


def rates(rows, accepted):
    sup = [r for r in rows if r["supported"]]
    uns = [r for r in rows if not r["supported"]]
    kept = sum(accepted(r) for r in sup) / len(sup) if sup else float("nan")
    caught = sum(not accepted(r) for r in uns) / len(uns) if uns else float("nan")
    return {"n_supported": len(sup), "n_unsupported": len(uns), "kept": kept, "caught": caught, "balanced_accuracy": (kept + caught) / 2}


def main() -> int:
    checker = get_checker(get_settings().nli_path)
    if checker is None:
        print("The meaning-based model is not available: run  python scripts/tools/fetch_nli_model.py")
        return 1
    rows = []
    items = [(p, [PASSAGES[p.passage_id]], "single") for p in PAIRS] + [(p, [PASSAGES[p.passage_id], PASSAGES[b]], "composite") for p, b in COMPOSITE]
    for p, passages, which in items:
        s = checker.best_support(p.sentence, passages)
        rows.append({**p._asdict(), "set": which, "entail": s.entail, "contradict": s.contradict, "lexical_ok": check_sentence(p.sentence, passages).ok})
    dev = [r for r in rows if r["split"] == "dev"]

    print("\nthreshold curve on the DEV items (single + composite): entailment >= threshold means 'supported'")
    curve = []
    for t in [x / 20 for x in range(2, 20)]:
        r = rates(dev, lambda row, t=t: row["entail"] >= t)
        curve.append((t, r))
        print(f"  {t:.2f}  kept {r['kept']:.0%}  caught {r['caught']:.0%}")
    # A health answer should err on the side of dropping a sentence, so take the STRICTEST threshold that still keeps nearly all of the
    # true sentences on dev (within 5 points of the best) and catches at least 95% of the false ones. (Taking the loosest threshold that
    # happens to score perfectly would be choosing on luck: a small dev set cannot tell 0.10 from 0.80.)
    ok = [(t, r) for t, r in curve if r["caught"] >= 0.95]
    best_kept = max(r["kept"] for _, r in ok) if ok else 0
    chosen = max(t for t, r in ok if r["kept"] >= best_kept - 0.05) if ok else max(curve, key=lambda x: x[1]["balanced_accuracy"])[0]
    print(f"\nchosen threshold (strictest that keeps >= best-5 points of true sentences and catches >= 95% of false ones, dev only): {chosen:.2f}")
    print("for transparency, the same curve on the held-out TEST items (not used to choose):")
    test_all = [r for r in rows if r["split"] == "test"]
    for t in [x / 20 for x in range(2, 20, 2)]:
        r = rates(test_all, lambda row, t=t: row["entail"] >= t)
        print(f"  {t:.2f}  kept {r['kept']:.0%}  caught {r['caught']:.0%}")

    result = {"threshold": chosen, "old_checker": {}, "new_checker": {}}
    for which in ("single", "composite"):
        for split in ("dev", "test"):
            subset = [r for r in rows if r["set"] == which and r["split"] == split]
            old = rates(subset, lambda r: r["lexical_ok"])
            new = rates(subset, lambda r: r["entail"] >= chosen)
            result["old_checker"][f"{which}/{split}"], result["new_checker"][f"{which}/{split}"] = old, new
            print(f"\n{which:>9} / {split:<4} ({old['n_supported']} supported, {old['n_unsupported']} unsupported)")
            print(f"   old (words)    kept {old['kept']:.0%}   caught {old['caught']:.0%}")
            print(f"   new (meaning)  kept {new['kept']:.0%}   caught {new['caught']:.0%}")

    print("\nTEST mistakes of the new checker (threshold from dev):")
    for r in test_all:
        if (r["entail"] >= chosen) != r["supported"]:
            print(f"   {'WRONGLY DROPPED' if r['supported'] else 'LEAKED':<15} [{r['set']}/{r['kind']}] entail {r['entail']:.2f} contradict {r['contradict']:.2f}  {r['sentence']!r}")
    glaucoma = next(r for r in rows if r["sentence"].startswith("Glaucoma is caused by fluid buildup"))
    print(f"\nthe glaucoma sentence the old checker dropped: old ok={glaucoma['lexical_ok']}, new entailment {glaucoma['entail']:.2f}")

    out = ROOT / "evaluation" / "results" / "system" / "grounding.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({**result, "pairs": rows, "curve": [{"threshold": t, **r} for t, r in curve]}, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"\nsaved {out.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
