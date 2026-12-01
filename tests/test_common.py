import pytest
from pydantic import BaseModel

from common import LLM, RefusalError, cost_usd, load_corpus, load_tickets, resolve_model
from tests.fakes import FakeClient, fake_message


def test_tier_resolution():
    assert resolve_model("fast") == "claude-haiku-5-5"
    assert resolve_model("smart") == "claude-opus-5-5"
    assert resolve_model("claude-sonnet-5-5") == "claude-sonnet-5-5"


def test_cost_math():
    # 1M input + 1M output on Haiku 5.5 = $0.10 + $0.50
    assert cost_usd("claude-haiku-5-5", 1_000_000, 1_000_000) == pytest.approx(0.60)
    assert cost_usd("unknown-model", 1000, 1000) == 0.0


def test_fast_tier_uses_plain_endpoint_and_tracks_cost():
    client = FakeClient()
    llm = LLM(client=client)
    result = llm.complete("hi", model="fast", tag="t")
    endpoint, method, params = client.calls[0]
    assert endpoint == "messages" and method == "create"
    assert "fallbacks" not in params
    assert result.text == "ok"
    assert llm.tracker.summary("t")["calls"] == 1
    assert result.cost_usd > 0


def test_smart_tier_enables_server_side_fallback():
    client = FakeClient()
    LLM(client=client).complete("hi", model="smart")
    endpoint, _, params = client.calls[0]
    assert endpoint == "beta.messages"
    assert params["fallbacks"] == "default"
    assert params["betas"] == ["server-side-fallback-2026-07-01"]


def test_effort_and_system_cache():
    client = FakeClient()
    LLM(client=client).complete("hi", system="be brief", model="fast", effort="low", cache_system=True)
    params = client.calls[0][2]
    assert params["output_config"] == {"effort": "low"}
    assert params["system"][0]["cache_control"] == {"type": "ephemeral"}


def test_refusal_raises():
    details = type("D", (), {"category": "cyber", "explanation": "nope"})()
    client = FakeClient([fake_message(stop_reason="refusal", stop_details=details)])
    with pytest.raises(RefusalError) as exc:
        LLM(client=client).complete("bad", model="fast")
    assert exc.value.category == "cyber"


def test_parse_returns_pydantic_object():
    class Out(BaseModel):
        label: str

    client = FakeClient([fake_message(parsed=Out(label="billing"))])
    obj, result = LLM(client=client).parse("x", Out, model="fast")
    assert obj.label == "billing"
    assert client.calls[0][1] == "parse"
    assert client.calls[0][2]["output_format"] is Out


def test_dataset_loads():
    docs = load_corpus()
    tickets = load_tickets()
    assert len(docs) >= 9 and all(d.title for d in docs)
    assert len(tickets) == 40
    assert {t.category for t in tickets} == {"billing", "technical", "account", "feature_request", "security"}


def test_api_key_prefers_anthropic_then_falls_back(monkeypatch):
    from common.llm import resolve_api_key

    monkeypatch.setenv("ANTHROPIC_API_KEY", "primary")
    monkeypatch.setenv("PLAYGROUND_ANTHROPIC_API_KEY", "fallback")
    assert resolve_api_key() == "primary"

    monkeypatch.setenv("ANTHROPIC_API_KEY", "")
    assert resolve_api_key() == "fallback"

    monkeypatch.delenv("ANTHROPIC_API_KEY")
    monkeypatch.delenv("PLAYGROUND_ANTHROPIC_API_KEY")
    assert resolve_api_key() is None
