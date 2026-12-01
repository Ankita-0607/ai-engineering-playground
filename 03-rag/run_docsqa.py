"""End-to-end DocsQA eval: retrieval + grounded answers, across model tiers.

    python 03-rag/run_docsqa.py                                  # 37 questions x 3 tiers
    python 03-rag/run_docsqa.py --models fast --limit 8
    python 03-rag/run_docsqa.py --retriever hybrid --rerank       # change the retrieval stage

Defaults use the best configuration from eval_retrieval.py (heading chunks + BM25).
Writes results/docsqa.json and prints a markdown table for the README. Cost and latency
per question include the rerank call when --rerank is on.
"""

from __future__ import annotations

import argparse
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from chunking import CHUNKERS  # noqa: E402
from docsqa import answer_question, score_answer  # noqa: E402
from eval_retrieval import build_retrievers, load_golden  # noqa: E402
from retrieval import LLMReranker  # noqa: E402

from common import LLM, load_corpus, resolve_model  # noqa: E402


def _pct(x: float | None) -> str:
    # A metric is None when the subset has no questions of that kind, e.g. a
    # --limit run with no unanswerable questions has no abstention score.
    return "n/a" if x is None else f"{x:.0%}"


def to_markdown(cells: list[dict]) -> str:
    lines = [
        "| Model | Answer accuracy | Citation accuracy | Abstention (unanswerable) "
        "| $ / 1K questions | p50 s | p95 s |",
        "|---|---|---|---|---|---|---|",
    ]
    for c in cells:
        lines.append(
            f"| {c['model']} | {_pct(c['answer_accuracy'])} | {_pct(c['citation_accuracy'])} | "
            f"{_pct(c['abstention_accuracy'])} | ${c['cost_per_1k_questions_usd']:.2f} | "
            f"{c['p50_latency_s']} | {c['p95_latency_s']} |"
        )
    return "\n".join(lines)


def run_one(llm, retriever, q, model, k, effort) -> dict:
    try:
        res = answer_question(llm, retriever, q["question"], k=k, model=model, effort=effort)
    except Exception as exc:  # one failure must not kill the run
        return {
            "id": q["id"],
            "answerable": q["answerable"],
            "correct": False,
            "cited": False,
            "error": f"{type(exc).__name__}: {exc}",
            "cost_usd": 0.0,
            "rerank_cost_usd": 0.0,
            "latency_s": 0.0,
        }
    return {
        **score_answer(res, q),
        "answer": res.answer.model_dump(),
        "cost_usd": res.total_cost_usd,  # rerank + answer
        "rerank_cost_usd": res.retrieval_cost_usd,
        "latency_s": round(res.total_latency_s, 2),  # rerank + answer
        "answer_latency_s": round(res.latency_s, 2),
    }


def summarize(rows: list[dict], model: str) -> dict:
    ans = [r for r in rows if r["answerable"]]
    unans = [r for r in rows if not r["answerable"]]
    ok = [r for r in rows if "error" not in r]
    lat = sorted(r["latency_s"] for r in ok) or [0.0]
    return {
        "model": resolve_model(model),
        "n": len(rows),
        "errors": len(rows) - len(ok),
        "answer_accuracy": round(sum(r["correct"] for r in ans) / len(ans), 3) if ans else None,
        "citation_accuracy": round(sum(bool(r["cited"]) for r in ans) / len(ans), 3) if ans else None,
        "abstention_accuracy": round(sum(r["correct"] for r in unans) / len(unans), 3) if unans else None,
        "cost_per_1k_questions_usd": round(1000 * sum(r["cost_usd"] for r in rows) / len(rows), 4),
        "rerank_cost_per_1k_questions_usd": round(1000 * sum(r["rerank_cost_usd"] for r in rows) / len(rows), 4),
        "p50_latency_s": lat[len(lat) // 2],
        "p95_latency_s": lat[max(0, int(round(0.95 * len(lat))) - 1)],
        "wrong": [r["id"] for r in rows if not r["correct"]],
        "rows": rows,
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--models", nargs="+", default=["fast", "balanced", "smart"])
    ap.add_argument("--chunking", choices=list(CHUNKERS), default="heading")
    ap.add_argument("--retriever", choices=["bm25", "dense", "hybrid"], default="bm25")
    ap.add_argument("--rerank", action="store_true")
    ap.add_argument("--k", type=int, default=5)
    ap.add_argument("--effort", default="low")
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--out", default=str(HERE / "results" / "docsqa.json"))
    args = ap.parse_args()

    questions = load_golden()[: args.limit]
    llm = LLM(log_name="p3_docsqa")
    retriever = build_retrievers(CHUNKERS[args.chunking](load_corpus()))[args.retriever]
    if args.rerank:
        retriever = LLMReranker(retriever, llm)
    cells = []
    for model in args.models:
        print(f"running {model} on {len(questions)} questions...", file=sys.stderr)
        with ThreadPoolExecutor(max_workers=args.workers) as pool:
            rows = list(pool.map(lambda q, m=model: run_one(llm, retriever, q, m, args.k, args.effort), questions))
        cell = summarize(rows, model)
        if cell["errors"] == cell["n"]:
            sys.exit(f"All {cell['n']} questions failed for {model}: {rows[0]['error']}")
        cells.append(cell)

    config = {"chunking": args.chunking, "retriever": args.retriever, "rerank": args.rerank, "k": args.k}
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"config": config, "cells": cells, "usage": llm.tracker.summary()}, indent=2))

    print(f"Retrieval: {config}\n")
    print(to_markdown(cells))
    print(f"\nTotal spend: ${llm.tracker.summary().get('total_cost_usd', 0):.4f}  ->  {out}", file=sys.stderr)


if __name__ == "__main__":
    main()
