"""Workflow vs agent vs agent + memory vs multi-agent team, on the same 10 research tasks.

    python 04-ai-agents/run_research.py                          # all configurations
    python 04-ai-agents/run_research.py --configs workflow-fast agent-fast --limit 3

Every configuration gets the same tools and data; only the orchestration and
the model tiers change. Writes results/latest.json and prints a markdown table.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from agent import load_tasks, merge_usage, run_agent, score, task_llm  # noqa: E402
from agent_tools import Toolbox  # noqa: E402
from memory import LongTermMemory  # noqa: E402
from team import run_team  # noqa: E402
from workflow import run_workflow  # noqa: E402

from common import LLM  # noqa: E402
from common.config import RUNS_DIR  # noqa: E402

CONFIGS: dict[str, dict] = {
    "workflow-fast": {"kind": "workflow", "model": "fast"},
    "workflow-balanced": {"kind": "workflow", "model": "balanced"},
    "workflow-smart": {"kind": "workflow", "model": "smart"},
    "agent-fast": {"kind": "agent", "model": "fast"},
    "agent-balanced": {"kind": "agent", "model": "balanced"},
    "agent-smart": {"kind": "agent", "model": "smart"},
    "agent-fast+memory": {"kind": "agent", "model": "fast", "memory": True},
    "team-fast": {"kind": "team", "lead": "fast", "researcher": "fast"},
    "team-smart-lead": {"kind": "team", "lead": "smart", "researcher": "fast"},
}


def run_one(llm: LLM, cfg_name: str, cfg: dict, task: dict, effort: str, memory: LongTermMemory | None) -> dict:
    tllm = task_llm(llm)
    toolbox = Toolbox(memory=memory)
    start = time.perf_counter()
    try:
        if cfg["kind"] == "workflow":
            out = run_workflow(tllm, task["question"], toolbox, model=cfg["model"], effort=effort)
        elif cfg["kind"] == "agent":
            ckpt = RUNS_DIR / "p4_checkpoints" / cfg_name / f"{task['id']}.json"
            st = run_agent(tllm, task["question"], toolbox, model=cfg["model"], effort=effort, checkpoint=ckpt)
            out = {
                "answer": st.answer,
                "status": st.status,
                "steps": st.steps,
                "tool_calls": len(st.tool_calls),
                "plan": st.plan,
                "tools_used": [c["name"] for c in st.tool_calls],
            }
        else:
            out = run_team(
                tllm,
                task["question"],
                toolbox,
                lead_model=cfg["lead"],
                researcher_model=cfg["researcher"],
                effort=effort,
            )
        error = None
    except Exception as exc:  # one failure must not kill the run
        out, error = {"answer": "", "status": "error", "steps": 0, "tool_calls": 0}, f"{type(exc).__name__}: {exc}"
    latency = time.perf_counter() - start
    usage = merge_usage(llm, tllm)
    graded = score(out["answer"], task)
    return {"id": task["id"], **graded, **out, **usage, "latency_s": round(latency, 2), "error": error}


def summarize(name: str, cfg: dict, rows: list[dict]) -> dict:
    ok = [r for r in rows if not r["error"]]
    lat = sorted(r["latency_s"] for r in ok) or [0.0]
    n = len(rows)
    return {
        "config": name,
        **cfg,
        "n": n,
        "errors": n - len(ok),
        "success": round(sum(r["passed"] for r in rows) / n, 3),
        "hit_step_limit": sum(r["status"] == "max_steps" for r in rows),
        "avg_llm_calls": round(sum(r["llm_calls"] for r in rows) / n, 2),
        "avg_tool_calls": round(sum(r["tool_calls"] for r in rows) / n, 2),
        "cost_per_1k_tasks_usd": round(1000 * sum(r["cost_usd"] for r in rows) / n, 2),
        "p50_latency_s": lat[len(lat) // 2],
        "p95_latency_s": lat[max(0, int(round(0.95 * len(lat))) - 1)],
        "failed": [r["id"] for r in rows if not r["passed"]],
        "rows": rows,
    }


def to_markdown(cells: list[dict]) -> str:
    lines = [
        "| Configuration | Task success | Avg LLM calls | Avg tool calls | $ / 1K tasks | p50 s | p95 s |",
        "|---|---|---|---|---|---|---|",
    ]
    for c in cells:
        lines.append(
            f"| {c['config']} | {c['success']:.0%} | {c['avg_llm_calls']} | {c['avg_tool_calls']} | "
            f"${c['cost_per_1k_tasks_usd']:.2f} | {c['p50_latency_s']} | {c['p95_latency_s']} |"
        )
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--configs", nargs="+", default=list(CONFIGS), choices=list(CONFIGS))
    ap.add_argument("--effort", default="low")
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--out", default=str(HERE / "results" / "latest.json"))
    args = ap.parse_args()

    tasks = load_tasks()[: args.limit]
    llm = LLM(log_name="p4_research")
    out = Path(args.out)
    cells = []
    for name in args.configs:
        cfg = CONFIGS[name]
        print(f"running {name} on {len(tasks)} tasks...", file=sys.stderr)
        if cfg.get("memory"):
            # Memory only helps if tasks run in order and share the store, so no parallelism here.
            memory = LongTermMemory()
            rows = [run_one(llm, name, cfg, t, args.effort, memory) for t in tasks]
            (out.parent / "memory_notes.json").parent.mkdir(parents=True, exist_ok=True)
            (out.parent / "memory_notes.json").write_text(json.dumps(memory.notes, indent=2))
        else:
            with ThreadPoolExecutor(max_workers=args.workers) as pool:
                rows = list(pool.map(lambda t, n=name, c=cfg: run_one(llm, n, c, t, args.effort, None), tasks))
        cell = summarize(name, cfg, rows)
        if cell["errors"] == cell["n"]:
            sys.exit(f"All {cell['n']} tasks failed for {name}: {rows[0]['error']}")
        cells.append(cell)

    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"effort": args.effort, "cells": cells, "usage": llm.tracker.summary()}, indent=2))
    print(to_markdown(cells))
    print(f"\nTotal spend: ${llm.tracker.summary().get('total_cost_usd', 0):.4f}  ->  {out}", file=sys.stderr)


if __name__ == "__main__":
    main()
