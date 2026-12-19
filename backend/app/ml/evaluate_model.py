"""Evaluation helpers for the Phase 4 symptom-category model, and `python -m backend.app.ml.evaluate_model` to re-check the saved model against the saved results.

What is reported, and why these choices:
  * accuracy AND macro precision / recall / F1. The classes are balanced (702 to 726 texts each), so accuracy is not misled by imbalance, but macro-F1 is still given as the headline
    because it weights every category equally; weighted and micro averages are not needed here.
  * only categories that have a held-out phrase are scored (`labels_eval`); the 20 single-phrase categories have no independent test data and are listed, not scored for recall.
  * every metric comes with a CLUSTER bootstrap interval: test rows that share a phrase are not independent, so groups (phrases), not rows, are resampled. The test set holds ~90 phrases,
    so the intervals are wide, and they should be read as the real size of the evidence (the 11,000 rows are mostly repeats of those phrases).
  * a confusion matrix, per-class precision / recall / F1 with false-positive and false-negative counts, and the most frequent mistakes with example texts.
These numbers describe agreement with the dataset's own labels on unseen wording of the same templated kind. They are NOT real-world medical accuracy.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.metrics import accuracy_score, confusion_matrix, f1_score, precision_recall_fscore_support

RESULTS_DIR = Path(__file__).resolve().parents[3] / "evaluation" / "results" / "ml"


def compute_metrics(y_true, y_pred, labels_eval) -> dict:
    y_true, y_pred = np.asarray(y_true), np.asarray(y_pred)
    p, r, f, _ = precision_recall_fscore_support(y_true, y_pred, labels=list(labels_eval), average="macro", zero_division=0)
    return {"n": int(len(y_true)), "accuracy": float(accuracy_score(y_true, y_pred)), "macro_precision": float(p), "macro_recall": float(r), "macro_f1": float(f),
            "classes_scored": len(labels_eval)}


def per_class_table(y_true, y_pred, labels_eval, all_labels) -> pd.DataFrame:
    """Per-category precision, recall, F1, support, and the counts behind them (false positives and false negatives)."""
    y_true, y_pred = np.asarray(y_true), np.asarray(y_pred)
    p, r, f, s = precision_recall_fscore_support(y_true, y_pred, labels=list(labels_eval), zero_division=0)
    rows = []
    for lab, pp, rr, ff, ss in zip(labels_eval, p, r, f, s):
        tp = int(((y_true == lab) & (y_pred == lab)).sum())
        fp = int(((y_true != lab) & (y_pred == lab)).sum())
        fn = int(((y_true == lab) & (y_pred != lab)).sum())
        rows.append({"category": lab, "precision": round(float(pp), 4), "recall": round(float(rr), 4), "f1": round(float(ff), 4), "support": int(ss), "true_positive": tp,
                     "false_positive": fp, "false_negative": fn})
    return pd.DataFrame(rows).sort_values("f1", ascending=False).reset_index(drop=True)


def confusion_frame(y_true, y_pred, labels_eval, all_labels) -> pd.DataFrame:
    """Rows: true category (scored categories). Columns: predicted category (all supported categories)."""
    m = confusion_matrix(np.asarray(y_true), np.asarray(y_pred), labels=list(all_labels))
    idx = [list(all_labels).index(lab) for lab in labels_eval]
    return pd.DataFrame(m[idx, :], index=list(labels_eval), columns=list(all_labels))


def top_confusions(y_true, y_pred, texts, k: int = 25, examples: int = 2) -> list[dict]:
    pairs: dict[tuple[str, str], list[str]] = {}
    for t, p, x in zip(y_true, y_pred, texts):
        if t != p:
            pairs.setdefault((t, p), []).append(x)
    ranked = sorted(pairs.items(), key=lambda kv: -len(kv[1]))[:k]
    return [{"true": t, "predicted": p, "count": len(xs), "examples": xs[:examples]} for (t, p), xs in ranked]


def cluster_bootstrap(y_true, y_pred, groups, labels_eval, n_boot: int = 500, seed: int = 42) -> dict:
    """95% percentile interval for accuracy and macro-F1, resampling GROUPS (phrases) with replacement, because rows of one phrase are not independent."""
    rng = np.random.RandomState(seed)
    y_true, y_pred, groups = np.asarray(y_true), np.asarray(y_pred), np.asarray(groups)
    uniq = np.unique(groups)
    idx_of = {g: np.where(groups == g)[0] for g in uniq}
    acc, mf = [], []
    for _ in range(n_boot):
        pick = rng.choice(uniq, len(uniq), replace=True)
        ii = np.concatenate([idx_of[g] for g in pick])
        acc.append(accuracy_score(y_true[ii], y_pred[ii]))
        present = [lab for lab in labels_eval if (y_true[ii] == lab).any()]        # a resample can drop every phrase of a label: that label then has no support and is not scored
        mf.append(f1_score(y_true[ii], y_pred[ii], labels=present, average="macro", zero_division=0))
    q = lambda a: [round(float(np.percentile(a, 2.5)), 4), round(float(np.percentile(a, 97.5)), 4)]      # noqa: E731
    return {"groups": int(len(uniq)), "n_boot": n_boot, "accuracy_95ci": q(acc), "macro_f1_95ci": q(mf)}


def selective_curve(score, correct, n_points: int = 40) -> list[dict]:
    """For thresholds along the score distribution: the share of inputs answered (coverage) and the accuracy among those answered."""
    score, correct = np.asarray(score, float), np.asarray(correct, bool)
    qs = np.unique(np.quantile(score, np.linspace(0, 0.99, n_points)))
    out = []
    for t in qs:
        keep = score >= t
        out.append({"threshold": round(float(t), 4), "coverage": round(float(keep.mean()), 4), "accuracy_answered": round(float(correct[keep].mean()), 4) if keep.any() else None,
                    "answered": int(keep.sum())})
    return out


def choose_threshold(score, correct, min_coverage: float = 0.10, reference_accuracy: float = 0.90) -> dict:
    """EXPERIMENTAL abstention threshold. Chosen on development data only (cross-validated predictions on phrases the model had not seen), never on the test set:
    the threshold that gives the HIGHEST accuracy among the answered predictions while the model still answers at least `min_coverage` (10%) of the inputs.
    Why a coverage floor: without one, the best accuracy is always reached by answering a handful of extremely confident cases, i.e. a model that practically never answers.
    The floor (10%) is the project author's choice for this experiment, not a clinical value; the whole accuracy-versus-coverage curve is saved so another choice can be read off it.
    `reference_accuracy` (0.90) is NOT a target the threshold is tuned to: it is recorded to say whether the curve ever reaches it (`reference_reached`)."""
    score, correct = np.asarray(score, float), np.asarray(correct, bool)
    cands = np.unique(np.quantile(score, np.linspace(0, 1, 401)))
    best = None
    reached = False
    for t in cands:
        keep = score >= t
        if keep.mean() < min_coverage:
            continue
        acc = float(correct[keep].mean())
        reached = reached or acc >= reference_accuracy
        if best is None or acc > best[1] + 1e-12:
            best = (float(t), acc, float(keep.mean()))
    t, acc, cov = best if best else (float(cands[0]), float(correct.mean()), 1.0)
    return {"threshold": t, "rule": "highest accuracy among answered predictions subject to coverage >= %.0f%%" % (min_coverage * 100), "min_coverage": min_coverage, "dev_accuracy_answered": acc,
            "dev_coverage": cov, "dev_accuracy_if_answering_everything": float(correct.mean()), "reference_accuracy": reference_accuracy, "reference_reached": reached}


def class_balance(labels) -> dict:
    s = pd.Series(list(labels)).value_counts()
    return {"classes": int(len(s)), "min": int(s.min()), "median": float(s.median()), "max": int(s.max()), "max_over_min": round(float(s.max() / s.min()), 3)}


def save_json(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=1, ensure_ascii=False, default=_json_default), encoding="utf-8")


def _json_default(o):
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (np.floating,)):
        return float(o)
    if isinstance(o, np.ndarray):
        return o.tolist()
    if isinstance(o, (set, frozenset)):
        return sorted(o)
    raise TypeError(f"cannot serialise {type(o)}")


def main() -> int:
    """Reload the saved model, rebuild the (deterministic) test split, and check the metrics equal the saved ones. Exit code 0 when they do."""
    from .data_preparation import SplitConfig, load_dataset, plan_splits, prepare_dataset
    from .model_loader import load_model
    from .predict import raw_scores

    lm = load_model()
    cfg = SplitConfig(**lm.metadata["split_config"])
    frame, _ = prepare_dataset(load_dataset(), cfg)
    plan = plan_splits(frame, cfg)
    test = plan[plan["part"] == "test"].reset_index(drop=True)
    pred, _ = raw_scores(lm, test["model_text"].tolist())
    labels_eval = sorted(test["label"].unique())
    m = compute_metrics(test["label"], [lm.classes[i] for i in pred], labels_eval)
    saved = json.loads((RESULTS_DIR / "results.json").read_text(encoding="utf-8"))["test"]["models"][lm.model_name]["metrics"]
    ok = all(abs(m[k] - saved[k]) < 1e-9 for k in ("accuracy", "macro_precision", "macro_recall", "macro_f1")) and m["n"] == saved["n"]
    print(json.dumps({"recomputed": m, "saved": saved, "match": ok}, indent=1))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
