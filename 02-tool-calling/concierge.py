"""Ops Concierge: the tool-use loop, written by hand.

Every agent framework is a variation of this loop:

    send messages + tool definitions
    while the reply contains tool_use blocks:
        append the assistant turn unchanged (it may hold thinking blocks too)
        run every requested tool (concurrently: they are independent)
        append ALL tool_result blocks in ONE user message
        call the model again
    return the final text

The loop is bounded (`max_turns`) because a model that keeps calling tools is
a cost incident waiting to happen.
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from pathlib import Path

from ops_backend import OpsBackend
from ops_tools import STRICT_TOOLS, TOOLS, ToolOutcome, execute, registry

from common import LLM

SYSTEM = """You are the Nimbus Cloud Ops Concierge. You answer questions from Nimbus customers' engineers about their workspaces, runs, invoices and the platform, using the tools provided.

Rules:
- Never guess account data (plans, run status, invoices, usage). Look it up with a tool.
- For policies, prices and fixes, use search_docs rather than memory.
- When several lookups are independent, request them in the same turn.
- If a tool returns a transient error, retry it once. If something is not found, say so plainly.
- You can only read data. If asked to change or delete something, say you can't do that and point to the right place.
- Answer in at most 4 sentences. Include the specific IDs, numbers and statuses you found."""

TASKS_FILE = Path(__file__).resolve().parent / "tasks.jsonl"


@dataclass
class Trace:
    question: str
    answer: str = ""
    turns: int = 0
    tool_calls: list[ToolOutcome] = field(default_factory=list)
    parallel_turns: int = 0  # turns where the model requested 2+ tools at once
    cost_usd: float = 0.0
    latency_s: float = 0.0
    stop: str = ""  # end_turn | max_turns | max_tokens | error

    @property
    def tool_errors(self) -> int:
        return sum(o.is_error for o in self.tool_calls)


def run_agent(
    llm: LLM,
    question: str,
    backend: OpsBackend | None = None,
    model: str = "fast",
    effort: str | None = "low",
    max_turns: int = 8,
    tool_timeout_s: float = 10.0,
    strict: bool = True,
) -> Trace:
    backend = backend or OpsBackend()
    funcs = registry(backend)
    tools = STRICT_TOOLS if strict else TOOLS
    trace = Trace(question)
    messages: list[dict] = [{"role": "user", "content": question}]
    start = time.perf_counter()
    try:
        for _ in range(max_turns):
            res = llm.complete(
                messages,
                system=SYSTEM,
                model=model,
                max_tokens=4096,
                effort=effort,
                tools=tools,
                tag=f"concierge:{model}",
            )
            trace.turns += 1
            trace.cost_usd += res.cost_usd
            response = res.response
            tool_uses = [b for b in response.content if getattr(b, "type", None) == "tool_use"]
            if not tool_uses:
                trace.answer, trace.stop = res.text, response.stop_reason or "end_turn"
                return trace
            if len(tool_uses) > 1:
                trace.parallel_turns += 1
            # Append the assistant turn exactly as received: tool_use ids must match,
            # and thinking blocks must be passed back unchanged.
            messages.append({"role": "assistant", "content": response.content})
            outcomes = execute([(b.id, b.name, dict(b.input)) for b in tool_uses], funcs, tool_timeout_s)
            trace.tool_calls.extend(outcomes)
            messages.append({"role": "user", "content": [o.as_block() for o in outcomes]})
        trace.stop = "max_turns"
        return trace
    finally:
        trace.latency_s = time.perf_counter() - start


# -------------------------------------------------------------------- scoring


def normalize(text: str) -> str:
    """Lowercase, treat _ and - as spaces, drop thousands separators and '$'."""
    text = re.sub(r"(\d),(\d{3})", r"\1\2", text.lower()).replace("$", "")
    return re.sub(r"\s+", " ", re.sub(r"[_\-]", " ", text))


def load_tasks(path: Path = TASKS_FILE) -> list[dict]:
    with path.open() as f:
        return [json.loads(line) for line in f if line.strip()]


def score_task(trace: Trace, task: dict) -> dict:
    """A task passes when the answer contains every expected fact.

    `expect` is a list of any-of groups: [["pro"], ["2", "two"]] means the answer
    must mention "pro" AND ("2" OR "two"). Deterministic: no LLM judge needed."""
    answer = normalize(trace.answer)
    facts_ok = all(any(normalize(alt) in answer for alt in group) for group in task["expect"])
    called = {o.name for o in trace.tool_calls}
    required = set(task.get("tools", []))
    return {
        "id": task["id"],
        "passed": facts_ok and trace.stop != "max_turns",
        "tool_recall": len(required & called) / len(required) if required else 1.0,
        "tool_calls": len(trace.tool_calls),
        "turns": trace.turns,
    }
