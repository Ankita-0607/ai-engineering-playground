from types import SimpleNamespace

import pytest
from agent import SYSTEM, AgentState, Plan, block_to_dict, load_tasks, mentions, run_agent, score
from agent_tools import Toolbox, search_docs
from memory import LongTermMemory
from run_research import run_one, summarize
from team import PLANNER_SYSTEM, WRITER_SYSTEM, SubQuestions, run_team
from workflow import gather, run_workflow

from common import LLM
from tests.fakes import FakeClient, fake_message, fake_tool_message


def test_tasks_file_is_well_formed():
    tasks = load_tasks()
    assert len(tasks) == 10 and len({t["id"] for t in tasks}) == 10
    for t in tasks:
        assert t["question"] and all(isinstance(g, list) and g for g in t["expect"])


def test_numbers_match_whole_and_words_match_as_prefixes():
    assert mentions("Included runs: 1,000.", "1000")
    assert not mentions("Included runs: 100,000.", "1000")  # the bug a plain substring check has
    assert not mentions("in 2025", "25")
    assert mentions("the concurrency limit", "concurren") and mentions("it costs $4.96", "4.96")
    assert mentions("invoice inv-0343", "inv_0343") and mentions("runs up to 24 hours", "24 h")
    task = {"expect": [["enterprise"], ["1500"]]}
    assert score("Enterprise, from $1,500/month.", task) == {"passed": True, "missing": []}
    assert score("Enterprise.", task) == {"passed": False, "missing": ["1500"]}


def test_search_docs_uses_project_3_heading_chunks():
    top = search_docs("Pro overage price per 1,000 runs")[0]
    assert top["section"] == "Plans and Limits > Overages" and "$0.40" in top["text"]


def test_agent_plans_then_acts_and_checkpoints(tmp_path):
    client = FakeClient(
        [
            fake_message(parsed=Plan(steps=["get_account ws_acme", "search overage price"])),
            fake_tool_message([("get_account", {"workspace_id": "ws_acme"}), ("search_docs", {"query": "overage"})]),
            fake_message(text="ws_acme is 12,400 runs over; $4.96."),
        ]
    )
    ckpt = tmp_path / "R01.json"
    st = run_agent(LLM(client=client), "How much overage?", model="fast", checkpoint=ckpt)
    assert st.status == "done" and st.steps == 2 and st.plan == ["get_account ws_acme", "search overage price"]
    assert [c["name"] for c in st.tool_calls] == ["get_account", "search_docs"]
    first_prompt = client.calls[1][2]["messages"][0]["content"]
    assert "1. get_account ws_acme" in first_prompt  # the plan is handed to the acting loop
    assert client.calls[1][2]["system"] == SYSTEM
    results = client.calls[2][2]["messages"][-1]["content"]
    assert [b["type"] for b in results] == ["tool_result", "tool_result"]  # parallel results in ONE message
    saved = AgentState.load(ckpt)
    assert saved.status == "done" and saved.answer.startswith("ws_acme")


class CrashingClient(FakeClient):
    """Raises on the Nth call, like a process killed mid-run."""

    def __init__(self, responses, crash_on: int):
        super().__init__(responses)
        self.crash_on = crash_on

    def next_response(self, params):
        if len(self.calls) == self.crash_on:
            raise ConnectionError("simulated crash")
        return super().next_response(params)


def test_resume_from_checkpoint_does_not_repeat_tool_calls(tmp_path):
    ckpt = tmp_path / "state.json"
    first = CrashingClient(
        [
            fake_message(parsed=Plan(steps=["look up the run"])),
            fake_tool_message([("get_run", {"run_id": "run_1002"})]),
        ],
        crash_on=3,
    )
    toolbox = Toolbox()
    with pytest.raises(ConnectionError):
        run_agent(LLM(client=first), "Why did run_1002 fail?", toolbox, checkpoint=ckpt)
    assert toolbox.backend.calls == ["get_run"] and AgentState.load(ckpt).steps == 1

    second = FakeClient([fake_message(text="Missing pandas: add it to requirements.txt and redeploy.")])
    st = run_agent(LLM(client=second), "Why did run_1002 fail?", toolbox, checkpoint=ckpt, resume=True)
    assert st.status == "done" and st.steps == 2
    assert toolbox.backend.calls == ["get_run"]  # the tool was not called again
    assert len(second.calls) == 1  # no second planning call either
    assert second.calls[0][2]["messages"][-1]["content"][0]["type"] == "tool_result"


