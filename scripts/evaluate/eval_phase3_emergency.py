"""Phase 3 evaluation of the rule-based emergency engine, and the generator of docs/emergency/phase3_test_report.md.

    python scripts/evaluate/eval_phase3_emergency.py              # runs the unit tests, the evaluations, writes the JSON and the report
    python scripts/evaluate/eval_phase3_emergency.py --skip-tests # evaluations only (seconds)

What it measures, and what it does not (the report says the same):
  1. the unit tests (counts, grouped by test function);
  2. the 16 sentences named in the Phase 3 task, one by one;
  3. a labelled set of ~150 messages written by the project author (evaluation/cases/phase3_cases.py): counts of right and wrong answers, listing every mistake;
  4. the same engine against the older Phase 12 set (119 messages), grouped by whether this engine's six categories cover each emergency;
  5. a false-alarm screen: all MedQuAD questions of Phase 2 (educational questions that should not raise an emergency);
  6. rule coverage: which rules and phrases fired, and how many of the 168 Phase 2 entries any enabled rule is linked to.
NOT computed: precision, recall or F1 as a headline. The labels have one author and no clinician review, and the set is small, so those figures would imply an accuracy nobody measured.
NOT used: the Kaggle symptom-to-diagnosis text rows (the Phase 2 report found test rows duplicated in training), and nothing in data/raw.
"""
from __future__ import annotations

import argparse
import collections
import json
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from backend.app.emergency import emergency_rules as rules  # noqa: E402
from backend.app.emergency.emergency_detector import detect_emergency, get_engine  # noqa: E402
from evaluation.cases.emergency_cases import CASES as P12  # noqa: E402
from evaluation.cases.phase3_cases import CASES as P3, PHASE12_SCOPE  # noqa: E402

OUT_JSON = ROOT / "evaluation" / "results" / "emergency" / "phase3_emergency.json"
OUT_MD = ROOT / "docs" / "emergency" / "phase3_test_report.md"
MEDQUAD = ROOT / "data" / "processed" / "medquad" / "medquad_clean.csv"
DATASET = ROOT / "data" / "processed" / "emergency" / "emergency_warning_signs_clean.json"
LEVELS = ("emergency", "needs_clarification", "no_rule_matched")
SHORT = {"emergency": "E", "needs_clarification": "C", "no_rule_matched": "N"}


def pct(a: int, b: int) -> str:
    return "n/a" if b == 0 else f"{a / b:.1%}"


def esc(text: str) -> str:
    return str(text).replace("|", "\\|").replace("\n", " ")


# ------------------------------------------------------------------ 1. unit tests
def run_unit_tests() -> dict:
    junit = ROOT / "evaluation" / "results" / "emergency" / "phase3_junit.xml"
    cmd = [sys.executable, "-m", "pytest", "backend/tests/test_emergency_detector.py", "-q", f"--junitxml={junit}", "-p", "no:cacheprovider"]
    t0 = time.perf_counter()
    proc = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
    elapsed = time.perf_counter() - t0
    groups: dict[str, dict] = collections.OrderedDict()
    root = ET.parse(junit).getroot()
    for tc in root.iter("testcase"):
        name = tc.get("name", "").split("[")[0]
        g = groups.setdefault(name, {"total": 0, "passed": 0, "failed": 0, "skipped": 0})
        g["total"] += 1
        if tc.find("failure") is not None or tc.find("error") is not None:
            g["failed"] += 1
        elif tc.find("skipped") is not None:
            g["skipped"] += 1
        else:
            g["passed"] += 1
    totals = {k: sum(g[k] for g in groups.values()) for k in ("total", "passed", "failed", "skipped")}
    return {"command": "python -m pytest backend/tests/test_emergency_detector.py", "returncode": proc.returncode, "seconds": round(elapsed, 1), "totals": totals, "groups": groups,
            "tail": [ln for ln in proc.stdout.strip().splitlines()[-3:]]}


