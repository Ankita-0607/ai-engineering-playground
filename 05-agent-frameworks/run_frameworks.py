"""One task, four ways: Project 4's agent from scratch, on LangGraph, on the OpenAI
Agents SDK (running Claude) and over MCP, on Project 4's 10 research tasks.

    python 05-agent-frameworks/run_frameworks.py                        # all four, fast tier
    python 05-agent-frameworks/run_frameworks.py --configs langgraph --limit 2

Same prompts, same tools, same model tier and effort; only the framework
changes. Also measures what each framework costs before a single model call:
code size, extra dependencies and import time. Writes results/latest.json.
"""

from __future__ import annotations

import argparse
import ast
import io
import json
import statistics
import subprocess
import sys
import time
import tokenize
from concurrent.futures import ThreadPoolExecutor
from importlib import metadata
from pathlib import Path

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import _p5_paths  # noqa: E402, F401
from agent import load_tasks, merge_usage, run_agent, score, task_llm  # noqa: E402
from agent_tools import Toolbox  # noqa: E402
from lg_agent import run_langgraph  # noqa: E402
from mcp_agent import run_mcp  # noqa: E402
from oai_agent import run_openai_agents  # noqa: E402

from common import LLM  # noqa: E402

ROOT = HERE.parent
CONFIGS = ["scratch", "langgraph", "openai-agents", "mcp"]

# What each implementation adds on top of the shared prompts, planner and tools.
# (file, top-level names to count; None = the whole file)
IMPLEMENTATION = {
    "scratch": [(ROOT / "04-ai-agents" / "agent.py", ["AgentState", "block_to_dict", "run_agent"])],
    "langgraph": [(HERE / "lg_agent.py", None)],
    "openai-agents": [(HERE / "oai_agent.py", None)],
    "mcp": [(HERE / "mcp_agent.py", None), (HERE / "mcp_server.py", None)],
}
PACKAGES = {"scratch": None, "langgraph": "langgraph", "openai-agents": "openai-agents", "mcp": "mcp"}
# Import time is measured on the implementation module, which loads the framework plus the shared code.
IMPORTS = {"scratch": "agent", "langgraph": "lg_agent", "openai-agents": "oai_agent", "mcp": "mcp_agent"}


def run_one(llm: LLM, cfg: str, task: dict, model: str, effort: str) -> dict:
    tllm = task_llm(llm)
    start = time.perf_counter()
    try:
        if cfg == "scratch":
            st = run_agent(tllm, task["question"], Toolbox(), model=model, effort=effort)
            out = {"answer": st.answer, "status": st.status, "steps": st.steps, "tool_calls": len(st.tool_calls)}
        elif cfg == "langgraph":
            out = run_langgraph(tllm, task["question"], Toolbox(), model=model, effort=effort, thread_id=task["id"])
        elif cfg == "openai-agents":
            out = run_openai_agents(tllm, task["question"], Toolbox(), model=model, effort=effort)
        else:
            out = run_mcp(tllm, task["question"], model=model, effort=effort)  # fresh stdio server per task
        error = None
    except Exception as exc:  # one failure must not kill the run
        out, error = {"answer": "", "status": "error", "steps": 0, "tool_calls": 0}, f"{type(exc).__name__}: {exc}"
    latency = time.perf_counter() - start
    usage = merge_usage(llm, tllm)
    return {
        "id": task["id"],
        **score(out["answer"], task),
        **out,
        **usage,
        "latency_s": round(latency, 2),
        "error": error,
    }


