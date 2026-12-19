"""Phase 12 load test of the running server (nothing external is called: no map lookups).

Start the server in the way each phase needs, then run this script against it:

  protection  the rate limiter must slow a flood down and say how long to wait (server with the DEFAULT limits)
      python -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000 --no-access-log
      python scripts/evaluate/load_test.py --phase protection

  capacity    how many requests per second, and how fast, with the limiters switched off so they do not hide the numbers
      $env:RATE_LIMIT_PER_MIN="0"; $env:AUTH_RATE_LIMIT_PER_MIN="0"; $env:AUTH_DB="$env:TEMP\\load_users.sqlite3"
      python -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000 --no-access-log
      python scripts/evaluate/load_test.py --phase capacity

What the capacity phase measures:
  static files and health   many small requests
  emergency check           the rule engine alone
  emergency chat            a full emergency reply from the assistant
  model saturation          more simultaneous health questions than the one language model can serve (it serves one at a time, so the
                            rest queue, and after LLM_WAIT_S they are told it is busy). While the queue is full, emergency
                            replies must stay as fast as ever: that is the property that matters for safety.
  sign-up                   password hashing is deliberately slow (scrypt): how many accounts can be made per second
Results are printed and saved in evaluation/results/system/load_test_<phase>.json.
"""
import argparse
import asyncio
import json
import statistics
import sys
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from evaluation.metrics import percentile  # noqa: E402

EMERGENCY = "my father has crushing chest pain and is sweating"
QUESTIONS = ["What are the symptoms of asthma?", "What is diabetes?", "How can I lower my blood pressure?", "What is osteoporosis?",
             "What causes anemia?", "What is epilepsy?", "What is psoriasis?", "What is sleep apnea?", "What is COPD?", "What is arthritis?",
             "What causes eczema?", "What is high cholesterol?", "What causes kidney stones?", "How is pneumonia treated?"]


def summarize(name: str, results: list[tuple[int, float]], wall: float) -> dict:
    lat = [t for _, t in results]
    codes: dict[int, int] = {}
    for c, _ in results:
        codes[c] = codes.get(c, 0) + 1
    out = {"name": name, "requests": len(results), "seconds": round(wall, 2), "per_second": round(len(results) / wall, 1) if wall else 0,
           "status": codes, "p50_ms": round(percentile(lat, 0.5) * 1000), "p95_ms": round(percentile(lat, 0.95) * 1000),
           "p99_ms": round(percentile(lat, 0.99) * 1000), "max_ms": round(max(lat) * 1000) if lat else 0,
           "errors": sum(n for c, n in codes.items() if c == 0 or c >= 500)}
    print(f"  {name:<34} {out['requests']:>4} req in {out['seconds']:>6}s = {out['per_second']:>7}/s | p50 {out['p50_ms']:>5} ms  p95 {out['p95_ms']:>5} ms  "
          f"p99 {out['p99_ms']:>5} ms  max {out['max_ms']:>6} ms | {codes}")
    return out


async def one(client: httpx.AsyncClient, method: str, path: str, body=None, timeout=150.0) -> tuple[int, float, dict | None]:
    t0 = time.perf_counter()
    try:
        r = await client.request(method, path, json=body, timeout=timeout)
        try:
            data = r.json()
        except ValueError:
            data = None
        return r.status_code, time.perf_counter() - t0, data
    except httpx.HTTPError:
        return 0, time.perf_counter() - t0, None


async def flood(client, n: int, concurrency: int, make) -> tuple[list[tuple[int, float]], float, list[dict | None]]:
    gate = asyncio.Semaphore(concurrency)

    async def run(i):
        async with gate:
            return await one(client, *make(i))

    t0 = time.perf_counter()
    done = await asyncio.gather(*(run(i) for i in range(n)))
    return [(c, t) for c, t, _ in done], time.perf_counter() - t0, [d for _, _, d in done]


async def protection(client) -> dict:
    print("\n=== protection: does the rate limiter slow a flood down? ===")
    res, wall, _ = await flood(client, 60, 60, lambda i: ("POST", "/api/emergency/detect", {"message": "hello, just testing"}))
    out = summarize("60 instant harmless checks", res, wall)
    ok = out["status"].get(200, 0)
    limited = out["status"].get(429, 0)
    r = await client.post("/api/emergency/detect", json={"message": "hello, just testing"})
    out["retry_after_header"] = r.headers.get("retry-after")
    # the flood came from the same address: a real emergency must still be answered, on both routes
    e1 = await client.post("/api/emergency/detect", json={"message": EMERGENCY})
    e2 = await client.post("/api/assistant/message", json={"message": EMERGENCY})
    out["emergency_during_flood"] = {"check": e1.status_code, "chat": e2.status_code,
                                     "ok": e1.status_code == 200 and e2.status_code == 200 and e2.json().get("status") == "emergency"}
    print(f"  emergency during the flood: check -> {e1.status_code}, chat -> {e2.status_code}  ->  {'OK, still answered' if out['emergency_during_flood']['ok'] else 'BLOCKED'}")
    out["verdict"] = "limiter active" if limited else "NO LIMIT SEEN (is the server running with RATE_LIMIT_PER_MIN=0?)"
    print(f"  accepted {ok}, refused {limited} with 429; Retry-After on a refusal: {out['retry_after_header']}  ->  {out['verdict']}")
    return {"protection": out}