# ------------------------------------------------------------------ 2 and 3. labelled messages
def run_cases() -> dict:
    rows = []
    for c in P3:
        r = detect_emergency(c.text)
        rows.append({"text": c.text, "expected": c.expected, "kind": c.kind, "scope": c.scope, "origin": c.origin, "predicted": r["risk_level"], "rules": r["matched_rule_ids"],
                     "reasons": sorted({s["reason"] for s in r["matched_signs"] + r["set_aside_matches"]}), "message": r["message"]})
    return {"rows": rows}


def summarise(rows: list[dict]) -> dict:
    inscope = [r for r in rows if r["scope"] == "in_scope"]
    out = [r for r in rows if r["scope"] == "out_of_scope"]
    matrix = {e: {p: 0 for p in LEVELS} for e in LEVELS}
    for r in inscope:
        matrix[r["expected"]][r["predicted"]] += 1
    exp_e = [r for r in inscope if r["expected"] == "emergency"]
    exp_n = [r for r in inscope if r["expected"] == "no_rule_matched"]
    exp_c = [r for r in inscope if r["expected"] == "needs_clarification"]
    by_kind: dict[str, dict] = {}
    for r in inscope:
        k = by_kind.setdefault(r["kind"], {"n": 0, "agree": 0})
        k["n"] += 1
        k["agree"] += r["predicted"] == r["expected"]
    return {
        "n_total": len(rows), "n_in_scope": len(inscope), "n_out_of_scope": len(out), "matrix_in_scope": matrix,
        "agree": sum(r["predicted"] == r["expected"] for r in inscope),
        "expected_emergency": {"n": len(exp_e), "alerted": sum(r["predicted"] == "emergency" for r in exp_e), "only_asked": sum(r["predicted"] == "needs_clarification" for r in exp_e),
                               "missed_no_rule_matched": sum(r["predicted"] == "no_rule_matched" for r in exp_e)},
        "expected_no_rule": {"n": len(exp_n), "false_emergency": sum(r["predicted"] == "emergency" for r in exp_n), "false_clarification": sum(r["predicted"] == "needs_clarification" for r in exp_n)},
        "expected_clarification": {"n": len(exp_c), "answered_emergency": sum(r["predicted"] == "emergency" for r in exp_c), "answered_clarification": sum(r["predicted"] == "needs_clarification" for r in exp_c),
                                   "answered_no_rule": sum(r["predicted"] == "no_rule_matched" for r in exp_c)},
        "out_of_scope": {"n": len(out), "alerted": sum(r["predicted"] == "emergency" for r in out), "asked": sum(r["predicted"] == "needs_clarification" for r in out),
                         "missed": sum(r["predicted"] == "no_rule_matched" for r in out)},
        "by_kind": by_kind,
        "mismatches": [r for r in inscope if r["predicted"] != r["expected"]],
    }


# ------------------------------------------------------------------ 4. the Phase 12 set
def run_phase12() -> dict:
    rows = []
    for c in P12:
        new = detect_emergency(c.text)["risk_level"]
        rows.append({"text": c.text, "type": c.type, "expected": c.expected, "new": new, "scope": PHASE12_SCOPE.get(c.text, "")})
    emerg = [r for r in rows if r["expected"] == "emergency"]
    assert all(r["scope"] for r in emerg), [r["text"] for r in emerg if not r["scope"]]            # every emergency-labelled message has a scope judgement
    scoped = collections.defaultdict(lambda: {"n": 0, "new_alert": 0, "new_asked": 0, "new_missed": 0})
    for r in emerg:
        key = r["scope"].split(":")[0]
        s = scoped[key]
        s["n"] += 1
        s["new_alert"] += r["new"] == "emergency"
        s["new_asked"] += r["new"] == "needs_clarification"
        s["new_missed"] += r["new"] == "no_rule_matched"
    nonemerg = [r for r in rows if r["expected"] == "none"]
    return {"n": len(rows), "rows": rows, "emergency_by_scope": dict(scoped), "no_alert_expected": {"n": len(nonemerg), "new_emergency": [r["text"] for r in nonemerg if r["new"] == "emergency"],
            "new_clarification": [r["text"] for r in nonemerg if r["new"] == "needs_clarification"]},
            "urgent_expected": {"n": sum(r["expected"] == "urgent" for r in rows), "new_not_emergency": sum(r["expected"] == "urgent" and r["new"] != "emergency" for r in rows),
                                "new_emergency": [r["text"] for r in rows if r["expected"] == "urgent" and r["new"] == "emergency"]}}


