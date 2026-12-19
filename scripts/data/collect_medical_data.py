"""Phase 1 (2/6): trusted medical documents from MedlinePlus, WHO and NHS, with source URL, title and the dates the sites give.

    python scripts/data/collect_medical_data.py                # both
    python scripts/data/collect_medical_data.py --only medlineplus
    python scripts/data/collect_medical_data.py --only who_nhs

Output (data/medical_documents/), one JSON object per line:
  medlineplus_topics.jsonl   every English MedlinePlus health topic (NLM's official XML download, https://medlineplus.gov/xml.html)
  who_nhs_pages.jsonl        the WHO fact sheets and NHS condition pages chosen in an earlier phase (scripts/data/who_nhs_pages.py), re-fetched so
                             that each carries its page dates and retrieval date

Licences (checked against each site's own terms on the day of collection; recorded on every record):
  MedlinePlus health-topic summaries   public domain (works of the US federal government); the page says so at medlineplus.gov/about/using/usingcontent/
  WHO fact sheets                      CC BY-NC-SA 3.0 IGO: attribution, NON-COMMERCIAL, share-alike
  NHS website content                  Open Government Licence v3.0. Re-publishing requires the statement "Information from the NHS website is licensed
                                       under the Open Government Licence v3.0" and keeping the content up to date (re-fetch at least every 7 days)
Only the official bulk download (MedlinePlus) and individual public pages (about 1.5 s apart, generic User-Agent) are used. Dates are taken from what the
pages state (NHS: "lastReviewed"; WHO: "datePublished"/"dateModified"; MedlinePlus: "date-created"); where a page states none the field is left empty,
never guessed.
"""
import argparse
import hashlib
import io
import json
import re
import sys
import xml.etree.ElementTree as ET
import zipfile

from bs4 import BeautifulSoup

from who_nhs_pages import NHS, WHO, extract
from phase1_common import DOCS, polite_get, session, today, write_status

MEDLINE_LICENSE = "Public domain (US federal government work); see https://medlineplus.gov/about/using/usingcontent/"
WHO_LICENSE = "CC BY-NC-SA 3.0 IGO (non-commercial, share-alike); https://www.who.int/about/policies/publishing/copyright"
NHS_LICENSE = "Open Government Licence v3.0 (NHS website content); https://www.nhs.uk/our-policies/terms-and-conditions/"


def html_to_text(fragment: str) -> str:
    soup = BeautifulSoup(fragment, "html.parser")
    for li in soup.find_all("li"):
        li.insert_before("\n- ")
    for p in soup.find_all(["p", "h2", "h3", "ul", "ol"]):
        p.insert_after("\n")
    text = soup.get_text()
    text = re.sub(r"[ \t]+", " ", text)
    return re.sub(r"\n\s*\n+", "\n", text).strip()


def collect_medlineplus(s) -> dict:
    page = polite_get(s, "https://medlineplus.gov/xml.html").text
    links = re.findall(r"https://medlineplus\.gov/xml/mplus_topics_compressed_[\d-]+\.zip", page)
    if not links:
        raise RuntimeError("the MedlinePlus download link was not found on https://medlineplus.gov/xml.html (the page layout may have changed)")
    zip_url = links[0]
    blob = polite_get(s, zip_url, timeout=120).content
    with zipfile.ZipFile(io.BytesIO(blob)) as z:
        name = next(n for n in z.namelist() if n.endswith(".xml"))
        root = ET.fromstring(z.read(name))
    generated = root.get("date-generated", "")
    out, skipped = [], 0
    for t in root.findall("health-topic"):
        if t.get("language") != "English":
            skipped += 1
            continue
        summary = html_to_text(t.findtext("full-summary") or "")
        if not summary:
            skipped += 1
            continue
        out.append({
            "doc_id": f"medlineplus-{t.get('id')}", "source": "MedlinePlus", "title": t.get("title"), "url": t.get("url"), "text": summary,
            "short_description": t.get("meta-desc"), "also_called": [e.text for e in t.findall("also-called") if e.text],
            "groups": [g.text for g in t.findall("group") if g.text], "mesh_headings": [m.findtext("descriptor") for m in t.findall("mesh-heading")],
            "related_topics": [r.text for r in t.findall("related-topic") if r.text], "primary_institute": (t.findtext("primary-institute") or None),
            "date_created": t.get("date-created"), "date_updated": None, "dataset_version": f"MedlinePlus XML generated {generated}",
            "license": MEDLINE_LICENSE, "retrieved_date": today(), "language": "English",
        })
    path = DOCS / "medlineplus_topics.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in out), encoding="utf-8")
    print(f"MedlinePlus: {len(out)} English topics ({skipped} Spanish/empty skipped) from {zip_url}")
    return {"downloaded_from": zip_url, "xml_generated": generated, "english_topics_saved": len(out), "skipped_spanish_or_empty": skipped,
            "output": "data/medical_documents/medlineplus_topics.jsonl",
            "date_note": "MedlinePlus states only the date a topic was created, not when it was last updated; date_updated is therefore empty"}


