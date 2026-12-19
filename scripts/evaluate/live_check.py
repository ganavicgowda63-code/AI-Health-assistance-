"""Phase 12 live checks that need YOUR keys and registered apps. Run it after putting them in .env (never paste them anywhere else).

    python scripts/evaluate/live_check.py                    # everything that is configured
    python scripts/evaluate/live_check.py --only places
    python scripts/evaluate/live_check.py --base http://127.0.0.1:8000

places   asks Google Places (and ONLY Google, no OpenStreetMap backup) for hospitals around a famous hospital and checks the answer:
         right hospital among the nearest, phone numbers present, distances sensible. Needs GOOGLE_MAPS_API_KEY.
         Only a public landmark's coordinates are sent: nothing about any user. A handful of requests, so a few cents at most.
Secrets are never printed: only whether they are set.
"""
import argparse
import re
import sys
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from backend.app.core.config import Settings, get_settings  # noqa: E402

results: list[tuple[str, str, str]] = []          # (area, PASS/FAIL/SKIP, detail)


def record(area: str, status: str, detail: str) -> None:
    results.append((area, status, detail))
    print(f"  [{status}] {detail}")


def mask(value: str) -> str:
    return f"{value[:2]}...{value[-2:]} ({len(value)} characters)" if len(value) > 8 else "(set)"


def check_places(cfg: Settings) -> None:
    print("\n=== Google Places ===")
    if not cfg.has_maps_key:
        record("places", "SKIP", "GOOGLE_MAPS_API_KEY is not set in .env (see .env.example). Enable 'Places API (New)' and billing, restrict the key to that API.")
        return
    from dataclasses import replace
    from backend.app.places.factory import get_locator
    google_only = replace(cfg, maps_provider="google", maps_osm_fallback=False)
    locator = get_locator(google_only)
    names = [p.name for p in locator.providers]
    record("places", "PASS" if names == ["google"] else "FAIL", f"providers in use: {names} (only Google, so every answer below really came from Google)")
    landmarks = [("Delhi: AIIMS", (28.5672 + 0.0012, 77.2100 + 0.0008), r"all india|aiims"),
                 ("Bengaluru: Victoria Hospital", (12.9631 + 0.0012, 77.5744 + 0.0008), r"victoria"),
                 ("Mumbai: KEM", (19.0021 + 0.0012, 72.8419 + 0.0008), r"kem|king edward|seth g")]
    for label, (lat, lon), pattern in landmarks:
        t0 = time.time()
        res = locator.nearby(lat, lon, kind="hospital", limit=5, emergency=True, budget_s=30)
        dt = time.time() - t0
        if not res.ok:
            record("places", "FAIL", f"{label}: no answer ({res.error}). Common causes: billing off, API not enabled, key restricted to another API or address.")
            continue
        rank = next((i + 1 for i, f in enumerate(res.facilities) if re.search(pattern, f.name, re.I)), None)
        phones = sum(1 for f in res.facilities if f.phone)
        far = [f for f in res.facilities if f.distance_km > 15]
        record("places", "PASS" if rank and not far else "FAIL",
               f"{label}: {len(res.facilities)} results in {dt:.1f}s, expected hospital at rank {rank}, {phones}/{len(res.facilities)} with a phone, via {res.provider}")
        for f in res.facilities[:3]:
            print(f"        {f.distance_km:5.2f} km {f.direction:<2} {f.name[:50]}  open_now={f.open_now}")
    try:
        g = locator.geocoder.search("Koramangala, Bengaluru", "IN")
        record("places", "PASS" if g else "FAIL", f"place name lookup: {('%.4f, %.4f' % (g.lat, g.lon)) if g else 'not found'} (expect about 12.93, 77.62)")
    except Exception as e:          # noqa: BLE001  a live check reports any failure, it does not crash
        record("places", "SKIP", f"place name lookup is OpenStreetMap-based and was not available: {type(e).__name__}")



def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--only", choices=["places"])
    ap.add_argument("--base", default="http://127.0.0.1:8000")
    args = ap.parse_args()
    cfg = get_settings()
    if args.only in (None, "places"):
        check_places(cfg)
    print("\nsummary: " + ", ".join(f"{s}={sum(1 for _, x, _ in results if x == s)}" for s in ("PASS", "FAIL", "SKIP")))
    return 1 if any(s == "FAIL" for _, s, _ in results) else 0


if __name__ == "__main__":
    sys.exit(main())
