"""Phase 1 (5/6): hospital information for India.

    python scripts/data/collect_hospital_data.py                    # OpenStreetMap (Overpass), every state and union territory; resumable
    python scripts/data/collect_hospital_data.py --states IN-GA IN-KA
    python scripts/data/collect_hospital_data.py --source datagov   # data.gov.in (needs DATA_GOV_IN_API_KEY and a resource id: see below)
    python scripts/data/collect_hospital_data.py --source abdm      # explains why the ABDM Health Facility Registry is not collected

Sources and what became of each (the honest status is also written to data/metadata/hospital_data.json):

  OpenStreetMap via the Overpass API   COLLECTED. Every element tagged amenity=hospital inside each state's boundary, one request per state, 20 s apart (the public
        Overpass servers are shared: be gentle; set OVERPASS_URL to your own mirror to go faster). Licence: ODbL 1.0, attribution "(c) OpenStreetMap contributors"
        and share-alike for derived databases. Raw answers are kept in data/raw/hospitals/overpass_<state>.json, the merged table in
        data/processed/hospitals_osm_india.csv.
  data.gov.in (Open Government Data Platform India)   NOT COLLECTED unless you supply a key. The API needs a free personal key (register at https://www.data.gov.in);
        put it in the DATA_GOV_IN_API_KEY environment variable and pass the catalogue resource id with --resource. This path is written from the platform's
        documented resource API and has NOT been run (no key here); treat its first run as a test.
  ABDM Health Facility Registry (https://facility.abdm.gov.in)   NOT COLLECTED. It is a registration and search system; bulk download is not offered publicly.
        Access is through ABDM's partner programme (sandbox then production credentials). Scraping it would break its terms and is not done.

Fields kept (missing ones stay empty; nothing is invented or guessed):
  hospital_id (osm type + id), name, address (from addr:* tags), state, district, postcode, latitude, longitude, phone, category (operator:type, when tagged),
  facility_class (the healthcare=* tag), specialties (healthcare:speciality), emergency_department (the "emergency" tag when it is exactly yes or no, otherwise empty;
  the tag is sometimes misused, for example emergency=ambulance_station or a phone number, so the raw value is kept in emergency_tag_raw), website, opening_hours,
  operator, source, source_license, last_verified_date (ONLY when a mapper wrote a check_date tag), osm_last_edit (when the object was last edited: NOT a verification).
A listing here does not confirm that a hospital is open, has an emergency department, or has any doctor available now.
"""
import argparse
import csv
import json
import os
import sys
import time

import requests

from phase1_common import PROCESSED, RAW, ROOT, USER_AGENT, session, today, write_status

OVERPASS = os.getenv("OVERPASS_URL", "https://overpass-api.de/api/interpreter")
OUT_DIR = RAW / "hospitals"
CSV_PATH = PROCESSED / "hospitals_osm_india.csv"
STATES = {   # ISO 3166-2 code -> name; a few states changed code, the alternatives are tried when the first finds no boundary
    "IN-AN": "Andaman and Nicobar Islands", "IN-AP": "Andhra Pradesh", "IN-AR": "Arunachal Pradesh", "IN-AS": "Assam", "IN-BR": "Bihar", "IN-CH": "Chandigarh",
    "IN-CG": "Chhattisgarh", "IN-DH": "Dadra and Nagar Haveli and Daman and Diu", "IN-DL": "Delhi", "IN-GA": "Goa", "IN-GJ": "Gujarat", "IN-HR": "Haryana",
    "IN-HP": "Himachal Pradesh", "IN-JK": "Jammu and Kashmir", "IN-JH": "Jharkhand", "IN-KA": "Karnataka", "IN-KL": "Kerala", "IN-LA": "Ladakh", "IN-LD": "Lakshadweep",
    "IN-MP": "Madhya Pradesh", "IN-MH": "Maharashtra", "IN-MN": "Manipur", "IN-ML": "Meghalaya", "IN-MZ": "Mizoram", "IN-NL": "Nagaland", "IN-OD": "Odisha",
    "IN-PY": "Puducherry", "IN-PB": "Punjab", "IN-RJ": "Rajasthan", "IN-SK": "Sikkim", "IN-TN": "Tamil Nadu", "IN-TG": "Telangana", "IN-TR": "Tripura",
    "IN-UP": "Uttar Pradesh", "IN-UK": "Uttarakhand", "IN-WB": "West Bengal",
}
ALTERNATIVE_CODES = {"IN-CG": ["IN-CT"], "IN-OD": ["IN-OR"], "IN-TG": ["IN-TS"], "IN-UK": ["IN-UT", "IN-UA"]}
COLUMNS = ["hospital_id", "name", "address", "state", "district", "postcode", "latitude", "longitude", "phone", "category", "facility_class", "specialties",
           "emergency_department", "emergency_tag_raw", "website", "opening_hours", "operator", "source", "source_license", "last_verified_date", "osm_last_edit", "collected_at"]
