"""Training and evaluation of the Phase 4 symptom-category models (EXPERIMENTAL).

    python -m backend.app.ml.train_model            # about 10 to 20 minutes on a laptop; writes data/models/ and evaluation/results/ml/
    python -m backend.app.ml.train_model --quick    # small grids, for a smoke test

Procedure (each step is recorded in evaluation/results/ml/results.json):
  1. Load the Phase 2 file read-only, normalise the text, drop texts that appear under two labels, give every row a phrase group (data_preparation.py).
  2. Hold out ~20% of each label's phrase groups as the TEST set. It is evaluated once, after every choice has been made. The rest is the DEV set.
  3. On DEV, compare Multinomial Naive Bayes, Logistic Regression and a linear SVM by grouped 5-fold cross-validation (every fold's vectoriser is fit on that fold's training rows only).
     Pooled out-of-fold macro-F1 chooses each model's hyper-parameter and the best model. The test set plays no part in these choices.
  4. Fit the three final models on all DEV rows (vectoriser fit on DEV only) and score them on the TEST set. The saved model is the one trained on DEV; it is NOT refit on everything,
     so the saved model is the model the numbers describe.
  5. Choose the experimental abstention threshold from the out-of-fold DEV predictions (evaluate_model.choose_threshold), then report how it behaves on TEST.
  6. Separately, run the conventional random row split with the same models, only to show how much a leaky split flatters them.
  7. Check behaviour on input the model should not answer (non-medical text, other registers, conditions outside its categories), without claiming accuracy there.

Class weights: NOT used. The 105 categories have 702 to 726 texts each (ratio 1.03), so there is no imbalance to correct, and "balanced" weighting would change nothing but the noise.
Oversampling (SMOTE or similar): NOT used. The limiting factor is the number of independent phrases, and synthetic rows would add none.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import platform
import sys
import time
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import sklearn
from joblib import Parallel, delayed
from sklearn.linear_model import LogisticRegression
from sklearn.naive_bayes import MultinomialNB
from sklearn.preprocessing import LabelEncoder
from sklearn.svm import LinearSVC

from . import evaluate_model as ev
from .data_preparation import DATA_PATH, ROOT, SplitConfig, cv_folds, group_table, load_dataset, plan_splits, prepare_dataset, random_row_split
from .feature_extraction import FeatureConfig, build_vectorizer
from .model_loader import MODEL_FILES, MODELS_DIR, sha256_of
from .predict import compute_scores

SEED = 42
SCORE_TYPE = {"multinomial_nb": "probability", "logistic_regression": "probability", "linear_svm": "margin"}
GRIDS = {
    "multinomial_nb": [{"alpha": a} for a in (0.01, 0.03, 0.1, 0.3, 1.0)],
    "logistic_regression": [{"C": c} for c in (0.3, 1.0, 3.0, 10.0, 30.0, 100.0)],
    "linear_svm": [{"C": c} for c in (0.03, 0.1, 0.3, 1.0, 3.0)],
}
QUICK_GRIDS = {"multinomial_nb": [{"alpha": 0.1}], "logistic_regression": [{"C": 10.0}], "linear_svm": [{"C": 1.0}]}
WHY = {
    "multinomial_nb": "Multinomial Naive Bayes: the standard fast baseline for word counts. TF-IDF values are non-negative, which is the input it needs; it assumes words are independent given the category.",
    "logistic_regression": "Logistic Regression: a linear model with a probability output, the usual strong baseline for TF-IDF text; L2-regularised.",
    "linear_svm": "Linear Support Vector Machine: the other standard linear text classifier, often best on sparse TF-IDF; no probability output, so its decision margin is used.",
}


def make_classifier(name: str, params: dict):
    if name == "multinomial_nb":
        return MultinomialNB(alpha=params["alpha"])
    if name == "logistic_regression":
        return LogisticRegression(C=params["C"], max_iter=1000, solver="lbfgs")
    if name == "linear_svm":
        return LinearSVC(C=params["C"], max_iter=5000)
    raise ValueError(name)


def _fold_job(name, params, feat_cfg, tr_text, tr_y, te_text, n_classes):
    """One fold: its own vectoriser fit on that fold's training rows only, then the classifier."""
    vec = build_vectorizer(feat_cfg)
    Xtr = vec.fit_transform(tr_text)
    clf = make_classifier(name, params).fit(Xtr, tr_y)
    assert len(clf.classes_) == n_classes, "a fold lost a category from its training rows"
    score, best, _ = compute_scores(clf, SCORE_TYPE[name], vec.transform(te_text))
    return best, score


