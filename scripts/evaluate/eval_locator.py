"""Phase 9 live check of the hospital locator against the real OpenStreetMap services.

Ground truth = famous public hospitals: we query ~150 m away from each and check that the right hospital is among the
nearest results. Also measures latency, how complete the data is (phone, address, emergency flag, opening hours), and
whether place-name / PIN-code geocoding lands in the right city. Only public landmark coordinates are sent: nothing about
any user. Usage: python scripts/evaluate/eval_locator.py
"""
import json
import re
import statistics as st
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from backend.app.core.config import get_settings  # noqa: E402
from backend.app.places.factory import get_locator  # noqa: E402
from backend.app.places import GeocodeError, haversine_km  # noqa: E402

# (city, landmark coordinates, regex that must match the name of one of the nearest results)
LANDMARKS = [
    ("Delhi", (28.5672, 77.2100), r"all india|aiims"),
    ("Bengaluru", (12.9631, 77.5744), r"victoria"),
    ("Mumbai", (19.0021, 72.8419), r"kem|king edward|seth g"),
    ("Chennai", (13.0817, 80.2756), r"rajiv gandhi|government general|\brggh\b"),
    ("Kolkata", (22.5394, 88.3423), r"sskm|seth sukhlal|post graduate|ipgmer"),
]
# (text typed by the user, region, a point that should be nearby, max km)
PLACES = [("Koramangala, Bengaluru", "IN", (12.9352, 77.6245), 3), ("560001", "IN", (12.9760, 77.5929), 6),
          ("Connaught Place, New Delhi", "IN", (28.6315, 77.2167), 3), ("Bandra West, Mumbai", "IN", (19.0596, 72.8295), 4)]

locator = get_locator()          # the same provider chain the assistant uses: Google Places if GOOGLE_MAPS_API_KEY is set, then OpenStreetMap
print("providers in use, in order:", [p.name for p in locator.providers], "| Google key set:", get_settings().has_maps_key, "\n")
rows, times, all_f = [], [], []
print("== A. nearest hospitals around famous hospitals (real map data)\n")
for city, (lat, lon), pattern in LANDMARKS:
    probe = (lat + 0.0012, lon + 0.0008)                                    # about 150 m away from the landmark
    t0 = time.time()
    res = locator.nearby(*probe, kind="hospital", limit=5, emergency=True, budget_s=40)
    dt = time.time() - t0
    times.append(dt)
    all_f += res.facilities
    names = [f.name for f in res.facilities]
    hit_rank = next((i + 1 for i, n in enumerate(names) if re.search(pattern, n, re.I)), None)
    rows.append({"city": city, "ok": res.ok, "provider": res.provider, "seconds": round(dt, 1), "n": len(res.facilities), "radius_m": res.radius_m,
                 "hit_rank": hit_rank, "error": res.error, "notes": res.notes, "top": [(f.name, round(f.distance_km, 2), f.direction) for f in res.facilities[:3]]})
    print(f"{city:<10} ok={res.ok}  via={res.provider or '-':<6} {dt:4.1f}s  radius={res.radius_m}m  results={len(res.facilities)}  expected hospital at rank {hit_rank}  {res.error}")
    for n in res.notes:
        print(f"           note: {n}")
    for f in res.facilities[:3]:
        print(f"           {f.distance_km:5.2f} km {f.direction:<2} {f.name[:48]:<48} er={f.emergency_dept} 24/7={f.is_24_7} open_now={f.open_now} phone={'yes' if f.phone else 'no'}")

ok_rows = [r for r in rows if r["ok"]]
frac = lambda pred: round(sum(1 for f in all_f if pred(f)) / max(len(all_f), 1), 2)
quality = {"facilities_checked": len(all_f), "have_phone": frac(lambda f: f.phone), "have_address": frac(lambda f: f.address),
           "have_opening_hours": frac(lambda f: f.opening_hours), "emergency_dept_known_yes": frac(lambda f: f.emergency_dept is True),
           "emergency_dept_unknown": frac(lambda f: f.emergency_dept is None), "open_24_7": frac(lambda f: f.is_24_7)}

print("\n== B. place names and PIN codes -> coordinates\n")
geo_rows = []
for text, region, expect, max_km in PLACES:
    try:
        g = locator.geocoder.search(text, region)
        d = haversine_km(g.lat, g.lon, *expect) if g else None
        good = bool(g) and d <= max_km
        geo_rows.append({"text": text, "found": bool(g), "km_from_expected": round(d, 1) if d is not None else None, "ok": good})
        print(f"{text:<28} -> {('%.4f, %.4f' % (g.lat, g.lon)) if g else 'not found':<20} {('%.1f km from expected' % d) if g else ''}  {'OK' if good else 'CHECK'}")
    except GeocodeError as e:
        geo_rows.append({"text": text, "found": False, "error": str(e), "ok": False})
        print(f"{text:<28} -> lookup failed: {e}")

summary = {"providers": [p.name for p in locator.providers], "answered_by": dict(__import__("collections").Counter(r["provider"] for r in rows if r["ok"])),
           "landmarks": len(rows), "queries_ok": len(ok_rows), "expected_hospital_in_top5": sum(1 for r in rows if r["hit_rank"]),
           "expected_hospital_rank1": sum(1 for r in rows if r["hit_rank"] == 1),
           "seconds_median": round(st.median(times), 1), "seconds_max": round(max(times), 1), "data_quality": quality,
           "geocoding_ok": f"{sum(1 for g in geo_rows if g['ok'])}/{len(geo_rows)}"}
print("\n" + json.dumps(summary, indent=2))
(ROOT / "evaluation" / "results" / "system" / "locator_eval.json").write_text(json.dumps({"summary": summary, "landmarks": rows, "geocoding": geo_rows}, indent=2), encoding="utf-8")
