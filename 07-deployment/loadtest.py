"""Load-test the running service: latency, throughput, errors, caching, streaming, overload.

    python 07-deployment/loadtest.py                    # starts its own servers (uvicorn), runs every scenario
    python 07-deployment/loadtest.py --url http://localhost:8080 --scenarios zipf-cache   # against a running one

Each scenario starts a fresh server with the settings it needs, so caches and
metrics start empty. Latency is measured by the client (what a user sees),
cost by the server's /metrics. Traffic:

    golden   the 37 golden questions once each, in order
    zipf     240 requests drawn from the golden questions with a Zipf (s = 1.1)
             popularity, seeded; a third get surface changes (case, spacing,
             punctuation) that the normalized cache still matches. Synthetic: real
             traffic has its own repeat rate, which is what decides a cache's value.

Writes results/load.json and prints a markdown table.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import random
import socket
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path

import httpx

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))

import _p7_paths  # noqa: E402, F401
from eval_retrieval import load_golden  # noqa: E402

# The rate limit is per client IP and the load generator is one IP, so every scenario except
# "rate-limit" lifts it; otherwise the test measures the limiter, not the service.
NO_LIMIT = {"DOCSQA_RATE_PER_MIN": "1000000", "DOCSQA_BURST": "1000000"}
SCENARIOS = {
    # name: (traffic, concurrency, stream, server env)
    "c1-nocache": ("golden", 1, False, {**NO_LIMIT, "DOCSQA_CACHE": "0"}),
    "c4-nocache": ("golden", 4, False, {**NO_LIMIT, "DOCSQA_CACHE": "0"}),
    "c16-nocache": ("golden", 16, False, {**NO_LIMIT, "DOCSQA_CACHE": "0", "DOCSQA_MAX_CONCURRENCY": "16"}),
    "c4-stream": ("golden", 4, True, {**NO_LIMIT, "DOCSQA_CACHE": "0"}),
    "zipf-nocache": ("zipf", 4, False, {**NO_LIMIT, "DOCSQA_CACHE": "0"}),
    "zipf-cache": ("zipf", 4, False, {**NO_LIMIT, "DOCSQA_CACHE": "1"}),
    # 16 clients against a replica that allows 2 model calls at once and waits 0.5 s for a slot
    "overload": (
        "golden",
        16,
        False,
        {**NO_LIMIT, "DOCSQA_CACHE": "0", "DOCSQA_MAX_CONCURRENCY": "2", "DOCSQA_QUEUE_TIMEOUT_S": "0.5"},
    ),
    # one client allowed 30 requests/min with a burst of 5, sending 20 as fast as it can
    "rate-limit": ("golden20", 1, False, {"DOCSQA_CACHE": "0", "DOCSQA_RATE_PER_MIN": "30", "DOCSQA_BURST": "5"}),
}


def traffic(kind: str, seed: int = 7) -> list[str]:
    qs = [g["question"] for g in load_golden()]
    if kind == "golden":
        return qs
    if kind == "golden20":
        return qs[:20]
    rng = random.Random(seed)
    weights = [1 / (rank**1.1) for rank in range(1, len(qs) + 1)]
    order = qs[:]
    rng.shuffle(order)  # popularity unrelated to file order
    out = []
    for q in rng.choices(order, weights=weights, k=240):
        r = rng.random()
        if r < 0.11:
            q = q.lower()
        elif r < 0.22:
            q = q.rstrip("?") + " ?"
        elif r < 0.33:
            q = "  " + q.replace(" ", "  ")
        out.append(q)
    return out


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@contextmanager
def server(env: dict):
    port = free_port()
    full_env = {**os.environ, **env, "PYTHONPATH": str(ROOT)}
    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app:app", "--app-dir", str(HERE), "--port", str(port), "--log-level", "warning"],
        env=full_env, cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )  # fmt: skip
    url = f"http://127.0.0.1:{port}"
    try:
        for _ in range(100):
            try:
                if httpx.get(f"{url}/readyz", timeout=1).status_code == 200:
                    break
            except httpx.HTTPError:
                pass
            time.sleep(0.1)
        else:
            raise RuntimeError("server did not become ready")
        yield url
    finally:
        proc.terminate()
        proc.wait(timeout=10)


async def one(client: httpx.AsyncClient, url: str, q: str, stream: bool) -> dict:
    start = time.perf_counter()
    if not stream:
        r = await client.post(f"{url}/v1/ask", json={"question": q})
        return {"status": r.status_code, "latency_s": time.perf_counter() - start, "cache": r.headers.get("x-cache")}
    first = None
    async with client.stream("POST", f"{url}/v1/ask/stream", json={"question": q}) as r:
        async for line in r.aiter_lines():
            if first is None and line.startswith("event: token"):
                first = time.perf_counter() - start
        status = r.status_code
    return {"status": status, "latency_s": time.perf_counter() - start, "first_token_s": first, "cache": None}


async def drive(url: str, questions: list[str], concurrency: int, stream: bool) -> tuple[list[dict], float]:
    sem = asyncio.Semaphore(concurrency)
    async with httpx.AsyncClient(timeout=60) as client:

        async def bounded(q):
            async with sem:
                return await one(client, url, q, stream)

        start = time.perf_counter()
        rows = await asyncio.gather(*(bounded(q) for q in questions))
        return list(rows), time.perf_counter() - start


def pctl(xs: list[float], q: float) -> float | None:
    if not xs:
        return None
    xs = sorted(xs)
    return round(xs[max(0, int(round(q * len(xs))) - 1)], 3)


def summarize(name: str, rows: list[dict], wall_s: float, metrics: dict, concurrency: int) -> dict:
    ok = [r for r in rows if r["status"] == 200]
    lat = [r["latency_s"] for r in ok]
    hits = [r["latency_s"] for r in ok if r["cache"] == "HIT"]
    misses = [r["latency_s"] for r in ok if r["cache"] in ("MISS", "OFF")]
    firsts = [r["first_token_s"] for r in ok if r.get("first_token_s") is not None]
    statuses: dict[str, int] = {}
    for r in rows:
        statuses[str(r["status"])] = statuses.get(str(r["status"]), 0) + 1
    return {
        "scenario": name,
        "concurrency": concurrency,
        "requests": len(rows),
        "statuses": statuses,
        "throughput_rps": round(len(ok) / wall_s, 2),
        "p50_s": pctl(lat, 0.5),
        "p95_s": pctl(lat, 0.95),
        "p50_first_token_s": pctl(firsts, 0.5),
        "p95_first_token_s": pctl(firsts, 0.95),
        "cache_hit_rate": round(len(hits) / len(ok), 3) if ok and metrics.get("cache") else None,
        "p50_hit_s": pctl(hits, 0.5),
        "p50_miss_s": pctl(misses, 0.5),
        "server_cost_usd": metrics.get("cost_usd"),
        "cost_per_1k_requests_usd": round(1000 * metrics.get("cost_usd", 0) / len(rows), 4),
        "server_metrics": metrics,
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--scenarios", nargs="+", default=list(SCENARIOS), choices=list(SCENARIOS))
    ap.add_argument("--url", default=None, help="test a running server instead of starting one per scenario")
    ap.add_argument("--out", default=str(HERE / "results" / "load.json"))
    args = ap.parse_args()

    cells = []
    for name in args.scenarios:
        kind, conc, stream, env = SCENARIOS[name]
        print(f"running {name}...", file=sys.stderr)
        qs = traffic(kind)
        if args.url:
            rows, wall = asyncio.run(drive(args.url, qs, conc, stream))
            metrics = httpx.get(f"{args.url}/metrics").json()
        else:
            with server(env) as url:
                rows, wall = asyncio.run(drive(url, qs, conc, stream))
                metrics = httpx.get(f"{url}/metrics").json()
        cells.append(summarize(name, rows, wall, metrics, conc))

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"cells": cells}, indent=2))
    print(
        "| Scenario | Conc. | Requests | Status codes | req/s | p50 s | p95 s | p50 first token s | Cache hit rate | $ / 1K requests |"
    )
    print("|---|---|---|---|---|---|---|---|---|---|")
    for c in cells:
        hr = "–" if c["cache_hit_rate"] is None else f"{c['cache_hit_rate']:.0%}"
        print(f"| {c['scenario']} | {c['concurrency']} | {c['requests']} | {c['statuses']} | {c['throughput_rps']} | {c['p50_s']} | "
              f"{c['p95_s']} | {c['p50_first_token_s'] or '–'} | {hr} | ${c['cost_per_1k_requests_usd']:.3f} |")  # fmt: skip
    total = sum(c["server_cost_usd"] or 0 for c in cells)
    print(f"\nTotal spend (server-side): ${total:.4f}  ->  {out}", file=sys.stderr)


if __name__ == "__main__":
    main()