LICENSE = "ODbL 1.0 - (c) OpenStreetMap contributors"


def query(code: str) -> str:
    return f'[out:json][timeout:180];area["ISO3166-2"="{code}"]->.a;nwr["amenity"="hospital"](area.a);out center meta;'


def fetch_state(code: str) -> tuple[dict | None, str]:
    """One Overpass request with backoff on 429 / 504 (the server is busy). Returns (json, note)."""
    for attempt in range(4):
        try:
            r = requests.post(OVERPASS, data={"data": query(code)}, headers={"User-Agent": USER_AGENT, "Accept": "application/json"}, timeout=240)
        except requests.RequestException as e:
            time.sleep(30 * (attempt + 1))
            note = f"{type(e).__name__}"
            continue
        if r.status_code == 200:
            return r.json(), "ok"
        note = f"HTTP {r.status_code}"
        if r.status_code in (429, 504, 502, 503):
            time.sleep(45 * (attempt + 1))
            continue
        break
    return None, note


def address_of(tags: dict) -> str | None:
    if tags.get("addr:full"):
        return tags["addr:full"]
    parts = [tags.get(k) for k in ("addr:housenumber", "addr:street", "addr:suburb", "addr:subdistrict", "addr:city", "addr:district", "addr:state", "addr:postcode")]
    parts = [p for p in parts if p]
    return ", ".join(parts) if parts else None


def to_row(e: dict, collected: str) -> dict:
    t = e.get("tags", {})
    lat, lon = (e.get("lat"), e.get("lon")) if e["type"] == "node" else (e.get("center", {}).get("lat"), e.get("center", {}).get("lon"))
    return {
        "hospital_id": f"osm-{e['type']}-{e['id']}", "name": t.get("name") or t.get("name:en"), "address": address_of(t), "state": t.get("addr:state"),
        "district": t.get("addr:district"), "postcode": t.get("addr:postcode"), "latitude": lat, "longitude": lon,
        "phone": t.get("phone") or t.get("contact:phone") or t.get("contact:mobile"), "category": t.get("operator:type"), "facility_class": t.get("healthcare"),
        "specialties": t.get("healthcare:speciality"),
        "emergency_department": t.get("emergency") if t.get("emergency") in ("yes", "no") else None, "emergency_tag_raw": t.get("emergency"), "website": t.get("website") or t.get("contact:website"),
        "opening_hours": t.get("opening_hours"), "operator": t.get("operator"), "source": "OpenStreetMap via Overpass API", "source_license": LICENSE,
        "last_verified_date": t.get("check_date"), "osm_last_edit": e.get("timestamp"), "collected_at": collected,
    }


def collect_osm(states: list[str]) -> dict:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    report, fetched = {}, 0
    for code in states:
        path = OUT_DIR / f"overpass_{code}.json"
        if path.exists():
            report[code] = {"status": "already collected", "elements": len(json.loads(path.read_text(encoding="utf-8"))["elements"])}
            continue
        if fetched:
            time.sleep(20)
        data, note = fetch_state(code)
        tried = [code]
        for alt in ALTERNATIVE_CODES.get(code, []) if (data is not None and not data["elements"]) or data is None else []:
            time.sleep(20)
            data, note = fetch_state(alt)
            tried.append(alt)
            if data and data["elements"]:
                break
        fetched += 1
        if data is None:
            report[code] = {"status": "FAILED", "reason": note, "tried": tried}
            print(f"  {code} {STATES[code]}: FAILED ({note})")
            continue
        path.write_text(json.dumps({"query_codes": tried, "retrieved": today(), "osm_base": data.get("osm3s", {}), "elements": data["elements"]}, ensure_ascii=False), encoding="utf-8")
        report[code] = {"status": "collected", "elements": len(data["elements"]), "tried": tried}
        print(f"  {code} {STATES[code]}: {len(data['elements'])} hospitals")
    return report


