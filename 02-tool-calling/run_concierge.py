"""Run the Ops Concierge eval: 12 tasks x model tiers, with and without tool faults.

    python 02-tool-calling/run_concierge.py                       # full grid
    python 02-tool-calling/run_concierge.py --models fast --limit 4

`--faults` mode makes every tool a task needs fail once with a transient error,
which measures whether the model retries instead of giving up or guessing.
Writes results/latest.json and prints a markdown table for the README.
"""

from __future__ import annotations

import argparse
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from concierge import load_tasks, run_agent, score_task  # noqa: E402
from ops_backend import OpsBackend  # noqa: E402

from common import LLM, resolve_model  # noqa: E402


def run_one(llm: LLM, task: dict, model: str, effort: str | None, faults: bool) -> dict:
    backend = OpsBackend(fail_first=set(task["tools"]) if faults else set())
    try:
        trace = run_agent(llm, task["question"], backend, model=model, effort=effort)
    except Exception as exc:  # one failed task must not kill the grid
        return {
            "id": task["id"],
            "passed": False,
            "error": f"{type(exc).__name__}: {exc}",
            "cost_usd": 0.0,
            "latency_s": 0.0,
            "tool_recall": 0.0,
            "tool_calls": 0,
            "turns": 0,
            "parallel_turns": 0,
            "tool_errors": 0,
        }
    return {
        **score_task(trace, task),
        "cost_usd": trace.cost_usd,
        "latency_s": round(trace.latency_s, 2),
        "parallel_turns": trace.parallel_turns,
        "tool_errors": trace.tool_errors,
        "stop": trace.stop,
        "answer": trace.answer,
        "calls": [{"name": o.name, "input": o.input, "is_error": o.is_error} for o in trace.tool_calls],
    }


def summarize(rows: list[dict], model: str, faults: bool) -> dict:
    n = len(rows)
    ok = [r for r in rows if "error" not in r]
    lat = sorted(r["latency_s"] for r in ok) or [0.0]
    return {
        "model": resolve_model(model),
        "faults": faults,
        "n": n,
        "errors": n - len(ok),
        "success": round(sum(r["passed"] for r in rows) / n, 3),
        "tool_recall": round(sum(r["tool_recall"] for r in rows) / n, 3),
        "avg_tool_calls": round(sum(r["tool_calls"] for r in rows) / n, 2),
        "avg_turns": round(sum(r["turns"] for r in rows) / n, 2),
        "tasks_with_parallel_calls": sum(r["parallel_turns"] > 0 for r in rows),
        "cost_per_1k_tasks_usd": round(1000 * sum(r["cost_usd"] for r in rows) / n, 4),
        "p50_latency_s": lat[len(lat) // 2],
        "p95_latency_s": lat[max(0, int(round(0.95 * len(lat))) - 1)],
        "failed_tasks": [r["id"] for r in rows if not r["passed"]],
        "tasks": rows,
    }


def to_markdown(cells: list[dict]) -> str:
    lines = [
        "| Model | Tool faults | Task success | Tool recall | Avg tool calls | Avg turns | Tasks w/ parallel calls "
        "| $ / 1K tasks | p50 s | p95 s |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for c in cells:
        lines.append(
            f"| {c['model']} | {'on' if c['faults'] else 'off'} | {c['success']:.0%} | {c['tool_recall']:.0%} | "
            f"{c['avg_tool_calls']} | {c['avg_turns']} | {c['tasks_with_parallel_calls']}/{c['n']} | "
            f"${c['cost_per_1k_tasks_usd']:.2f} | {c['p50_latency_s']} | {c['p95_latency_s']} |"
        )
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--models", nargs="+", default=["fast", "balanced", "smart"])
    ap.add_argument("--faults", choices=["off", "on", "both"], default="both")
    ap.add_argument("--effort", default="low")
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--out", default=str(HERE / "results" / "latest.json"))
    args = ap.parse_args()

    tasks = load_tasks()[: args.limit]
    fault_modes = {"off": [False], "on": [True], "both": [False, True]}[args.faults]
    llm = LLM(log_name="p2_concierge")
    cells = []
    for model in args.models:
        for faults in fault_modes:
            print(f"running {model} faults={'on' if faults else 'off'} on {len(tasks)} tasks...", file=sys.stderr)
            with ThreadPoolExecutor(max_workers=args.workers) as pool:
                rows = list(pool.map(lambda t, m=model, f=faults: run_one(llm, t, m, args.effort, f), tasks))
            cell = summarize(rows, model, faults)
            if cell["errors"] == cell["n"]:
                sys.exit(f"All {cell['n']} tasks failed for {model}: {rows[0]['error']}")
            cells.append(cell)

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"cells": cells, "usage": llm.tracker.summary()}, indent=2, default=str))
    print(to_markdown(cells))
    print(f"\nTotal spend: ${llm.tracker.summary().get('total_cost_usd', 0):.4f}  ->  {out}", file=sys.stderr)


if __name__ == "__main__":
    main()
