import json
import threading
from pathlib import Path

import _p7_paths  # noqa: F401
import pytest

pytest.importorskip("fastapi")
from app import UNAVAILABLE, Settings, create_app  # noqa: E402
from cache import RateLimiter, ResponseCache, SemanticCache, normalize  # noqa: E402
from docsqa import Answer  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from qa import DocsQAService, parse_streamed  # noqa: E402

from common import LLM  # noqa: E402
from tests.fakes import FakeClient, fake_message  # noqa: E402

HERE = Path(__file__).resolve().parent


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


def service(*responses) -> tuple[DocsQAService, FakeClient]:
    client = FakeClient(list(responses))
    return DocsQAService(LLM(client=client)), client


def structured(text="Pro costs $49 per month [1].", answerable=True):
    return fake_message(parsed=Answer(answerable=answerable, answer=text, citations=[1] if answerable else []))


# --- streaming through common.LLM ------------------------------------------------


def test_llm_stream_yields_text_and_records_the_call():
    llm = LLM(client=FakeClient([fake_message(text="hello streaming world", output_tokens=7)]))
    s = llm.stream("hi", model="fast", tag="t")
    assert "".join(s) == "hello streaming world"
    assert s.result.text == "hello streaming world" and s.first_token_s is not None
    assert llm.tracker.records[0].tag == "t" and llm.tracker.records[0].output_tokens == 7


def test_streamed_text_parses_back_to_a_structured_answer():
    a = parse_streamed("Pro costs $49 [2]. Seats are $10 [2, 3].")
    assert a.answerable and a.citations == [2, 3]
    r = parse_streamed("NOT COVERED: The docs don't say.")
    assert not r.answerable and r.answer == "The docs don't say." and r.citations == []


@pytest.mark.parametrize(
    "text,expected,answerable",
    [
        ("Pro costs $49 per month [1].", "Pro costs $49 per month [1].", True),
        ("NOT COVERED: The docs don't cover GPUs.", "The docs don't cover GPUs.", False),
        ("No [1].", "No [1].", True),  # shorter than the marker
    ],
)
def test_stream_sends_each_answer_once_and_never_the_refusal_marker(text, expected, answerable):
    svc, _ = service(fake_message(text=text))
    events = list(svc.stream("What does Pro cost?"))
    assert "".join(e["text"] for e in events if e["type"] == "token") == expected
    assert events[-1]["type"] == "done" and events[-1]["answerable"] is answerable


def test_long_context_caches_the_docs_in_the_system_prompt():
    svc, client = service(structured())
    res, _ = svc.ask_long("What does Pro cost?")
    system = client.calls[0][2]["system"]
    assert system[0]["cache_control"] == {"type": "ephemeral"} and "Plans and Limits" in system[0]["text"]
    assert res.answer.answerable and len(res.passages) == 9  # every doc, no retrieval


def test_service_refuses_to_start_without_docs(monkeypatch):
    import qa

    monkeypatch.setattr(qa, "load_corpus", lambda: [])
    with pytest.raises(RuntimeError, match="No docs found"):
        DocsQAService(LLM(client=FakeClient()))


# --- caches and rate limiting ------------------------------------------------------


def test_response_cache_normalizes_expires_evicts_and_is_versioned():
    clock = Clock()
    c = ResponseCache(max_items=2, ttl_s=10, clock=clock)
    c.put("v1", "What does Pro cost?", {"a": 1})
    assert c.get("v1", "  what does PRO cost ") == {"a": 1}
    assert c.get("v2", "What does Pro cost?") is None  # a new docs/prompt/model version misses
    clock.t = 11
    assert c.get("v1", "What does Pro cost?") is None  # expired
    for q in ("a?", "b?", "c?"):
        c.put("v1", q, {"q": q})
    assert c.get("v1", "a?") is None and c.get("v1", "c?") == {"q": "c?"}  # least recently used evicted
    assert normalize("What's the Pro price?!") == "what s the pro price"


def test_semantic_cache_serves_the_nearest_question_above_threshold():
    vecs = {"pro price": [1.0, 0.0], "price of pro": [0.99, 0.141], "enterprise price": [0.8, 0.6]}
    cache = SemanticCache(lambda texts: __import__("numpy").array([vecs[t] for t in texts]), threshold=0.95)
    cache.put("v", "pro price", {"answer": "$49"})
    assert cache.get("v", "price of pro") == {"answer": "$49"}
    assert cache.get("v", "enterprise price") is None  # 0.8 < 0.95
    cache.threshold = 0.7
    assert cache.get("v", "enterprise price") == {"answer": "$49"}  # the failure mode: a wrong answer


def test_rate_limiter_allows_a_burst_then_refills():
    clock = Clock()
    rl = RateLimiter(rate_per_min=60, burst=3, clock=clock)
    assert [rl.allow("a") for _ in range(4)] == [True, True, True, False]
    assert rl.allow("b")  # per client
    clock.t = 1.0
    assert rl.allow("a") and not rl.allow("a")  # one token per second