def merge_csv() -> dict:
    rows, seen = [], set()
    collected = today()
    for path in sorted(OUT_DIR.glob("overpass_IN-*.json")):
        d = json.loads(path.read_text(encoding="utf-8"))
        for e in d["elements"]:
            row = to_row(e, d.get("retrieved", collected))
            if row["hospital_id"] in seen:
                continue
            seen.add(row["hospital_id"])
            rows.append(row)
    PROCESSED.mkdir(parents=True, exist_ok=True)
    with CSV_PATH.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS)
        w.writeheader()
        w.writerows(rows)
    return {"rows": len(rows), "output": str(CSV_PATH.relative_to(ROOT))}


def datagov(resource: str | None) -> dict:
    key = os.getenv("DATA_GOV_IN_API_KEY", "").strip()
    if not key:
        return {"status": "NOT COLLECTED", "reason": "data.gov.in needs a free personal API key; none is set in DATA_GOV_IN_API_KEY",
                "manual_instructions": "1) Register at https://www.data.gov.in and create an API key. 2) Search the catalogue for 'hospital' (for example the hospital directory "
                                       "published by the Ministry of Health) and note the dataset's resource id. 3) set DATA_GOV_IN_API_KEY, then run: "
                                       "python scripts/data/collect_hospital_data.py --source datagov --resource <id>. Alternatively download the CSV from the dataset page "
                                       "into data/raw/hospitals/datagov/ by hand and note its licence (most are under the Government Open Data License - India)."}
    if not resource:
        return {"status": "NOT COLLECTED", "reason": "a key is set but no --resource id was given"}
    s, rows, offset = session(), [], 0
    while True:
        r = s.get(f"https://api.data.gov.in/resource/{resource}", params={"api-key": key, "format": "json", "offset": offset, "limit": 500}, timeout=60)
        r.raise_for_status()
        page = r.json()
        batch = page.get("records", [])
        rows += batch
        if len(batch) < 500:
            break
        offset += 500
        time.sleep(2)
    out = OUT_DIR / "datagov"
    out.mkdir(parents=True, exist_ok=True)
    (out / f"{resource}.json").write_text(json.dumps({"retrieved": today(), "title": page.get("title"), "org": page.get("org"), "records": rows}, ensure_ascii=False), encoding="utf-8")
    return {"status": "collected (first run: verify the fields and the licence on the dataset page)", "records": len(rows), "resource": resource}


def abdm() -> dict:
    return {"status": "NOT COLLECTED", "reason": "the ABDM Health Facility Registry (https://facility.abdm.gov.in) offers registration and search for facilities, not a public bulk download or open API",
            "how_to_get_access": "apply for ABDM sandbox access as a software partner (https://sandbox.abdm.gov.in), then production credentials after the ABDM compliance review; "
                                 "the registry's facility search APIs are available to approved partners. Do not scrape the website."}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--source", choices=["osm", "datagov", "abdm", "all"], default="osm")
    ap.add_argument("--states", nargs="*", help="ISO codes, e.g. IN-GA IN-KA (default: all)")
    ap.add_argument("--resource", help="data.gov.in resource id")
    args = ap.parse_args()
    status = {}
    if args.source in ("osm", "all"):
        states = args.states or list(STATES)
        unknown = [c for c in states if c not in STATES]
        if unknown:
            sys.exit(f"unknown state code(s): {unknown}")
        per_state = collect_osm(states)
        status["openstreetmap"] = {"per_state": per_state, "merged": merge_csv(), "state_codes_with_no_hospitals_or_failed": [c for c, v in per_state.items() if v.get("status") == "FAILED" or not v.get("elements")]}
    if args.source in ("datagov", "all"):
        status["data_gov_in"] = datagov(args.resource)
    if args.source in ("abdm", "all"):
        status["abdm_hfr"] = abdm()
    write_status("hospital_data" if args.source == "all" else f"hospital_data_{args.source}", **status)
    for k, v in status.items():
        print(k, "->", v.get("status") or v.get("merged"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
