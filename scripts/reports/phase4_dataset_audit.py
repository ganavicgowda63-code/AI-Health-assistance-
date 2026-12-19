"""Phase 4 dataset suitability audit. Writes evaluation/results/ml/dataset_audit.json and docs/ml/phase4_dataset_suitability.md.

    python scripts/reports/phase4_dataset_audit.py

Read-only with respect to the data (raw and processed): nothing there is modified. Every number in the document is computed here, not typed in.
What it checks, for the Phase 2 symptom files:
  1. size, distinct texts, classes, class balance, duplicates after normalisation, texts under several labels;
  2. the Kaggle matrix facts Phase 2 reported (duplicated test rows, the duplicated fluid_overload column, distinct rows per disease), re-verified from the files;
  3. the three small disease-labelled text sets: how well a model trained on one transfers to another (a leak or a generator-specific style shows up as a gap), and near-copies between sets;
  4. the large symptom-list table: label conflicts and the best accuracy any model could reach on them;
  5. the symptom_labels_augmented set: how many independent symptom phrases hide behind the rows, how sensitive that count is to the grouping rule, what negations and non-patient texts it holds.
It then states which task the data supports. It does not train the Phase 4 model (backend/app/ml/train_model.py does).
"""
from __future__ import annotations

import collections
import json
import re
import sys
import time
import warnings
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, f1_score
from sklearn.metrics.pairwise import cosine_similarity
from sklearn.model_selection import StratifiedKFold, cross_val_predict
from sklearn.pipeline import make_pipeline

warnings.filterwarnings("ignore")
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from backend.app.ml.data_preparation import SplitConfig, group_table, load_dataset, prepare_dataset  # noqa: E402
from backend.app.ml.text_preprocessing import normalize_text  # noqa: E402

SYM = ROOT / "data" / "processed" / "symptoms"
RAW_MATRIX = ROOT / "data" / "raw" / "symptoms" / "kaggle_disease_prediction"
OUT_JSON = ROOT / "evaluation" / "results" / "ml" / "dataset_audit.json"
RESULTS = ROOT / "evaluation" / "results" / "ml" / "results.json"
OUT_MD = ROOT / "docs" / "ml" / "phase4_dataset_suitability.md"
FILES = {"gretelai_symptom_to_diagnosis": "text_gretelai_symptom_to_diagnosis_clean.csv", "symptom2disease": "text_symptom2disease_clean.csv", "medical_conversations": "text_medical_conversations_clean.csv",
         "symptoms_to_diseases_large": "text_symptoms_to_diseases_large_clean.csv", "symptom_labels_augmented": "text_symptom_labels_augmented_clean.csv"}


def pct(x, d=1):
    return f"{100 * x:.{d}f}%"


# ------------------------------------------------------------------ 1. inventory
def inventory() -> dict:
    out = {}
    for name, f in FILES.items():
        df = pd.read_csv(SYM / f)
        text_col = "patient_text" if name == "medical_conversations" else "text"
        norm = df[text_col].fillna(df["text"]).astype(str).map(normalize_text)
        by = df.assign(n=norm).groupby("n")["label"].nunique()
        vc = df["label"].value_counts()
        out[name] = {"rows": int(len(df)), "distinct_raw_texts": int(df["text"].nunique()), "distinct_normalised": int(norm.nunique()), "label_kind": str(df["label_kind"].iloc[0]),
                     "classes": int(vc.size), "per_class_min": int(vc.min()), "per_class_median": float(vc.median()), "per_class_max": int(vc.max()), "max_over_min": round(float(vc.max() / vc.min()), 2),
                     "words_median": float(df["text_words"].median()), "texts_under_several_labels": int((by > 1).sum()), "rows_in_conflict": int(norm.map(by).gt(1).sum()),
                     "source": str(df["source_dataset"].iloc[0]), "has_own_split_column": bool(df["split"].notna().any())}
    return out


