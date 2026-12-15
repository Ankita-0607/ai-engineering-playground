"""Project 4's agent as a LangGraph graph.

    START ─► plan ─► agent ──(tool calls?)──► tools ─┐
                       ▲                             │
                       └─────────────────────────────┘
                       │ (no tool calls)
                       ▼
                    review ─► END        (human-in-the-loop: pauses for approval)

What LangGraph adds over Project 4's loop:
- State is a typed dict that the graph merges after every node.
- Checkpointing is built in: pass a checkpointer and a thread_id, and every
  step is saved; `graph.get_state(config)` shows where a run is.
- `interrupt()` pauses a run mid-graph until a human answers, then resumes it
  from the checkpoint with `Command(resume=...)`.

What it does NOT change: the model calls still go through common.LLM and the
tools are Project 4's Toolbox, so cost tracking and tool behaviour are identical.
"""

from __future__ import annotations

import operator
from typing import Annotated, TypedDict

import _p5_paths  # noqa: F401
from agent import MEMORY_RULES, SYSTEM, block_to_dict, make_plan
from agent_tools import Toolbox
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from common import LLM


class ResearchState(TypedDict, total=False):
    question: str
    plan: list[str]
    messages: Annotated[list[dict], operator.add]  # nodes return new messages; LangGraph appends
    steps: int
    tool_calls: Annotated[list[dict], operator.add]
    answer: str
    status: str
    review: str  # "approved", or the reviewer's note


def build_graph(
    llm: LLM,
    toolbox: Toolbox,
    model: str = "fast",
    effort: str | None = "low",
    max_steps: int = 10,
    require_approval: bool = False,
    checkpointer=None,
):
    system = SYSTEM + (MEMORY_RULES if toolbox.memory is not None else "")

    def plan(state: ResearchState) -> dict:
        steps = make_plan(llm, state["question"], model, effort)
        prompt = state["question"] + "\n\nYour plan (adapt it if the results call for it):\n"
        prompt += "\n".join(f"{i}. {s}" for i, s in enumerate(steps, start=1))
        return {"plan": steps, "messages": [{"role": "user", "content": prompt}], "steps": 0}

    def agent(state: ResearchState) -> dict:
        res = llm.complete(
            state["messages"],
            system=system,
            model=model,
            max_tokens=4096,
            effort=effort,
            tools=toolbox.tools,
            tag=f"langgraph:{model}",
        )
        content = [block_to_dict(b) for b in res.response.content]
        if not any(b.get("type") == "tool_use" for b in content):
            return {"answer": res.text, "steps": state["steps"] + 1, "status": "done"}
        return {"messages": [{"role": "assistant", "content": content}], "steps": state["steps"] + 1}

    def tools(state: ResearchState) -> dict:
        uses = [b for b in state["messages"][-1]["content"] if b.get("type") == "tool_use"]
        outcomes = toolbox.run([(b["id"], b["name"], dict(b["input"])) for b in uses])
        return {
            "messages": [{"role": "user", "content": [o.as_block() for o in outcomes]}],
            "tool_calls": [{"name": o.name, "input": o.input, "is_error": o.is_error} for o in outcomes],
        }

    def review(state: ResearchState) -> dict:
        if not require_approval:
            return {"review": "auto-approved"}
        # Pauses the run here. The graph's state is checkpointed; a human (or a UI)
        # resumes it with Command(resume="approved") or a note asking for changes.
        decision = interrupt({"question": state["question"], "report": state["answer"]})
        return {"review": decision}

    def route(state: ResearchState) -> str:
        if state.get("status") == "done":
            return "review"
        if state["steps"] >= max_steps:
            return "stop"
        return "tools"

    g = StateGraph(ResearchState)
    g.add_node("plan", plan)
    g.add_node("agent", agent)
    g.add_node("tools", tools)
    g.add_node("review", review)
    g.add_node("stop", lambda state: {"status": "max_steps"})
    g.add_edge(START, "plan")
    g.add_edge("plan", "agent")
    g.add_conditional_edges("agent", route, {"review": "review", "tools": "tools", "stop": "stop"})
    g.add_edge("tools", "agent")
    g.add_edge("review", END)
    g.add_edge("stop", END)
    return g.compile(checkpointer=checkpointer or InMemorySaver())


def run_langgraph(
    llm: LLM, question: str, toolbox: Toolbox | None = None, model: str = "fast", effort="low", thread_id="t1"
) -> dict:
    graph = build_graph(llm, toolbox or Toolbox(), model=model, effort=effort)
    final = graph.invoke({"question": question}, {"configurable": {"thread_id": thread_id}, "recursion_limit": 50})
    return {
        "answer": final.get("answer", ""),
        "status": final.get("status", "error"),
        "steps": final.get("steps", 0),
        "tool_calls": len(final.get("tool_calls", [])),
    }
