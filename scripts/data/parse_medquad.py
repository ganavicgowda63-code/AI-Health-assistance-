"""Phase 2: flatten the MedQuAD XML files into one CSV (raw, uncleaned).

Cleaning / dedup / missing-value handling happens in Phase 3.
Usage: python scripts/data/parse_medquad.py
"""
import csv
import xml.etree.ElementTree as ET
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from phase1_common import RAW, shown  # noqa: E402

SRC = RAW / "medquad" / "MedQuAD_repo"
OUT = RAW / "medquad" / "medquad_raw.csv"

FIELDS = ["doc_id", "source", "url", "focus", "qid", "qtype", "question", "answer"]


def main() -> None:
    rows, errors = [], 0
    for xml_file in sorted(SRC.rglob("*.xml")):
        try:
            doc = ET.parse(xml_file).getroot()
        except ET.ParseError:
            errors += 1
            continue
        focus = (doc.findtext("Focus") or "").strip()
        for qa in doc.iter("QAPair"):
            q, a = qa.find("Question"), qa.find("Answer")
            rows.append({
                "doc_id": doc.get("id", ""),
                "source": doc.get("source", ""),
                "url": doc.get("url", ""),
                "focus": focus,
                "qid": q.get("qid", "") if q is not None else "",
                "qtype": q.get("qtype", "") if q is not None else "",
                "question": (q.text or "") if q is not None else "",
                "answer": (a.text or "") if a is not None else "",
            })
    with OUT.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(rows)
    print(f"Wrote {len(rows)} QA pairs to {shown(OUT)} ({errors} unparsable files)")


if __name__ == "__main__":
    main()