def cross_validate(name, params, dev: pd.DataFrame, y: np.ndarray, feat_cfg, n_folds: int, n_classes: int):
    texts = dev["model_text"].to_numpy()
    jobs = [(tr, te) for tr, te, _ in cv_folds(dev, n_folds)]
    out = Parallel(n_jobs=min(n_folds, 5))(delayed(_fold_job)(name, params, feat_cfg, texts[tr].tolist(), y[tr], texts[te].tolist(), n_classes) for tr, te in jobs)
    pred = np.full(len(dev), -1)
    score = np.zeros(len(dev))
    for (_, te), (b, s) in zip(jobs, out):
        pred[te], score[te] = b, s
    return pred, score


def _digest(obj) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, default=str).encode()).hexdigest()[:16]


def run(quick: bool = False, models_dir: Path | None = None, results_dir: Path | None = None, data_path: Path | None = None, verbose: bool = True) -> dict:
    t_start = time.time()
    models_dir = Path(models_dir or MODELS_DIR)
    results_dir = Path(results_dir or ev.RESULTS_DIR)
    log = (lambda *a: print(*a, flush=True)) if verbose else (lambda *a: None)
    split_cfg, feat_cfg = SplitConfig(seed=SEED), FeatureConfig()
    grids = QUICK_GRIDS if quick else GRIDS

    # ------------------------------------------------------------------ 1. data
    raw = load_dataset(data_path)
    frame, prep_report = prepare_dataset(raw, split_cfg)
    plan = plan_splits(frame, split_cfg)
    enc = LabelEncoder().fit(plan["label"])
    classes = [str(c) for c in enc.classes_]
    plan["y"] = enc.transform(plan["label"])
    dev = plan[plan["part"] == "dev"].reset_index(drop=True)
    test = plan[plan["part"] == "test"].reset_index(drop=True)
    gt = group_table(plan)
    labels_eval = sorted(test["label"].unique())
    unscored = sorted(set(classes) - set(labels_eval))
    log(f"rows {len(plan)} | labels {len(classes)} | groups {plan['group'].nunique()} | dev {len(dev)} rows | test {len(test)} rows, {test['group'].nunique()} phrase groups, {len(labels_eval)} labels scored, {len(unscored)} not scoreable")

    # ------------------------------------------------------------------ 2. how much of each split's test rows repeat a phrase that is in its training rows
    tr_a, te_a = random_row_split(plan, split_cfg)
    seen_a = plan.iloc[te_a]["group"].isin(set(plan.iloc[tr_a]["group"]))
    seen_b = test["group"].isin(set(dev["group"]))
    leak = {"random_row_split": {"test_rows": int(len(te_a)), "share_with_a_phrase_group_also_in_training": float(seen_a.mean())},
            "phrase_group_split": {"test_rows": int(len(test)), "share_with_a_phrase_group_also_in_training": float(seen_b.mean())},
            "note": "groups are (label, symptom phrase); the random split shares them across training and test, the grouped split never does"}
    log("test rows whose phrase is also in training:", {k: round(v["share_with_a_phrase_group_also_in_training"], 3) for k, v in leak.items() if isinstance(v, dict)})

    # ------------------------------------------------------------------ 3. grouped CV on dev
    y_dev, y_test = dev["y"].to_numpy(), test["y"].to_numpy()
    scored_dev = (dev["fold"] >= 0).to_numpy()
    cv_rows, oof = [], {}
    chosen: dict[str, dict] = {}
    for name, grid in grids.items():
        best = None
        for params in grid:
            t0 = time.time()
            pred, score = cross_validate(name, params, dev, y_dev, feat_cfg, split_cfg.n_folds, len(classes))
            m = ev.compute_metrics(dev.loc[scored_dev, "label"], [classes[i] for i in pred[scored_dev]], sorted(dev.loc[scored_dev, "label"].unique()))
            row = {"model": name, **{k: v for k, v in params.items()}, "oof_accuracy": round(m["accuracy"], 4), "oof_macro_f1": round(m["macro_f1"], 4), "seconds": round(time.time() - t0, 1)}
            cv_rows.append(row)
            log("  cv", row)
            oof[(name, _digest(params))] = (pred, score)
            if best is None or m["macro_f1"] > best[0]:
                best = (m["macro_f1"], params)
        chosen[name] = best[1]
        edge = [k for k, v in best[1].items() if v in (grid[0][k], grid[-1][k])] if len(grid) > 1 else []
        chosen[name] = {**best[1]}
        chosen[name]["_on_grid_edge"] = bool(edge)
    selected = max(chosen, key=lambda n: next(r["oof_macro_f1"] for r in cv_rows if r["model"] == n and all(r.get(k) == v for k, v in chosen[n].items() if not k.startswith("_"))))
    log("selected by development cross-validation:", selected, chosen[selected])

    # ------------------------------------------------------------------ 4. final fit on DEV, one evaluation on TEST
    vec = build_vectorizer(feat_cfg)
    Xdev = vec.fit_transform(dev["model_text"])
    Xtest = vec.transform(test["model_text"])
    log("vocabulary size", len(vec.vocabulary_))
    fitted, test_out = {}, {}
    for name in grids:
        p = {k: v for k, v in chosen[name].items() if not k.startswith("_")}
        clf = make_classifier(name, p).fit(Xdev, y_dev)
        fitted[name] = clf
        score, best, _ = compute_scores(clf, SCORE_TYPE[name], Xtest)
        pred_lab = np.array([classes[i] for i in best])
        true_lab = test["label"].to_numpy()
        metrics = ev.compute_metrics(true_lab, pred_lab, labels_eval)
        boot = ev.cluster_bootstrap(true_lab, pred_lab, test["group"], labels_eval)
        pc = ev.per_class_table(true_lab, pred_lab, labels_eval, classes)
        results_dir.mkdir(parents=True, exist_ok=True)
        pc.to_csv(results_dir / f"per_class_{name}.csv", index=False)
        ev.confusion_frame(true_lab, pred_lab, labels_eval, classes).to_csv(results_dir / f"confusion_matrix_{name}.csv")
        into_unscored = int(np.isin(pred_lab, unscored).sum())
        test_out[name] = {"params": p, "metrics": metrics, "bootstrap": boot, "predictions_into_unscored_categories": into_unscored,
                          "top_confusions": ev.top_confusions(true_lab, pred_lab, test["normalized"], 25),
                          "worst_categories": pc.sort_values("f1").head(10)[["category", "precision", "recall", "f1", "support"]].to_dict("records"),
                          "best_categories": pc.head(10)[["category", "precision", "recall", "f1", "support"]].to_dict("records"),
                          "categories_with_zero_recall": pc.loc[pc["recall"] == 0, "category"].tolist(), "_score": score, "_pred": best}
        log(f"  TEST {name:20s} acc={metrics['accuracy']:.3f} macro-F1={metrics['macro_f1']:.3f} 95% CI {boot['macro_f1_95ci']}")

    # ------------------------------------------------------------------ 5. abstention threshold from DEV out-of-fold predictions
    abst: dict[str, dict] = {}
    for name in grids:
        p = {k: v for k, v in chosen[name].items() if not k.startswith("_")}
        pred_o, score_o = oof[(name, _digest(p))]
        correct = (pred_o[scored_dev] == y_dev[scored_dev])
        c = ev.choose_threshold(score_o[scored_dev], correct)
        c["score_type"] = SCORE_TYPE[name]
        c["selection_rule"] = (f"The threshold that gives the highest accuracy among answered predictions while at least {c['min_coverage']:.0%} of inputs are still answered, chosen on the "
                               f"cross-validated DEVELOPMENT predictions (phrases not seen in training), never on the test set. Answering everything gave {c['dev_accuracy_if_answering_everything']:.1%} agreement; "
                               f"the best reachable at this threshold was {c['dev_accuracy_answered']:.1%} at {c['dev_coverage']:.0%} coverage. "
                               f"A reference accuracy of {c['reference_accuracy']:.0%} was {'reached' if c['reference_reached'] else 'NOT reached at any threshold with that coverage'}. "
                               "The coverage floor is the project author's choice for this experiment, not a clinical value.")
        ts = test_out[name]["_score"]
        answered = ts >= c["threshold"]
        correct_t = (test_out[name]["_pred"] == y_test)
        c["test_check"] = {"coverage": float(answered.mean()), "accuracy_answered": float(correct_t[answered].mean()) if answered.any() else None, "answered_rows": int(answered.sum()),
                           "note": "reported for information; the test set did not influence the threshold"}
        c["dev_curve"] = ev.selective_curve(score_o[scored_dev], correct)
        c["test_curve"] = ev.selective_curve(ts, correct_t)
        abst[name] = c
        log(f"  threshold {name:20s} {c['threshold']:.4f} reference_reached={c['reference_reached']} dev answered acc={c['dev_accuracy_answered']:.3f} cov={c['dev_coverage']:.3f} | test cov={c['test_check']['coverage']:.3f} acc={c['test_check']['accuracy_answered']}")

    # ------------------------------------------------------------------ 6. the leaky conventional split, to show the inflation (never used to choose anything)
    leaky = {}
    plan_a_train, plan_a_test = plan.iloc[tr_a], plan.iloc[te_a]
    vec_a = build_vectorizer(feat_cfg)
    Xa = vec_a.fit_transform(plan_a_train["model_text"])
    Xat = vec_a.transform(plan_a_test["model_text"])
    for name in grids:
        p = {k: v for k, v in chosen[name].items() if not k.startswith("_")}
        clf = make_classifier(name, p).fit(Xa, plan_a_train["y"].to_numpy())
        _, best, _ = compute_scores(clf, SCORE_TYPE[name], Xat)
        leaky[name] = ev.compute_metrics(plan_a_test["label"], [classes[i] for i in best], sorted(plan_a_test["label"].unique()))
    log("  leaky random split:", {k: round(v["accuracy"], 3) for k, v in leaky.items()})

    # ------------------------------------------------------------------ 7. save artefacts
    models_dir.mkdir(parents=True, exist_ok=True)
    for old in models_dir.glob("*"):
        if old.is_file() and old.suffix in (".joblib", ".json"):
            old.unlink()
    joblib.dump(vec, models_dir / MODEL_FILES["vectorizer"], compress=3)
    joblib.dump(enc, models_dir / MODEL_FILES["encoder"], compress=3)
    for name, clf in fitted.items():
        joblib.dump(clf, models_dir / MODEL_FILES[name], compress=3)
    config = {
        "task": "symptom_category_classification", "status": "experimental", "selected_model": selected, "classes": classes,
        "feature_config": feat_cfg.to_dict(), "preprocessing": "backend/app/ml/text_preprocessing.py (lower-case, contractions expanded, negation tagged, punctuation removed)",
        "models": {n: {"params": test_out[n]["params"], "score_type": SCORE_TYPE[n], "why_used": WHY[n]} for n in grids},
        "class_weights": "none (classes are balanced, max/min = %.2f)" % ev.class_balance(plan["label"])["max_over_min"],
        "abstention": {"per_model": {n: {k: v for k, v in abst[n].items() if k not in ("dev_curve", "test_curve")} for n in grids}, "also_abstains_when": ["invalid input", "no word in the model's vocabulary"]},
        "intended_use": "Experimental research only. Not for diagnosis, triage or advice. The emergency engine must run first and can never be overridden by this model.",
    }
    meta = {
        "created": time.strftime("%Y-%m-%d %H:%M:%S"), "seed": SEED, "split_config": split_cfg.to_dict(), "data_file": str(Path(data_path or DATA_PATH).relative_to(ROOT)),
        "data_file_sha256": sha256_of(Path(data_path or DATA_PATH)), "preparation": prep_report, "rows_dev": int(len(dev)), "rows_test": int(len(test)), "groups_dev": int(dev["group"].nunique()),
        "groups_test": int(test["group"].nunique()), "labels_total": len(classes), "labels_scored_on_test": len(labels_eval), "labels_not_scoreable": unscored,
        "vocabulary_size": int(len(vec.vocabulary_)), "trained_on": "development rows only (not refit on the test rows)", "training_seconds": round(time.time() - t_start, 1),
        "data_licence_note": "Source dataset licence is unstated (Phase 2: 'private study only'); do not redistribute the data or this model.",
        "libraries": {"python": platform.python_version(), "scikit-learn": sklearn.__version__, "numpy": np.__version__, "pandas": pd.__version__, "joblib": joblib.__version__},
    }
    (models_dir / "model_config.json").write_text(json.dumps(config, indent=1), encoding="utf-8")
    (models_dir / "training_metadata.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")

    # ------------------------------------------------------------------ 8. unsupported / unlike-training input (no accuracy claimed)
    from .model_loader import clear_model_cache
    clear_model_cache()
    summary_eval = {"selected_model": selected, "test": {n: {"metrics": test_out[n]["metrics"], "bootstrap": test_out[n]["bootstrap"]} for n in grids},
                    "leaky_random_split_accuracy": {n: leaky[n]["accuracy"] for n in grids}, "note": "Full detail: evaluation/results/ml/results.json"}
    (models_dir / "evaluation_results.json").write_text(json.dumps(summary_eval, indent=1), encoding="utf-8")
    manifest = {"files": {p.name: sha256_of(p) for p in sorted(models_dir.glob("*")) if p.is_file() and p.name != "manifest.json"}, "library_versions": meta["libraries"]}
    (models_dir / "manifest.json").write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    from .unsupported_input_probe import run_probe
    probe = run_probe(models_dir)
    log("unsupported-input probe:", {k: v for k, v in probe["summary"].items()})

    # ------------------------------------------------------------------ 9. results
    for n in grids:                                          # arrays are only for the calculations above
        test_out[n].pop("_score"), test_out[n].pop("_pred")
    results = {
        "created": meta["created"], "task": "symptom-category classification of short symptom descriptions (105 categories)", "data": {"file": meta["data_file"], "preparation": prep_report,
                   "class_balance": ev.class_balance(plan["label"]), "groups_per_label": gt.groupby("label")["group"].nunique().describe().round(2).to_dict(),
                   "labels_with_one_phrase_group": sorted(gt.loc[gt["groups_in_label"] == 1, "label"]), "distinct_groups": int(plan["group"].nunique())},
        "split": {"config": split_cfg.to_dict(), "dev_rows": int(len(dev)), "test_rows": int(len(test)), "test_groups": int(test["group"].nunique()), "labels_scored": len(labels_eval),
                  "labels_not_scoreable": unscored, "test_group_ids": sorted(test["group"].unique())},
        "leakage_check": leak, "feature_config": feat_cfg.to_dict(), "cv": {"table": cv_rows, "chosen": chosen, "selected_model": selected},
        "protocol_a_random_rows_LEAKY": leaky, "test": {"selected_model": selected, "n_rows": int(len(test)), "n_groups": int(test["group"].nunique()), "models": test_out},
        "abstention": abst, "unsupported_input_probe": probe, "seconds": round(time.time() - t_start, 1),
    }
    ev.save_json(results_dir / "results.json", results)
    pd.DataFrame(cv_rows).to_csv(results_dir / "cv_results.csv", index=False)
    pd.DataFrame(abst[selected]["dev_curve"]).to_csv(results_dir / "selective_curve_dev.csv", index=False)
    pd.DataFrame(abst[selected]["test_curve"]).to_csv(results_dir / "selective_curve_test.csv", index=False)
    ev.save_json(results_dir / "split_manifest.json", {"seed": SEED, "config": split_cfg.to_dict(), "test_group_ids": sorted(test["group"].unique()),
                                                       "groups_per_label": {k: int(v) for k, v in gt.groupby("label")["group"].nunique().items()}, "labels_not_scoreable": unscored,
                                                       "dropped": prep_report["dropped"]})
    log(f"done in {time.time() - t_start:.0f} s; selected {selected}")
    return results


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--quick", action="store_true", help="one hyper-parameter value per model (smoke test)")
    args = ap.parse_args(argv)
    run(quick=args.quick)
    return 0


if __name__ == "__main__":
    sys.exit(main())
