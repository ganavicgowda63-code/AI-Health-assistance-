"""Phase 5 NLP evaluation. Writes evaluation/results/nlp/phase5_nlp.json and docs/nlp/phase5_nlp_evaluation.md.

    python scripts/evaluate/eval_phase5_nlp.py              # runs the unit tests too (about a minute)
    python scripts/evaluate/eval_phase5_nlp.py --skip-tests

WHAT IS MEASURED
  1. unit tests (counts by test function);
  2. a hand-labelled set (evaluation/cases/phase5_nlp_cases.py): exact agreement per dimension, every disagreement listed. Single author, no clinician review: NOT accuracy, and no precision / recall / F1;
  3. data-labelled checks (the label comes from where the text came from, not from the author):
       MedQuAD questions        should be `medical_question`;
       patient-style texts      (the three Phase 2 disease-labelled text sets) should be `symptom_report`;
       augmented symptom texts  a text that contains its label's wording should yield that symptom;
  4. vocabulary self-consistency: every Phase 2 vocabulary entry, typed as "I have <name>" and "I do not have <name>", must come back as itself, affirmed and negated;
  5. what the pipeline does NOT understand: top unmatched phrases in patient texts, vocabulary exclusions, ambiguous inputs;
  6. robustness and speed.
Read-only on dataset/. The Kaggle symptom-to-diagnosis rows are not used as a test set (Phase 2 found test rows duplicated in training), and the older top-level nlp/ package is not involved.
"""
from __future__ import annotations

import argparse
import collections
import json
import random
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from backend.app.nlp import vocabulary as vocab_mod  # noqa: E402
from backend.app.nlp.nlp_pipeline import process_user_message  # noqa: E402
from backend.app.nlp.text_preprocessing import lemma_of, lemmatizer_backend, prepare_message  # noqa: E402
from evaluation.cases.phase5_nlp_cases import CASES, HELD_OUT  # noqa: E402

OUT_JSON = ROOT / "evaluation" / "results" / "nlp" / "phase5_nlp.json"
FIRST_RUN = ROOT / "evaluation" / "results" / "nlp" / "phase5_nlp_first_run.json"
OUT_MD = ROOT / "docs" / "nlp" / "phase5_nlp_evaluation.md"
SYM = ROOT / "data" / "processed" / "symptoms"
INTENTS = ["symptom_report", "medical_question", "hospital_search", "emergency_help", "appointment_request", "general_conversation", "unknown"]


def pct(a, b, d=1):
    return "n/a" if not b else f"{100 * a / b:.{d}f}%"


def esc(t):
    return str(t).replace("|", "\\|").replace("\n", " ")


# ------------------------------------------------------------------ 1. unit tests
def run_unit_tests() -> dict:
    junit = ROOT / "evaluation" / "results" / "nlp" / "phase5_junit.xml"
    junit.parent.mkdir(parents=True, exist_ok=True)
    proc = subprocess.run([sys.executable, "-m", "pytest", "backend/tests/test_nlp_pipeline.py", "-q", f"--junitxml={junit}", "-p", "no:cacheprovider"], cwd=ROOT, capture_output=True, text=True)
    groups: dict = collections.OrderedDict()
    for tc in ET.parse(junit).getroot().iter("testcase"):
        g = groups.setdefault(tc.get("name", "").split("[")[0], {"total": 0, "passed": 0, "failed": 0})
        g["total"] += 1
        if tc.find("failure") is not None or tc.find("error") is not None:
            g["failed"] += 1
        elif tc.find("skipped") is None:
            g["passed"] += 1
    totals = {k: sum(g[k] for g in groups.values()) for k in ("total", "passed", "failed")}
    return {"command": "python -m pytest backend/tests/test_nlp_pipeline.py", "returncode": proc.returncode, "totals": totals, "groups": groups}


# ------------------------------------------------------------------ 2. the labelled set
def _symptom_map(r) -> dict:
    out = {}
    for s in r["symptoms"]:
        out[s["name"]] = "negated" if s["status"] == "negated" else "ambiguous" if s["status"] == "ambiguous" else "uncertain" if s["uncertain"] else "present"
    return out


