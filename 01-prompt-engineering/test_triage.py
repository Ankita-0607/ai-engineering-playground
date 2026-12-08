from context import estimate_tokens, head_tail_budget
from prompts import FEW_SHOT_EXAMPLES, VARIANTS
from triage import Prediction, TriageResult, classify, score

from common import LLM, load_tickets
from tests.fakes import FakeClient, fake_message

TICKETS = load_tickets()


def test_few_shot_examples_do_not_leak_eval_set():
    eval_texts = {t.body for t in TICKETS} | {t.subject for t in TICKETS}
    for ex in FEW_SHOT_EXAMPLES:
        assert ex["body"] not in eval_texts and ex["subject"] not in eval_texts


def test_variants_build_valid_conversations():
    t = TICKETS[0]
    for name, build in VARIANTS.items():
        system, messages = build(t.subject, t.body)
        assert messages[0]["role"] == "user" and messages[-1]["role"] == "user", name
        assert t.body in messages[-1]["content"]
    assert VARIANTS["naive"](t.subject, t.body)[0] is None  # naive has no system prompt


def test_classify_uses_structured_output():
    gold = TICKETS[0]
    parsed = TriageResult(reasoning="x", category=gold.category, priority=gold.priority, sentiment=gold.sentiment)
    client = FakeClient([fake_message(parsed=parsed)])
    pred = classify(LLM(client=client), gold, variant="guided", model="fast")
    assert pred.result == parsed and pred.error is None
    _, method, params = client.calls[0]
    assert method == "parse" and params["output_format"] is TriageResult


def test_classify_survives_api_errors():
    class Boom(FakeClient):
        def next_response(self, params):
            raise RuntimeError("network down")

    pred = classify(LLM(client=Boom()), TICKETS[0])
    assert pred.result is None and "network down" in pred.error


def test_score():
    t1, t2 = TICKETS[0], TICKETS[1]
    right = TriageResult(reasoning="", category=t1.category, priority=t1.priority, sentiment=t1.sentiment)
    wrong_cat = TriageResult(reasoning="", category="security", priority=t2.priority, sentiment=t2.sentiment)
    preds = [Prediction(t1.ticket_id, right, 0, 0), Prediction(t2.ticket_id, wrong_cat, 0, 0)]
    s = score(preds, TICKETS)
    assert s["category_acc"] == 0.5 and s["priority_acc"] == 1.0 and s["exact_match"] == 0.5
    assert s["category_confusions"] == [{"gold": t2.category, "pred": "security", "count": 1}]


def test_head_tail_keeps_problem_statement_and_newest():
    msgs = ["PROBLEM " * 10] + [f"msg{i} " * 10 for i in range(20)]
    kept, dropped = head_tail_budget(msgs, budget_tokens=100)
    assert kept[0] == msgs[0] and kept[-1] == msgs[-1]
    assert "omitted" in kept[1] and len(dropped) > 0
    assert sum(estimate_tokens(m) for m in [kept[0], *kept[2:]]) <= 100


def test_head_tail_no_drop_when_it_fits():
    kept, dropped = head_tail_budget(["a", "b", "c"], budget_tokens=1000)
    assert kept == ["a", "b", "c"] and dropped == []
