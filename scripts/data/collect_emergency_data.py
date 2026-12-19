"""Phase 1 (4/6): emergency warning-sign information from trusted sources, as JSON. No rule is invented here and nothing is clinically validated.

    python scripts/data/collect_emergency_data.py

What is collected, and how (every excerpt is copied word for word from the page; the script re-checks that each one occurs in the saved page text):

  NHS (Open Government Licence v3.0)   Each NHS page marks its emergency box in the HTML: a card headed "Immediate action required: Call 999 if:" whose list
        items are the warning signs, followed by an information box with the safety guidance ("Do not drive yourself to A&E ..."). They are read from the
        markup, not guessed. NOTE: the numbers in NHS text are UK numbers (999, 111); the project's regional numbers are a later-phase concern.
  MedlinePlus health topics (public domain)   the topic summary, from data/medical_documents/medlineplus_topics.jsonl (run collect_medical_data.py first):
        the sentences that give an emergency instruction ("call 911", "get help right away", "emergency") and the symptom list under "Symptoms ... include".
  CDC stroke signs page (US federal, public domain)   the F.A.S.T. lines and the "call 9-1-1" sentences.

The topic tags (cardiac, stroke, breathing, unconsciousness, severe_bleeding, ...) are my keyword labels on the copied text so that a later phase can find
"all the unconsciousness signs"; they are labels, not medical statements, and a record can have several or none.

Gaps are reported, not filled: the NHS moved its first-aid pages (bleeding, CPR, unconscious person) to St John Ambulance, a charity whose text is
copyrighted, and MedlinePlus's bleeding and coma summaries give no emergency instruction. Where a topic has no source with an explicit instruction, the
output says so in "coverage".
Outputs: data/raw/emergency/<id>.txt (page text), data/processed/emergency_warning_signs.json, data/metadata/emergency_data.json
"""
import json
import re
import sys

from bs4 import BeautifulSoup

from phase1_common import DOCS, PROCESSED, RAW, polite_get, session, today, write_json, write_status

NHS_LICENSE = "Open Government Licence v3.0 (NHS website content); https://www.nhs.uk/our-policies/terms-and-conditions/"
MEDLINE_LICENSE = "Public domain (US federal government work); https://medlineplus.gov/about/using/usingcontent/"
CDC_LICENSE = "Public domain (US federal government work); https://www.cdc.gov/other/policies/index.html"
NHS_PAGES = [
    "conditions/heart-attack/", "symptoms/chest-pain/", "symptoms/shortness-of-breath/", "conditions/stroke/symptoms/", "conditions/anaphylaxis/", "conditions/sepsis/",
    "conditions/meningitis/", "conditions/poisoning/", "conditions/head-injury-and-concussion/", "conditions/burns-and-scalds/", "conditions/epilepsy/",
    "conditions/low-blood-sugar-hypoglycaemia/", "conditions/asthma/", "conditions/carbon-monoxide-poisoning/", "conditions/heat-exhaustion-heatstroke/",
    "conditions/nosebleed/", "conditions/pulmonary-embolism/", "conditions/appendicitis/", "conditions/dehydration/",
    "mental-health/feelings-symptoms-behaviours/behaviours/help-for-suicidal-thoughts/",
]
MEDLINE_TOPICS = ["Heart Attack", "Sudden Cardiac Arrest", "Stroke", "Ischemic Stroke", "Hemorrhagic Stroke", "Breathing Problems", "Bleeding", "Coma", "Fainting", "Choking",
                  "Seizures", "Shock", "Poisoning", "Anaphylaxis", "Burns", "Head Injuries", "Heat Illness", "Drowning", "Meningitis", "Sepsis", "Suicide", "Opioid Overdose",
                  "First Aid", "Emergency Medical Services"]
CDC_PAGES = {"https://www.cdc.gov/stroke/signs-symptoms/index.html": "Stroke Signs and Symptoms"}
TAGS = {   # keyword labels applied to the COPIED text
    "cardiac": r"chest|heart|cardiac|angina",
    "stroke": r"stroke|face (?:has )?droop|slurred|arm weakness|F\.?A\.?S\.?T|numbness or weakness",
    "breathing": r"breath|gasping|wheez|choking|airway",
    "unconsciousness": r"unconscious|passed out|not responding|unresponsive|collapse|faint|coma\b|lose consciousness|loss of consciousness|blackout",
    "severe_bleeding": r"bleed|blood that|vomiting blood|coughing up blood|haemorrhage|hemorrhage",
    "seizure": r"seizure|fit\b|fits\b|convuls",
    "allergy": r"anaphyla|allergic reaction|swelling of (?:the )?(?:throat|tongue|face|lips)",
    "poisoning": r"poison|overdose|swallow(?:ed)? (?:a |some )?(?:chemical|medicine)",
    "burns": r"\bburn|scald",
    "head_injury": r"head injury|knocked out|skull",
    "sepsis_meningitis": r"sepsis|meningitis|stiff neck|non-blanching|rash that does not fade|glass test",
    "diabetic": r"hypo|blood sugar",
    "heat": r"heatstroke|heat exhaustion|hot,? dry skin",
    "mental_health_crisis": r"suicid|harm yourself|end your life|take your own life",
    "pregnancy": r"pregnan|baby.{0,20}movement",
}
CUE = re.compile(r"\b(?:911|9-1-1|999|112|emergency|right away|immediately|straight away|call)\b", re.I)