# --- the HTTP service -----------------------------------------------------------------


def test_ask_caches_by_normalized_question():
    svc, client = service(structured())
    with TestClient(create_app(svc, Settings())) as tc:
        first = tc.post("/v1/ask", json={"question": "What does Pro cost?"}, headers={"X-Request-ID": "abc"})
        second = tc.post("/v1/ask", json={"question": "what does PRO cost"})
        metrics = tc.get("/metrics").json()
    assert first.status_code == 200 and first.headers["x-cache"] == "MISS" and first.headers["x-request-id"] == "abc"
    assert first.json()["answer"] == "Pro costs $49 per month [1]." and first.json()["sources"]
    assert second.headers["x-cache"] == "HIT" and second.json()["cached"] and len(client.calls) == 1
    assert metrics["cache"]["hit_rate"] == 0.5 and metrics["counts"]["ask"] == 2


def test_stream_endpoint_sends_server_sent_events():
    svc, _ = service(fake_message(text="Pro costs $49 per month [1]."))
    with TestClient(create_app(svc, Settings())) as tc:
        r = tc.post("/v1/ask/stream", json={"question": "What does Pro cost?"})
    events = [json.loads(line[6:]) for line in r.text.splitlines() if line.startswith("data: ")]
    assert r.headers["content-type"].startswith("text/event-stream")
    assert events[-1]["type"] == "done" and events[-1]["citations"] == [1]
    assert "".join(e["text"] for e in events if e["type"] == "token") == "Pro costs $49 per month [1]."


def test_validation_auth_and_rate_limit():
    svc, _ = service(structured())
    app = create_app(svc, Settings(api_keys=["k1"], rate_per_min=60, burst=1))
    with TestClient(app) as tc:
        assert tc.post("/v1/ask", json={"question": "hi"}, headers={"X-API-Key": "k1"}).status_code == 422
        assert tc.post("/v1/ask", json={"question": "What does Pro cost?"}).status_code == 401
        limited = tc.post("/v1/ask", json={"question": "What does Pro cost?"}, headers={"X-API-Key": "k1"})
        assert limited.status_code == 429 and limited.headers["retry-after"] == "1"
        assert tc.get("/healthz").json() == {"status": "ok"}  # health checks are never limited


def test_full_replica_sheds_load_with_503():
    svc, _ = service(structured())
    release, holding = threading.Event(), threading.Event()
    original = svc.ask

    def slow(q):  # the first request takes the only slot and holds it
        holding.set()
        release.wait(5)
        return original(q)

    svc.ask = slow
    with TestClient(create_app(svc, Settings(max_concurrency=1, queue_timeout_s=0.01))) as tc:
        first = threading.Thread(target=lambda: tc.post("/v1/ask", json={"question": "What does Pro cost?"}))
        first.start()
        assert holding.wait(5)
        busy = tc.post("/v1/ask", json={"question": "Something else entirely?"})
        release.set()
        first.join()
    assert busy.status_code == 503 and busy.json()["answer"] == UNAVAILABLE and busy.headers["retry-after"] == "2"


def test_upstream_failure_degrades_to_a_fallback():
    svc, _ = service()

    def boom(q):
        raise TimeoutError("upstream timed out")

    svc.ask = boom
    with TestClient(create_app(svc, Settings())) as tc:
        r = tc.post("/v1/ask", json={"question": "What does Pro cost?"})
        metrics = tc.get("/metrics").json()
    assert r.status_code == 503 and r.json()["answer"] == UNAVAILABLE and metrics["counts"]["upstream_error"] == 1


def test_readiness_and_dashboard():
    svc, _ = service()
    with TestClient(create_app(svc, Settings())) as tc:
        ready = tc.get("/readyz").json()
        page = tc.get("/dashboard").text
    assert ready["ready"] and ready["version"].endswith(":k5")
    assert "/metrics" in page and "<title>DocsQA metrics</title>" in page


# --- packaging and committed results ------------------------------------------------------


def test_dockerfile_runs_unprivileged_and_uses_the_repo_common():
    df = (HERE / "Dockerfile").read_text()
    assert "USER app" in df and "PYTHONPATH=/app" in df and "${PORT}" in df
    ignore = (HERE.parent / ".dockerignore").read_text().split()
    assert ".env" in ignore and ".runs" in ignore


def test_semantic_cache_results_show_the_trade_off():
    rows = json.loads((HERE / "results" / "semantic_cache.json").read_text())["rows"]
    exact = rows[0]
    assert exact["cache"].startswith("exact") and exact["wrong_answers_served"] == 0
    assert all(r["wrong_answers_served"] > 0 for r in rows[1:])  # every threshold served wrong answers