def run_labelled(cases=None) -> dict:
    cases = CASES if cases is None else cases
    rows = []
    for c in cases:
        r = process_user_message(c.text)
        row = {"text": c.text if len(c.text) < 120 else c.text[:60] + f"...({len(c.text)} chars)", "tags": list(c.tags), "dims": {}, "diffs": {}}
        if c.error:
            ok = (not r["success"]) and r.get("error", {}).get("code") == c.error
            row["dims"] = {"error": ok}
            if not ok:
                row["diffs"]["error"] = {"expected": c.error, "got": r.get("error", {}).get("code") if not r["success"] else "processed"}
            row["pass"] = ok
            row["intent_got"] = None
            rows.append(row)
            continue
        got_sym = _symptom_map(r)
        got_cond = sorted(x["name"] for x in r["conditions_mentioned"])
        unm = [u["text"].lower() for u in r["unmatched_phrases"] if not u["negated"]]
        unm_ok = all(any(e in u for u in unm) for e in c.unmatched) and (len(unm) >= len(c.unmatched)) and (bool(unm) == bool(c.unmatched))
        ent = r["entities"]
        checks = {
            "intent": r["intent"] == c.intent,
            "symptoms": got_sym == c.symptoms,
            "conditions": got_cond == sorted(c.conditions),
            "unmatched": unm_ok,
            "severity": ent["severity"] == list(c.severity),
            "duration": ent["duration"] == list(c.duration),
            "body_parts": sorted(ent["body_parts"]) == sorted(c.body_parts),
            "age": ent["age"] == c.age,
            "clarification": r["requires_clarification"] == c.clarification,
        }
        row["dims"] = checks
        row["intent_got"] = r["intent"]
        row["pass"] = all(checks.values())
        got = {"intent": r["intent"], "symptoms": got_sym, "conditions": got_cond, "unmatched": unm, "severity": ent["severity"], "duration": ent["duration"], "body_parts": ent["body_parts"],
               "age": ent["age"], "clarification": r["requires_clarification"]}
        exp = {"intent": c.intent, "symptoms": c.symptoms, "conditions": sorted(c.conditions), "unmatched": list(c.unmatched), "severity": list(c.severity), "duration": list(c.duration),
               "body_parts": list(c.body_parts), "age": c.age, "clarification": c.clarification}
        row["diffs"] = {k: {"expected": exp[k], "got": got[k]} for k, ok in checks.items() if not ok}
        rows.append(row)
    dims = collections.defaultdict(lambda: [0, 0])
    for r in rows:
        for k, ok in r["dims"].items():
            dims[k][0] += ok
            dims[k][1] += 1
    tags = collections.defaultdict(lambda: [0, 0])
    for r in rows:
        for t in r["tags"]:
            tags[t][0] += r["pass"]
            tags[t][1] += 1
    conf = collections.Counter()
    for c, r in zip(cases, rows):
        if not c.error:
            conf[(c.intent, r["intent_got"])] += 1
    return {"rows": rows, "n": len(rows), "passed": sum(r["pass"] for r in rows), "dims": {k: v for k, v in dims.items()}, "tags": {k: v for k, v in tags.items()},
            "intent_confusion": {f"{a}->{b}": n for (a, b), n in conf.items()}}


