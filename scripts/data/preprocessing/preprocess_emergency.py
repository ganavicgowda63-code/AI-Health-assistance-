"""Phase 2 (3/4): clean and standardise the emergency warning-sign information collected in Phase 1.

    python scripts/data/preprocessing/preprocess_emergency.py

Input   data/processed/emergency_warning_signs.json  (39 page-level records from NHS, MedlinePlus and CDC, copied word for word; Phase 1)
Output  data/processed/emergency/
          emergency_warning_signs_clean.json   {about, disclaimer, entries: [...]}  one entry per distinct warning sign or source statement
          emergency_warning_signs_clean.jsonl / .csv   the same entries
          emergency_removed_duplicates.csv     entries merged into another one (their sources are kept inside the surviving entry)
Report  data/reports/preprocessing_emergency.json

Each entry follows the standard structure
  {id, warning_sign, category, guidance, source, source_url, verification_status}  plus provenance and review fields.
What this phase does NOT do: it creates no emergency rules, adds no medical content, and claims no clinical validation. Every entry has verification_status "needs_review".
The wording is the source's; only formatting is standardised (whitespace, first letter capital, trailing ; or ,), and the exact source wording stays in `warning_sign_original`.
`category` comes from keyword labels on the sign's own words (fallback: the topic of the page it came from, flagged); it is a label to organise the data, not a medical statement.
Entries that are unclear, UK/US-specific, age-specific, mention medicines, or are not a discrete sign get `review_flags` so a person can check them first.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from collect_emergency_data import TAGS  # noqa: E402  (the keyword labels used in Phase 1)
from preprocessing.cleaners import clean_text, dedupe_key  # noqa: E402
from preprocessing.common import PROCESSED, REPORTS, Report, get_logger, require_file, write_csv, write_json, write_jsonl  # noqa: E402

log = get_logger("preprocess_emergency")
INPUT = PROCESSED / "emergency_warning_signs.json"
OUT_DIR = PROCESSED / "emergency"

PRIORITY = ["unconsciousness", "cardiac", "breathing", "stroke", "severe_bleeding", "seizure", "allergy", "poisoning", "burns", "head_injury", "sepsis_meningitis", "diabetic", "heat",
            "mental_health_crisis", "pregnancy"]
CATEGORY_LABEL = {"unconsciousness": "Unconsciousness / collapse", "cardiac": "Heart (chest pain, heart attack)", "breathing": "Breathing difficulty or choking", "stroke": "Stroke",
                  "severe_bleeding": "Bleeding", "seizure": "Seizure / fits", "allergy": "Severe allergic reaction", "poisoning": "Poisoning / overdose", "burns": "Burns and scalds",
                  "head_injury": "Head injury", "sepsis_meningitis": "Sepsis / meningitis", "diabetic": "Low or high blood sugar", "heat": "Heat illness", "mental_health_crisis": "Suicidal thoughts / mental-health crisis",
                  "pregnancy": "Pregnancy", "abdominal": "Severe abdominal pain", "dehydration_or_shock": "Dehydration or shock", "unassigned": "Unassigned (category unclear)"}
# Page titles whose topic the keyword labels do not cover. A label on the SOURCE page (documented here), used only when the sign's own words give no category.
PAGE_TOPIC_CATEGORY = {"Epilepsy": "seizure", "Asthma": "breathing", "Appendicitis": "abdominal", "Dehydration": "dehydration_or_shock", "Shock": "dehydration_or_shock"}
SOURCE_ORG = {"NHS": "NHS (UK National Health Service)", "MedlinePlus": "MedlinePlus (US National Library of Medicine)", "CDC": "CDC (US Centers for Disease Control and Prevention)"}
UK_RE = re.compile(r"\b(?:999|111|A&E|NHS 111)\b")
US_RE = re.compile(r"\b(?:911|9-1-1)\b")
AGE_RE = re.compile(r"\b(?:child|children|baby|babies|infant|newborn|toddler)\b", re.I)
# A named drug, a device or a dose. The generic words 'medicine(s)' are NOT flagged: "bring any medicines you take" is not a medicine instruction.
MEDICINE_RE = re.compile(r"\b(?:aspirin|tablet|tablets|inhaler|adrenaline|epinephrine|antibiotic|antibiotics|injection|auto-?injector|GTN|spray|dose|doses)\b", re.I)
FIRST_PERSON_RE = re.compile(r"^(?:you\b|you're\b|you've\b|your\b)", re.I)
THIRD_PERSON_RE = re.compile(r"^(?:someone\b|a person\b|a child\b|a baby\b|they\b|their\b|the person\b|your child\b|your baby\b|he\b|she\b)", re.I)


def standardize_sign(text: str) -> str:
    """Whitespace normalised, trailing ';' or ',' removed, first letter capitalised. The words are unchanged."""
    t = clean_text(text).rstrip(";, ").strip()
    return t[:1].upper() + t[1:] if t else t


def categorise(sign: str, page_title: str) -> tuple[str, list[str], str]:
    """(primary category, other categories, basis). Basis: 'sign_text' | 'page_topic' | 'unassigned'."""
    def hits(text: str) -> list[str]:
        return [t for t in PRIORITY if t in TAGS and re.search(TAGS[t], text, re.I)]
    own = hits(sign)
    if own:
        return own[0], own[1:], "sign_text"
    topic = hits(page_title)
    if topic:
        return topic[0], topic[1:], "page_topic"
    if page_title in PAGE_TOPIC_CATEGORY:
        return PAGE_TOPIC_CATEGORY[page_title], [], "page_topic"
    return "unassigned", [], "unassigned"


def urgency_from_heading(heading: str | None, statements: list[str]) -> list[str]:
    """What the SOURCE asks the reader to do, read from its own heading/sentences: not a new rule."""
    text = " ".join([heading or ""] + statements)
    out = []
    if re.search(r"\bcall (?:999|911|9-1-1|112)\b|\bcall an ambulance|\bcall 9-1-1", text, re.I):
        out.append("call_emergency_number")
    if re.search(r"\bgo to A&E\b|\bemergency room\b|\bemergency department\b", text, re.I):
        out.append("go_to_emergency_department")
    return out


def flags_for(entry: dict) -> list[str]:
    f = []
    text = entry["warning_sign"] + " " + (entry["guidance"] or "")
    if UK_RE.search(text):
        f.append("uk_specific_numbers_or_services")
    if US_RE.search(text):
        f.append("us_specific_numbers")
    if AGE_RE.search(entry["warning_sign"]):
        f.append("age_specific_child_or_baby")
    if MEDICINE_RE.search(text):
        f.append("mentions_drug_device_or_dose_check_before_use")
    if entry["entry_type"] == "source_statement":
        f.append("sentence_not_a_discrete_sign")
    elif len(entry["warning_sign"]) > 200:
        f.append("long_text_may_hold_several_signs")
    if len(entry["warning_sign"].split()) < 3:
        f.append("very_short_or_unclear")
    if entry["category_basis"] == "page_topic":
        f.append("category_from_page_topic")
    if entry["category"] == "unassigned":
        f.append("category_unclear")
    if not entry["guidance"]:
        f.append("no_guidance_in_source")
    if entry["urgency_in_source"] == ["go_to_emergency_department"]:
        f.append("lower_urgency_than_call_emergency_number")
    return f


def build_entries(records: list[dict]) -> list[dict]:
    entries = []
    for r in records:
        heading = r.get("action_heading")
        guidance_items = [clean_text(g) for g in r.get("safety_guidance", []) if clean_text(g)]
        statements = [clean_text(s) for s in r.get("emergency_statements", []) if clean_text(s)]
        action_fallback = re.sub(r"\s+if(?: your child)?:?$|:$", "", heading).strip() if heading else ""
        base = {"source": r["source"], "source_organisation": SOURCE_ORG.get(r["source"], r["source"]), "source_title": r["source_title"], "source_url": r["source_url"],
                "license": r["license"], "date_accessed": r["date_accessed"], "source_dates": r.get("page_dates") or {}, "source_record_id": r["id"], "action_in_source": heading,
                "phase1_topic_tags": r.get("topic_tags", [])}
        for kind, items in (("warning_sign", r.get("warning_signs", [])), ("source_statement", [s for s in r.get("emergency_statements", [])])):
            for original in items:
                text = standardize_sign(original)
                if not text:
                    continue
                if kind == "warning_sign":
                    guidance_list = guidance_items or statements
                    guidance = " ".join(guidance_list) if guidance_list else (action_fallback or None)
                    guidance_basis = "page guidance box" if guidance_items else ("page statements" if statements else ("action heading" if action_fallback else "none"))
                else:
                    guidance, guidance_basis = text, "the statement itself"
                category, others, basis = categorise(text, r["source_title"])
                entry = {**base, "entry_type": kind, "warning_sign": text, "warning_sign_original": original, "category": category, "category_label": CATEGORY_LABEL[category],
                         "secondary_categories": others, "category_basis": basis, "guidance": guidance, "guidance_basis": guidance_basis,
                         "guidance_items": guidance_items if kind == "warning_sign" else [], "urgency_in_source": urgency_from_heading(heading, statements if kind == "warning_sign" else [text]),
                         "perspective": "first_person" if FIRST_PERSON_RE.match(text) else ("third_person" if THIRD_PERSON_RE.match(text) else "neutral"),
                         "verification_status": "needs_review"}
                entries.append(entry)
    return entries


def deduplicate(entries: list[dict]) -> tuple[list[dict], list[dict]]:
    """Exact duplicates (same wording, ignoring case/spacing) are merged into the first entry; every source stays listed in supporting_sources."""
    kept: dict[str, dict] = {}
    removed = []
    for e in entries:
        key = dedupe_key(e["warning_sign"]) + "|" + e["entry_type"]
        src = {"source": e["source"], "source_title": e["source_title"], "source_url": e["source_url"], "source_record_id": e["source_record_id"]}
        if key not in kept:
            e["supporting_sources"] = [src]
            kept[key] = e
        else:
            if src not in kept[key]["supporting_sources"]:
                kept[key]["supporting_sources"].append(src)
            removed.append({"warning_sign": e["warning_sign"], "merged_into_id": None, "key": key, "source": e["source"], "source_url": e["source_url"], "source_record_id": e["source_record_id"],
                            "reason": "exact duplicate wording; source kept in supporting_sources of the surviving entry"})
    out = list(kept.values())
    for i, e in enumerate(out, 1):
        e["id"] = f"ews-{i:04d}"
    ids = {k: v["id"] for k, v in kept.items()}
    for r in removed:
        r["merged_into_id"] = ids[r.pop("key")]
    return out, removed


def main() -> int:
    require_file(INPUT, "The Phase 1 emergency warning-sign file", "python scripts/data/collect_emergency_data.py")
    doc = json.loads(INPUT.read_text(encoding="utf-8"))
    records = doc["records"]
    if not records:
        raise ValueError("the emergency file has no records")
    report = Report("emergency", [INPUT], OUT_DIR)
    n_items = sum(len(r.get("warning_signs", [])) + len(r.get("emergency_statements", [])) for r in records)
    log.info("read %d page records holding %d signs/statements", len(records), n_items)

    entries = build_entries(records)
    report.step("flatten page records into one entry per warning sign or source statement (empty texts dropped)", n_items, len(entries), "wording standardised; original wording kept in warning_sign_original")
    entries, removed = deduplicate(entries)
    report.step("merge exact duplicate entries (sources kept in supporting_sources)", len(entries) + len(removed), len(entries), f"{len(removed)} merged")
    for e in entries:
        e["review_flags"] = flags_for(e)
        e["needs_review_reason"] = "; ".join(e["review_flags"]) if e["review_flags"] else "no clinician review yet (all entries)"

    cols_first = ["id", "warning_sign", "category", "guidance", "source", "source_url", "verification_status"]
    ordered = [{**{k: e[k] for k in cols_first}, **{k: v for k, v in e.items() if k not in cols_first}} for e in entries]
    out_doc = {"about": "Emergency warning-sign entries standardised from NHS, MedlinePlus and CDC pages (Phase 2). Wording is the sources'; nothing was added.",
               "disclaimer": "NOT clinically validated and no emergency rule is created here. Every entry is needs_review. Numbers inside the text belong to the source's country (NHS: UK 999/111; MedlinePlus, CDC: US 911).",
               "date_accessed": records[0]["date_accessed"], "entry_count": len(ordered), "entries": ordered}
    write_json(OUT_DIR / "emergency_warning_signs_clean.json", out_doc)
    write_jsonl(OUT_DIR / "emergency_warning_signs_clean.jsonl", ordered)
    flat = pd.DataFrame([{**{k: (json.dumps(v, ensure_ascii=False) if isinstance(v, (list, dict)) else v) for k, v in e.items()}} for e in ordered])
    write_csv(flat, OUT_DIR / "emergency_warning_signs_clean.csv")
    write_csv(pd.DataFrame(removed), OUT_DIR / "emergency_removed_duplicates.csv")
    report.output("clean entries (json; jsonl and csv hold the same entries)", OUT_DIR / "emergency_warning_signs_clean.json", len(ordered))
    report.output("merged duplicates", OUT_DIR / "emergency_removed_duplicates.csv", len(removed))

    flags = pd.Series([f for e in ordered for f in e["review_flags"]]).value_counts().to_dict()
    needs_attention = [e for e in ordered if set(e["review_flags"]) - {"uk_specific_numbers_or_services", "us_specific_numbers"}]
    write_csv(pd.DataFrame([{"id": e["id"], "warning_sign": e["warning_sign"], "category": e["category"], "source": e["source"], "source_url": e["source_url"], "review_flags": "; ".join(e["review_flags"])}
                            for e in needs_attention]), REPORTS / "manual_review_emergency.csv")
    report.quality(
        original_records=len(records), original_items=n_items, records_after_cleaning=len(ordered), duplicate_records_removed=len(removed),
        records_with_missing_values=sum(1 for e in ordered if not e["guidance"]), missing_values={"no_guidance": sum(1 for e in ordered if not e["guidance"])},
        invalid_records=sum(1 for e in ordered if "very_short_or_unclear" in e["review_flags"]), records_requiring_manual_review=len(needs_attention),
        all_entries_verification_status=pd.Series([e["verification_status"] for e in ordered]).value_counts().to_dict(),
        entry_type_distribution=pd.Series([e["entry_type"] for e in ordered]).value_counts().to_dict(), category_distribution=pd.Series([e["category"] for e in ordered]).value_counts().to_dict(),
        category_basis_distribution=pd.Series([e["category_basis"] for e in ordered]).value_counts().to_dict(), source_distribution=pd.Series([e["source"] for e in ordered]).value_counts().to_dict(),
        review_flag_distribution=flags, entries_with_several_supporting_sources=sum(1 for e in ordered if len(e["supporting_sources"]) > 1),
        entries_per_category_and_source=pd.crosstab(pd.Series([e["category"] for e in ordered], name="category"), pd.Series([e["source"] for e in ordered], name="source")).to_dict(),
        columns=sorted({k for e in ordered for k in e}),
        limitations=["No clinician has reviewed any entry: every entry is needs_review.",
                     "Coverage is uneven: heart, breathing and stroke have many entries; severe bleeding and unconsciousness come only from a few NHS emergency boxes and MedlinePlus sentences (the NHS first-aid pages are not reusable).",
                     "UK (999, 111, A&E) and US (911) numbers and services appear in the text: Indian numbers (112, 108) belong to a later phase.",
                     "Several entries are written from the reader's view ('you have chest pain') and some for a child or baby: they are kept as written and flagged.",
                     "Categories are keyword labels on the wording, not medical classifications; entries in category_from_page_topic or unassigned need a person to decide."])
    report.note("raw pages in data/raw/emergency and the Phase 1 file were not modified")
    report.save("preprocessing_emergency")
    log.info("emergency: %d items -> %d entries (%d merged); %d need attention beyond the UK/US-number flag", n_items, len(ordered), len(removed), len(needs_attention))
    return 0


if __name__ == "__main__":
    sys.exit(main())
