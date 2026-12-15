"""Same questions, three serving designs: what each does to quality, cost and latency.

    python 07-deployment/eval_variants.py               # 37 golden questions, fast tier

    structured    Project 3 as is: 5 retrieved chunks, structured output (what /v1/ask serves)
    streamed      same retrieval, text streamed with [n] citations (what /v1/ask/stream serves)
    long+cache    no retrieval: all 9 docs in a cached system prompt, structured output

All three are graded with Project 3's checks (expected facts, citations, abstention).
Writes results/variants.json and prints a markdown table.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import _p7_paths  # noqa: E402, F401
from docsqa import score_answer  # noqa: E402
from eval_retrieval import load_golden  # noqa: E402
from qa import DocsQAService  # noqa: E402

from common import LLM  # noqa: E402


def pctl(xs: list[float], q: float) -> float:
    xs = sorted(xs)
    return round(xs[max(0, int(round(q * len(xs))) - 1)], 2)


def run_variant(svc: DocsQAService, name: str, golden: list[dict], workers: int) -> dict:
    def one(g):
        start = time.perf_counter()
        first, tokens = None, None
        if name == "structured":
            res = svc.ask(g["question"])
        elif name == "streamed":
            res, first = svc.stream_result(g["question"])
        else:
            res, tokens = svc.ask_long(g["question"])
        return {**score_answer(res, g), "answer": res.answer.model_dump(), "cost_usd": res.cost_usd,
                "latency_s": round(time.perf_counter() - start, 3), "first_token_s": first, "tokens": tokens}  # fmt: skip

    if name == "long+cache":
        rows = [one(golden[0])]  # the first call writes the cache; the rest can read it
        with ThreadPoolExecutor(max_workers=workers) as pool:
            rows += list(pool.map(one, golden[1:]))
    else:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            rows = list(pool.map(one, golden))
    ans = [r for r in rows if r["answerable"]]
    unans = [r for r in rows if not r["answerable"]]
    lat = [r["latency_s"] for r in rows]
    cell = {
        "variant": name,
        "n": len(rows),
        "answer_accuracy": round(sum(r["correct"] for r in ans) / len(ans), 3),
        "citation_accuracy": round(sum(bool(r["cited"]) for r in ans) / len(ans), 3),
        "abstention_accuracy": round(sum(r["correct"] for r in unans) / len(unans), 3),
        "cost_per_1k_usd": round(1000 * sum(r["cost_usd"] for r in rows) / len(rows), 4),
        "p50_latency_s": round(statistics.median(lat), 2),
        "p95_latency_s": pctl(lat, 0.95),
        "wrong": [g["id"] for g, r in zip(golden, rows, strict=True) if not r["correct"]],
    }
    firsts = [r["first_token_s"] for r in rows if r["first_token_s"] is not None]
    if firsts:
        cell["p50_first_token_s"], cell["p95_first_token_s"] = round(statistics.median(firsts), 2), pctl(firsts, 0.95)
    toks = [r["tokens"] for r in rows if r["tokens"]]
    if toks:
        cell["cache_read_calls"] = sum(t["cache_read"] > 0 for t in toks)
        cell["cache_write_calls"] = sum(t["cache_write"] > 0 for t in toks)
        cell["cached_prompt_tokens"] = max(t["cache_read"] + t["cache_write"] for t in toks)
    return {**cell, "rows": [{"id": g["id"], **r} for g, r in zip(golden, rows, strict=True)]}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--variants", nargs="+", default=["structured", "streamed", "long+cache"])
    ap.add_argument("--model", default="fast")
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--out", default=str(HERE / "results" / "variants.json"))
    args = ap.parse_args()

    golden = load_golden()[: args.limit]
    llm = LLM(log_name="p7_variants")
    svc = DocsQAService(llm, model=args.model)
    cells = []
    for v in args.variants:
        print(f"running {v} on {len(golden)} questions...", file=sys.stderr)
        cells.append(run_variant(svc, v, golden, args.workers))
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"model": args.model, "cells": cells, "usage": llm.tracker.summary()}, indent=2))
    print("| Variant | Answer acc. | Citation acc. | Abstention | $ / 1K | p50 s | p95 s | p50 first token s |")
    print("|---|---|---|---|---|---|---|---|")
    for c in cells:
        print(f"| {c['variant']} | {c['answer_accuracy']:.0%} | {c['citation_accuracy']:.0%} | {c['abstention_accuracy']:.0%} | "
              f"${c['cost_per_1k_usd']:.3f} | {c['p50_latency_s']} | {c['p95_latency_s']} | {c.get('p50_first_token_s', '–')} |")  # fmt: skip
    for c in cells:
        if "cache_read_calls" in c:
            print(
                f"\n{c['variant']}: {c['cached_prompt_tokens']} cached tokens; {c['cache_write_calls']} writes, {c['cache_read_calls']} reads"
            )
    print(f"\nTotal spend: ${llm.tracker.summary().get('total_cost_usd', 0):.4f}  ->  {out}", file=sys.stderr)


if __name__ == "__main__":
    main()