def norm(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def tags_for(texts: list[str]) -> list[str]:
    blob = " ".join(texts)
    return [t for t, pat in TAGS.items() if re.search(pat, blob, re.I)]


def sentences(text: str) -> list[str]:
    return [norm(x) for x in re.split(r"(?<=[.!?])\s+|\n+", text) if len(norm(x)) > 12]


def nhs_dates(html: str) -> dict:
    m = re.search(r'"lastReviewed":\s*\[\s*"([^"]+)"(?:\s*,\s*"([^"]+)")?', html)
    d = re.search(r'"dateModified":\s*"([^"]+)"', html)
    return {"date_reviewed": m.group(1) if m else None, "next_review_due": m.group(2) if m and m.group(2) else None, "date_updated": d.group(1) if d else None}


def nhs_records(s, raw_dir) -> tuple[list[dict], list[dict]]:
    records, notes = [], []
    for path in NHS_PAGES:
        url = f"https://www.nhs.uk/{path}"
        try:
            r = polite_get(s, url, delay=1.2, retries=1)
        except Exception as e:  # noqa: BLE001
            notes.append({"source": "NHS", "url": url, "result": f"not collected: {type(e).__name__}"})
            continue
        soup = BeautifulSoup(r.text, "html.parser")
        title = norm(soup.h1.get_text()) if soup.h1 else path
        page_text = norm(soup.get_text(" "))
        cards = soup.select("div.nhsuk-card--care--emergency")
        if not cards:
            notes.append({"source": "NHS", "url": r.url, "result": "page fetched, no 'Immediate action required' box on it"})
            continue
        slug = re.sub(r"[^a-z0-9]+", "-", path.strip("/").lower()).strip("-")
        (raw_dir / f"nhs-{slug}.txt").write_text(page_text, encoding="utf-8")
        for i, card in enumerate(cards, 1):
            heading = norm((card.select_one(".nhsuk-card__heading") or card).get_text(" ")).replace("Immediate action required:", "").strip()
            signs = [norm(li.get_text(" ")) for li in card.select("li")]
            guidance, sib = [], card.find_parent("section") or card
            for box in sib.select("div.nhsuk-inset-text"):
                guidance += [norm(p.get_text(" ")) for p in box.select("p")] or [norm(box.get_text(" ")).replace("Information:", "").strip()]
            records.append({
                "id": f"nhs-{slug}-{i}", "source": "NHS", "source_title": title, "source_url": r.url, "license": NHS_LICENSE,
                "date_accessed": today(), "page_dates": nhs_dates(r.text), "extraction": "html emergency card (nhsuk-card--care--emergency), verbatim",
                "action_heading": heading, "warning_signs": signs, "safety_guidance": [g for g in guidance if g], "emergency_statements": [],
                "topic_tags": tags_for(signs + [title]), "raw_text_file": f"data/raw/emergency/nhs-{slug}.txt",
            })
    return records, notes


def medline_records(raw_dir) -> tuple[list[dict], list[dict]]:
    path = DOCS / "medlineplus_topics.jsonl"
    if not path.exists():
        return [], [{"source": "MedlinePlus", "result": "not collected: run scripts/data/collect_medical_data.py --only medlineplus first"}]
    docs = {d["title"]: d for d in map(json.loads, path.read_text(encoding="utf-8").splitlines())}
    records, notes = [], []
    for title in MEDLINE_TOPICS:
        d = docs.get(title)
        if not d:
            notes.append({"source": "MedlinePlus", "topic": title, "result": "topic not found in the MedlinePlus download"})
            continue
        text = d["text"]
        statements = [x for x in sentences(text) if CUE.search(x) and not x.startswith("NIH")]
        symptoms = []
        lines = text.split("\n")
        for i, ln in enumerate(lines):
            if re.match(r"^\s*(?:Symptoms|Signs|Warning signs)[^:]{0,60}(?:include|are|may be)[^:]{0,20}:?\s*$", ln, re.I):
                j = i + 1
                while j < len(lines) and lines[j].lstrip().startswith("- "):
                    symptoms.append(norm(lines[j].lstrip()[2:]))
                    j += 1
        if not statements and not symptoms:
            notes.append({"source": "MedlinePlus", "topic": title, "url": d["url"], "result": "no emergency instruction and no symptom list in the topic summary (nothing recorded)"})
            continue
        slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")
        (raw_dir / f"medlineplus-{slug}.txt").write_text(text, encoding="utf-8")
        records.append({
            "id": f"medlineplus-{slug}", "source": "MedlinePlus", "source_title": title, "source_url": d["url"], "license": MEDLINE_LICENSE, "date_accessed": today(),
            "page_dates": {"date_created": d.get("date_created"), "dataset_version": d.get("dataset_version")},
            "extraction": "sentences with an emergency cue and the symptom list, verbatim from the topic summary", "action_heading": None,
            "warning_signs": symptoms, "safety_guidance": [], "emergency_statements": statements, "topic_tags": tags_for(symptoms + statements + [title]),
            "raw_text_file": f"data/raw/emergency/medlineplus-{slug}.txt",
        })
    return records, notes


def cdc_records(s, raw_dir) -> tuple[list[dict], list[dict]]:
    records, notes = [], []
    for url, title in CDC_PAGES.items():
        try:
            r = polite_get(s, url, delay=1.2, retries=1)
        except Exception as e:  # noqa: BLE001
            notes.append({"source": "CDC", "url": url, "result": f"not collected: {type(e).__name__}"})
            continue
        soup = BeautifulSoup(r.text, "html.parser")
        for t in soup(["script", "style", "nav", "footer", "header", "aside", "form"]):
            t.decompose()
        main = soup.select_one("main") or soup.body
        lines = [norm(e.get_text(" ")) for e in main.find_all(["p", "li", "h2", "h3"])]
        text = "\n".join(lines)
        fast = [x for x in lines if re.match(r"^[FAST]\s*[—-]", x)]
        statements = [x for x in sentences(text) if re.search(r"\b(?:911|9-1-1)\b", x)]
        if not (fast or statements):
            notes.append({"source": "CDC", "url": url, "result": "page fetched but no F.A.S.T. lines or emergency call sentences found"})
            continue
        (raw_dir / "cdc-stroke-signs.txt").write_text(text, encoding="utf-8")
        records.append({"id": "cdc-stroke-signs", "source": "CDC", "source_title": title, "source_url": url, "license": CDC_LICENSE, "date_accessed": today(),
                        "page_dates": {}, "extraction": "F.A.S.T. lines and call-9-1-1 sentences, verbatim", "action_heading": None, "warning_signs": fast,
                        "safety_guidance": [], "emergency_statements": list(dict.fromkeys(statements)), "topic_tags": tags_for(fast + statements + [title]),
                        "raw_text_file": "data/raw/emergency/cdc-stroke-signs.txt"})
    return records, notes


def verify(records: list[dict]) -> None:
    """Every excerpt must occur word for word in the saved page text. A record that fails is dropped from the output and reported."""
    for rec in records:
        raw = norm((RAW.parent.parent / rec["raw_text_file"]).read_text(encoding="utf-8"))
        excerpts = rec["warning_signs"] + rec["safety_guidance"] + rec["emergency_statements"] + ([rec["action_heading"]] if rec["action_heading"] else [])
        rec["verbatim_verified"] = all(norm(x) in raw for x in excerpts)


def main() -> int:
    raw_dir = RAW / "emergency"
    raw_dir.mkdir(parents=True, exist_ok=True)
    s = session()
    nhs, nhs_notes = nhs_records(s, raw_dir)
    med, med_notes = medline_records(raw_dir)
    cdc, cdc_notes = cdc_records(s, raw_dir)
    records = nhs + med + cdc
    verify(records)
    bad = [r["id"] for r in records if not r["verbatim_verified"]]
    records = [r for r in records if r["verbatim_verified"]]
    coverage = {}
    for tag in TAGS:
        hits = [r for r in records if tag in r["topic_tags"]]
        coverage[tag] = {"records": len(hits), "with_action_text": sum(1 for r in hits if r["safety_guidance"] or r["emergency_statements"] or r["action_heading"]),
                         "sources": sorted({r["source"] for r in hits})}
    doc = {
        "about": "Emergency warning-sign information copied word for word from NHS, MedlinePlus and CDC pages, for the later rule-based emergency detector.",
        "disclaimer": "NOT clinically validated. No warning sign or rule here was invented by this project; topic_tags are keyword labels on the copied text. "
                      "Emergency numbers inside the text belong to the source's country (NHS: UK 999/111; MedlinePlus and CDC: US 911). Use only with a medical disclaimer.",
        "date_accessed": today(), "record_count": len(records), "coverage_by_topic": coverage, "records": records,
    }
    write_json(PROCESSED / "emergency_warning_signs.json", doc)
    write_status("emergency_data", records=len(records), by_source={k: sum(1 for r in records if r["source"] == k) for k in ("NHS", "MedlinePlus", "CDC")},
                 failed_verbatim_check=bad, not_collected_or_empty=nhs_notes + med_notes + cdc_notes, coverage_by_topic=coverage,
                 gaps="no source with an explicit call-for-help instruction for a person who is unconscious or has severe uncontrolled bleeding other than the 'passed out' and "
                      "'bleeding' items inside NHS emergency boxes; NHS first-aid pages moved to St John Ambulance (copyrighted); see coverage_by_topic")
    print(f"{len(records)} records ({len(nhs)} NHS, {len(med)} MedlinePlus, {len(cdc)} CDC); verbatim check failed for {len(bad)}")
    for tag, c in coverage.items():
        print(f"  {tag:<22} {c['records']:>2} records, {c['with_action_text']:>2} with a call instruction  {c['sources']}")
    for n in nhs_notes + med_notes + cdc_notes:
        print("  note:", n)
    return 0


if __name__ == "__main__":
    sys.exit(main())