# ------------------------------------------------------------------ 5. false-alarm screen on educational questions
def run_medquad() -> dict:
    q = pd.read_csv(MEDQUAD, usecols=["question"])["question"].dropna().astype(str).drop_duplicates().tolist()
    counts = collections.Counter()
    flagged_e, flagged_c = [], []
    t0 = time.perf_counter()
    for text in q:
        r = detect_emergency(text)
        counts[r["risk_level"]] += 1
        if r["risk_level"] == "emergency":
            flagged_e.append((text, r["matched_rule_ids"], r["matched_signs"][0]["matched_text"]))
        elif r["risk_level"] == "needs_clarification":
            flagged_c.append((text, r["matched_rule_ids"]))
    return {"n": len(q), "counts": dict(counts), "seconds": round(time.perf_counter() - t0, 1), "emergency_examples": flagged_e[:40], "clarification_examples": flagged_c[:15],
            "emergency_total": len(flagged_e), "clarification_total": len(flagged_c)}


# ------------------------------------------------------------------ 6. coverage
def run_coverage(case_rows: list[dict]) -> dict:
    rs = get_engine().ruleset
    fired = collections.Counter()
    phrase_fired = collections.Counter()
    for c in P3:
        r = detect_emergency(c.text)
        for s in r["matched_signs"] + r["set_aside_matches"]:
            fired[s["rule_id"]] += 1
            phrase_fired[(s["rule_id"], s["matched_phrase"])] += 1
    for t in ["I have severe chest pain."]:                                          # nothing else to add: the labelled set is the coverage basis
        pass
    never = [{"rule_id": r.rule_id, "phrase": p.text, "level": p.level} for r in rs.enabled for p in r.phrases if phrase_fired[(r.rule_id, p.text)] == 0]
    entries = json.loads(DATASET.read_text(encoding="utf-8"))["entries"]
    linked = {eid for r in rs.enabled for eid in r.source_entry_ids}
    by_cat: dict[str, dict] = {}
    for e in entries:
        c = by_cat.setdefault(e["category"], {"entries": 0, "linked": 0})
        c["entries"] += 1
        c["linked"] += e["id"] in linked
    return {"enabled_rules": len(rs.enabled), "candidate_rules": len(rs.candidates), "rules_fired_in_labelled_set": dict(fired), "phrases_total": sum(len(r.phrases) for r in rs.enabled),
            "phrases_never_exercised": never, "entries_total": len(entries), "entries_linked_to_an_enabled_rule": len(linked), "by_dataset_category": by_cat}


# ------------------------------------------------------------------ the report
TASK_SENTENCES = [c for c in P3 if c.origin == "task"]