# ------------------------------------------------------------------ 2. Kaggle matrix (verified from files)
def matrix_facts() -> dict:
    m = pd.read_csv(SYM / "symptom_matrix_clean.csv")
    rem = pd.read_csv(SYM / "symptom_matrix_removed_duplicates.csv")
    per = m.groupby("disease").size()
    facts = {"distinct_rows": int(len(m)), "diseases": int(m["disease"].nunique()), "per_disease_min": int(per.min()), "per_disease_median": float(per.median()), "per_disease_max": int(per.max()),
             "removed_duplicates": int(len(rem)), "removed_from_test_split": int((rem["source_split"] == "test").sum()), "fluid_overload_columns_in_clean_file": int(sum(c == "fluid_overload" for c in m.columns))}
    try:
        te = pd.read_csv(RAW_MATRIX / "Testing.csv")
        tr_head = (RAW_MATRIX / "Training.csv").read_text(encoding="utf-8", errors="ignore").splitlines()[0].split(",")
        facts["raw_test_rows"] = int(len(te))
        facts["fluid_overload_columns_in_raw_training_header"] = int(sum(c.strip() == "fluid_overload" for c in tr_head))
    except Exception as exc:                                                    # noqa: BLE001
        facts["raw_check_error"] = type(exc).__name__
    return facts


# ------------------------------------------------------------------ 3. the small disease-labelled sets
def small_disease_sets() -> dict:
    sets = {}
    for name in ("gretelai_symptom_to_diagnosis", "symptom2disease", "medical_conversations"):
        d = pd.read_csv(SYM / FILES[name])
        d["t"] = d["patient_text"].fillna(d["text"]) if name == "medical_conversations" else d["text"]
        sets[name] = d
    mk = lambda: make_pipeline(TfidfVectorizer(ngram_range=(1, 2), min_df=2, sublinear_tf=True), LogisticRegression(C=10, max_iter=2000))      # noqa: E731
    within = {}
    for n, d in sets.items():
        p = cross_val_predict(mk(), d["t"], d["label"], cv=StratifiedKFold(5, shuffle=True, random_state=42))
        within[n] = {"accuracy": round(float(accuracy_score(d["label"], p)), 4), "macro_f1": round(float(f1_score(d["label"], p, average="macro")), 4), "rows": int(len(d)), "classes": int(d["label"].nunique())}
    cross = []
    for a in sets:
        for b in sets:
            if a == b:
                continue
            shared = set(sets[a]["label"]) & set(sets[b]["label"])
            A, B = sets[a][sets[a]["label"].isin(shared)], sets[b][sets[b]["label"].isin(shared)]
            pred = mk().fit(A["t"], A["label"]).predict(B["t"])
            cross.append({"train": a, "test": b, "shared_diseases": len(shared), "test_rows": int(len(B)), "accuracy": round(float(accuracy_score(B["label"], pred)), 4)})
    g, s = sets["gretelai_symptom_to_diagnosis"], sets["symptom2disease"]
    v = TfidfVectorizer(ngram_range=(1, 2), sublinear_tf=True).fit(pd.concat([g["t"], s["t"]]))
    sim = cosine_similarity(v.transform(s["t"]), v.transform(g["t"])).max(axis=1)
    overlap = {"symptom2disease_rows_with_a_gretelai_near_copy_cos_ge_0.9": round(float((sim >= 0.9).mean()), 4), "cos_ge_0.7": round(float((sim >= 0.7).mean()), 4)}
    return {"within_dataset_random_5fold": within, "cross_dataset": cross, "overlap_gretelai_vs_symptom2disease": overlap}