def summarize(name: str, rows: list[dict]) -> dict:
    ok = [r for r in rows if not r["error"]]
    lat = sorted(r["latency_s"] for r in ok) or [0.0]
    n = len(rows)
    cell = {
        "config": name,
        "n": n,
        "errors": n - len(ok),
        "success": round(sum(r["passed"] for r in rows) / n, 3),
        "hit_step_limit": sum(r["status"] == "max_steps" for r in rows),
        "refused": sum(r["status"] == "refused" for r in rows),
        "avg_llm_calls": round(sum(r["llm_calls"] for r in rows) / n, 2),
        "avg_tool_calls": round(sum(r["tool_calls"] for r in rows) / n, 2),
        "cost_per_1k_tasks_usd": round(1000 * sum(r["cost_usd"] for r in rows) / n, 2),
        "p50_latency_s": lat[len(lat) // 2],
        "p95_latency_s": lat[max(0, int(round(0.95 * len(lat))) - 1)],
        "failed": [r["id"] for r in rows if not r["passed"]],
    }
    if any("connect_s" in r for r in rows):
        cell["avg_connect_s"] = round(statistics.mean(r["connect_s"] for r in rows if "connect_s" in r), 3)
    return {**cell, "rows": rows}


# ------------------------------------------------------------- framework costs


def code_lines(path: Path, names: list[str] | None) -> int:
    """Lines holding code: no blank lines, comments or docstrings."""
    src = path.read_text()
    tree = ast.parse(src)
    nodes = [n for n in tree.body if names is None or getattr(n, "name", None) in names]
    keep: set[int] = set()
    for n in nodes:
        keep.update(range(n.lineno, n.end_lineno + 1))
    doc: set[int] = set()
    for n in ast.walk(tree):
        body = getattr(n, "body", None)
        if isinstance(body, list) and body and isinstance(body[0], ast.Expr):
            if isinstance(getattr(body[0], "value", None), ast.Constant) and isinstance(body[0].value.value, str):
                doc.update(range(body[0].lineno, body[0].end_lineno + 1))
    code: set[int] = set()
    skip = {tokenize.COMMENT, tokenize.NL, tokenize.NEWLINE, tokenize.INDENT, tokenize.DEDENT, tokenize.ENDMARKER}
    for tok in tokenize.generate_tokens(io.StringIO(src).readline):
        if tok.type not in skip:
            code.update(range(tok.start[0], tok.end[0] + 1))
    return len((code & keep) - doc)


def _requires(dist: str) -> set[str]:
    """Runtime requirements of an installed package on this platform (no extras)."""
    try:
        reqs = metadata.requires(dist) or []
    except metadata.PackageNotFoundError:
        return set()
    names = set()
    for line in reqs:
        req = Requirement(line)
        if req.marker is None or req.marker.evaluate({"extra": ""}):
            names.add(canonicalize_name(req.name))
    return names


def closure(dist: str) -> set[str]:
    seen, todo = set(), [dist.lower()]
    while todo:
        d = todo.pop()
        if d not in seen:
            seen.add(d)
            todo.extend(_requires(d) - seen)
    return seen


def import_time(module: str, repeats: int = 5) -> float:
    """Median cold import time in a fresh interpreter (after one warm-up for the disk cache)."""
    code = (
        f"import sys, time; sys.path[:0] = [{str(HERE)!r}, {str(ROOT / '04-ai-agents')!r}]; "
        f"t = time.perf_counter(); import {module}; print(time.perf_counter() - t)"
    )
    runs = [float(subprocess.check_output([sys.executable, "-c", code], cwd=ROOT)) for _ in range(repeats + 1)]
    return round(statistics.median(runs[1:]), 3)


def framework_costs() -> dict:
    base = closure("ai-engineering-playground")  # what the project already installs
    out = {}
    for name in CONFIGS:
        pkg = PACKAGES[name]
        new = sorted(closure(pkg) - base) if pkg else []
        out[name] = {
            "code_lines": sum(code_lines(p, names) for p, names in IMPLEMENTATION[name]),
            "package": pkg,
            "new_dependencies": len(new),
            "new_dependency_names": new,
            "import_s": import_time(IMPORTS[name]),
        }
    return out


def to_markdown(cells: list[dict], costs: dict) -> str:
    lines = [
        "| Framework | Task success | Avg LLM calls | Avg tool calls | $ / 1K tasks | p50 s | p95 s "
        "| Code lines | New deps | Import s |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for c in cells:
        k = costs[c["config"]]
        lines.append(
            f"| {c['config']} | {c['success']:.0%} | {c['avg_llm_calls']} | {c['avg_tool_calls']} | "
            f"${c['cost_per_1k_tasks_usd']:.2f} | {c['p50_latency_s']} | {c['p95_latency_s']} | "
            f"{k['code_lines']} | {k['new_dependencies']} | {k['import_s']} |"
        )
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--configs", nargs="+", default=CONFIGS, choices=CONFIGS)
    ap.add_argument("--model", default="fast")
    ap.add_argument("--effort", default="low")
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--out", default=str(HERE / "results" / "latest.json"))
    args = ap.parse_args()

    tasks = load_tasks()[: args.limit]
    llm = LLM(log_name="p5_frameworks")
    cells = []
    for name in args.configs:
        print(f"running {name} on {len(tasks)} tasks...", file=sys.stderr)
        with ThreadPoolExecutor(max_workers=args.workers) as pool:
            rows = list(pool.map(lambda t, n=name: run_one(llm, n, t, args.model, args.effort), tasks))
        cell = summarize(name, rows)
        if cell["errors"] == cell["n"]:
            sys.exit(f"All {cell['n']} tasks failed for {name}: {rows[0]['error']}")
        cells.append(cell)

    costs = framework_costs()
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    report = {"model": args.model, "effort": args.effort, "cells": cells, "framework_costs": costs}
    out.write_text(json.dumps({**report, "usage": llm.tracker.summary()}, indent=2))
    print(to_markdown(cells, costs))
    print(f"\nTotal spend: ${llm.tracker.summary().get('total_cost_usd', 0):.4f}  ->  {out}", file=sys.stderr)


if __name__ == "__main__":
    main()
