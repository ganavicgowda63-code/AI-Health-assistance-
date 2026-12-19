"""Records the real answers of the server as frontend test fixtures (frontend/test/fixtures/*.json). The map fixtures use public map services (internet needed).

The frontend tests use genuine server output so that a change in the server's response shape fails a test instead of a person's screen.
Run it from the project folder with the project's Python (the assistant calls need Ollama running for the two model-written answers):

    .venv\\Scripts\\python.exe scripts/tools/capture_integration_fixtures.py

Nothing personal goes in: the messages are generic, the position is a public landmark in Bengaluru, and the saved file holds only the response body.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient  # noqa: E402

from backend.app.main import create_app  # noqa: E402

OUT = ROOT / "frontend" / "test" / "fixtures"
BLR = {"latitude": 12.9716, "longitude": 77.5946}  # a public landmark; the same one the browser tests use


def save(name: str, response, expect: int = 200, prefix: str = "api_") -> dict:
    body = response.json()
    if response.status_code != expect:
        raise SystemExit(f"{name}: expected {expect}, got {response.status_code}: {str(body)[:200]}")
    (OUT / f"{prefix}{name}.json").write_text(json.dumps(body, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"{prefix}{name}.json  {response.status_code}  {len(response.content)} bytes")
    return body


def main() -> None:
    client = TestClient(create_app(warmup=False))
    post = client.post
    get = client.get
    # the assistant (Phase 7)
    save("assistant_emergency", post("/api/assistant/message", json={"message": "I have severe chest pain right now"}))
    save("assistant_greeting", post("/api/assistant/message", json={"message": "hello"}))
    save("assistant_hospital", post("/api/assistant/message", json={"message": "find hospitals near me"}))
    save("assistant_appointment", post("/api/assistant/message", json={"message": "I want to book an appointment"}))
    save("assistant_symptom", post("/api/assistant/message", json={"message": "I have a headache and fever since yesterday"}))
    save("assistant_question", post("/api/assistant/message", json={"message": "What are the common symptoms of dengue?"}))
    save("assistant_dose_refusal", post("/api/assistant/message", json={"message": "How much paracetamol can I give my two-year-old child?"}))
    save("assistant_rejected", post("/api/assistant/message", json={"message": "   "}), expect=422)
    # emergency (Phases 3 and 11)
    save("emergency_contacts", get("/api/emergency/contacts"))
    save("emergency_assistance", post("/api/emergency/assistance", json={"message": "I have severe chest pain"}))
    save("emergency_assistance_clear", post("/api/emergency/assistance", json={"message": "I would like a recipe for lentil soup"}))
    save("emergency_nearby", post("/api/emergency/nearby-hospitals", json={**BLR, "limit": 3}))
    save("ambulance_status", get("/api/ambulance/status"))
    # hospitals (Phase 8)
    nearby = save("hospitals_nearby", post("/api/hospitals/nearby", json={**BLR, "radius_km": 5, "limit": 3}))
    save("hospitals_nearby_empty", post("/api/hospitals/nearby", json={"latitude": 25.0, "longitude": 60.0, "radius_km": 5, "limit": 3}))
    save("hospitals_search", get("/api/hospitals/search", params={"city": "Bengaluru", "limit": 3}))
    hid = nearby["hospitals"][0]["hospital_id"]
    save("hospital_detail", get(f"/api/hospitals/{hid}"))
    print("hospital id used:", hid)
    # server status and the live map search (pharmacies and other places)
    save("health", get("/api/health"), prefix="")
    landmark = {"lat": BLR["latitude"], "lon": BLR["longitude"]}
    save("nearby_hospitals", post("/api/hospitals/nearby", json={"location": landmark, "kind": "hospital", "limit": 3, "emergency": True, "region": "IN"}), prefix="")
    save("nearby_pharmacy_place", post("/api/hospitals/nearby", json={"place": "Koramangala, Bengaluru", "kind": "pharmacy", "limit": 3, "region": "IN"}), prefix="")


if __name__ == "__main__":
    main()