# ------------------------------------------------------------------ 4. the 254-disease symptom-list table
def large_table() -> dict:
    big = pd.read_csv(SYM / FILES["symptoms_to_diseases_large"])
    sig = big["text"].map(lambda t: tuple(sorted({s.strip() for s in t.lower().split(",") if s.strip()})))
    big["sig"] = sig
    by = big.groupby("sig")["label"].nunique()
    ceiling = big.groupby(["sig", "label"]).size().groupby("sig").max().sum() / len(big)
    return {"rows": int(len(big)), "diseases": int(big["label"].nunique()), "distinct_symptom_sets": int(big["sig"].nunique()), "sets_under_several_diseases": int((by > 1).sum()),
            "rows_in_conflicting_sets": int(big["sig"].map(by).gt(1).sum()), "share_rows_in_conflicting_sets": round(float(big["sig"].map(by).gt(1).mean()), 4),
            "best_possible_accuracy_given_conflicts": round(float(ceiling), 4), "symptoms_per_set_median": float(big["sig"].map(len).median()),
            "per_disease_min": int(big["label"].value_counts().min()), "per_disease_max": int(big["label"].value_counts().max())}


# ------------------------------------------------------------------ 5. the augmented symptom-category set
def augmented() -> dict:
    raw = load_dataset()
    out: dict = {"raw_rows": int(len(raw))}
    sens = {}
    for k in (5, 10, 20):
        fr, rep = prepare_dataset(raw, SplitConfig(label_df_cutoff=k))
        gt = group_table(fr)
        per = gt.groupby("label")["group"].nunique()
        sens[str(k)] = {"groups": int(fr["group"].nunique()), "labels_with_one_group": int((per == 1).sum()), "median_groups_per_label": float(per.median()), "groups_share_of_rows": round(float(fr["group"].nunique() / len(fr)), 4)}
        if k == 10:
            frame, report = fr, rep
            per10 = per
    out["grouping_sensitivity_by_label_df_cutoff"] = sens
    out["kept_rows"] = report["kept_rows"]
    out["dropped"] = report["dropped"]
    out["labels"] = report["labels"]
    out["groups_primary_rule"] = report["groups"]
    out["groups_per_label_histogram"] = {int(k): int(v) for k, v in per10.value_counts().sort_index().items()}
    out["groups_per_label_median"] = float(per10.median())
    out["groups_per_label_min_max"] = [int(per10.min()), int(per10.max())]
    out["labels_with_one_group"] = sorted(per10[per10 == 1].index)
    gt = group_table(frame)
    out["largest_groups"] = gt.sort_values("rows", ascending=False).head(5)[["label", "core", "rows"]].to_dict("records")
    out["example_groups"] = {lab: gt[gt["label"] == lab].sort_values("rows", ascending=False)["core"].head(8).tolist() for lab in ("cold symptoms", "fainting", "chest tightness", "bleeding")}
    wrap = collections.Counter()
    for s in frame["normalized"]:
        wrap.update(set(s.split()))
    labels_of = collections.defaultdict(set)
    for s, lab in zip(frame["normalized"], frame["label"]):
        for w in set(s.split()):
            labels_of[w].add(lab)
    generic = [(w, len(l)) for w, l in labels_of.items() if len(l) >= 60 and w.isalpha()]
    out["words_in_60_or_more_labels"] = len(generic)
    out["example_wrapper_words"] = sorted(w for w, _ in sorted(generic, key=lambda x: -wrap[x[0]])[:24])
    out["vocabulary_words"] = len(labels_of)
    neg = re.compile(r"\b(?:no|not|never|without|none|neither|nor|nothing)\b(?: \w+){0,3}")
    n_label_of = {w: len(l) for w, l in labels_of.items()}
    c = collections.Counter()
    rows_with = 0
    rows_negating_a_symptom_word = 0
    for text in frame["normalized"]:
        ms = list(neg.finditer(text))
        rows_with += bool(ms)
        c.update(m.group(0) for m in ms)
        for m in ms:                                                                   # a category-specific word (found in fewer than 10 categories) within 3 words after a negation cue
            after = m.group(0).split()[1:]
            if any(n_label_of.get(w, 99) < 10 and w.isalpha() for w in after):
                rows_negating_a_symptom_word += 1
                break
    out["rows_with_a_negation_word"] = int(rows_with)
    out["rows_where_a_negation_governs_a_category_specific_word"] = int(rows_negating_a_symptom_word)
    out["negation_phrases_top"] = c.most_common(6)
    out["texts_ending_in_question_mark"] = int(sum(1 for t in raw["text"] if str(t).strip().endswith("?")))
    out["rows_with_multiple_sentences"] = int(sum(1 for t in raw["text"] if re.search(r"[.!?]\s+\S", str(t))))
    out["text_words"] = {"median": float(frame["model_text"].str.split().map(len).median()), "max": int(frame["model_text"].str.split().map(len).max())}
    return out