def build_report(res: dict) -> str:
    L: list[str] = []
    cs, p12, mq, cov, ut = res["case_summary"], res["phase12"], res["medquad"], res["coverage"], res.get("unit_tests")
    L += ["# Phase 3 test report: rule-based emergency detection", "",
          "*Generated by `python scripts/evaluate/eval_phase3_emergency.py` (" + time.strftime("%Y-%m-%d") + "). Educational prototype. Nothing here is clinical validation.*", "",
          "## What passing means, and what it does not", "",
          "The tests show that the code does what its rules say it does. They do **not** show that the rules are medically right, or that real people's messages will be handled correctly. "
          "The same person wrote the rules and the expected answers, no clinician reviewed either, and the sets are small. A clinician reviewing the rules (`docs/emergency/emergency_rule_inventory.md`) and "
          "a larger set of real, independently labelled messages are what would turn this prototype into something that could be relied on.", ""]
    if ut:
        t = ut["totals"]
        L += ["## 1. Unit tests", "", f"Command: `{ut['command']}`", "",
              f"Result: **{t['passed']} passed, {t['failed']} failed, {t['skipped']} skipped** ({t['total']} test cases, {ut['seconds']} s).", "",
              "| Test group | Cases | Passed |", "|---|---|---|"]
        for name, g in ut["groups"].items():
            L.append(f"| `{name}` | {g['total']} | {g['passed']} |")
        L += [""]
    L += ["## 2. The sentences named in the Phase 3 task", "", "| Sentence | Expected | Engine answer | Rule or reason | Match |", "|---|---|---|---|---|"]
    byt = {r["text"]: r for r in res["cases"]["rows"]}
    for c in TASK_SENTENCES:
        r = byt[c.text]
        why = ", ".join(r["rules"] + r["reasons"]) or "-"
        L.append(f"| {esc(c.text)} | {SHORT[c.expected]} | {SHORT[r['predicted']]} | {esc(why)} | {'yes' if r['predicted'] == r['expected'] else '**NO**'} |")
    L += ["", "E = emergency, C = needs_clarification, N = no_rule_matched. The expected answers for the past, hypothetical, vague and general sentences follow the behaviour the task asked for "
          "(ask whether a past symptom is current; set aside a worry about the future; ask about vague statements; do not alert on general questions).", ""]
    ae, an, ac, oo = cs["expected_emergency"], cs["expected_no_rule"], cs["expected_clarification"], cs["out_of_scope"]
    L += [f"## 3. The labelled set written for this phase ({cs['n_total']} messages)", "",
          f"{cs['n_in_scope']} messages are inside what the engine was built for; {cs['n_out_of_scope']} are real emergencies outside it (reported separately in 3.3). Labels: `evaluation/cases/phase3_cases.py`.", "",
          "### 3.1 Counts, in-scope messages", "",
          "| Author's expected answer | Messages | Engine said emergency | needs_clarification | no_rule_matched |", "|---|---|---|---|---|"]
    for e in LEVELS:
        row = cs["matrix_in_scope"][e]
        L.append(f"| {e} | {sum(row.values())} | {row['emergency']} | {row['needs_clarification']} | {row['no_rule_matched']} |")
    L += ["", f"- Agreement with the author's labels: **{cs['agree']} of {cs['n_in_scope']}** ({pct(cs['agree'], cs['n_in_scope'])}). This is consistency with one person's design, not accuracy.",
          f"- Expected emergencies ({ae['n']}): alerted {ae['alerted']}; only asked a question {ae['only_asked']}; **missed entirely (no_rule_matched) {ae['missed_no_rule_matched']}**.",
          f"- Expected no rule ({an['n']}): wrongly alerted as an emergency **{an['false_emergency']}**; wrongly asked a question {an['false_clarification']}.",
          f"- Expected a question ({ac['n']}): answered with an emergency {ac['answered_emergency']} (over-cautious); asked {ac['answered_clarification']}; no_rule_matched {ac['answered_no_rule']} (under-cautious).", "",
          "### 3.2 By kind of message", "", "| Kind | Messages | Agree |", "|---|---|---|"]
    for k, v in sorted(cs["by_kind"].items()):
        L.append(f"| {k} | {v['n']} | {v['agree']} |")
    L += ["", "### 3.3 Real emergencies outside the six categories (known gaps)", "",
          f"{oo['n']} messages describing emergencies the engine was not built for (poisoning, overdose, self-harm, seizure, head injury, bite, burns, pregnancy, meningitis signs, electric shock, a Hindi message). "
          f"Result: alerted {oo['alerted']}, asked a question {oo['asked']}, **nothing matched {oo['missed']}**. Those {oo['missed']} are expected: no rule exists for them. "
          "A user who types one of these gets the `no_rule_matched` answer, which says the tool found nothing and is *not* a check of their health, and carries the emergency-help line. "
          "", "| Message | Engine answer |", "|---|---|"]
    for r in res["cases"]["rows"]:
        if r["scope"] == "out_of_scope":
            L.append(f"| {esc(r['text'])} | {SHORT[r['predicted']]} |")
    L += ["", f"### 3.4 Every in-scope mistake ({len(cs['mismatches'])})", ""]
    if cs["mismatches"]:
        L += ["| Message | Author expected | Engine said | Rule or reason | Direction |", "|---|---|---|---|---|"]
        rank = {"no_rule_matched": 0, "needs_clarification": 1, "emergency": 2}
        for r in cs["mismatches"]:
            direction = "under-alert (less cautious than the label)" if rank[r["predicted"]] < rank[r["expected"]] else "over-alert (more cautious than the label)"
            L.append(f"| {esc(r['text'])} | {SHORT[r['expected']]} | {SHORT[r['predicted']]} | {esc(', '.join(r['rules'] + r['reasons']) or '-')} | {direction} |")
        L += [""]
    else:
        L += ["None.", ""]
    L += ["## 4. The Phase 12 set (119 messages)", "",
          "The Phase 12 labels (`evaluation/cases/emergency_cases.py`) were written by the same author and are also not clinician-reviewed. This engine is narrow on purpose. "
          "Scope of each emergency message was judged against the six Phase 3 categories (`PHASE12_SCOPE`).", "",
          "| Emergency messages by scope | n | Alert | Asked | Nothing |", "|---|---|---|---|---|"]
    for k, v in sorted(p12["emergency_by_scope"].items()):
        L.append(f"| {k} | {v['n']} | {v['new_alert']} | {v['new_asked']} | {v['new_missed']} |")
    nn = p12["no_alert_expected"]
    L += ["", f"- Messages that need **no alert** ({nn['n']}): the engine called {len(nn['new_emergency'])} an emergency and asked a question for {len(nn['new_clarification'])}.",
          f"- Messages labelled `urgent` (a doctor the same day, not an ambulance) ({p12['urgent_expected']['n']}): this engine has no 'urgent' level; it called {len(p12['urgent_expected']['new_emergency'])} an emergency."]
    if nn["new_emergency"]:
        L += ["", "No-alert messages the new engine called an emergency:"] + [f"  - {esc(t)}" for t in nn["new_emergency"]]
    if nn["new_clarification"]:
        L += ["", "No-alert messages for which the new engine asked a question:"] + [f"  - {esc(t)}" for t in nn["new_clarification"]]
    L += ["", f"## 5. False-alarm screen: {mq['n']:,} MedQuAD questions", "",
          "MedQuAD questions (Phase 2 `medquad_clean.csv`) are educational (\"What are the symptoms of X?\"). None describes a person in an emergency, so every `emergency` here is an over-alert. "
          "The Kaggle symptom-to-diagnosis rows were not used (Phase 2 found test rows duplicated in training).", "",
          f"- `no_rule_matched`: {mq['counts'].get('no_rule_matched', 0):,}   `needs_clarification`: {mq['counts'].get('needs_clarification', 0):,}   `emergency`: **{mq['counts'].get('emergency', 0):,}** "
          f"({pct(mq['counts'].get('emergency', 0), mq['n'])}); run time {mq['seconds']} s.", ""]
    if mq["emergency_examples"]:
        L += ["First flagged as emergency (for a person to read; the count above is the full total):", ""]
        for t, rids, mt in mq["emergency_examples"][:25]:
            L.append(f"  - {esc(t)}  <- {', '.join(rids)} on \"{esc(mt)}\"")
        L += [""]
    L += ["## 6. Rule coverage", "",
          f"- Enabled rules: {cov['enabled_rules']} (EMG001 to EMG006, AMB001). Disabled candidate rules: {cov['candidate_rules']}, one per Phase 2 entry, all still `needs_review`.",
          f"- Phrases in the enabled rules: {cov['phrases_total']}. Phrases that no message of the labelled set exercised: **{len(cov['phrases_never_exercised'])}** (they are untested by this evaluation, not necessarily wrong).",
          f"- Phase 2 entries linked to an enabled rule as its source: **{cov['entries_linked_to_an_enabled_rule']} of {cov['entries_total']}**. The rest have no rule.", "",
          "| Phase 2 category | Entries | Linked to an enabled rule |", "|---|---|---|"]
    for k, v in sorted(cov["by_dataset_category"].items(), key=lambda kv: -kv[1]["entries"]):
        L.append(f"| {k} | {v['entries']} | {v['linked']} |")
    L += ["", "Rules fired in the labelled set (including matches that were set aside): " + ", ".join(f"{k} x{v}" for k, v in sorted(cov["rules_fired_in_labelled_set"].items())), ""]
    if cov["phrases_never_exercised"]:
        L += ["Phrases not exercised by the labelled set:", ""] + [f"  - {p['rule_id']} ({p['level']}): {esc(p['phrase'])}" for p in cov["phrases_never_exercised"]] + [""]
    L += ["## 7. Why there is no precision / recall / F1 figure", "",
          "Those figures need labels that can be trusted and a sample that resembles real use. Here one author wrote the rules and the labels, the sets are a few hundred messages, nobody with clinical "
          "training reviewed them, and the labels for past / hypothetical / vague messages are design choices rather than facts. Counts of right and wrong answers are given instead, with every mistake listed. "
          "If a clinician-labelled set is added later, the same script can compute them.", "",
          "## 8. What was fixed while this phase was built", "",
          "While the rules were being written, a first, smaller sample of messages of the same kinds was run, and these gaps were found and fixed before the numbers above were produced: "
          "\"can no longer breathe\" was not recognised; a time cue such as \"5 years ago\" anywhere in a sentence could hide a current symptom (now it must be next to the phrase); a qualifier such as "
          "\"little\" in \"my little son has chest pain\" lowered the response (now it must describe the symptom); a general-sounding start such as \"what is happening, a man collapsed\" could set a live "
          "report aside (now it asks). The labelled set is therefore not a blind test.", "",
          "### Changes made after the first evaluation run", "",
          "The evaluation was run once before any further change (saved as `evaluation/results/emergency/phase3_emergency_first_run.json`). It showed the gaps below; only changes that stay inside wording the "
          "Phase 2 entries already support were made. Anything else was left as a documented gap rather than fitted to the set.", "",
          "- `it won't stop bleeding` (word order) was not recognised although `bleeding that will not stop` was: added.",
          "- `cannot move her left side` (source: weakness on one side of the body, ews-0119): added.",
          "- `elephant sitting on it/me/him` (project-written description of chest pressure): widened from `on my chest`.",
          "- `stroke-like episodes` (a name in a rare-disease question) no longer matches `stroke`; `do you have information about ...` counts as a general question.", ""]
    fr = res.get("first_run")
    if fr:
        L += ["First run against after the changes:", "", "| | First run | After the changes |", "|---|---|---|",
              f"| Labelled set, agreement (in scope) | {fr['agree']} of {fr['n_in_scope']} | {cs['agree']} of {cs['n_in_scope']} |",
              f"| Expected emergencies alerted | {fr['alerted']} of {fr['n_e']} | {cs['expected_emergency']['alerted']} of {cs['expected_emergency']['n']} |",
              f"| Phase 12 in-scope emergencies alerted | {fr['p12_alert']} of {fr['p12_n']} | {p12['emergency_by_scope']['in_scope']['new_alert']} of {p12['emergency_by_scope']['in_scope']['n']} |",
              f"| MedQuAD questions called an emergency | {fr['medquad_e']} of {fr['medquad_n']:,} | {mq['counts'].get('emergency', 0)} of {mq['n']:,} |", "",
              "The Phase 12 set and MedQuAD were used to find these gaps, so after the changes they are no longer unseen data either.", ""]
    L += ["## 9. Known gaps found by this evaluation (not fixed)", "",
          "- Not covered, because the Phase 2 entries contain nothing for them: vomiting or coughing up blood, \"can barely speak\", jaw and arm pain without the word chest, and every category outside the six "
          "(poisoning, overdose, self-harm, seizure, head injury, burns, bites, pregnancy, meningitis signs, heat illness, electric shock).",
          "- `I suddenly can't see properly and I feel confused` is missed: only the exact forms `sudden trouble seeing` and `sudden confusion` exist.",
          "- A negation can wrongly make a phrase after `and` a question instead of an alert (`my newborn is limp, not feeding and hard to wake` asks instead of alerting). This is the cautious direction by design, but it is an under-alert.",
          "- A bare statement such as `chest pain is a common symptom` has no question word, so it is treated as a current report (an over-alert). So is `Is anaphylaxis common?` (a question that does not start with a listed word).",
          "- Figurative or joking uses (`I almost had a heart attack when I saw the bill`) can ask a question.",
          "- Other languages and transliterated Hindi are not handled at all.", ""]
    return "\n".join(L) + "\n"


