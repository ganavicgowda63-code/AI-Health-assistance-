"""Phase 2 (4/4): clean and standardise the hospital and healthcare-facility data collected in Phase 1.

    python scripts/data/preprocessing/preprocess_hospitals.py

Inputs (read only)
  data/raw/hospitals/overpass_IN-*.json                      OpenStreetMap, every object tagged amenity=hospital, one file per state / union territory
  data/raw/hospitals/kaggle_indian_medical_facility_dataset/geocode_health_centre.csv    Kaggle (CC0): 200,438 government facilities with coordinates
  data/raw/hospitals/kaggle_indian_medical_facility_dataset/nin-health-facilities.csv    Kaggle (CC0): 192,904 facilities, partly misaligned
NOT used, with the reason in the report: the anonymized Kaggle hospital table (no hospital names), the state-total tables (counts, not facilities), data.gov.in and ABDM (never collected).

Output  data/processed/hospitals/
          hospitals_clean.csv / .jsonl     hospital-level records in the standard structure (OSM hospitals + district, sub-district and community hospitals from the Kaggle lists)
          health_centres_clean.csv.gz      primary health centres and sub-centres (not hospitals) from the Kaggle geocoded list, cleaned the same way (gzip: 181,046 rows)
          hospitals_rejected.csv           every record removed, with its reason (no name, misaligned row, exact duplicate)
          hospitals_possible_duplicates.csv  records that may describe the same hospital (flagged, NOT removed)
          hospitals_manual_review.csv      records with a problem flag
Report  data/reports/preprocessing_hospitals.json

Principles
  * Nothing is invented. A missing phone, address, city, specialty or type stays null/unknown. Missing information is NOT treated as proof that a service does not exist.
  * Being listed does not mean a hospital has an emergency department: `emergency_service_in_source` is filled only where the source says exactly yes or no.
  * `hospital_type` comes only from what the source states (operator:type, or the operator's own name; the Kaggle lists say "Public"). Names like "Civil Hospital" are not used as proof.
  * `state` for OpenStreetMap is the administrative boundary the object was found inside (each file is one state query): reliable, and used because the address tag is often missing or
    misspelt (3,327 hospitals say "Maharastra"). The tag is kept in `state_tag_original`; a disagreement is flagged.
  * Coordinates are kept only when valid (numbers, inside the globe, inside India's bounding box, not swapped); otherwise they become null with a `location_status`.
  * Phone numbers are standardised to +91XXXXXXXXXX when they are complete; incomplete ones are not repaired (no STD code is guessed) and stay in `phone_original`.
  * Possible duplicates (same area, alike names) are flagged, never merged: two hospitals can share a building and a name.
  * Every record keeps its source, a link to the original object, the licence and its identifier. verification_status is "unverified" for every record.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from preprocessing.cleaners import clean_text  # noqa: E402
from preprocessing.common import PROCESSED, RAW, REPORTS, Report, get_logger, read_csv_text, records_of, require_columns, require_file, write_csv, write_jsonl  # noqa: E402
from preprocessing.geo import (canonical_state, check_coordinates, has_non_latin_letters, is_generic_name, map_hospital_type, name_key, possible_duplicate_groups,  # noqa: E402
                               standardize_name, standardize_phone, standardize_specialties, valid_pincode)

log = get_logger("preprocess_hospitals")
HOSP = RAW / "hospitals"
KAGGLE = HOSP / "kaggle_indian_medical_facility_dataset"
OUT_DIR = PROCESSED / "hospitals"
LICENSE_OSM = "ODbL 1.0 (c) OpenStreetMap contributors"
LICENSE_KAGGLE = "CC0 (Kaggle upload); origin may be GODL-India"

KAGGLE_LEVEL = {"dis_h": "District Hospital", "s_t_h": "Sub-District / Taluk Hospital", "chc": "Community Health Centre", "phc": "Primary Health Centre", "sub_cen": "Sub-Centre"}
HOSPITAL_LEVELS = {"dis_h", "s_t_h", "chc"}
PRIMARY_LEVELS = {"phc", "sub_cen"}
PLACEHOLDERS = {"na", "n/a", "nan", "none", "null", "nil", "-", "--", "?", "#n/a"}       # text that stands for "no value" in some sources


def nullify(series: pd.Series) -> pd.Series:
    """A placeholder such as 'NIL', 'NA' or 'none' is a missing value, not information: it becomes null (the source value stays in the *_original columns where one exists)."""
    return series.map(lambda v: None if v is None or (isinstance(v, str) and (v.strip() == "" or v.strip().lower() in PLACEHOLDERS)) else v)


PROBLEM_FLAGS = {"name_looks_like_placeholder", "generic_name", "location_not_valid", "phone_incomplete", "conflicting_facility_tags", "possible_duplicate", "state_tag_disagrees_with_boundary", "state_unresolved",
                 "postcode_invalid", "misaligned_source_row"}


# =============================================================================== loaders: each returns a DataFrame with the same raw-ish columns
def _s(v) -> str:
    return "" if v is None else str(v).strip()


def load_osm(report: Report) -> pd.DataFrame:
    from collect_hospital_data import STATES as CODE_TO_STATE   # ISO code -> state name used when the files were collected
    files = sorted(HOSP.glob("overpass_IN-*.json"))
    if not files:
        raise FileNotFoundError("no overpass_IN-*.json files in data/raw/hospitals; run python scripts/data/collect_hospital_data.py")
    rows, seen = [], set()
    for f in files:
        code = f.stem.replace("overpass_", "")
        state_query = canonical_state(CODE_TO_STATE.get(code, ""))
        for e in json.loads(f.read_text(encoding="utf-8"))["elements"]:
            sid = f"osm-{e['type']}-{e['id']}"
            if sid in seen:
                continue
            seen.add(sid)
            t = e.get("tags", {})
            lat, lon = (e.get("lat"), e.get("lon")) if e["type"] == "node" else (e.get("center", {}).get("lat"), e.get("center", {}).get("lon"))
            parts = [t.get(k) for k in ("addr:housenumber", "addr:street", "addr:suburb", "addr:subdistrict", "addr:city", "addr:town", "addr:village", "addr:district")]
            rows.append({"source": "OpenStreetMap", "source_id": sid, "source_url": f"https://www.openstreetmap.org/{e['type']}/{e['id']}", "license": LICENSE_OSM,
                         "name_raw": t.get("name") or t.get("name:en") or "", "address_raw": t.get("addr:full") or ", ".join(p for p in parts if p), "city_raw": t.get("addr:city") or t.get("addr:town") or t.get("addr:village") or "",
                         "district_raw": t.get("addr:district", ""), "state_tag": t.get("addr:state", ""), "state_query": state_query, "pincode_raw": t.get("addr:postcode", ""),
                         "phone_raw": t.get("phone") or t.get("contact:phone") or t.get("contact:mobile") or "", "operator_type": t.get("operator:type", ""), "operator": t.get("operator", ""),
                         "specialties_raw": t.get("healthcare:speciality", ""), "emergency_tag": t.get("emergency", ""), "facility_class_raw": t.get("healthcare", ""),
                         "website": t.get("website") or t.get("contact:website") or "", "opening_hours": t.get("opening_hours", ""), "check_date": t.get("check_date", ""), "source_edit": e.get("timestamp", ""),
                         "facility_level_raw": "", "locality_type": "", "lat_raw": lat, "lon_raw": lon, "source_row": sid})
    df = pd.DataFrame(rows)
    report.note(f"OpenStreetMap: {len(df):,} distinct objects read from {len(files)} state files")
    return df


def load_kaggle_geocode() -> pd.DataFrame:
    path = require_file(KAGGLE / "geocode_health_centre.csv", "Kaggle geocode_health_centre.csv", "python scripts/data/collect_kaggle_extra.py")
    d = read_csv_text(path)
    require_columns(d, ["State Name", "District Name", "Facility Type", "Facility Name", "Facility Address", "Latitude", "Longitude", "ActiveFlag_C", "Location Type", "Type Of Facility"], path.name)
    na = lambda v: "" if _s(v).upper() in ("NA", "N/A", "NULL", "NONE", "-") else _s(v)
    return pd.DataFrame({"source": "Kaggle chekoduadarsh/indian-medical-facility-dataset: geocode_health_centre.csv", "source_id": [f"kgl-geo-{i:06d}" for i in range(len(d))],
                         "source_url": "https://www.kaggle.com/datasets/chekoduadarsh/indian-medical-facility-dataset", "license": LICENSE_KAGGLE, "name_raw": d["Facility Name"].map(na),
                         "address_raw": d["Facility Address"].map(na), "city_raw": "", "district_raw": d["District Name"].map(na), "state_tag": d["State Name"].map(na), "state_query": None,
                         "pincode_raw": "", "phone_raw": "", "operator_type": d["Type Of Facility"].map(lambda v: "government" if _s(v).lower() == "public" else ""), "operator": "", "specialties_raw": "",
                         "emergency_tag": "", "facility_class_raw": "", "website": "", "opening_hours": "", "check_date": "", "source_edit": "", "facility_level_raw": d["Facility Type"].str.strip(),
                         "locality_type": d["Location Type"].map(lambda v: v if v in ("Rural", "Urban") else ""), "lat_raw": d["Latitude"], "lon_raw": d["Longitude"], "source_row": range(len(d)),
                         "row_aligned": d["ActiveFlag_C"].eq("Y") & d["Location Type"].isin(["Rural", "Urban"])})


def load_nin() -> pd.DataFrame:
    path = require_file(KAGGLE / "nin-health-facilities.csv", "Kaggle nin-health-facilities.csv", "python scripts/data/collect_kaggle_extra.py")
    d = read_csv_text(path)
    require_columns(d, ["Health Facility Name", "pincode", "latitude", "longitude", "Facility Type", "State_Name", "District_Name"], path.name)
    return pd.DataFrame({"source": "Kaggle chekoduadarsh/indian-medical-facility-dataset: nin-health-facilities.csv", "source_id": [f"kgl-nin-{i:06d}" for i in range(len(d))],
                         "source_url": "https://www.kaggle.com/datasets/chekoduadarsh/indian-medical-facility-dataset", "license": LICENSE_KAGGLE, "name_raw": d["Health Facility Name"].map(_s),
                         "address_raw": "", "city_raw": "", "district_raw": d["District_Name"].map(_s), "state_tag": d["State_Name"].map(_s), "state_query": None, "pincode_raw": d["pincode"].map(_s),
                         "phone_raw": "", "operator_type": "", "operator": "", "specialties_raw": "", "emergency_tag": "", "facility_class_raw": "", "website": "", "opening_hours": "", "check_date": "",
                         "source_edit": "", "facility_level_raw": d["Facility Type"].map(_s), "locality_type": "", "lat_raw": d["latitude"], "lon_raw": d["longitude"], "source_row": range(len(d)),
                         "row_aligned": d["State_Name"].map(canonical_state).notna()})


# =============================================================================== standardisation
def facility_tags_conflict(tag: str) -> bool:
    """An OSM object tagged amenity=hospital whose healthcare tag names something else (dentist, pharmacy, laboratory ...)."""
    toks = {t.strip().lower() for t in tag.split(";") if t.strip()}
    if not toks or "hospital" in toks:
        return False
    return not toks <= {"yes", "centre", "center", "rehabilitation", "hospice"}


def standardize(df: pd.DataFrame) -> pd.DataFrame:
    out = pd.DataFrame(index=df.index)
    out["hospital_id"], out["source"], out["source_url"], out["source_license"] = df["source_id"], df["source"], df["source_url"], df["license"]
    out["hospital_name_original"] = df["name_raw"]
    out["hospital_name"] = df["name_raw"].map(standardize_name)

    # state: OSM uses the boundary the object was found in; the Kaggle lists use their own state field
    tag_state = df["state_tag"].map(canonical_state)
    if "state_query" in df and df["state_query"].notna().any():
        out["state"], out["state_basis"] = df["state_query"], "osm_boundary_query"
        out["state_tag_original"] = df["state_tag"].replace("", None)
        disagree = tag_state.notna() & df["state_query"].notna() & (tag_state != df["state_query"])
    else:
        out["state"], out["state_basis"] = tag_state, "source_state_field"
        out["state_tag_original"] = df["state_tag"].replace("", None)
        disagree = pd.Series(False, index=df.index)
    out["state_basis"] = np.where(out["state"].isna(), "unresolved", out["state_basis"])

    out["district"] = nullify(df["district_raw"].map(clean_text))
    out["city"] = nullify(df["city_raw"].map(clean_text))
    out["address"] = nullify(df["address_raw"].map(clean_text))
    pin = df["pincode_raw"].map(valid_pincode)
    out["pincode"] = pin
    pin_invalid = df["pincode_raw"].map(_s).ne("") & pin.isna()

    ph = df["phone_raw"].map(standardize_phone)
    out["phone"] = ph.map(lambda x: x["primary"])
    out["phones_all"] = ph.map(lambda x: x["phones"])
    out["phone_original"] = df["phone_raw"].replace("", None)
    phone_incomplete = df["phone_raw"].map(_s).ne("") & ph.map(lambda x: bool(x["issues"]) and not x["phones"])

    typ = [map_hospital_type(a, b) for a, b in zip(df["operator_type"], df["operator"])]
    out["hospital_type"], out["hospital_type_basis"] = [t[0] for t in typ], [t[1] for t in typ]
    out["specialties"] = df["specialties_raw"].map(standardize_specialties)
    out["specialties_status"] = np.where(out["specialties"].map(len) > 0, "listed_in_source", "unknown")
    out["facility_class"] = df["facility_class_raw"].replace("", None)
    out["facility_level"] = df["facility_level_raw"].map(lambda v: KAGGLE_LEVEL.get(v, v) or None)
    out["locality_type"] = df["locality_type"].replace("", None)
    out["emergency_service_in_source"] = df["emergency_tag"].map(lambda v: v if v in ("yes", "no") else None)
    out["opening_hours"] = nullify(df["opening_hours"])
    out["website"] = nullify(df["website"])
    out["source_check_date"] = df["check_date"].replace("", None)
    out["source_last_edit"] = df["source_edit"].replace("", None)

    coords = [check_coordinates(a, b) for a, b in zip(df["lat_raw"], df["lon_raw"])]
    out["latitude"], out["longitude"], out["location_status"] = [c[0] for c in coords], [c[1] for c in coords], [c[2] for c in coords]
    out["latitude_original"], out["longitude_original"] = df["lat_raw"].map(_s).replace("", None), df["lon_raw"].map(_s).replace("", None)
    out["verification_status"] = "unverified"
    out["source_row"] = df["source_row"].astype(str)

    flags = []
    conflict = df["facility_class_raw"].map(facility_tags_conflict)
    misaligned = ~df["row_aligned"] if "row_aligned" in df else pd.Series(False, index=df.index)
    for i in df.index:
        f = []
        if is_generic_name(out.at[i, "hospital_name"]):
            f.append("generic_name")
        if out.at[i, "hospital_name"].strip().lower() in PLACEHOLDERS:
            f.append("name_looks_like_placeholder")                    # a name such as 'Nan' or 'NIL' may be a real place or a data-entry artefact: kept, flagged for a person
        if has_non_latin_letters(out.at[i, "hospital_name"]):
            f.append("name_in_non_latin_script")
        if out.at[i, "location_status"] != "valid":
            f.append("location_not_valid")
        if phone_incomplete.at[i]:
            f.append("phone_incomplete")
        if conflict.at[i]:
            f.append("conflicting_facility_tags")
        if disagree.at[i]:
            f.append("state_tag_disagrees_with_boundary")
        if out.at[i, "state_basis"] == "unresolved":
            f.append("state_unresolved")
        if pin_invalid.at[i]:
            f.append("postcode_invalid")
        if misaligned.at[i]:
            f.append("misaligned_source_row")
        flags.append(f)
    out["quality_flags"] = flags
    return out


def _filled(df: pd.DataFrame) -> pd.Series:
    cols = ["address", "city", "district", "phone", "pincode", "website", "opening_hours", "latitude"]
    return df[cols].notna().sum(axis=1) + df["specialties"].map(len).gt(0)


def dedupe_exact(df: pd.DataFrame, reason: str) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Exact duplicates = same normalised name AND same place (coordinates to 5 decimals, or the same state/district/address when there are none). The record with more filled fields
    is kept (ties: the first); the removed copies are returned with a reason and their ids/sources are written into the survivor's `also_found_in`."""
    d = df.copy()
    d["_nk"] = d["hospital_name"].map(name_key)
    d["_place"] = np.where(d["latitude"].notna(), d["latitude"].round(5).astype(str) + "," + d["longitude"].round(5).astype(str),
                           "no-coords|" + d["state"].fillna("") + "|" + d["district"].fillna("") + "|" + d["address"].fillna(""))
    d["_filled"] = _filled(d)
    d = d.sort_values(["_filled"], ascending=False, kind="stable")
    dup = d.duplicated(["_nk", "_place"], keep="first")
    removed = d[dup]
    kept = d[~dup].copy()
    if len(removed):
        also = removed.groupby(["_nk", "_place"]).apply(lambda g: "; ".join(f"{i} ({s})" for i, s in zip(g["hospital_id"], g["source"])), include_groups=False)
        kept["also_found_in"] = [also.get((a, b)) for a, b in zip(kept["_nk"], kept["_place"])]
    else:
        kept["also_found_in"] = None
    rej = removed[["hospital_id", "source", "hospital_name_original", "source_row"]].assign(reason=reason)
    return kept.drop(columns=["_nk", "_place", "_filled"]).sort_values("hospital_id", kind="stable"), rej


