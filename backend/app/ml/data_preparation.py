"""Loading, de-duplication, leakage-aware grouping and splitting of the symptom-category data (Phase 4).

DATASET USED: data/processed/symptoms/text_symptom_labels_augmented_clean.csv (Phase 2 output, READ ONLY; nothing in data/processed/ is ever written by this package).
Why this one, and why the others were not used: docs/ml/phase4_dataset_suitability.md.

WHAT THE AUDIT FOUND (numbers are recomputed by scripts/reports/phase4_dataset_audit.py, not typed in):
  The 74,649 texts are ~512 distinct "label + symptom phrase" pairs (5 per label in the median; 20 labels have only one) wrapped in many sentence templates with optional
  co-symptoms. Two rows that differ only in their wrapper carry the SAME information. A random split therefore puts the same phrase in training and test, and the model only has
  to recognise a phrase it has seen. So:

  GROUPS.  A row's group is (label, its "core"): the words of the text that belong to few labels (a word that occurs in 10 or more of the 105 labels, such as "patient", "severe",
           "days", "nausea", is wrapper or co-symptom noise and is left out of the core). Rows of one group are never split between training and test. Grouping only decides which
           split a row goes to; it is never a model input.
  TEST.    About 20% of each label's groups (at least one) are held out as the test set, once. Only labels with at least 3 groups can give a held-out phrase and still keep >= 2 to train on.
           The 20 labels with a single phrase are used for training only and are NOT scored for recall: they have no independent test evidence. (Listed in the results.)
  DEV.     The remaining groups form the development set; models are compared and the abstention threshold is chosen there by grouped cross-validation (folds are made of groups,
           and one label's groups go to different folds).
  A        A conventional random row split is also run, ONLY to show how much it flatters the model (it is leaky by construction). It is never used to choose or to report a result.

AMBIGUOUS TEXTS (the same normalised text under two labels, 76 rows) are dropped from training and evaluation: they have no single right answer.
The seed (42), fractions and fold count are recorded with the model (SplitConfig).
"""
from __future__ import annotations

import collections
from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from .text_preprocessing import normalize_text, prepare_text

ROOT = Path(__file__).resolve().parents[3]
DATA_PATH = ROOT / "data" / "processed" / "symptoms" / "text_symptom_labels_augmented_clean.csv"
TEMPLATE_ONLY = "<template-only>"


@dataclass(frozen=True)
class SplitConfig:
    seed: int = 42
    test_group_fraction: float = 0.2
    n_folds: int = 5
    label_df_cutoff: int = 10          # a word found in >= this many labels is wrapper/co-symptom noise, not part of the symptom phrase
    min_groups_to_evaluate: int = 3

    def to_dict(self) -> dict:
        return asdict(self)


def load_dataset(path: Path | str | None = None) -> pd.DataFrame:
    """The Phase 2 clean file, read only. Columns used: id, text, label (the rest are ignored)."""
    p = Path(path or DATA_PATH)
    if not p.is_file():
        raise FileNotFoundError(f"{p} not found. Run: python scripts/data/preprocessing/run_all_preprocessing.py")
    df = pd.read_csv(p, usecols=["id", "text", "label"])
    return df


def _word_tokens(normalized: str) -> list[str]:
    return [w for w in normalized.split() if any(c.isalnum() for c in w)]


def prepare_dataset(df: pd.DataFrame, cfg: SplitConfig | None = None) -> tuple[pd.DataFrame, dict]:
    """Add model text and group ids; drop unusable and ambiguous rows. Returns (frame, report of what was dropped)."""
    cfg = cfg or SplitConfig()
    rows = []
    dropped = collections.Counter()
    for i, t, lab in zip(df["id"], df["text"], df["label"]):
        p = prepare_text(t)
        if not p.valid or not isinstance(lab, str) or not lab.strip():
            dropped["unusable_text_or_label"] += 1
            continue
        rows.append((i, lab.strip(), p.normalized, p.model_text))
    out = pd.DataFrame(rows, columns=["id", "label", "normalized", "model_text"])
    n_labels = out.groupby("normalized")["label"].transform("nunique")
    ambiguous = n_labels > 1
    dropped["same_text_under_several_labels"] = int(ambiguous.sum())
    out = out[~ambiguous]
    before = len(out)
    out = out.drop_duplicates(["normalized", "label"])
    dropped["exact_duplicate_after_normalisation"] = before - len(out)
    out = out.reset_index(drop=True)

    label_df = collections.defaultdict(set)                     # word -> labels whose texts contain it
    for norm, lab in zip(out["normalized"], out["label"]):
        for w in set(_word_tokens(norm)):
            label_df[w].add(lab)
    n_label_of = {w: len(s) for w, s in label_df.items()}
    cut = cfg.label_df_cutoff
    core = out["normalized"].map(lambda s: " ".join(w for w in _word_tokens(s) if n_label_of[w] < cut) or TEMPLATE_ONLY)
    out["core"] = core
    out["group"] = out["label"] + "|" + core
    return out, {"kept_rows": len(out), "dropped": dict(dropped), "labels": int(out["label"].nunique()), "groups": int(out["group"].nunique())}