# ------------------------------------------------------------------ 3. data-labelled checks
def run_corpora() -> dict:
    out: dict = {}
    mq = pd.read_csv(ROOT / "data" / "processed" / "medquad" / "medquad_clean.csv", usecols=["question", "question_type"]).dropna()
    mq = mq.drop_duplicates("question")
    cnt, bytype, bad = collections.Counter(), collections.defaultdict(collections.Counter), []
    t0 = time.perf_counter()
    for q, qt in zip(mq["question"], mq["question_type"]):
        r = process_user_message(q)
        cnt[r["intent"]] += 1
        bytype[qt][r["intent"]] += 1
        if r["intent"] != "medical_question" and len(bad) < 40:
            bad.append((q, r["intent"]))
    sec = time.perf_counter() - t0
    out["medquad"] = {"n": int(len(mq)), "intents": dict(cnt), "seconds": round(sec, 1), "ms_per_message": round(1000 * sec / len(mq), 2),
                      "by_question_type": {k: {"n": sum(v.values()), "medical_question": v.get("medical_question", 0)} for k, v in bytype.items()}, "examples_not_medical_question": bad}
    sets = {"gretelai_symptom_to_diagnosis": ("text_gretelai_symptom_to_diagnosis_clean.csv", "text"), "symptom2disease": ("text_symptom2disease_clean.csv", "text"),
            "medical_conversations (patient turns)": ("text_medical_conversations_clean.csv", "patient_text")}
    pat: dict = {}
    unmatched_counter, sym_counter = collections.Counter(), collections.Counter()
    tot = collections.Counter()
    zero_examples = []
    for name, (fname, col) in sets.items():
        df = pd.read_csv(SYM / fname)
        texts = df[col].fillna(df["text"]).astype(str).tolist()
        icnt = collections.Counter()
        s = collections.Counter()
        for t in texts:
            r = process_user_message(t)
            icnt[r["intent"]] += 1
            n_sym = len(r["symptoms"])
            s["texts"] += 1
            s["with_symptom"] += n_sym > 0
            s["symptoms_total"] += n_sym
            s["with_negated"] += any(x["status"] == "negated" for x in r["symptoms"])
            s["with_ambiguous"] += any(x["status"] == "ambiguous" for x in r["symptoms"])
            s["with_uncertain"] += any(x["uncertain"] for x in r["symptoms"])
            s["with_unmatched"] += any(not u["negated"] for u in r["unmatched_phrases"])
            s["with_condition"] += len(r["conditions_mentioned"]) > 0
            s["clarification"] += r["requires_clarification"]
            e = r["entities"]
            s["with_duration"] += bool(e["duration"])
            s["with_severity"] += bool(e["severity"])
            s["with_body_part"] += bool(e["body_parts"])
            s["with_age"] += e["age"] is not None
            for x in r["symptoms"]:
                sym_counter[x["name"]] += 1
            for u in r["unmatched_phrases"]:
                unmatched_counter[u["text"].lower()] += 1
            if n_sym == 0 and len(zero_examples) < 12:
                zero_examples.append(t[:150])
        pat[name] = {"intents": dict(icnt), "stats": dict(s)}
        tot.update(s)
    out["patient_texts"] = {"sets": pat, "symptom_report_share": None, "top_symptoms": sym_counter.most_common(25), "top_unmatched_phrases": unmatched_counter.most_common(40),
                            "examples_with_no_symptom": zero_examples}
    n_tot = sum(v["stats"]["texts"] for v in pat.values())
    n_sr = sum(v["intents"].get("symptom_report", 0) for v in pat.values())
    out["patient_texts"]["symptom_report_share"] = n_sr / n_tot
    out["patient_texts"]["n"] = n_tot
    # augmented symptom texts: a text that contains its label's wording should yield that symptom
    aug = pd.read_csv(SYM / "text_symptom_labels_augmented_clean.csv", usecols=["text", "label"])
    sample = aug.sample(5000, random_state=42)
    v = vocab_mod.get_vocabulary()
    verb, verb_hit, other, other_any = 0, 0, 0, 0
    misses = []
    for text, label in zip(sample["text"], sample["label"]):
        forms = vocab_mod._forms_for(label.lower())
        p = prepare_message(text)
        lem = [t.lemma for t in p.tokens if t.kind == "word"]
        contains = any(any(tuple(lem[i:i + len(f)]) == f for i in range(len(lem) - len(f) + 1)) for f in forms)
        r = process_user_message(text)
        names = {s["name"] for s in r["symptoms"]} | {c["name"] for c in r["conditions_mentioned"]}
        target = next((v.index[f].canonical for f in forms if f in v.index), label)
        if contains:
            verb += 1
            if target in names or any(set(target.split()) <= set(nm.split()) for nm in names):          # a more specific entry ("skin rash" for the label "rash") counts
                verb_hit += 1
            elif len(misses) < 15:
                misses.append((text, label, sorted(names)))
        else:
            other += 1
            other_any += bool(names)
    out["augmented_label_recall"] = {"sample": 5000, "text_contains_label_wording": verb, "label_symptom_found": verb_hit, "other_wording_texts": other, "other_wording_with_any_symptom": other_any,
                                     "misses": misses}
    return out