async def capacity(client, with_accounts: bool) -> dict:
    print("\n=== capacity (limiters should be off) ===")
    results = {}
    probe = await client.post("/api/emergency/detect", json={"message": "hello"})
    if probe.status_code == 429:
        print("  the limiter is ON: restart the server with RATE_LIMIT_PER_MIN=0 AUTH_RATE_LIMIT_PER_MIN=0 for these numbers")

    res, wall, _ = await flood(client, 400, 40, lambda i: ("GET", ["/api/health", "/", "/js/app.js", "/css/styles.css"][i % 4], None))
    results["static_and_health"] = summarize("static files + health, 40 at once", res, wall)
    res, wall, _ = await flood(client, 600, 40, lambda i: ("POST", "/api/emergency/detect", {"message": EMERGENCY}))
    results["emergency_check"] = summarize("emergency check, 40 at once", res, wall)
    res, wall, data = await flood(client, 300, 30, lambda i: ("POST", "/api/assistant/message", {"message": EMERGENCY}))
    results["emergency_chat"] = summarize("emergency chat, 30 at once", res, wall)
    wrong = sum(1 for d in data if not d or d.get("status") != "emergency")
    results["emergency_chat"]["not_an_emergency_reply"] = wrong
    print(f"  every emergency chat reply was an emergency reply: {'yes' if wrong == 0 else f'NO, {wrong} were not'}")

    # ---- the language model is saturated; are emergencies still fast?
    print("\n  language model saturated: 14 health questions at once (it answers one at a time) + 40 emergency chats meanwhile")
    qs = QUESTIONS

    async def questions():
        return await flood(client, len(qs), len(qs), lambda i: ("POST", "/api/assistant/message", {"message": qs[i]}))

    async def emergencies_meanwhile():
        await asyncio.sleep(2.0)                                      # let the questions queue up first
        return await flood(client, 40, 10, lambda i: ("POST", "/api/assistant/message", {"message": EMERGENCY}))

    (q_res, q_wall, q_data), (e_res, e_wall, e_data) = await asyncio.gather(questions(), emergencies_meanwhile())
    results["model_saturation_questions"] = summarize("14 health questions at once", q_res, q_wall)
    kinds: dict[str, int] = {}
    for d in q_data:
        k = (d or {}).get("status", "error")
        kinds[k] = kinds.get(k, 0) + 1
    results["model_saturation_questions"]["reply_kinds"] = kinds
    print(f"    reply statuses: {kinds}  (answered = the model answered in time; busy or degraded = it did not, so no model text was shown)")
    results["emergency_during_saturation"] = summarize("40 emergency chats during that", e_res, e_wall)
    slow = results["emergency_during_saturation"]["p95_ms"]
    base = results["emergency_chat"]["p95_ms"]
    print(f"    emergency p95 during saturation {slow} ms vs {base} ms normally: {'still fast' if slow < max(1000, base * 4) else 'SLOWED DOWN'}")

    if with_accounts:
        print("\n  accounts (password hashing is slow on purpose)")
        stamp = int(time.time())
        res, wall, _ = await flood(client, 24, 8, lambda i: ("POST", "/api/auth/register",
                                                           {"name": f"Load {i}", "email": f"load-{stamp}-{i}@example.com", "password": f"Load-test-password-{i}-x"}))
        results["sign_up"] = summarize("24 sign-ups, 8 at once", res, wall)
    return results


async def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base", default="http://127.0.0.1:8000")
    ap.add_argument("--phase", choices=["protection", "capacity"], required=True)
    ap.add_argument("--with-accounts", action="store_true", help="also make 24 accounts (start the server with AUTH_DB pointing at a throw-away file!)")
    args = ap.parse_args()
    limits = httpx.Limits(max_connections=100)
    async with httpx.AsyncClient(base_url=args.base, limits=limits) as client:
        try:
            health = (await client.get("/api/health", timeout=10)).json()
        except httpx.HTTPError:
            print(f"No server at {args.base}: start it first (see the top of this file).")
            return 1
        print(f"server ready={health.get('ready')} status={health.get('status')} grounding/model: {health['components'].get('language_model')}")
        out = await (protection(client) if args.phase == "protection" else capacity(client, args.with_accounts))
    path = ROOT / "evaluation" / "results" / "system" / f"load_test_{args.phase}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8")
    print(f"\nsaved {path.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