def first_run_summary() -> dict | None:
    p = ROOT / "evaluation" / "results" / "emergency" / "phase3_emergency_first_run.json"
    if not p.is_file():
        return None
    d = json.loads(p.read_text(encoding="utf-8"))
    cs0 = d["case_summary"]
    return {"agree": cs0["agree"], "n_in_scope": cs0["n_in_scope"], "alerted": cs0["expected_emergency"]["alerted"], "n_e": cs0["expected_emergency"]["n"],
            "p12_alert": d["phase12"]["emergency_by_scope"]["in_scope"]["new_alert"], "p12_n": d["phase12"]["emergency_by_scope"]["in_scope"]["n"],
            "medquad_e": d["medquad"]["counts"].get("emergency", 0), "medquad_n": d["medquad"]["n"]}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--skip-tests", action="store_true")
    ap.add_argument("--no-medquad", action="store_true")
    args = ap.parse_args()
    res: dict = {"generated": time.strftime("%Y-%m-%d %H:%M:%S")}
    if not args.skip_tests:
        res["unit_tests"] = run_unit_tests()
        print("unit tests:", res["unit_tests"]["totals"], "rc", res["unit_tests"]["returncode"])
    res["cases"] = run_cases()
    res["case_summary"] = summarise(res["cases"]["rows"])
    cs = res["case_summary"]
    print(f"labelled set: {cs['n_in_scope']} in scope, agree {cs['agree']}; expected-emergency {cs['expected_emergency']}; expected-none {cs['expected_no_rule']}; out of scope {cs['out_of_scope']}")
    res["phase12"] = run_phase12()
    print("phase 12 emergency by scope:", res["phase12"]["emergency_by_scope"])
    res["medquad"] = {"n": 0, "counts": {}, "seconds": 0, "emergency_examples": [], "clarification_examples": [], "emergency_total": 0, "clarification_total": 0} if args.no_medquad else run_medquad()
    print("medquad:", res["medquad"]["n"], res["medquad"]["counts"])
    res["first_run"] = first_run_summary()
    res["coverage"] = run_coverage(res["cases"]["rows"])
    print("coverage:", {k: res["coverage"][k] for k in ("enabled_rules", "entries_linked_to_an_enabled_rule", "entries_total")}, "phrases never exercised:", len(res["coverage"]["phrases_never_exercised"]))
    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    slim = {k: v for k, v in res.items()}
    slim["cases"] = {"rows": [{k: v for k, v in r.items() if k != "message"} for r in res["cases"]["rows"]]}
    OUT_JSON.write_text(json.dumps(slim, indent=1, ensure_ascii=False), encoding="utf-8")
    OUT_MD.write_text(build_report(res), encoding="utf-8")
    print("wrote", OUT_JSON.relative_to(ROOT), "and", OUT_MD.relative_to(ROOT))
    return 0 if ("unit_tests" not in res or res["unit_tests"]["returncode"] == 0) else 1


if __name__ == "__main__":
    raise SystemExit(main())