# ------------------------------------------------------------------ 4. vocabulary self-consistency
def run_vocabulary() -> dict:
    v = vocab_mod.get_vocabulary()
    bad_aff, bad_neg = [], []
    for e in v.entries.values():
        r = process_user_message(f"I have {e.canonical}.")
        names = [s["name"] for s in r["symptoms"]] + [c["name"] for c in r["conditions_mentioned"]]
        if e.canonical not in names:
            bad_aff.append((e.canonical, names))
        r2 = process_user_message(f"I do not have {e.canonical}.")
        items = r2["symptoms"] + r2["conditions_mentioned"]
        if not any(i["name"] == e.canonical and i["status"] == "negated" for i in items):
            bad_neg.append(e.canonical)
    return {"entries": len(v.entries), "affirmed_failures": bad_aff, "negated_failures": bad_neg, "summary": v.summary()}


# ------------------------------------------------------------------ 5/6. robustness
def run_robustness() -> dict:
    rnd = random.Random(7)
    samples = ["".join(rnd.choice("abcdefghij klmnop,.;!? 012345'\"-") for _ in range(rnd.randint(1, 300))) for _ in range(500)]
    samples += ["छाती में दर्द", "胸痛", "😀😀", "a" * 4999, "no " * 1500, "headache, " * 600, "\x00\x01\x02", "I have a headache" * 300, "\n\n\n", "' " * 800]
    errors, success_false = 0, 0
    t0 = time.perf_counter()
    for s in samples:
        try:
            r = process_user_message(s)
            success_false += not r["success"]
        except Exception:                                   # noqa: BLE001  the pipeline promises not to raise
            errors += 1
    return {"inputs": len(samples), "exceptions": errors, "reported_as_unprocessable": success_false, "seconds": round(time.perf_counter() - t0, 2)}