def reject_and_dedupe(std: pd.DataFrame, raw: pd.DataFrame, report: Report, label: str) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Returns (kept, rejected). Rejected: no usable name, a misaligned source row, or an exact duplicate (same name and same place; the record with more filled fields is kept)."""
    n0 = len(std)
    rejected = []

    def reject(mask: pd.Series, reason: str):
        if mask.any():
            r = std[mask][["hospital_id", "source", "hospital_name_original", "source_row"]].copy()
            r["reason"] = reason
            rejected.append(r)
    short = std["hospital_name"].str.len().lt(2)
    reject(short, "no usable name (empty or a single character): not enough to identify a facility")
    mis = std["quality_flags"].map(lambda f: "misaligned_source_row" in f) & ~short
    reject(mis, "misaligned source row (the columns of this row are shifted, so its values cannot be trusted)")
    keep, dups = dedupe_exact(std[~short & ~mis], "exact duplicate (same name and same place); the record with more filled fields was kept")
    if len(dups):
        rejected.append(dups)
    rej = pd.concat(rejected) if rejected else pd.DataFrame(columns=["hospital_id", "source", "hospital_name_original", "source_row", "reason"])
    report.step(f"{label}: remove records without a usable name", n0, n0 - int(short.sum()))
    report.step(f"{label}: remove misaligned source rows", n0 - int(short.sum()), n0 - int(short.sum()) - int(mis.sum()))
    report.step(f"{label}: remove exact duplicates (same name, same place)", len(std) - int(short.sum()) - int(mis.sum()), len(keep), f"{len(dups)} removed")
    return keep, rej


def main() -> int:
    inputs = sorted(HOSP.glob("overpass_IN-*.json"))[:1] + [KAGGLE / "geocode_health_centre.csv", KAGGLE / "nin-health-facilities.csv"]
    report = Report("hospitals", inputs, OUT_DIR)

    osm = load_osm(report)
    geo = load_kaggle_geocode()
    nin = load_nin()
    log.info("read: OSM %s, Kaggle geocode %s, Kaggle NIN %s rows", f"{len(osm):,}", f"{len(geo):,}", f"{len(nin):,}")

    # which rows are hospital-level, which are primary-care centres
    geo_level = geo["facility_level_raw"]
    nin_hosp = nin["facility_level_raw"].str.contains("hospital", case=False)
    parts = {"osm": osm, "kaggle_geocode_hospital_level": geo[geo_level.isin(HOSPITAL_LEVELS)], "kaggle_nin_hospital_level": nin[nin_hosp]}
    primary = geo[geo_level.isin(PRIMARY_LEVELS)]
    other_geo = geo[~geo_level.isin(HOSPITAL_LEVELS | PRIMARY_LEVELS)]
    skipped_nin = nin[~nin_hosp]

    kept_parts, rejected_parts, source_counts = [], [], {}
    for name, raw in parts.items():
        std = standardize(raw)
        kept, rej = reject_and_dedupe(std, raw, report, name)
        kept_parts.append(kept)
        rejected_parts.append(rej)
        source_counts[name] = {"read": len(raw), "kept": len(kept), "rejected": len(rej), "rejected_by_reason": rej["reason"].value_counts().to_dict()}
        log.info("%s: %s read -> %s kept (%s rejected)", name, f"{len(raw):,}", f"{len(kept):,}", f"{len(rej):,}")
    hospitals = pd.concat(kept_parts, ignore_index=True)
    n_before_cross = len(hospitals)
    hospitals, cross_rej = dedupe_exact(hospitals, "exact duplicate across sources (same name and same place in another source); kept the record with more fields, the other source is in also_found_in")
    hospitals = hospitals.reset_index(drop=True)
    report.step("all sources joined: remove exact duplicates across sources (same name, same place)", n_before_cross, len(hospitals), f"{len(cross_rej)} removed; the other source stays in also_found_in")
    rejected_parts.append(cross_rej)
    log.info("exact duplicates across sources removed: %d", len(cross_rej))

    # possible duplicates (flag only)
    mask = hospitals["latitude"].notna()
    items = [(int(i), name_key(n), float(a), float(b)) for i, n, a, b in zip(hospitals.index[mask], hospitals.loc[mask, "hospital_name"], hospitals.loc[mask, "latitude"], hospitals.loc[mask, "longitude"])]
    groups = possible_duplicate_groups(items)
    hospitals["possible_duplicate_group"] = hospitals.index.map(lambda i: f"pd-{groups[i]:05d}" if i in groups else None)
    hospitals["quality_flags"] = [f + (["possible_duplicate"] if pd.notna(g) else []) for f, g in zip(hospitals["quality_flags"], hospitals["possible_duplicate_group"])]
    hospitals["needs_manual_review"] = hospitals["quality_flags"].map(lambda f: bool(set(f) & PROBLEM_FLAGS))
    cross_source = int(hospitals[hospitals["possible_duplicate_group"].notna()].groupby("possible_duplicate_group")["source"].nunique().gt(1).sum())
    log.info("possible duplicate groups: %d (%d records)", len(set(groups.values())), len(groups))

    # primary-care centres: same cleaning, exact duplicates only
    prim_std = standardize(primary)
    prim_kept, prim_rej = reject_and_dedupe(prim_std, primary, report, "kaggle primary health centres and sub-centres")
    prim_kept["needs_manual_review"] = prim_kept["quality_flags"].map(lambda f: bool(set(f) & PROBLEM_FLAGS))

    cols_main = ["hospital_id", "hospital_name", "hospital_type", "address", "city", "state", "latitude", "longitude", "phone", "specialties", "source", "source_url", "verification_status"]
    extra = [c for c in hospitals.columns if c not in cols_main]
    hospitals = hospitals[cols_main + extra].sort_values("hospital_id", kind="stable").reset_index(drop=True)
    rejected = pd.concat(rejected_parts + [prim_rej], ignore_index=True)

    def csv_ready(df: pd.DataFrame) -> pd.DataFrame:
        d = df.copy()
        for c in d.columns:
            if d[c].map(lambda v: isinstance(v, list)).any():
                d[c] = d[c].map(lambda v: json.dumps(v, ensure_ascii=False) if isinstance(v, list) else v)
        return d

    write_csv(csv_ready(hospitals), OUT_DIR / "hospitals_clean.csv")
    # JSONL: the standard keys are always present (null when unknown); optional keys are written only when they hold something (keeps the file half the size)
    always = {"quality_flags", "needs_manual_review", "location_status", "state_basis", "hospital_type_basis", "specialties_status", "hospital_name_original", "source_license", "source_row"}

    def compact(rec: dict) -> dict:
        return {k: v for k, v in rec.items() if k in cols_main or k in always or not (v is None or v == [] or v == "")}
    write_jsonl(OUT_DIR / "hospitals_clean.jsonl", (compact(r) for r in records_of(hospitals)))
    prim_cols = ["hospital_id", "hospital_name", "hospital_type", "address", "district", "state", "latitude", "longitude", "source", "source_url", "verification_status", "facility_level", "locality_type",
                 "location_status", "state_basis", "state_tag_original", "hospital_name_original", "latitude_original", "longitude_original", "source_row", "quality_flags", "needs_manual_review"]
    prim_out = prim_kept[prim_cols].sort_values("hospital_id", kind="stable")
    write_csv(csv_ready(prim_out), OUT_DIR / "health_centres_clean.csv.gz")
    write_csv(rejected, OUT_DIR / "hospitals_rejected.csv")
    dups = hospitals[hospitals["possible_duplicate_group"].notna()][["possible_duplicate_group", "hospital_id", "hospital_name", "state", "latitude", "longitude", "source", "source_url"]].sort_values(["possible_duplicate_group", "hospital_id"])
    write_csv(dups, OUT_DIR / "hospitals_possible_duplicates.csv")
    review = hospitals[hospitals["needs_manual_review"]][["hospital_id", "hospital_name", "state", "source", "source_url"]].assign(quality_flags=hospitals.loc[hospitals["needs_manual_review"], "quality_flags"].map(lambda f: "; ".join(f)))
    write_csv(review, OUT_DIR / "hospitals_manual_review.csv")
    write_csv(review, REPORTS / "manual_review_hospitals.csv")

    for label, path, rows in [("clean hospitals (csv; jsonl has the same rows)", OUT_DIR / "hospitals_clean.csv", len(hospitals)), ("primary health centres and sub-centres", OUT_DIR / "health_centres_clean.csv.gz", len(prim_out)),
                              ("rejected records with reasons", OUT_DIR / "hospitals_rejected.csv", len(rejected)), ("possible duplicates (flagged only)", OUT_DIR / "hospitals_possible_duplicates.csv", len(dups)),
                              ("records needing manual review", OUT_DIR / "hospitals_manual_review.csv", len(review))]:
        report.output(label, path, rows)

    h = hospitals
    flat_flags = pd.Series([f for fl in h["quality_flags"] for f in fl]).value_counts().to_dict()
    phone_raw_present = int(h["phone_original"].notna().sum())
    report.quality(
        original_records_hospital_level=int(sum(v["read"] for v in source_counts.values())), records_after_cleaning=len(h), duplicate_records_removed=int(sum(v["rejected_by_reason"].get(k, 0) for v in source_counts.values() for k in v["rejected_by_reason"] if "duplicate" in k)) + len(cross_rej),
        exact_duplicates_removed_across_sources=len(cross_rej), records_rejected_total=int(sum(v["rejected"] for v in source_counts.values())) + len(cross_rej), sources=source_counts,
        not_used={"kaggle_hospitals_in_india_anonymized": "no hospital names (ids like 'Hospital #0'): cannot identify a facility", "state_total_tables": "counts per state, not facilities",
                  "kaggle_geocode_other_rows": f"{len(other_geo):,} rows that are neither hospital-level nor primary-care types", "kaggle_nin_non_hospital_rows": f"{len(skipped_nin):,} NIN rows that are not hospital types (sub-centres, PHCs, dispensaries ...)",
                  "data_gov_in_and_abdm": "never collected in Phase 1 (login / partner access)"},
        primary_health_centres={"read": len(primary), "kept": len(prim_out), "rejected": len(prim_rej)},
        missing_values={c: int(h[c].isna().sum()) for c in ["address", "city", "district", "state", "pincode", "phone", "website", "opening_hours", "latitude"]},
        specialties_unknown=int((h["specialties_status"] == "unknown").sum()), records_with_missing_values=int(h[["address", "city", "phone", "latitude"]].isna().any(axis=1).sum()),
        invalid_records=int((h["location_status"] != "valid").sum()), location_status=h["location_status"].value_counts().to_dict(),
        records_requiring_manual_review=int(h["needs_manual_review"].sum()), quality_flag_counts=flat_flags, possible_duplicate_groups=len(set(groups.values())), records_in_possible_duplicate_groups=len(groups), possible_duplicate_groups_across_sources=cross_source,
        hospital_type_distribution=h["hospital_type"].value_counts().to_dict(), hospital_type_basis=h["hospital_type_basis"].value_counts().to_dict(), state_distribution=h["state"].fillna("(unresolved)").value_counts().to_dict(),
        state_basis=h["state_basis"].value_counts().to_dict(), phones={"records_with_a_phone_in_source": phone_raw_present, "standardised_valid": int(h["phone"].notna().sum()), "incomplete_not_repaired": int(h["quality_flags"].map(lambda f: "phone_incomplete" in f).sum()),
                                                                     "records_with_several_numbers": int(h["phones_all"].map(len).gt(1).sum())},
        emergency_service_in_source=h["emergency_service_in_source"].fillna("unknown").value_counts().to_dict(), source_distribution=h["source"].value_counts().to_dict(),
        specialty_top=pd.Series([s for sp in h["specialties"] for s in sp]).value_counts().head(15).to_dict(), columns={c: str(t) for c, t in h.dtypes.items()},
        limitations=["OpenStreetMap is volunteer data: coverage and accuracy differ between states, some objects tagged as hospitals are clinics, dentists or pharmacies (flagged conflicting_facility_tags).",
                     "Most records have no phone, no specialty list, no hospital type and no opening hours in the source; they are null/unknown, not 'none'. A listing says nothing about emergency services or doctors being available.",
                     "'hospital_type' is known only where the source states an operator; for most records it is Unknown.",
                     "The Kaggle lists are government facilities only (no private hospitals), have no phone or emergency flag, give a facility name that is often just the locality, and part of their coordinates were invalid and are null.",
                     "Possible duplicates are flagged, not merged: the same hospital can appear as a point and as a building, or in two sources (OSM and Kaggle).",
                     "'Andhra Pradesh Old' in the Kaggle geocoded list is the pre-2014 undivided state; those records have no resolvable state."])
    report.note("raw files under data/raw/hospitals and the Phase 1 CSV were not modified")
    report.save("preprocessing_hospitals")
    log.info("hospitals: %s hospital-level records read -> %s kept; %s need manual review; %s possible-duplicate groups", f"{sum(v['read'] for v in source_counts.values()):,}", f"{len(h):,}", f"{int(h['needs_manual_review'].sum()):,}", len(set(groups.values())))
    return 0


if __name__ == "__main__":
    sys.exit(main())
