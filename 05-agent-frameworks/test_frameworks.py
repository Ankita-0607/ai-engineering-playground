import pytest

pytest.importorskip("langgraph")
pytest.importorskip("agents")
pytest.importorskip("mcp")

import _p5_paths  # noqa: E402, F401
from agent import Plan, load_tasks, run_agent  # noqa: E402
from langgraph.checkpoint.memory import InMemorySaver  # noqa: E402
from langgraph.types import Command  # noqa: E402
from lg_agent import build_graph, run_langgraph  # noqa: E402
from mcp_agent import McpToolbox  # noqa: E402
from mcp_server import build_server  # noqa: E402
from oai_agent import WRITE_REQUEST, ClaudeModel, run_openai_agents  # noqa: E402

from common import LLM  # noqa: E402
from tests.fakes import FakeClient, fake_message, fake_tool_message  # noqa: E402


def scripted():
    """Plan, one parallel tool turn, then the answer."""
    return FakeClient(
        [
            fake_message(parsed=Plan(steps=["get the run", "search the fix"])),
            fake_tool_message([("get_run", {"run_id": "run_1002"}), ("search_docs", {"query": "exit code 137"})]),
            fake_message(text="run_1002 ran out of memory; raise the memory limit."),
        ]
    )


# --- LangGraph -------------------------------------------------------------


def test_langgraph_plan_tools_answer():
    client = scripted()
    out = run_langgraph(LLM(client=client), "Why did run_1002 fail?")
    assert out == {
        "answer": "run_1002 ran out of memory; raise the memory limit.",
        "status": "done",
        "steps": 2,
        "tool_calls": 2,
    }
    second = client.calls[2][2]["messages"]
    assert "1. get the run" in second[0]["content"]  # the plan reaches the acting loop
    assert [b["type"] for b in second[-1]["content"]] == ["tool_result", "tool_result"]


def test_langgraph_pauses_for_approval_and_resumes_from_checkpoint():
    from agent_tools import Toolbox

    graph = build_graph(LLM(client=scripted()), Toolbox(), require_approval=True, checkpointer=InMemorySaver())
    config = {"configurable": {"thread_id": "review-1"}}
    paused = graph.invoke({"question": "Why did run_1002 fail?"}, config)
    assert "__interrupt__" in paused
    state = graph.get_state(config)
    assert state.next == ("review",) and state.values["answer"].startswith("run_1002")
    final = graph.invoke(Command(resume="approved"), config)
    assert final["review"] == "approved" and final["status"] == "done"


def test_langgraph_step_limit_is_an_outcome():
    from agent_tools import Toolbox

    loop = [fake_tool_message([("get_status", {})]) for _ in range(5)]
    client = FakeClient([fake_message(parsed=Plan(steps=["check status"])), *loop])
    graph = build_graph(LLM(client=client), Toolbox(), max_steps=3)
    final = graph.invoke({"question": "Status?"}, {"configurable": {"thread_id": "x"}})
    assert final["status"] == "max_steps" and final["steps"] == 3


# --- OpenAI Agents SDK on Claude -------------------------------------------


def test_claude_model_replays_original_blocks_including_thinking():
    model = ClaudeModel(LLM(client=FakeClient()))
    blocks = [
        {"type": "thinking", "thinking": "need the run", "signature": "sig"},
        {"type": "text", "text": "Looking."},
        {"type": "tool_use", "id": "toolu_1", "name": "get_run", "input": {"run_id": "run_1002"}},
    ]
    items = model.to_items(blocks)
    assert [i.type for i in items] == ["message", "function_call"]
    history = [
        {"role": "user", "content": "Why?"},
        *[i.model_dump() for i in items],
        {"type": "function_call_output", "call_id": "toolu_1", "output": "OOM"},
    ]
    msgs = model.to_messages(history)
    assert [m["role"] for m in msgs] == ["user", "assistant", "user"]
    assert msgs[1]["content"] == blocks  # replayed once, unchanged, thinking signature intact
    assert msgs[2]["content"] == [{"type": "tool_result", "tool_use_id": "toolu_1", "content": "OOM"}]


def test_openai_agents_runner_end_to_end():
    client = scripted()
    out = run_openai_agents(LLM(client=client), "Why did run_1002 fail?")
    assert out["status"] == "done" and out["tool_calls"] == 2 and out["steps"] == 2
    assert out["answer"].startswith("run_1002")
    call = client.calls[1][2]
    assert {t["name"] for t in call["tools"]} >= {"get_run", "search_docs"}
    assert all(t["strict"] for t in call["tools"])
    results = client.calls[2][2]["messages"][-1]["content"]
    assert sorted(b["tool_use_id"] for b in results) == ["toolu_0_get_run", "toolu_1_search_docs"]


def test_guardrail_refuses_writes_without_a_model_call():
    client = FakeClient()
    out = run_openai_agents(LLM(client=client), "Delete workspace ws_beta.")
    assert out["status"] == "refused" and client.calls == []


def test_sdk_guardrail_blocks_the_first_model_call():
    from agent_tools import Toolbox
    from agents import InputGuardrailTripwireTriggered, Runner
    from oai_agent import build_agent

    client = FakeClient()
    with pytest.raises(InputGuardrailTripwireTriggered):
        Runner.run_sync(build_agent(LLM(client=client), Toolbox()), "Please cancel invoice inv_0343")
    assert client.calls == []  # blocking guardrail: the model was never called


def test_guardrail_does_not_trip_on_any_eval_task():
    assert not [t["id"] for t in load_tasks() if WRITE_REQUEST.search(t["question"])]


# --- MCP -------------------------------------------------------------------


def test_mcp_toolbox_lists_and_calls_tools_in_process():
    tb = McpToolbox(build_server())
    try:
        assert [t["name"] for t in tb.tools] == [
            "get_account", "get_run", "list_runs", "list_invoices", "get_status", "search_docs"
        ]  # fmt: skip
        ok, missing = tb.run([("a", "get_run", {"run_id": "run_1002"}), ("b", "get_run", {"run_id": "nope"})])
        assert not ok.is_error and "nightly-report" in ok.content
        assert missing.is_error and "not found" in missing.content.lower()  # ToolError keeps its message
    finally:
        tb.close()


def test_project_4_agent_runs_unchanged_over_mcp():
    tb = McpToolbox(build_server())
    try:
        st = run_agent(LLM(client=scripted()), "Why did run_1002 fail?", tb, model="fast")
    finally:
        tb.close()
    assert st.status == "done" and [c["name"] for c in st.tool_calls] == ["get_run", "search_docs"]
    assert not any(c["is_error"] for c in st.tool_calls)


def test_docs_qa_tool_reports_answer_and_sources():
    from docsqa import Answer

    client = FakeClient(
        [fake_message(parsed=Answer(answerable=True, answer="$0.40 per 1,000 runs [1]", citations=[1]))]
    )
    tb = McpToolbox(build_server(llm=LLM(client=client)), tool_names=["docs_qa"])
    try:
        (res,) = tb.run([("a", "docs_qa", {"question": "Pro overage price?"})])
    finally:
        tb.close()
    assert not res.is_error and "$0.40" in res.content and "sources" in res.content