def page_dates(source: str, html: str) -> dict:
    def first(pattern):
        m = re.search(pattern, html)
        return m.group(1) if m else None
    if source == "NHS":
        m = re.search(r'"lastReviewed":\s*\[\s*"([^"]+)"(?:\s*,\s*"([^"]+)")?', html)
        return {"date_published": None, "date_updated": first(r'"dateModified":\s*"([^"]+)"'),
                "date_reviewed": m.group(1) if m else None, "next_review_due": (m.group(2) if m else None)}
    return {"date_published": first(r'"datePublished":"([^"]+)"'), "date_updated": first(r'"dateModified":"([^"]+)"'), "date_reviewed": None, "next_review_due": None}


def collect_who_nhs(s) -> dict:
    jobs = [("WHO", f"https://www.who.int/news-room/fact-sheets/detail/{slug}", WHO_LICENSE, ["article", "main"]) for slug in sorted(WHO)]
    jobs += [("NHS", f"https://www.nhs.uk/conditions/{slug}/", NHS_LICENSE, ["main", "article"]) for slug in NHS]
    ok, failed, with_date = [], [], 0
    path = DOCS / "who_nhs_pages.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        for source, url, lic, selectors in jobs:
            try:
                r = polite_get(s, url, retries=1)
                title, text = extract(r.text, selectors)
                if len(text) < 500:
                    raise ValueError(f"too little text ({len(text)} characters)")
            except Exception as e:  # noqa: BLE001  a failed page is reported, never silently dropped or invented
                failed.append({"url": url, "reason": f"{type(e).__name__}: {str(e)[:120]}"})
                print(f"  FAILED {url}: {e}")
                continue
            dates = page_dates(source, r.text)
            with_date += any(dates[k] for k in ("date_published", "date_updated", "date_reviewed"))
            f.write(json.dumps({"doc_id": f"{source.lower()}-{hashlib.sha1(url.encode()).hexdigest()[:10]}", "source": source, "title": title, "url": url, "text": text,
                                **dates, "license": lic, "retrieved_date": today(), "language": "English",
                                "content_sha256": hashlib.sha256(text.encode()).hexdigest()}, ensure_ascii=False) + "\n")
            ok.append(url)
    print(f"WHO/NHS: {len(ok)} pages saved, {len(failed)} failed, {with_date} with at least one stated date")
    return {"attempted": len(jobs), "saved": len(ok), "pages_with_a_stated_date": with_date, "failed": failed, "output": "data/medical_documents/who_nhs_pages.jsonl",
            "nhs_licence_obligation": "attribution statement and refresh at least every 7 days if the content is republished"}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--only", choices=["medlineplus", "who_nhs"])
    args = ap.parse_args()
    s, status = session(), {}
    if args.only in (None, "medlineplus"):
        status["medlineplus"] = collect_medlineplus(s)
    if args.only in (None, "who_nhs"):
        status["who_nhs"] = collect_who_nhs(s)
    write_status("medical_documents" if not args.only else f"medical_documents_{args.only}", **status)
    return 0


if __name__ == "__main__":
    sys.exit(main())
