import json
import time

import pytest
from concierge import Trace, load_tasks, normalize, run_agent, score_task
from ops_backend import WORKSPACES, OpsBackend
from ops_tools import STRICT_TOOLS, TOOLS, ToolOutcome, execute, registry, search_docs

from common import LLM
from tests.fakes import FakeClient, fake_message, fake_tool_message


def test_tool_schemas_are_strict_compatible():
    for tool in STRICT_TOOLS:
        schema = tool["input_schema"]
        assert tool["strict"] is True
        assert schema["additionalProperties"] is False
        assert set(schema["required"]) == set(schema["properties"]), tool["name"]


def test_every_tool_has_an_implementation():
    funcs = registry(OpsBackend())
    assert {t["name"] for t in TOOLS} == set(funcs)


def test_loop_runs_parallel_tools_and_returns_all_results_in_one_message():
    client = FakeClient(
        [
            fake_tool_message([("get_status", {}), ("get_account", {"workspace_id": "ws_acme"})]),
            fake_message(text="Incident inc_77 is in eu-west; ws_acme runs in us-east, so it is not affected."),
        ]
    )
    trace = run_agent(LLM(client=client), "Is there an incident affecting ws_acme?", model="fast")
    assert trace.stop == "end_turn" and trace.turns == 2 and trace.parallel_turns == 1
    assert [o.name for o in trace.tool_calls] == ["get_status", "get_account"]

    second_call = client.calls[1][2]["messages"]
    assert [m["role"] for m in second_call] == ["user", "assistant", "user"]
    results = second_call[2]["content"]
    assert [r["type"] for r in results] == ["tool_result", "tool_result"]  # both in ONE user message
    assert results[0]["tool_use_id"] == "toolu_0_get_status"
    assert json.loads(results[1]["content"])["region"] == "us-east"
    assert client.calls[0][2]["tools"] == STRICT_TOOLS


def test_tool_errors_are_returned_as_is_error_results():
    client = FakeClient(
        [fake_tool_message([("get_run", {"run_id": "run_9999"})]), fake_message(text="Run run_9999 not found.")]
    )
    trace = run_agent(LLM(client=client), "Is run_9999 ok?")
    block = client.calls[1][2]["messages"][2]["content"][0]
    assert block["is_error"] is True and "not found" in block["content"]
    assert trace.tool_errors == 1


def test_transient_fault_fails_once_then_succeeds():
    backend = OpsBackend(fail_first={"get_run"})
    funcs = registry(backend)
    first = execute([("a", "get_run", {"run_id": "run_1002"})], funcs)[0]
    second = execute([("b", "get_run", {"run_id": "run_1002"})], funcs)[0]
    assert first.is_error and "transient" in first.content
    assert not second.is_error and "pandas" in second.content


def test_executor_times_out_slow_tools_and_survives_unknown_tools():
    funcs = {"slow": lambda: time.sleep(1) or "late"}
    out = execute([("a", "slow", {}), ("b", "nope", {})], funcs, timeout_s=0.05)
    assert out[0].is_error and "timed out" in out[0].content
    assert out[1].is_error and "unknown tool" in out[1].content


def test_loop_stops_at_max_turns():
    client = FakeClient([fake_tool_message([("get_status", {})]) for _ in range(5)])
    trace = run_agent(LLM(client=client), "loop forever", max_turns=3)
    assert trace.stop == "max_turns" and trace.turns == 3


def test_search_docs_finds_the_overage_price():
    hits = search_docs("Pro overage price per 1,000 runs")
    assert any("$0.40 per 1,000 runs" in h["text"] for h in hits)


def test_backend_facts_match_the_docs():
    acme = WORKSPACES["ws_acme"]
    assert acme["member_limit"] == 20 and acme["concurrent_run_limit"] == 25  # Pro limits in plans-and-limits.md
    overage = (acme["runs_used_this_month"] - acme["included_runs"]) / 1000 * 0.40
    assert overage == pytest.approx(4.96)


def test_scoring():
    task = {"id": "X", "expect": [["pro"], ["2 more", "two"]], "tools": ["get_account"]}
    good = Trace("q", answer="ws_acme is on Pro; you can add 2 more members.", stop="end_turn")
    good.tool_calls = [ToolOutcome("t", "get_account", {}, "{}", False)]
    assert score_task(good, task) == {"id": "X", "passed": True, "tool_recall": 1.0, "tool_calls": 1, "turns": 0}
    bad = Trace("q", answer="Free plan.", stop="end_turn")
    assert score_task(bad, task)["passed"] is False and score_task(bad, task)["tool_recall"] == 0.0
    assert normalize("TIMED_OUT after 1,000 runs ($4.96)") == "timed out after 1000 runs (4.96)"


def test_tasks_file_is_well_formed():
    tasks = load_tasks()
    assert len(tasks) == 12 and len({t["id"] for t in tasks}) == 12
    names = {t["name"] for t in TOOLS}
    for t in tasks:
        assert set(t["tools"]) <= names and all(isinstance(g, list) and g for g in t["expect"])


def test_ops11_accepts_concurrency_wording():
    # Regression: a correct live answer said "concurrency limit" and failed a
    # grader that only accepted "concurrent".
    task = next(t for t in load_tasks() if t["id"] == "OPS11")
    trace = Trace(
        "q", answer="It is waiting because the workspace is at its concurrency limit: 25 of 25 runs.", stop="end_turn"
    )
    assert score_task(trace, task)["passed"] is True
