"""A research agent built from scratch: plan, then act and observe in a loop.

    plan     one structured call: the steps the agent intends to take
    act      the model requests tools (several at once when independent)
    observe  tool results go back in ONE user message; repeat until it answers

Three things separate this from Project 2's loop, and they are the agent
engineering concerns this project is about:

1. Explicit state. `AgentState` holds the plan, the messages (as plain JSON),
   the step count and every tool call. Nothing lives only in local variables.
2. Limits. `max_steps` bounds the loop; hitting it is a recorded outcome.
3. Checkpoints. The state is written to disk after the plan and after every
   step, so a crashed or interrupted run resumes without repeating tool calls
   (which, for tools with side effects, could mean doing something twice).
"""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from agent_tools import Toolbox
from pydantic import BaseModel, Field

from common import LLM, UsageTracker

HERE = Path(__file__).resolve().parent
TASKS_FILE = HERE / "tasks.jsonl"

SYSTEM = """You are a research agent for Nimbus Cloud's support team. You investigate a customer's question with the tools provided and write a short report.

Rules:
- Never guess account data (plan, usage, runs, invoices, members). Look it up.
- Never answer policies, prices, limits or fixes from memory. Use search_docs.
- Request independent lookups in the same turn.
- If a tool returns a transient error, retry it once. If something is not found, say so.
- You can only read data. If an action is needed, say who should take it and how.

Finish with the report: at most 8 short sentences or bullets that answer every part of the question, with the specific IDs, numbers, plan names and doc facts you found."""

MEMORY_RULES = """

Long-term memory:
- Start by calling recall with the main topics of the question. Notes are from earlier tasks.
- Trust notes for policies, prices and limits. Always re-check live account data with the ops tools.
- Before your report, save any new durable fact (a price, limit or policy you looked up) with save_note."""


class Plan(BaseModel):
    steps: list[str] = Field(description="At most 5 concrete lookups or checks, in order.")


PLAN_SYSTEM = """You plan research for Nimbus Cloud support questions. Tools available to the researcher: get_account, get_run, list_runs, list_invoices, get_status (account and platform data) and search_docs (product docs: plans, prices, policies, fixes).
Write at most 5 short steps. Each step names what to look up and why. Do not answer the question."""


@dataclass
class AgentState:
    question: str
    plan: list[str] = field(default_factory=list)
    messages: list[dict] = field(default_factory=list)  # plain JSON, so the state can be checkpointed
    steps: int = 0  # model calls in the act/observe loop
    tool_calls: list[dict] = field(default_factory=list)
    answer: str = ""
    status: str = "new"  # new | acting | done | max_steps | error

    def save(self, path: Path | None) -> None:
        if path:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(asdict(self), indent=1, default=str))
            tmp.replace(path)  # atomic: a crash mid-write never leaves a half checkpoint

    @classmethod
    def load(cls, path: Path) -> AgentState:
        return cls(**json.loads(path.read_text()))


def block_to_dict(block: Any) -> dict:
    """An SDK content block as plain JSON, keeping every field (thinking signatures included).

    Blocks must go back to the API unchanged; dumping them to dicts is what makes
    the conversation checkpointable without losing anything."""
    if isinstance(block, dict):
        return block
    if hasattr(block, "model_dump"):
        return block.model_dump(mode="json", exclude_none=True)
    return {k: v for k, v in vars(block).items() if v is not None}


def make_plan(llm: LLM, question: str, model: str, effort: str | None) -> list[str]:
    plan, _ = llm.parse(
        question, Plan, system=PLAN_SYSTEM, model=model, max_tokens=2048, effort=effort, tag=f"plan:{model}"
    )
    return plan.steps[:5]


def run_agent(
    llm: LLM,
    question: str,
    toolbox: Toolbox | None = None,
    model: str = "fast",
    effort: str | None = "low",
    max_steps: int = 10,
    plan: bool = True,
    checkpoint: Path | None = None,
    resume: bool = False,
) -> AgentState:
    """Plan (optional), then loop: call the model, run the tools it asks for, repeat."""
    toolbox = toolbox or Toolbox()
    if resume and checkpoint and checkpoint.exists():
        state = AgentState.load(checkpoint)
        if state.status in ("done", "max_steps"):
            return state
    else:
        state = AgentState(question)

    system = SYSTEM + (MEMORY_RULES if toolbox.memory is not None else "")
    if not state.messages:
        if plan:
            state.plan = make_plan(llm, question, model, effort)
        prompt = question
        if state.plan:
            prompt += "\n\nYour plan (adapt it if the results call for it):\n" + "\n".join(
                f"{i}. {s}" for i, s in enumerate(state.plan, start=1)
            )
        state.messages = [{"role": "user", "content": prompt}]
        state.status = "acting"
        state.save(checkpoint)

    while state.steps < max_steps:
        res = llm.complete(
            state.messages,
            system=system,
            model=model,
            max_tokens=4096,
            effort=effort,
            tools=toolbox.tools,
            tag=f"agent:{model}",
        )
        state.steps += 1
        content = [block_to_dict(b) for b in res.response.content]
        tool_uses = [b for b in content if b.get("type") == "tool_use"]
        if not tool_uses:
            state.answer, state.status = res.text, "done"
            state.save(checkpoint)
            return state
        state.messages.append({"role": "assistant", "content": content})
        outcomes = toolbox.run([(b["id"], b["name"], dict(b["input"])) for b in tool_uses])
        state.tool_calls += [{"name": o.name, "input": o.input, "is_error": o.is_error} for o in outcomes]
        state.messages.append({"role": "user", "content": [o.as_block() for o in outcomes]})
        state.save(checkpoint)

    state.status = "max_steps"
    state.save(checkpoint)
    return state


# ------------------------------------------------------------------ bookkeeping


def task_llm(llm: LLM) -> LLM:
    """A view of `llm` with its own tracker, so each task's cost can be summed."""
    return LLM(client=llm.client, tracker=UsageTracker(), use_fallbacks=llm.use_fallbacks)


def merge_usage(into: LLM, task: LLM) -> dict:
    for r in task.tracker.records:
        into.tracker.add(r)
    recs = task.tracker.records
    return {"llm_calls": len(recs), "cost_usd": round(sum(r.cost_usd for r in recs), 6)}


# ---------------------------------------------------------------------- scoring


def normalize(text: str) -> str:
    """Lowercase, treat _ and - as spaces, drop thousands separators and '$' (as in Project 2)."""
    text = re.sub(r"(\d),(\d{3})", r"\1\2", text.lower()).replace("$", "")
    return re.sub(r"\s+", " ", re.sub(r"[_\-]", " ", text))


def mentions(answer: str, alt: str) -> bool:
    """Does `answer` mention `alt`? Words match as prefixes ("concurren" matches
    "concurrency"); numbers must match whole ("1000" does not match "100000")."""
    alt = normalize(alt)
    tail = r"(?![\d])" if alt[-1].isdigit() else ""
    return re.search(r"(?<![a-z0-9.])" + re.escape(alt) + tail, normalize(answer)) is not None


def load_tasks(path: Path = TASKS_FILE) -> list[dict]:
    with path.open() as f:
        return [json.loads(line) for line in f if line.strip()]


def score(answer: str, task: dict) -> dict:
    """A task passes when the report mentions every expected fact (any-of groups)."""
    missing = [group[0] for group in task["expect"] if not any(mentions(answer, alt) for alt in group)]
    return {"passed": not missing, "missing": missing}