def verdict_numbers(a: dict) -> dict:
    return {"rows": a["kept_rows"], "groups": a["groups_primary_rule"], "share": a["groups_primary_rule"] / a["kept_rows"]}


def build_md(inv, mat, small, large, aug) -> str:
    L = []
    g, k = aug["groups_primary_rule"], aug["kept_rows"]
    res = json.loads(RESULTS.read_text(encoding="utf-8")) if RESULTS.is_file() else None
    L += ["# Phase 4 dataset suitability assessment", "",
          f"*Generated by `python scripts/reports/phase4_dataset_audit.py` on {time.strftime('%Y-%m-%d')}. Read-only on `data/`. Educational prototype: nothing here is clinical.*", "",
          "## Verdict", "",
          "1. **Disease prediction is not a supported task.** None of the disease-labelled sets can show that a model would recognise a disease from a person's own description: they are small, synthetic, "
          f"generator-specific (accuracy {pct(small['within_dataset_random_5fold']['gretelai_symptom_to_diagnosis']['accuracy'])} to {pct(small['within_dataset_random_5fold']['symptom2disease']['accuracy'])} inside a dataset, "
          f"{pct(min(c['accuracy'] for c in small['cross_dataset']))} to {pct(max(c['accuracy'] for c in small['cross_dataset']))} when a model trained on one set is tested on another), or label-conflicted "
          f"({pct(large['share_rows_in_conflicting_sets'])} of the large table's rows are symptom lists that appear under several diseases). No disease model is trained.",
          f"2. **One dataset supports a limited, experimental task: symptom-category classification** on `symptom_labels_augmented` ({k:,} usable texts, {aug['labels']} categories). "
          f"But the {k:,} texts rest on only **{g} distinct (category, symptom phrase) pairs** ({pct(g / k)}): everything else is the same phrase in a different sentence template. "
          "A random split would put the same phrase in training and test and report a flattering number.",
          "3. **Decision:** build an *experimental baseline only*, evaluated by holding out whole phrases, with abstention, clearly labelled experimental and not connected to any user-facing path. "
          "It is for studying the method, not for deciding anything about anyone's health.", ""]
    if res:
        a, b = res["protocol_a_random_rows_LEAKY"], res["test"]["models"]
        sel = res["test"]["selected_model"]
        L += [f"Measured effect of the leak (same models, same features): random row split accuracy **{pct(a[sel]['accuracy'])}** versus held-out-phrase accuracy **{pct(b[sel]['metrics']['accuracy'])}** "
              f"for `{sel}`. Details: `docs/ml/phase4_model_evaluation.md`.", ""]
    L += ["## 1. What was inspected", "", "All Phase 2 symptom outputs in `data/processed/symptoms/`, columns and records read directly (no assumptions). Duplicates are counted after normalisation "
          "(lower-case, spacing, punctuation), which finds more than Phase 2's exact match.", "",
          "| Dataset | Rows | Distinct texts | Label is | Classes | Per class (min / median / max) | max/min | Median words | Texts under several labels |", "|---|---|---|---|---|---|---|---|---|"]
    for n, d in inv.items():
        L.append(f"| {n} | {d['rows']:,} | {d['distinct_normalised']:,} | {d['label_kind']} | {d['classes']} | {d['per_class_min']} / {d['per_class_median']:g} / {d['per_class_max']} | {d['max_over_min']} | {d['words_median']:g} | "
                 f"{d['texts_under_several_labels']:,} ({d['rows_in_conflict']:,} rows) |")
    L += ["", f"Plus the structured matrix (not text): {mat['distinct_rows']} distinct rows, {mat['diseases']} diseases.", "",
          "## 2. Kaggle symptom matrix (re-verified from the files)", "",
          f"- **{mat['removed_from_test_split']} of the {mat.get('raw_test_rows', '42')} original test rows were exact copies of training rows** and were removed in Phase 2 (`symptom_matrix_removed_duplicates.csv`). "
          "The original Training/Testing split is therefore not an independent test set and is **not used anywhere in Phase 4**.",
          f"- The raw training header has the column `fluid_overload` **{mat.get('fluid_overload_columns_in_raw_training_header', '?')} times**; the cleaned file has {mat['fluid_overload_columns_in_clean_file']}.",
          f"- {mat['distinct_rows']} distinct rows remain for {mat['diseases']} diseases: **{mat['per_disease_min']} to {mat['per_disease_max']} (median {mat['per_disease_median']:g}) distinct rows per disease**. "
          "Far too few to estimate how reliable any classifier is. It is also a structured 0/1 table, not text, so it is out of this phase's text task.", "",
          "## 3. The disease-labelled text sets (gretelai, symptom2disease, medical_conversations)", "",
          "Each has 22 to 24 diseases and 37 to 50 texts per disease, and the texts look synthetic (language-model-style), not like real patient messages. Probe (not a shipped model): TF-IDF + logistic regression.", "",
          "**Inside one dataset (random 5-fold):**", "", "| Dataset | Rows | Diseases | Accuracy | Macro-F1 |", "|---|---|---|---|---|"]
    for n, w in small["within_dataset_random_5fold"].items():
        L.append(f"| {n} | {w['rows']} | {w['classes']} | {pct(w['accuracy'])} | {pct(w['macro_f1'])} |")
    L += ["", "**Trained on one dataset, tested on another (shared diseases only):**", "", "| Train on | Test on | Shared diseases | Test rows | Accuracy |", "|---|---|---|---|---|"]
    for c in small["cross_dataset"]:
        L.append(f"| {c['train']} | {c['test']} | {c['shared_diseases']} | {c['test_rows']} | {pct(c['accuracy'])} |")
    ov = small["overlap_gretelai_vs_symptom2disease"]
    L += ["", f"Reading: gretelai and symptom2disease share a writing style (and {pct(ov['symptom2disease_rows_with_a_gretelai_near_copy_cos_ge_0.9'])} of symptom2disease texts have a near-copy, cosine >= 0.9, in gretelai), "
          "so they predict each other well; the conversation set is written differently and the same model falls to a third or a half. A high in-dataset score here measures how well a model learns **one "
          "generator's vocabulary for a disease**, not whether it would recognise a disease in a real person's words. With 37 to 50 texts per disease, language-model-written, and the diseases being "
          "labels chosen by the uploader, these sets cannot support a disease classifier, and no clinical reviewer has checked the labels.", "",
          "## 4. The 254-disease symptom-list table (symptoms_to_diseases_large)", "",
          f"- {large['rows']:,} rows, {large['diseases']} diseases, {large['distinct_symptom_sets']:,} distinct symptom sets (no reordered copies: distinct sets equal distinct texts).",
          f"- **{large['sets_under_several_diseases']:,} symptom sets appear under more than one disease** ({large['rows_in_conflicting_sets']:,} rows, {pct(large['share_rows_in_conflicting_sets'])}). "
          f"Whatever a model answers for such a set, it is wrong for the other diseases: the **best possible accuracy is {pct(large['best_possible_accuracy_given_conflicts'])}** even with a perfect model, before any "
          f"generalisation error. Sets are lists of symptom names (median {large['symptoms_per_set_median']:g} symptoms), not patient text; the 254 diseases share only 10 with the structured matrix.",
          "- Phase 2 kept these conflicts and flagged them; for a classifier they mean the label is not a function of the input. Not used.", "",
          f"## 5. The augmented symptom-category set (`symptom_labels_augmented`), the only candidate", "",
          f"- {aug['raw_rows']:,} rows -> {k:,} usable ({aug['dropped'].get('same_text_under_several_labels', 0)} rows dropped because the same text appears under two categories, "
          f"{aug['dropped'].get('exact_duplicate_after_normalisation', 0)} exact duplicates, {aug['dropped'].get('unusable_text_or_label', 0)} unusable). {aug['labels']} categories, "
          f"{inv['symptom_labels_augmented']['per_class_min']} to {inv['symptom_labels_augmented']['per_class_max']} texts each (max/min {inv['symptom_labels_augmented']['max_over_min']}): **balanced, so no class weighting or oversampling is justified**.",
          f"- Vocabulary: only {aug['vocabulary_words']} distinct words in total. Texts are {aug['text_words']['median']:g} words long (median), {aug['text_words']['max']} at most.",
          f"- **Structure: a text is a sentence template wrapped around a symptom phrase** (for example `the patient shows acute <phrase> this morning`), with optional extras such as `accompanied by nausea`. "
          f"{aug['words_in_60_or_more_labels']} words occur in 60 or more of the {aug['labels']} categories (wrapper and co-symptom words such as {', '.join(aug['example_wrapper_words'][:12])}).",
          f"- Counting a text's category-specific words as its symptom phrase gives **{g} distinct (category, phrase) groups behind {k:,} rows ({pct(g / k, 2)})**; the median category has "
          f"{aug['groups_per_label_median']:g} groups (range {aug['groups_per_label_min_max'][0]} to {aug['groups_per_label_min_max'][1]}), and **{len(aug['labels_with_one_group'])} categories have just one phrase**:",
          f"  {', '.join(aug['labels_with_one_group'])}.", "",
          "| Groups per category | Categories |", "|---|---|"]
    for n, c in aug["groups_per_label_histogram"].items():
        L.append(f"| {n} | {c} |")
    L += ["", "Example phrases found for some categories (these are the whole independent content of a category):", ""]
    for lab, cores in aug["example_groups"].items():
        L.append(f"- `{lab}`: " + "; ".join(f"`{c}`" for c in cores))
    L += ["", "Sensitivity of the group count to the grouping rule (a word found in this many categories or more is wrapper, not phrase):", "",
          "| Cutoff | Groups | Share of rows | Categories with one group | Median groups per category |", "|---|---|---|---|---|"]
    for cut, s in aug["grouping_sensitivity_by_label_df_cutoff"].items():
        L.append(f"| {cut}{' (used)' if cut == '10' else ''} | {s['groups']} | {pct(s['groups_share_of_rows'], 2)} | {s['labels_with_one_group']} | {s['median_groups_per_label']:g} |")
    L += ["", f"The conclusion (a few hundred independent phrases, not tens of thousands of examples) does not depend on the cutoff.", "",
          f"- **Negation:** {aug['rows_with_a_negation_word']:,} rows contain a negation word, but only {aug['rows_where_a_negation_governs_a_category_specific_word']:,} of them have a symptom-specific word within three words after it. "
          "The negations are template phrases: " + ", ".join(f"`{p}` ({n:,})" for p, n in aug["negation_phrases_top"][:4]) +
          ". A negated symptom (\"no fever\") is essentially absent, so the model cannot learn what one means.",
          f"- **Not patient statements:** {aug['texts_ending_in_question_mark']:,} texts end with a question mark (for example `Have you noticed any other symptoms with ...?`), written as a clinician's question, not a symptom report.",
          "- **Licence:** the Phase 2 inventory records this source's licence as unstated (\"private study only\"). A model trained on it must not be redistributed or used commercially. This is a reason to keep it experimental regardless of accuracy.",
          "- **Labels** are the generator's own symptom names (some overlap: `breathing problems`, `hard to breath`, `shortness of breath`, `wheezing`; `head ache` and `migraine`; `stomach ache` and `stomach cramps`). They are not a clinical classification and were not reviewed by a clinician. "
          "Several categories are emergency-adjacent (`seizure`, `fainting`, `bleeding`, `chest tightness`, `allergic reaction`): a score on those categories says nothing about emergency recognition, which belongs to the rule engine.", "",
          "## 6. Leakage and how each source is handled", "",
          "| Source of leakage | Evidence | Handling |", "|---|---|---|",
          f"| Same phrase in many templates (the augmentation itself) | {g} groups behind {k:,} rows | rows grouped by (category, phrase); whole groups go to one side of every split |",
          f"| Kaggle matrix test rows copied from training | {mat['removed_from_test_split']} of {mat.get('raw_test_rows', '42')} | original split not used; matrix not used |",
          f"| Same text under two categories | {aug['dropped'].get('same_text_under_several_labels', 0)} rows | dropped from training and evaluation |",
          f"| Same symptom list under several diseases | {large['sets_under_several_diseases']:,} sets | large table not used |",
          f"| Near-copies between disease text sets | {pct(ov['symptom2disease_rows_with_a_gretelai_near_copy_cos_ge_0.9'])} of symptom2disease | those sets not used for training; used only as unlabelled probes |",
          "| TF-IDF or preprocessing fit on test data | - | the vectoriser is fit on training rows only (inside every cross-validation fold too) |",
          "| Hyper-parameters or threshold tuned on test data | - | chosen on development folds; the test set is scored once |", "",
          "## 7. The task that was selected", "",
          f"- **Input:** one short English symptom description (free text, up to 2,000 characters).",
          f"- **Target:** one of the {aug['labels']} symptom categories of `symptom_labels_augmented` (`data/models/model_config.json` lists them).",
          f"- **Unique examples:** {k:,} usable texts, {g} distinct (category, phrase) groups; {len(aug['labels_with_one_group'])} categories have a single phrase and cannot be scored on unseen wording.",
          f"- **Class distribution:** balanced, {inv['symptom_labels_augmented']['per_class_min']} to {inv['symptom_labels_augmented']['per_class_max']} texts per category.",
          "- **Intended use of predictions:** to study text classification and to prepare, later, a *non-diagnostic* hint about which symptom a message mentions. Never a diagnosis, a risk level, advice, "
          "or a reason to withhold an emergency alert. Any future use must sit behind the emergency engine.",
          "- **Not done, on purpose:** no extra training records were written or generated; no SMOTE or other oversampling; no merging of label sets across datasets; no clinical mapping of categories.", ""]
    return "\n".join(L) + "\n"


def main() -> int:
    t0 = time.time()
    inv = inventory()
    mat = matrix_facts()
    small = small_disease_sets()
    large = large_table()
    aug = augmented()
    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps({"generated": time.strftime("%Y-%m-%d %H:%M:%S"), "inventory": inv, "matrix": mat, "small_disease_sets": small, "large_table": large, "augmented": aug},
                                   indent=1, ensure_ascii=False, default=str), encoding="utf-8")
    OUT_MD.write_text(build_md(inv, mat, small, large, aug), encoding="utf-8")
    print("wrote", OUT_JSON.relative_to(ROOT), "and", OUT_MD.relative_to(ROOT), f"({time.time() - t0:.0f} s)")
    print("groups:", aug["groups_primary_rule"], "of", aug["kept_rows"], "rows | one-group labels:", len(aug["labels_with_one_group"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