# ------------------------------------------------------------------ the report
def build_report(res: dict) -> str:
    L = ["# Phase 5 NLP evaluation", "",
         f"*Generated by `python scripts/evaluate/eval_phase5_nlp.py` on {time.strftime('%Y-%m-%d')}. Educational prototype. Nothing here is clinical accuracy. Lemmatiser backend: {lemmatizer_backend()}.*", "",
         "## What this evaluation is, and is not", "",
         "Rule-based NLP was tested three ways: (1) a hand-labelled set written by the same person who wrote the rules, with no clinician review; (2) checks where the *data* supplies the label "
         "(MedQuAD questions, patient-style texts, the augmented symptom texts); (3) a self-consistency check of the whole vocabulary. **No precision, recall or F1 is reported**: the only "
         "hand labels are single-author and small, and the data-supplied labels cover one class each, so those numbers would claim a measured accuracy that was not measured. Counts of agreement and "
         "every disagreement are given instead. Passing means the pipeline does what its rules say, not that the rules are medically right.", ""]
    ut = res.get("unit_tests")
    if ut:
        t = ut["totals"]
        L += ["## 1. Unit tests", "", f"`{ut['command']}`: **{t['passed']} passed, {t['failed']} failed** ({t['total']} cases).", "", "| Test group | Cases | Passed |", "|---|---|---|"]
        for n, g in ut["groups"].items():
            L.append(f"| `{n}` | {g['total']} | {g['passed']} |")
        L += [""]
    lab = res["labelled"]
    L += [f"## 2. Hand-labelled set ({lab['n']} messages)", "", f"Labels: `evaluation/cases/phase5_nlp_cases.py`. Messages the pipeline got **entirely** as labelled (every dimension): **{lab['passed']} of {lab['n']}**.", "",
          "| Dimension | Agreement | |", "|---|---|---|"]
    for k, (ok, n) in lab["dims"].items():
        L.append(f"| {k} | {ok} of {n} | {pct(ok, n)} |")
    L += ["", "By kind of message (all dimensions must agree):", "", "| Kind | Messages | Fully agree |", "|---|---|---|"]
    for k, (ok, n) in sorted(lab["tags"].items()):
        L.append(f"| {k} | {n} | {ok} |")
    fails = [r for r in lab["rows"] if not r["pass"]]
    L += ["", f"### Every disagreement ({len(fails)})", ""]
    if fails:
        L += ["| Message | Dimension | Expected | Got |", "|---|---|---|---|"]
        for r in fails:
            for k, d in r["diffs"].items():
                L.append(f"| {esc(r['text'])} | {k} | {esc(d['expected'])} | {esc(d['got'])} |")
    else:
        L.append("None.")
    L += ["", "Cases tagged `gap` or `unsupported` record wording the pipeline is known not to handle; they are kept so the limits stay visible.", ""]
    ho = res.get("heldout")
    if ho:
        L += [f"## 2b. Held-out set ({ho['n']} messages, run once)", "",
              "The set above was used to find and fix problems, so its agreement after the fixes is **not** an unseen-data result (see section 9 for the first run). This second set was written after all those "
              "changes and run **once**; nothing was changed after seeing its result, and its disagreements are limitations, not bugs awaiting a patch. Same author, no clinician: still not accuracy.", "",
              f"Fully as labelled (every dimension): **{ho['passed']} of {ho['n']}** ({pct(ho['passed'], ho['n'])}). By dimension: " + ", ".join(f"{k} {ok}/{n}" for k, (ok, n) in ho["dims"].items()) + ".", "",
              "| Message | Dimension | Expected | Got |", "|---|---|---|---|"]
        for r in ho["rows"]:
            for k, d in r["diffs"].items():
                L.append(f"| {esc(r['text'])}{' (gap)' if 'gap' in r['tags'] else ''} | {k} | {esc(d['expected'])} | {esc(d['got'])} |")
        L += [""]
    mq, pt, au = res["corpora"]["medquad"], res["corpora"]["patient_texts"], res["corpora"]["augmented_label_recall"]
    L += ["## 3. Intent classification", "", "On the hand-labelled messages (expected -> got, counts; only mismatches and the diagonal that exist):", "", "| Expected | Got | Messages |", "|---|---|---|"]
    for k, n in sorted(lab["intent_confusion"].items()):
        a, b = k.split("->")
        L.append(f"| {a} | {b} | {n}{'' if a == b else '  (disagreement)'} |")
    L += ["", f"**MedQuAD questions** ({mq['n']:,} distinct questions from the Phase 2 file; every one is a general health question, so the label comes from the data): "
          f"`medical_question` for **{mq['intents'].get('medical_question', 0):,}** ({pct(mq['intents'].get('medical_question', 0), mq['n'])}); the rest: " +
          ", ".join(f"{k} {v:,}" for k, v in sorted(mq["intents"].items(), key=lambda kv: -kv[1]) if k != "medical_question") + ".", "",
          "Weakest question types (share classified as `medical_question`):", "", "| Question type | Questions | `medical_question` |", "|---|---|---|"]
    for k, v in sorted(mq["by_question_type"].items(), key=lambda kv: kv[1]["medical_question"] / max(kv[1]["n"], 1))[:6]:
        L.append(f"| {k} | {v['n']:,} | {pct(v['medical_question'], v['n'])} |")
    L += ["", "First questions that were not `medical_question` (to read, not hidden):", ""] + [f"- {esc(q)} -> {i}" for q, i in mq["examples_not_medical_question"][:12]] + [""]
    L += [f"**Patient-style texts** ({pt['n']:,} texts from the three Phase 2 disease-labelled sets; each describes a person's symptoms, so the label comes from the data): "
          f"`symptom_report` for **{pct(pt['symptom_report_share'], 1)}**. The Kaggle symptom-to-diagnosis rows were not used.", "", "| Set | Texts | `symptom_report` | other intents |", "|---|---|---|---|"]
    for n, v in pt["sets"].items():
        sr = v["intents"].get("symptom_report", 0)
        L.append(f"| {n} | {v['stats']['texts']:,} | {sr:,} ({pct(sr, v['stats']['texts'])}) | " + (", ".join(f"{k} {c}" for k, c in v["intents"].items() if k != "symptom_report") or "-") + " |")
    L += ["", "## 4. Symptom extraction", "",
          f"- Hand-labelled set: symptoms agree for {lab['dims']['symptoms'][0]} of {lab['dims']['symptoms'][1]} messages; conditions {lab['dims']['conditions'][0]} of {lab['dims']['conditions'][1]}; "
          f"unmatched phrases {lab['dims']['unmatched'][0]} of {lab['dims']['unmatched'][1]}.",
          f"- **Augmented symptom texts** (5,000 sampled; the label is the seed symptom): {au['text_contains_label_wording']:,} contain their label's wording, and for **{au['label_symptom_found']:,}** of those the pipeline "
          f"returned that symptom ({pct(au['label_symptom_found'], au['text_contains_label_wording'])}). The other {au['other_wording_texts']:,} use a synonym the vocabulary deliberately does not contain; "
          f"the pipeline found some symptom in {au['other_wording_with_any_symptom']:,} of them ({pct(au['other_wording_with_any_symptom'], au['other_wording_texts'])}), and those are not scored.", ""]
    if au["misses"]:
        L += ["First texts containing the label's wording but missed:", ""] + [f"- `{esc(t)}` (label `{lab_}`; found {f})" for t, lab_, f in au["misses"][:8]] + [""]
    sets_stats = pt["sets"]
    tot = collections.Counter()
    for v in sets_stats.values():
        tot.update(v["stats"])
    nt = tot["texts"]
    L += [f"- **Patient-style texts** ({nt:,}): at least one Phase 2 symptom found in **{pct(tot['with_symptom'], nt)}**; mean {tot['symptoms_total'] / nt:.2f} symptoms per text; "
          f"an unmatched complaint phrase reported in {pct(tot['with_unmatched'], nt)}; a named condition in {pct(tot['with_condition'], nt)}; clarification requested for {pct(tot['clarification'], nt)}.", "",
          "Symptoms found most often: " + ", ".join(f"{n} ({c:,})" for n, c in pt["top_symptoms"][:15]) + ".", "",
          "### Vocabulary coverage limits (what is NOT understood)", "",
          "The vocabulary is the Phase 2 data only (`backend/app/nlp/vocabulary.py`). Everyday wording outside it is missed or reported as unmatched. The most frequent complaint phrases in patient texts that the "
          "vocabulary could not match:", "", "| Unmatched phrase | Times |", "|---|---|"]
    for t, c in pt["top_unmatched_phrases"][:25]:
        L.append(f"| {esc(t)} | {c:,} |")
    vs = res["vocabulary"]["summary"]
    L += ["", f"Vocabulary size: {vs['symptom_entries']} symptom entries ({vs['from_catalog']} from the Kaggle catalogue, {vs['from_symptom_labels']} from the augmented symptom labels, {vs['in_both_sources']} in both) and "
          f"{vs['condition_entries']} condition names. Catalogue names left out on purpose ({len(vs['excluded_catalog_names'])}): " + ", ".join(f"`{k}`" for k in vs["excluded_catalog_names"]) +
          ". Not used as aliases: the generator's synonym phrases in the augmented texts.", "",
          f"**Self-consistency:** each of the {res['vocabulary']['entries']} entries typed as \"I have <name>\" came back as itself in {res['vocabulary']['entries'] - len(res['vocabulary']['affirmed_failures'])} cases; "
          f"typed as \"I do not have <name>\" it came back negated in {res['vocabulary']['entries'] - len(res['vocabulary']['negated_failures'])}."]
    if res["vocabulary"]["affirmed_failures"]:
        L += ["", "Entries that did not come back as themselves:", ""] + [f"- `{n}` -> {g}" for n, g in res["vocabulary"]["affirmed_failures"][:15]]
    if res["vocabulary"]["negated_failures"]:
        L += ["", "Entries not recognised as negated: " + ", ".join(f"`{n}`" for n in res["vocabulary"]["negated_failures"][:15])]
    neg_tags = [r for r in lab["rows"] if "negation" in r["tags"]]
    L += ["", "## 5. Negation handling", "",
          f"Hand-labelled negation messages (`negation` tag, including list, clause, ambiguous and not-a-negation cases): **{sum(r['pass'] for r in neg_tags)} of {len(neg_tags)}** agree on every dimension. "
          f"In the patient-style texts, {pct(tot['with_negated'], nt)} had a symptom the user denied, {pct(tot['with_ambiguous'], nt)} an ambiguous negation, and {pct(tot['with_uncertain'], nt)} a hedged (uncertain) symptom. "
          "Ambiguity is reported (`status: ambiguous`, `negated: false`, clarification requested), never resolved by guessing. **Negation here never affects emergency detection**: that is Phase 3's own, "
          "independent handling (tests check that the pipeline cannot change what the emergency engine returns).", "",
          "## 6. Entity extraction", "", "| Entity | Agreement on the labelled set | Found in patient-style texts |", "|---|---|---|",
          f"| severity | {lab['dims']['severity'][0]} of {lab['dims']['severity'][1]} | {pct(tot['with_severity'], nt)} |",
          f"| duration | {lab['dims']['duration'][0]} of {lab['dims']['duration'][1]} | {pct(tot['with_duration'], nt)} |",
          f"| body parts | {lab['dims']['body_parts'][0]} of {lab['dims']['body_parts'][1]} | {pct(tot['with_body_part'], nt)} |",
          f"| age | {lab['dims']['age'][0]} of {lab['dims']['age'][1]} | {pct(tot['with_age'], nt)} |", "",
          "Nothing is inferred: a missing age, duration, severity or place stays empty. Age of another person is kept in `entity_details.age`, not in `entities.age`. Names, phone numbers and addresses are not extracted.", "",
          "## 7. Unsupported phrases and ambiguous inputs", ""]
    unsup = [r for r in lab["rows"] if any(t in ("unsupported", "gap", "vague", "ambiguous", "unrelated") for t in r["tags"])]
    L += ["| Message | Tags | Fully as labelled |", "|---|---|---|"]
    for r in unsup:
        L.append(f"| {esc(r['text'])} | {', '.join(r['tags'])} | {'yes' if r['pass'] else '**no**'} |")
    rb = res["robustness"]
    L += ["", "## 8. Robustness and speed", "",
          f"{rb['inputs']} odd inputs (random punctuation, other scripts, emoji, control characters, 5,000-character strings, repeated words) went through the pipeline: **{rb['exceptions']} exceptions**, "
          f"{rb['reported_as_unprocessable']} reported as unprocessable (empty, over 5,000 characters, no letters), {rb['seconds']} s in total. Speed on MedQuAD questions: {mq['ms_per_message']} ms per message.", ""]
    fr = res.get("first_run")
    if fr:
        L += ["## 9. First run and changes made after it", "",
              f"The evaluation was run once before any change made because of it (saved as `evaluation/results/nlp/phase5_nlp_first_run.json`): labelled set fully as labelled **{fr['passed']} of {fr['n']}**; "
              f"MedQuAD `medical_question` {pct(fr['mq'], fr['mq_n'])}; patient texts `symptom_report` {pct(fr['pt'], 1)} .", "",
              f"After the changes: **{lab['passed']} of {lab['n']}**; MedQuAD `medical_question` {pct(mq['intents'].get('medical_question', 0), mq['n'])}; patient texts `symptom_report` {pct(pt['symptom_report_share'], 1)}.", ""]
        if res.get("changes"):
            L += ["What changed, and why:", ""] + [f"- {c}" for c in res["changes"]] + [""]
        L += ["The MedQuAD and patient-style checks were also used to find these gaps (the MedQuAD question frames in particular), so after the changes they are **no longer unseen data**; the first-run "
              "numbers above are the fairer ones. The held-out set (2b) is the only check that was not used for any change.", ""]
    L += ["## 10. Known limitations", "",
          "- English only; the vocabulary is the Phase 2 data, so everyday wording (`tummy ache`, `throwing up`, `short of breath`, `hard to breathe`, `I have a cold`) is not matched and is reported as unmatched when a complaint word is present.",
          "- Patterns map `my stomach hurts` to `stomach pain` only because that entry exists; they say nothing about what the two mean medically. An alternative entry is listed when there is one.",
          "- One symptom label per phrase; elliptical lists (`stomach and back hurt`) are handled for one pattern only. A modifier is not attached to a symptom unless it sits directly before it.",
          "- Negation: no sarcasm, no negated questions, no ellipsis (`I do not, but my mother does`), no denial after the phrase except a few forms. `no fever and cough` is ambiguous by design.",
          "- Intent rules are keyword and phrase patterns: unusual wording, sarcasm and mixed requests in one sentence can be missed; a statement with a health word but no symptom (`my blood pressure is high`) comes out `unknown`.",
          "- The labelled set is small and single-author; the data-labelled checks cover one class each. No clinician reviewed anything.",
          "- `confidence` is always null: nothing here is calibrated.",
          "- Found by the held-out set and NOT fixed: `no vomiting or diarrhoea, just nausea` reports nausea as ambiguous (a negation continues across a comma and a word like `just` is not read as a contrast); "
          "word order the patterns do not cover (`my urine is dark`, `my vision is blurry`) is missed; an unmatched complaint word inside a QUESTION (`how to treat a burn`) still asks for clarification; "
          "two vocabulary entries can cover the same thing (`I feel dizzy` returns the label `feeling dizzy`, not `dizziness`), and they are never merged.", ""]
    return "\n".join(L) + "\n"