def group_table(frame: pd.DataFrame) -> pd.DataFrame:
    """One row per group: label, core, rows. Used by the audit and the results."""
    g = frame.groupby(["label", "core", "group"]).size().reset_index(name="rows")
    g["groups_in_label"] = g.groupby("label")["group"].transform("count")
    return g


def plan_splits(frame: pd.DataFrame, cfg: SplitConfig | None = None) -> pd.DataFrame:
    """Add `part` ("dev" | "test"), `evaluable` (the label has enough groups to be tested on an unseen phrase) and `fold` (0..n-1 for scored dev rows, -1 for dev rows that are always
    training data) to a copy of the frame. Deterministic for a given seed."""
    cfg = cfg or SplitConfig()
    rng = np.random.RandomState(cfg.seed)
    f = frame.copy()
    gt = group_table(f)
    test_groups: set[str] = set()
    fold_of: dict[str, int] = {}
    evaluable_labels = set(gt.loc[gt["groups_in_label"] >= cfg.min_groups_to_evaluate, "label"])
    for label in sorted(evaluable_labels):
        groups = sorted(gt.loc[gt["label"] == label, "group"])
        rng.shuffle(groups)
        n_test = max(1, int(round(cfg.test_group_fraction * len(groups))))
        test_groups |= set(groups[:n_test])
        dev = groups[n_test:]
        start = int(rng.randint(cfg.n_folds))
        for i, g in enumerate(dev):                                # groups of one label go to different folds (while there are enough folds)
            fold_of[g] = (start + i) % cfg.n_folds
    f["evaluable"] = f["label"].isin(evaluable_labels)
    f["part"] = np.where(f["group"].isin(test_groups), "test", "dev")
    f["fold"] = f["group"].map(fold_of).fillna(-1).astype(int)
    return f


def random_row_split(frame: pd.DataFrame, cfg: SplitConfig | None = None) -> tuple[np.ndarray, np.ndarray]:
    """The conventional stratified random 80/20 row split. LEAKY for this dataset (the same phrase lands on both sides); used only to measure how much it flatters a model."""
    cfg = cfg or SplitConfig()
    rng = np.random.RandomState(cfg.seed)
    test_idx = []
    for _, idx in frame.groupby("label").indices.items():
        idx = np.array(idx)
        rng.shuffle(idx)
        test_idx.extend(idx[: max(1, int(round(0.2 * len(idx))))])
    mask = np.zeros(len(frame), dtype=bool)
    mask[test_idx] = True
    return np.where(~mask)[0], np.where(mask)[0]


def cv_folds(dev: pd.DataFrame, n_folds: int):
    """Yield (train_positions, test_positions, fold) over a DEV frame (reset index). Scored rows are those with fold == f; every row with fold != f (including fold -1) trains."""
    folds = dev["fold"].to_numpy()
    for f in range(n_folds):
        yield np.where(folds != f)[0], np.where(folds == f)[0], f


def nearest_neighbour_similarity(train_texts, test_texts, sample: int = 2000, seed: int = 42, chunk: int = 250) -> dict:
    """How much of the test set has a near-copy in training, measured on the TEXT ITSELF (independent of how groups were defined): the cosine similarity (word TF-IDF fit on the
    TRAINING texts) of each sampled test text to its closest training text."""
    from sklearn.feature_extraction.text import TfidfVectorizer
    rng = np.random.RandomState(seed)
    test_texts = list(test_texts)
    pick = rng.choice(len(test_texts), min(sample, len(test_texts)), replace=False)
    v = TfidfVectorizer(ngram_range=(1, 2), min_df=1, sublinear_tf=True).fit(train_texts)
    A = v.transform(train_texts).T.tocsr()
    B = v.transform([test_texts[i] for i in pick])
    best = np.zeros(B.shape[0])
    for s in range(0, B.shape[0], chunk):
        best[s:s + chunk] = (B[s:s + chunk] @ A).max(axis=1).toarray().ravel()
    return {"sampled": int(len(pick)), "share_with_cosine_ge_0.9": float((best >= 0.9).mean()), "share_with_cosine_ge_0.8": float((best >= 0.8).mean()),
            "share_with_cosine_ge_0.7": float((best >= 0.7).mean()), "median_nearest_cosine": float(np.median(best))}
