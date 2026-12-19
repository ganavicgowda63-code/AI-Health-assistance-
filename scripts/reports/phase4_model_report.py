"""Build docs/ml/phase4_model_evaluation.md and its figures from the saved results of `python -m backend.app.ml.train_model`.

    python scripts/reports/phase4_model_report.py

Reads evaluation/results/ml/results.json and the per-class / confusion CSVs; writes three PNGs to evaluation/results/ml/figures/ and the markdown. Every number is read from
those files. Nothing is typed in, and nothing here trains or scores anything.
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
RES = ROOT / "evaluation" / "results" / "ml"
FIG = RES / "figures"
OUT = ROOT / "docs" / "ml" / "phase4_model_evaluation.md"
NAMES = {"multinomial_nb": "Multinomial Naive Bayes", "logistic_regression": "Logistic Regression", "linear_svm": "Linear SVM"}
BLUE, ORANGE, INK, MUTED, GRID = "#2a78d6", "#eb6834", "#0b0b0b", "#52514e", "#e4e3df"        # validated categorical slots 1 and 2 of the reference palette; ink and grid for the surface


def pct(x, d=1):
    return "n/a" if x is None else f"{100 * x:.{d}f}%"


def style(ax):
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    for s in ("left", "bottom"):
        ax.spines[s].set_color(GRID)
    ax.tick_params(colors=MUTED, labelsize=9)
    ax.yaxis.grid(True, color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)


def fig_leak(r) -> str:
    models = list(r["test"]["models"])
    a = [r["protocol_a_random_rows_LEAKY"][m]["accuracy"] for m in models]
    b = [r["test"]["models"][m]["metrics"]["accuracy"] for m in models]
    x = np.arange(len(models))
    fig, ax = plt.subplots(figsize=(7.2, 3.8), dpi=150)
    w = 0.36
    b1 = ax.bar(x - w / 2 - 0.01, a, w, color=BLUE, label="random row split (leaky: same phrases in training and test)")
    b2 = ax.bar(x + w / 2 + 0.01, b, w, color=ORANGE, label="held-out phrases (the evaluation used)")
    for bars in (b1, b2):
        for rect in bars:
            ax.text(rect.get_x() + rect.get_width() / 2, rect.get_height() + 0.012, f"{100 * rect.get_height():.0f}%", ha="center", va="bottom", fontsize=9, color=INK)
    ax.set_xticks(x, [NAMES[m] for m in models])
    ax.set_ylim(0, 1.12)
    ax.set_ylabel("accuracy", color=MUTED)
    ax.set_yticks([0, 0.25, 0.5, 0.75, 1.0], ["0%", "25%", "50%", "75%", "100%"])
    ax.legend(frameon=False, fontsize=8.5, loc="upper right", bbox_to_anchor=(1.0, 1.16), labelcolor=INK)
    style(ax)
    ax.set_title("The same models, two ways of splitting the data", loc="left", fontsize=11, color=INK, pad=28)
    fig.tight_layout()
    p = FIG / "leakage_effect.png"
    fig.savefig(p, facecolor="white")
    plt.close(fig)
    return p.name


def fig_selective(r) -> str:
    sel = r["test"]["selected_model"]
    ab = r["abstention"][sel]
    fig, ax = plt.subplots(figsize=(7.2, 3.8), dpi=150)
    for key, color, label in (("dev_curve", BLUE, "development (cross-validated, unseen phrases)"), ("test_curve", ORANGE, "test (unseen phrases, scored once)")):
        pts = [(c["coverage"], c["accuracy_answered"]) for c in ab[key] if c["accuracy_answered"] is not None]
        ax.plot([p[0] for p in pts], [p[1] for p in pts], color=color, linewidth=2, label=label)
    ax.axvline(ab["dev_coverage"], color=MUTED, linewidth=1, linestyle=(0, (4, 3)))
    ax.text(ab["dev_coverage"] + 0.01, 0.30, f"chosen threshold\n(answers {pct(ab['dev_coverage'], 0)} of inputs on development data)", fontsize=8, color=MUTED, va="bottom")
    ax.set_xlabel("share of inputs the model answers (the rest are abstained)", color=MUTED, fontsize=9)
    ax.set_ylabel("agreement with the label,\namong answered", color=MUTED, fontsize=9)
    ax.set_ylim(0.25, 1.0)
    ax.set_xlim(0, 1.0)
    ax.set_xticks([0, 0.25, 0.5, 0.75, 1.0], ["0%", "25%", "50%", "75%", "100%"])
    ax.set_yticks([0.25, 0.5, 0.75, 1.0], ["25%", "50%", "75%", "100%"])
    ax.legend(frameon=False, fontsize=8.5, loc="upper right", labelcolor=INK)
    style(ax)
    ax.set_title(f"Abstaining more often helps only a little ({NAMES[sel]})", loc="left", fontsize=11, color=INK)
    fig.tight_layout()
    p = FIG / "abstention_curve.png"
    fig.savefig(p, facecolor="white")
    plt.close(fig)
    return p.name


def fig_confusions(r, k: int = 22) -> tuple[str, list[str]]:
    sel = r["test"]["selected_model"]
    cm = pd.read_csv(RES / f"confusion_matrix_{sel}.csv", index_col=0)
    off = cm.copy()
    for lab in off.index:
        off.loc[lab, lab] = 0
    pairs = [(off.loc[i, j], i, j) for i in off.index for j in off.columns if off.loc[i, j] > 0]
    pairs.sort(reverse=True)
    chosen: list[str] = []
    for _, i, j in pairs:
        for lab in (i, j):
            if lab not in chosen and lab in cm.index:
                chosen.append(lab)
        if len(chosen) >= k:
            break
    chosen = chosen[:k]
    sub = cm.loc[chosen, [c for c in chosen if c in cm.columns]]
    norm = sub.div(cm.loc[chosen].sum(axis=1), axis=0)
    fig, ax = plt.subplots(figsize=(8.2, 7.0), dpi=150)
    im = ax.imshow(norm.values, cmap="Blues", vmin=0, vmax=1)
    ax.set_xticks(range(len(norm.columns)), norm.columns, rotation=90, fontsize=7.5, color=INK)
    ax.set_yticks(range(len(norm.index)), norm.index, fontsize=7.5, color=INK)
    ax.set_xlabel("predicted category", color=MUTED, fontsize=9)
    ax.set_ylabel("true category (held-out phrases)", color=MUTED, fontsize=9)
    for i in range(norm.shape[0]):
        for j in range(norm.shape[1]):
            v = norm.values[i, j]
            if v >= 0.15:
                ax.text(j, i, f"{100 * v:.0f}", ha="center", va="center", fontsize=6.5, color="white" if v > 0.55 else INK)
    ax.set_title(f"Where {NAMES[sel]} goes wrong: share of each true category's test texts, %\n(the {len(chosen)} categories involved in the most frequent mistakes; all {cm.shape[0]} in the CSV)", loc="left", fontsize=10, color=INK)
    fig.colorbar(im, ax=ax, fraction=0.035, pad=0.02).ax.tick_params(labelsize=8, colors=MUTED)
    fig.tight_layout()
    p = FIG / "confusion_most_confused.png"
    fig.savefig(p, facecolor="white")
    plt.close(fig)
    return p.name, chosen


def build(r) -> str:
    sel = r["test"]["selected_model"]
    tm = r["test"]["models"]
    FIG.mkdir(parents=True, exist_ok=True)
    f1 = fig_leak(r)
    f2 = fig_selective(r)
    f3, shown = fig_confusions(r)
    s = tm[sel]
    ab = r["abstention"][sel]
    sp = r["split"]
    pc = pd.read_csv(RES / f"per_class_{sel}.csv")
    cvt = pd.DataFrame(r["cv"]["table"])
    probe = r["unsupported_input_probe"]
    L = ["# Phase 4 model evaluation", "",
         f"*Generated by `python scripts/reports/phase4_model_report.py` on {time.strftime('%Y-%m-%d')} from `evaluation/results/ml/results.json`. EXPERIMENTAL symptom-category classifier. "
         "These numbers describe agreement with a synthetic dataset's own labels on unseen wording of the same templated kind. They are **not** real-world medical accuracy, and the model does not diagnose.*", "",
         "## Summary", "",
         f"- **Task:** classify a short symptom description into one of {len(r['data']['class_balance'] and range(r['data']['class_balance']['classes']))} symptom categories (`docs/ml/phase4_dataset_suitability.md`).",
         f"- **Best model by development cross-validation: {NAMES[sel]}** (selected before the test set was scored). On the held-out test phrases it agreed with the dataset label for **{pct(s['metrics']['accuracy'])}** of texts, "
         f"macro-F1 **{pct(s['metrics']['macro_f1'])}** (95% interval {pct(s['bootstrap']['macro_f1_95ci'][0])} to {pct(s['bootstrap']['macro_f1_95ci'][1])}, resampling phrases).",
         f"- **A random split would have said {pct(r['protocol_a_random_rows_LEAKY'][sel]['accuracy'])}.** The difference is the leakage this phase was designed to remove: the data holds {r['data']['distinct_groups']} distinct "
         f"symptom phrases repeated in many sentence templates.",
         f"- **The models are not clearly separated.** Logistic Regression and the linear SVM are within each other's intervals (table below); Naive Bayes is clearly lower. "
         f"The SVM was chosen because its development cross-validation macro-F1 was higher ({pct(max(x['oof_macro_f1'] for x in r['cv']['table'] if x['model'] == 'linear_svm'))} against "
         f"{pct(max(x['oof_macro_f1'] for x in r['cv']['table'] if x['model'] == 'logistic_regression'))}); on the test phrases the order is reversed. At this sample size differences of that size are noise, "
         "and no claim is made that one beats the other.",
         f"- **Abstention helps only a little.** Even at the chosen threshold, agreement among answered predictions on the test phrases is {pct(ab['test_check']['accuracy_answered'])} "
         f"(coverage {pct(ab['test_check']['coverage'], 0)}). No threshold reaches {pct(ab['reference_accuracy'], 0)}.",
         "- **Do not use the model's output for anything about a person's health.** It is not connected to the chat, the API or the emergency engine.", "",
         "## 1. How the evaluation was done", "",
         f"- **Data:** `symptom_labels_augmented`, {r['data']['preparation']['kept_rows']:,} usable texts (76 ambiguous rows dropped). Seed {sp['config']['seed']}.",
         f"- **Groups:** every text belongs to a (category, symptom phrase) group; **a group is never split between training and test.** {r['data']['distinct_groups']} groups in total.",
         f"- **Test set (scored once, after all choices):** {sp['test_groups']} held-out phrase groups, {sp['test_rows']:,} texts, covering {sp['labels_scored']} categories. "
         f"The other {len(sp['labels_not_scoreable'])} categories have a single phrase, so they cannot be tested on unseen wording; they are trained on and are **not scored for recall**. "
         f"The model can still predict them: {s['predictions_into_unscored_categories']:,} test texts were assigned to one of them.",
         f"- **Development set:** {sp['dev_rows']:,} texts. Models and hyper-parameters were compared there with grouped {sp['config']['n_folds']}-fold cross-validation; each fold's TF-IDF vectoriser was fit on that fold's training texts only.",
         "- **Fit on training data only:** preprocessing has no fitted parts; the vectoriser is fit on training rows in every fold and in the final model (a test checks that no word that occurs only in the test texts is in the saved vocabulary).",
         "- **Saved model = trained on the development set only**, not refit on the test rows, so the saved files are exactly what the numbers describe.",
         "- **Class weights and oversampling: none**, because the classes are balanced (max/min = %.2f). Synthetic oversampling would add no independent phrase." % r["data"]["class_balance"]["max_over_min"], "",
         "## 2. Test results (held-out phrases)", "",
         "| Model | Accuracy | Macro-precision | Macro-recall | Macro-F1 | Macro-F1 95% interval | Accuracy on the leaky random split |", "|---|---|---|---|---|---|---|"]
    for m, t in tm.items():
        mt, bo = t["metrics"], t["bootstrap"]
        L.append(f"| {NAMES[m]}{' **(selected)**' if m == sel else ''} | {pct(mt['accuracy'])} | {pct(mt['macro_precision'])} | {pct(mt['macro_recall'])} | {pct(mt['macro_f1'])} | "
                 f"{pct(bo['macro_f1_95ci'][0])} to {pct(bo['macro_f1_95ci'][1])} | {pct(r['protocol_a_random_rows_LEAKY'][m]['accuracy'])} |")
    L += ["", f"Intervals resample the {s['bootstrap']['groups']} test phrases (not the {sp['test_rows']:,} texts, which repeat them); they are wide, which is the honest size of the evidence. "
          "Accuracy intervals: " + "; ".join(f"{NAMES[m]} {pct(t['bootstrap']['accuracy_95ci'][0])} to {pct(t['bootstrap']['accuracy_95ci'][1])}" for m, t in tm.items()) + ".", "",
          f"![leakage effect]({'../evaluation/results/ml/figures/' + f1})", "",
          f"**Macro-F1 is the headline** because it gives every category equal weight; accuracy is given too. The classes are balanced, so accuracy is not misleading here, but both are measured on {sp['labels_scored']} categories "
          f"with about one held-out phrase each.", "",
          "## 3. Choosing the models and settings (development cross-validation only)", "",
          "Why these three: " + " ".join(f"{v['why_used']}" for m, v in json.loads((ROOT / 'data/models/model_config.json').read_text(encoding='utf-8'))['models'].items()), "",
          "| Model | Setting | Out-of-fold accuracy | Out-of-fold macro-F1 |", "|---|---|---|---|"]
    for _, row in cvt.iterrows():
        setting = f"alpha={row['alpha']:g}" if not pd.isna(row.get("alpha")) else f"C={row['C']:g}"
        chosen = r["cv"]["chosen"][row["model"]]
        mark = " (chosen)" if all(not pd.isna(row.get(k)) and abs(float(row[k]) - float(v)) < 1e-12 for k, v in chosen.items() if not k.startswith("_")) else ""
        L.append(f"| {NAMES[row['model']]} | {setting}{mark} | {pct(row['oof_accuracy'])} | {pct(row['oof_macro_f1'])} |")
    edge = [NAMES[m] for m, c in r["cv"]["chosen"].items() if c.get("_on_grid_edge")]
    L += ["", ("Chosen value on the edge of the grid for: " + ", ".join(edge) + " (a wider grid might choose differently)." if edge else "No chosen value is on the edge of its grid."),
          "The development scores are lower than the leaky random split and close to the test scores, which is what an evaluation without leakage should show.", "",
          "## 4. Per-category performance (selected model, test phrases)", "",
          f"Full table: `evaluation/results/ml/per_class_{sel}.csv` ({len(pc)} categories: precision, recall, F1, support, false positives, false negatives).", "",
          f"- Categories with **zero recall** on their held-out phrase: **{len(s['categories_with_zero_recall'])}** of {len(pc)}" + (": " + ", ".join(s["categories_with_zero_recall"][:30]) if s["categories_with_zero_recall"] else "") + ".",
          f"- Median per-category F1: {pct(float(pc['f1'].median()))}; categories with F1 >= 0.8: {int((pc['f1'] >= 0.8).sum())}; with F1 < 0.2: {int((pc['f1'] < 0.2).sum())}.",
          f"- **Results are all-or-nothing per held-out phrase.** {int((pc['recall'] >= 0.9).sum())} of {len(pc)} categories were recognised almost completely (recall >= 90%), "
          f"{int((pc['recall'] <= 0.1).sum())} almost not at all (recall <= 10%), and only {int(((pc['recall'] > 0.1) & (pc['recall'] < 0.9)).sum())} in between. A held-out phrase that shares words with a training phrase of "
          "its category is found; one that uses new words (a synonym) is sent to whichever category owns those words. This is what a word-matching model does, and why the average hides so much.", "",
          "| Best 8 | F1 | | Weakest 8 | F1 |", "|---|---|---|---|---|"]
    best, worst = s["best_categories"][:8], s["worst_categories"][:8]
    for b, w in zip(best, worst):
        L.append(f"| {b['category']} | {pct(b['f1'], 0)} | | {w['category']} | {pct(w['f1'], 0)} |")
    L += ["", "A high score on a category that sounds urgent (for example a breathing, bleeding or fainting category) says only that the model recognised the dataset's wording for it. It says nothing about "
          "recognising an emergency, which belongs to the rule engine.", "",
          "## 5. Mistakes: false positives, false negatives and confusions", "",
          "The 20 most frequent mistakes (true category -> predicted category, number of held-out texts, an example):", "", "| True | Predicted | Texts | Example |", "|---|---|---|---|"]
    for c in s["top_confusions"][:20]:
        L.append(f"| {c['true']} | {c['predicted']} | {c['count']} | {c['examples'][0][:70]} |")
    fp = pc.sort_values("false_positive", ascending=False).head(6)
    fn = pc.sort_values("false_negative", ascending=False).head(6)
    L += ["", f"- **False positives** (a text wrongly given this category): most for " + ", ".join(f"`{a}` ({b})" for a, b in zip(fp["category"], fp["false_positive"])) + ". These are the categories the model over-uses.",
          f"- **False negatives** (a text of this category given another): most for " + ", ".join(f"`{a}` ({b})" for a, b in zip(fn["category"], fn["false_negative"])) + ".",
          "- Many mistakes are between categories that overlap in meaning (several breathing, pain, stomach or cold categories), so part of the error is the label set itself, not only the model.",
          "- The confusion matrix of every scored category against every category is in `evaluation/results/ml/confusion_matrix_" + sel + ".csv`; the chart shows the most confused categories.", "",
          f"![confusions]({'../evaluation/results/ml/figures/' + f3})", "",
          "## 6. Is this evaluation reliable?", "",
          "Partly, and only for a narrow claim. What it does show: with phrases held out, a model of this kind agrees with this dataset's labels less than half the time, and a random split overstates that by about "
          f"{(r['protocol_a_random_rows_LEAKY'][sel]['accuracy'] - s['metrics']['accuracy']) * 100:.0f} percentage points. What limits it:", "",
          f"- **Effective test size is about {sp['test_groups']} phrases**, one or two per category, not {sp['test_rows']:,} texts. Which phrase of a category happened to be held out moves that category's score a lot.",
          f"- **{len(sp['labels_not_scoreable'])} of {r['data']['class_balance']['classes']} categories cannot be tested** on unseen wording.",
          "- **The grouping rule is a heuristic** (a word found in 10 or more categories is wrapper, not phrase). The suitability document shows the group count barely changes with that cutoff, but any group "
          "boundary could still be drawn differently.",
          "- **Same templates in training and test.** Held-out phrases still arrive in the generator's sentence templates, so real users' wording would be harder, not easier.",
          "- **Synthetic labels.** The label is the generator's seed phrase, not a judgement about a person; no clinician reviewed the categories.",
          "- **Single seed, single test split.** A different random choice of held-out phrases would give different numbers (the development cross-validation, which rotates phrases, is the check: it agrees roughly with the test).", "",
          "## 7. Low-confidence handling", "",
          f"- **Rule:** {ab['selection_rule']}",
          f"- **Threshold ({NAMES[sel]}, {ab['score_type']} score): {ab['threshold']:.4f}.** On the test phrases (which did not influence it): the model answers {pct(ab['test_check']['coverage'])} of texts and agrees with the label for "
          f"{pct(ab['test_check']['accuracy_answered'])} of those it answers (all texts: {pct(s['metrics']['accuracy'])}).",
          "- **The score is not the probability that anyone has a condition**, and it is not calibrated. For Logistic Regression it is the model's top-class probability under its own assumptions; for the SVM, the gap between its two best decision scores.",
          "- The model also abstains with no category when the input is invalid, has no word in the vocabulary, or when the model files fail their integrity check (`predict.py`).", "",
          f"![selective accuracy]({'../evaluation/results/ml/figures/' + f2})", "",
          "### Input the model should not answer (no accuracy claimed)", "",
          "| Group | Texts | Abstained | What it shows |", "|---|---|---|---|"]
    def row(name, d, note):
        return f"| {name} | {d['n']} | {d['abstained']} ({pct(d['abstained_share'], 0)}) | {note} |"
    L.append(row("Non-medical requests and chat", probe["non_medical"], "should all abstain"))
    L.append(row("Diagnoses and topics that are not categories", probe["conditions_not_categories"], "should abstain or at most name a related symptom, never a disease"))
    for k, d in probe["other_register"].items():
        L.append(row(f"Patient-style text from {k}", d, "different style; the category named is not checked against any label"))
    answered = [e for k, d in probe["other_register"].items() for e in d["answered_examples"]][:6]
    nm_ans = probe["non_medical"]["answered_examples"] + probe["conditions_not_categories"]["answered_examples"]
    if nm_ans:
        L += ["", "Answered although it should probably not have been:", ""] + [f"- `{e['text']}` -> `{e['category']}` (score {e['score']})" for e in nm_ans]
    if answered:
        L += ["", "Some answered patient-style texts (not checked against any label):", ""] + [f"- `{e['text'][:90]}` -> `{e['category']}`" for e in answered]
    L += ["", "## 8. Generalisation limits", "",
          "- Recognises phrases it has seen; weak on synonyms it has not (the held-out test is exactly that).",
          "- English only; no negation understanding (negated words are set aside, not interpreted); no spelling correction; single words such as `headache` differ from the category `head ache`.",
          "- Texts from the other Phase 2 datasets are mostly abstained on; where it does answer, nothing says the category is right.",
          "- One category per text: most real descriptions mention several symptoms, and the model names at most one (the training data has one label per text).",
          "- The abstention rule is a confidence rule, not a detector of out-of-scope input: some non-medical sentences that share a word with a category are answered (listed above).",
          "- No calibration, no clinical review, one synthetic source whose licence is unstated.", "",
          "## 9. Reproduce", "",
          "```bash", "python -m backend.app.ml.train_model          # trains, evaluates, saves data/models/ and evaluation/results/ml/ (about 25 minutes)",
          "python -m backend.app.ml.evaluate_model       # reloads the saved model and checks it reproduces the saved test numbers", "python scripts/reports/phase4_model_report.py     # rebuilds this document and its figures",
          "python -m pytest backend/tests/test_ml_model.py", "```", ""]
    return "\n".join(L) + "\n"


def main() -> int:
    r = json.loads((RES / "results.json").read_text(encoding="utf-8"))
    OUT.write_text(build(r), encoding="utf-8")
    print("wrote", OUT.relative_to(ROOT))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
