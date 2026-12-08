"""A multi-agent team: planner -> researchers (in parallel) -> writer.

    planner     splits the question into independent sub-questions (structured output)
    researcher  one agent per sub-question, each with its own short context
    writer      turns the researchers' findings into one report

Why split at all? Each researcher's context holds only its own lookups, the
researchers run in parallel, and a cheaper model can do the reading while a
stronger one plans and writes. What it costs: more model calls, a lossy
hand-off (the writer sees findings, not raw data) and more moving parts.
Whether that trade pays off is what run_research.py measures.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

from agent import AgentState, run_agent
from agent_tools import Toolbox
from pydantic import BaseModel, Field

from common import LLM

PLANNER_SYSTEM = """You lead a small research team for Nimbus Cloud support. Split the question into 2 to 4 independent sub-questions, each answerable on its own by a researcher with these tools: get_account, get_run, list_runs, list_invoices, get_status (account and platform data) and search_docs (product docs: plans, prices, policies, fixes).
Each sub-question must name the workspace, run or invoice IDs it concerns. Do not answer the question."""

RESEARCHER_TASK = """You are one researcher on a team. Answer ONLY this sub-question, as part of the larger question below. Report the specific facts you found (IDs, numbers, plan names, doc facts) in at most 5 bullets.

Sub-question: {sub}

Larger question (for context only): {question}"""

WRITER_SYSTEM = """You write short research reports for Nimbus Cloud's support team from your researchers' findings. Use ONLY the findings. If they conflict or something is missing, say so.

Write at most 8 short sentences or bullets that answer every part of the question, with the specific IDs, numbers, plan names and doc facts from the findings."""


class SubQuestions(BaseModel):
    sub_questions: list[str] = Field(description="2 to 4 independent sub-questions.")


def run_team(
    llm: LLM,
    question: str,
    toolbox: Toolbox | None = None,
    lead_model: str = "fast",
    researcher_model: str = "fast",
    effort: str | None = "low",
    max_steps: int = 6,
) -> dict:
    toolbox = toolbox or Toolbox()
    plan, _ = llm.parse(
        question,
        SubQuestions,
        system=PLANNER_SYSTEM,
        model=lead_model,
        max_tokens=2048,
        effort=effort,
        tag=f"team-plan:{lead_model}",
    )
    subs = plan.sub_questions[:4]

    def research(sub: str) -> AgentState:
        return run_agent(
            llm,
            RESEARCHER_TASK.format(sub=sub, question=question),
            toolbox,
            model=researcher_model,
            effort=effort,
            max_steps=max_steps,
            plan=False,
        )

    with ThreadPoolExecutor(max_workers=max(1, len(subs))) as pool:
        states = list(pool.map(research, subs))

    findings = "\n\n".join(
        f"<finding sub_question={i}>\nSub-question: {sub}\n{st.answer or '(researcher stopped: ' + st.status + ')'}\n"
        f"</finding>"
        for i, (sub, st) in enumerate(zip(subs, states, strict=True), start=1)
    )
    res = llm.complete(
        f"{findings}\n\nQuestion: {question}",
        system=WRITER_SYSTEM,
        model=lead_model,
        max_tokens=4096,
        effort=effort,
        tag=f"team-write:{lead_model}",
    )
    return {
        "answer": res.text,
        "status": "done",
        "sub_questions": subs,
        "steps": sum(st.steps for st in states),
        "tool_calls": sum(len(st.tool_calls) for st in states),
        "researcher_status": [st.status for st in states],
    }
