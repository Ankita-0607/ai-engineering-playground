"""Tool definitions (JSON Schema) and the executor that runs them safely.

Three rules make tool calling reliable in production, and all three live here:

1. Strict schemas. `strict: true` + `additionalProperties: false` means the API
   guarantees every `tool_use.input` matches the schema exactly.
2. Errors are results, not crashes. A failed tool returns a `tool_result` with
   `is_error: true` and a message the model can act on ("not found", "transient,
   retry"). Dropping the result, or raising, breaks the conversation.
3. Every tool call has a timeout. One hung upstream must not hang the agent.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from dataclasses import dataclass

from ops_backend import NotFoundError, OpsBackend, TransientToolError

from common import load_corpus


def _schema(properties: dict, required: list[str]) -> dict:
    return {"type": "object", "properties": properties, "required": required, "additionalProperties": False}


WORKSPACE_ID = {"type": "string", "description": "Workspace ID, e.g. ws_acme."}

TOOLS: list[dict] = [
    {
        "name": "get_account",
        "description": "Get a workspace's plan, region, member count and limit, runs used this month vs included "
        "runs, concurrent runs active vs limit, and spend cap.",
        "input_schema": _schema({"workspace_id": WORKSPACE_ID}, ["workspace_id"]),
    },
    {
        "name": "get_run",
        "description": "Get one run by ID (run_...): job, status, duration, start time, error and log tail.",
        "input_schema": _schema({"run_id": {"type": "string", "description": "Run ID, e.g. run_1002."}}, ["run_id"]),
    },
    {
        "name": "list_runs",
        "description": "List a workspace's recent runs, optionally filtered by job name and/or status.",
        "input_schema": _schema(
            {
                "workspace_id": WORKSPACE_ID,
                "job": {"type": ["string", "null"], "description": "Job name filter, or null for all jobs."},
                "status": {
                    "type": ["string", "null"],
                    "description": "Status filter (SUCCEEDED, FAILED, TIMED_OUT, QUEUED, REJECTED), or null for all.",
                },
            },
            ["workspace_id", "job", "status"],
        ),
    },
    {
        "name": "list_invoices",
        "description": "List a workspace's invoices: ID, date, amount, description, status.",
        "input_schema": _schema({"workspace_id": WORKSPACE_ID}, ["workspace_id"]),
    },
    {
        "name": "get_status",
        "description": "Get the Nimbus platform status page: overall status and open incidents with their region.",
        "input_schema": _schema({}, []),
    },
    {
        "name": "search_docs",
        "description": "Search the Nimbus product docs (plans, pricing, limits, billing policy, troubleshooting). "
        "Returns the best-matching doc sections. Use it for policy questions and fixes.",
        "input_schema": _schema({"query": {"type": "string", "description": "Keywords to search for."}}, ["query"]),
    },
]
STRICT_TOOLS = [{**t, "strict": True} for t in TOOLS]


# ---------------------------------------------------------------- search_docs

_WORD = re.compile(r"[a-z0-9_]+")


def _sections() -> list[dict]:
    out = []
    for doc in load_corpus():
        for part in re.split(r"\n(?=## )", doc.text):
            heading = part.splitlines()[0].lstrip("# ").strip()
            out.append({"doc": doc.doc_id, "section": heading, "text": part.strip()})
    return out


_SECTIONS = _sections()


def search_docs(query: str, k: int = 3) -> list[dict]:
    """Keyword-overlap search. Deliberately simple: Project 3 builds real retrieval."""
    q = set(_WORD.findall(query.lower()))
    scored = []
    for s in _SECTIONS:
        words = _WORD.findall(s["text"].lower())
        score = sum(words.count(t) for t in q) / (1 + len(words) ** 0.5)
        if score > 0:
            scored.append((score, s))
    scored.sort(key=lambda x: -x[0])
    return [{**s, "text": s["text"][:1200]} for _, s in scored[:k]]


# ------------------------------------------------------------------- executor


@dataclass
class ToolOutcome:
    tool_use_id: str
    name: str
    input: dict
    content: str
    is_error: bool

    def as_block(self) -> dict:
        block = {"type": "tool_result", "tool_use_id": self.tool_use_id, "content": self.content}
        if self.is_error:
            block["is_error"] = True
        return block


def registry(backend: OpsBackend) -> dict[str, Callable[..., object]]:
    return {
        "get_account": backend.get_account,
        "get_run": backend.get_run,
        "list_runs": backend.list_runs,
        "list_invoices": backend.list_invoices,
        "get_status": backend.get_status,
        "search_docs": search_docs,
    }


def execute(
    calls: list[tuple[str, str, dict]],
    funcs: dict[str, Callable[..., object]],
    timeout_s: float = 10.0,
) -> list[ToolOutcome]:
    """Run (tool_use_id, name, input) calls concurrently, each with a timeout.

    Results come back in the same order as the calls, so they can all go back
    to the model in one user message, which is what parallel tool use expects."""

    def run_one(name: str, args: dict) -> object:
        if name not in funcs:
            raise KeyError(f"unknown tool {name!r}")
        return funcs[name](**args)

    pool = ThreadPoolExecutor(max_workers=max(1, len(calls)))
    try:
        futures = [pool.submit(run_one, name, args) for _, name, args in calls]
        outcomes = []
        for (tid, name, args), fut in zip(calls, futures, strict=True):
            try:
                content, is_error = json.dumps(fut.result(timeout=timeout_s)), False
            except FutureTimeout:
                content, is_error = f"{name} timed out after {timeout_s}s (transient, safe to retry)", True
            except TransientToolError as exc:
                content, is_error = str(exc), True
            except NotFoundError as exc:
                content, is_error = f"Not found: {exc}", True
            except Exception as exc:  # bad arguments, bugs: tell the model, don't crash the loop
                content, is_error = f"{type(exc).__name__}: {exc}", True
            outcomes.append(ToolOutcome(tid, name, args, content, is_error))
        return outcomes
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