def test_step_limit_is_a_recorded_outcome():
    client = FakeClient([fake_tool_message([("get_status", {})]) for _ in range(3)])
    st = run_agent(LLM(client=client), "loop forever", plan=False, max_steps=3)
    assert st.status == "max_steps" and st.steps == 3 and len(st.tool_calls) == 3


def test_block_to_dict_keeps_thinking_signature():
    block = SimpleNamespace(type="thinking", thinking="", signature="sig123", extra=None)
    assert block_to_dict(block) == {"type": "thinking", "thinking": "", "signature": "sig123"}


def test_memory_saves_and_recalls_across_tasks(tmp_path):
    path = tmp_path / "notes.json"
    mem = LongTermMemory(path)
    assert mem.recall("anything") == []
    mem.save_note("Pro overage price", "Pro: $0.40 per 1,000 runs over 100,000 (plans-and-limits).")
    mem.save_note("Support SLA", "Pro support: email, 1 business day.")
    assert mem.recall("overage price")[0]["topic"] == "Pro overage price"
    assert LongTermMemory(path).notes == mem.notes  # persisted
    assert {"recall", "save_note"} <= {t["name"] for t in Toolbox(memory=mem).tools}
    assert "recall" not in {t["name"] for t in Toolbox().tools}


def test_memory_rules_are_added_only_with_memory():
    client = FakeClient([fake_message(text="done")])
    run_agent(LLM(client=client), "q", Toolbox(memory=LongTermMemory()), plan=False)
    assert "Long-term memory" in client.calls[0][2]["system"]


def test_workflow_fetches_named_workspace_and_makes_one_call():
    tb = Toolbox()
    data = gather("Audit ws_beta's invoices", tb)
    assert list(data["workspaces"]) == ["ws_beta"] and data["workspaces"]["ws_beta"]["runs"][0]["error"]
    assert set(gather("Any incidents?", Toolbox())["workspaces"]) == {"ws_acme", "ws_beta"}  # none named: all
    client = FakeClient([fake_message(text="report")])
    out = run_workflow(LLM(client=client), "Audit ws_beta", Toolbox())
    assert out["answer"] == "report" and len(client.calls) == 1 and "QUOTA_EXCEEDED" in str(client.calls[0][2])


class RoutingClient(FakeClient):
    """Answers by role, so the team's parallel researchers can run in any order."""

    def next_response(self, params):
        system = params.get("system")
        if system == PLANNER_SYSTEM:
            return fake_message(parsed=SubQuestions(sub_questions=["ws_acme usage?", "Pro overage price?"]))
        if system == WRITER_SYSTEM:
            return fake_message(text="final report", model=params["model"])
        sub = params["messages"][0]["content"].split("Sub-question: ")[1].split("\n")[0]
        return fake_message(text=f"finding for {sub}")


def test_team_plans_researches_in_parallel_and_writes():
    client = RoutingClient()
    out = run_team(LLM(client=client), "What will ws_acme pay?", lead_model="smart", researcher_model="fast")
    assert out["answer"] == "final report" and out["sub_questions"] == ["ws_acme usage?", "Pro overage price?"]
    writer_call = next(c for c in client.calls if c[2].get("system") == WRITER_SYSTEM)
    prompt = writer_call[2]["messages"][0]["content"]
    assert "finding for ws_acme usage?" in prompt and "finding for Pro overage price?" in prompt
    assert writer_call[2]["model"] == "claude-opus-5-5"  # lead tier
    researcher_models = {c[2]["model"] for c in client.calls if "tools" in c[2]}
    assert researcher_models == {"claude-haiku-5-5"}


def test_run_one_records_cost_and_survives_errors():
    llm = LLM(client=FakeClient([fake_message(text="Enterprise, from $1,500, with a BAA; eu-west works.")]))
    task = {"id": "T", "question": "q about ws_beta", "expect": [["enterprise"], ["1500"]]}
    row = run_one(llm, "workflow-fast", {"kind": "workflow", "model": "fast"}, task, "low", None)
    assert row["passed"] and row["llm_calls"] == 1 and row["cost_usd"] > 0 and row["error"] is None
    assert len(llm.tracker.records) == 1  # task usage is merged into the run's tracker

    class Boom(FakeClient):
        def next_response(self, params):
            raise RuntimeError("API down")

    bad = run_one(LLM(client=Boom()), "agent-fast", {"kind": "agent", "model": "fast"}, task, "low", None)
    assert bad["status"] == "error" and not bad["passed"] and "API down" in bad["error"]
    cell = summarize("x", {}, [row, bad])
    assert cell["success"] == 0.5 and cell["errors"] == 1 and cell["failed"] == ["T"]
