"""The baseline that is not an agent: fetch everything relevant in code, then make one call.

If the questions are predictable ("about workspace X"), code can decide what to
fetch: every account record for the workspaces mentioned, the details of their
runs, the status page and the top doc sections. The model only writes. This is
the "when NOT to build an agent" arm of the experiment: no loop, no tool
choice, one model call, fully predictable cost.
"""

from __future__ import annotations

import json
import re
import time

from agent_tools import Toolbox, search_docs
from ops_backend import WORKSPACES

from common import LLM

SYSTEM = """You write short research reports for Nimbus Cloud's support team. Use ONLY the account data and doc sections provided. If something needed is missing, say so.

Write at most 8 short sentences or bullets that answer every part of the question, with the specific IDs, numbers, plan names and doc facts from the data."""


def gather(question: str, toolbox: Toolbox, k_docs: int = 5) -> dict:
    """Deterministic retrieval: what a developer would fetch for any question about a workspace."""
    b = toolbox.backend
    workspaces = re.findall(r"ws_[a-z0-9]+", question) or list(WORKSPACES)  # none named: fetch all
    data: dict = {"status": b.get_status(), "workspaces": {}}
    for ws in dict.fromkeys(workspaces):
        if ws not in WORKSPACES:
            continue
        runs = [b.get_run(r["run_id"]) for r in b.list_runs(ws)]
        data["workspaces"][ws] = {"account": b.get_account(ws), "runs": runs, "invoices": b.list_invoices(ws)}
    data["docs"] = search_docs(question, k=k_docs)
    return data


def run_workflow(llm: LLM, question: str, toolbox: Toolbox | None = None, model: str = "fast", effort="low"):
    toolbox = toolbox or Toolbox()
    start = time.perf_counter()
    data = gather(question, toolbox)
    prompt = f"<data>\n{json.dumps(data, indent=1)}\n</data>\n\nQuestion: {question}"
    res = llm.complete(prompt, system=SYSTEM, model=model, max_tokens=4096, effort=effort, tag=f"workflow:{model}")
    return {"answer": res.text, "status": "done", "steps": 1, "tool_calls": 0, "latency_s": time.perf_counter() - start}