def first_run_summary() -> dict | None:
    if not FIRST_RUN.is_file():
        return None
    d = json.loads(FIRST_RUN.read_text(encoding="utf-8"))
    return {"passed": d["labelled"]["passed"], "n": d["labelled"]["n"], "mq": d["corpora"]["medquad"]["intents"].get("medical_question", 0), "mq_n": d["corpora"]["medquad"]["n"],
            "pt": d["corpora"]["patient_texts"]["symptom_report_share"]}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--skip-tests", action="store_true")
    ap.add_argument("--changes", nargs="*", default=[], help="text lines describing changes made after the first run (for the report)")
    args = ap.parse_args()
    res: dict = {"generated": time.strftime("%Y-%m-%d %H:%M:%S"), "lemmatizer": lemmatizer_backend()}
    if not args.skip_tests:
        res["unit_tests"] = run_unit_tests()
        print("unit tests:", res["unit_tests"]["totals"])
    res["labelled"] = run_labelled()
    res["heldout"] = run_labelled(HELD_OUT)
    print("held-out:", res["heldout"]["passed"], "of", res["heldout"]["n"], "| dims:", {k: f"{v[0]}/{v[1]}" for k, v in res["heldout"]["dims"].items()})
    print("labelled:", res["labelled"]["passed"], "of", res["labelled"]["n"], "| dims:", {k: f"{v[0]}/{v[1]}" for k, v in res["labelled"]["dims"].items()})
    res["corpora"] = run_corpora()
    c = res["corpora"]
    print("medquad medical_question:", c["medquad"]["intents"].get("medical_question", 0), "of", c["medquad"]["n"], "| patient symptom_report share:", round(c["patient_texts"]["symptom_report_share"], 3),
          "| label recall:", c["augmented_label_recall"]["label_symptom_found"], "/", c["augmented_label_recall"]["text_contains_label_wording"])
    res["vocabulary"] = run_vocabulary()
    print("vocabulary self-consistency failures:", len(res["vocabulary"]["affirmed_failures"]), len(res["vocabulary"]["negated_failures"]))
    res["robustness"] = run_robustness()
    print("robustness:", res["robustness"])
    res["first_run"] = first_run_summary()
    res["changes"] = args.changes
    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(res, indent=1, ensure_ascii=False, default=str), encoding="utf-8")
    if not FIRST_RUN.is_file():
        FIRST_RUN.write_text(OUT_JSON.read_text(encoding="utf-8"), encoding="utf-8")
        print("saved the first run:", FIRST_RUN.relative_to(ROOT))
    ho = ROOT / "evaluation" / "results" / "nlp" / "phase5_nlp_heldout_first_run.json"
    if not ho.is_file():                                      # the held-out set is run once; its first result is kept untouched
        ho.write_text(json.dumps(res["heldout"], indent=1, ensure_ascii=False, default=str), encoding="utf-8")
        print("saved the held-out first run:", ho.relative_to(ROOT))
    OUT_MD.write_text(build_report(res), encoding="utf-8")
    print("wrote", OUT_JSON.relative_to(ROOT), "and", OUT_MD.relative_to(ROOT))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
