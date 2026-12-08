import pytest
from chunking import CHUNKERS, Chunk, fixed_chunks, heading_chunks
from docsqa import Answer, QAResult, answer_question, score_answer
from eval_retrieval import build_retrievers, load_golden
from retrieval import BM25, DenseRetriever, Hybrid, LLMReranker, RerankResult, first_relevant_rank, retrieval_metrics

from common import LLM, load_corpus
from tests.fakes import FakeClient, fake_message

DOCS = load_corpus()
GOLDEN = load_golden()
CORPUS_TEXT = "\n".join(d.text for d in DOCS)


def test_golden_evidence_exists_exactly_once_in_corpus():
    assert len(GOLDEN) == 37 and len({q["id"] for q in GOLDEN}) == 37
    for q in GOLDEN:
        if q["answerable"]:
            assert q["evidence"] and q["expect"], q["id"]
            assert any(CORPUS_TEXT.count(e) == 1 for e in q["evidence"]), q["id"]
        else:
            assert q["evidence"] == [] and q["expect"] == []


@pytest.mark.parametrize("name", list(CHUNKERS))
def test_chunkers_cover_every_word_of_the_corpus(name):
    chunks = CHUNKERS[name](DOCS)
    for doc in DOCS:
        joined = " ".join(c.text for c in chunks if c.doc_id == doc.doc_id)
        assert set(doc.text.split()) <= set(joined.split()), (name, doc.doc_id)
    assert len({c.chunk_id for c in chunks}) == len(chunks)


def test_fixed_chunks_respect_size_and_overlap():
    chunks = fixed_chunks(DOCS[:1], size=50, overlap=10)
    assert all(len(c.text.split()) <= 50 for c in chunks)
    a, b = chunks[0].text.split(), chunks[1].text.split()
    assert a[-10:] == b[:10]


def test_heading_chunks_carry_breadcrumbs():
    chunks = heading_chunks(DOCS)
    refunds = next(c for c in chunks if c.text.startswith("## Refunds"))
    assert refunds.context == "Billing and Invoices > Refunds"
    sig = next(c for c in chunks if c.text.startswith("### Signature verification"))
    assert sig.context == "Webhooks > Outgoing webhooks (run events) > Signature verification"


def test_bm25_ranks_exact_term_match_first():
    chunks = [Chunk("a", "d", "", "refunds for annual plans"), Chunk("b", "d", "", "webhook retries and backoff")]
    assert BM25(chunks).search("webhook retry", 1)[0][0].chunk_id == "b"


def test_dense_retriever_returns_normalized_cosine_scores():
    dense = DenseRetriever(heading_chunks(DOCS))
    results = dense.search("refund for annual plan", 5)
    assert all(-1.0001 <= s <= 1.0001 for _, s in results)
    assert any(c.doc_id == "billing" for c, _ in results[:3])


def test_hybrid_fuses_both_rankings():
    chunks = heading_chunks(DOCS)
    hybrid = Hybrid([BM25(chunks), DenseRetriever(chunks)])
    results = hybrid.search("How many runs per batch request?", 3)
    assert first_relevant_rank(results, ["accepts up to 500 runs per request"]) == 1


def test_metrics():
    m = retrieval_metrics([1, 2, None, 4])
    assert m == {"recall@1": 0.25, "recall@3": 0.5, "recall@5": 0.75, "mrr": 0.438}


def test_reranker_reorders_candidates_and_keeps_the_rest():
    chunks = [Chunk(str(i), "d", "", f"text {i}") for i in range(4)]

    class Fixed:
        def search(self, query, k=5):
            return [(c, 1.0) for c in chunks][:k]

    client = FakeClient([fake_message(parsed=RerankResult(ranking=[3, 3, 1, 99]))])
    out = LLMReranker(Fixed(), LLM(client=client), candidates=4).search("q", 4)
    assert [c.chunk_id for c, _ in out] == ["2", "0", "1", "3"]
    assert client.calls[0][2]["output_format"] is RerankResult


def test_answer_question_sends_numbered_passages_and_scores_citations():
    q = next(g for g in GOLDEN if g["id"] == "Q21")
    retriever = build_retrievers(heading_chunks(DOCS))["bm25"]
    parsed = Answer(answerable=True, answer="Up to 500 runs per batch request.", citations=[1])
    client = FakeClient([fake_message(parsed=parsed)])
    res = answer_question(LLM(client=client), retriever, q["question"], k=3, model="fast")
    prompt = client.calls[0][2]["messages"][0]["content"]
    assert "[1]" in prompt and "[3]" in prompt and "Question:" in prompt
    assert score_answer(res, q) == {"id": "Q21", "answerable": True, "correct": True, "cited": True}


def test_score_answer_abstention_and_wrong_citation():
    unans = next(g for g in GOLDEN if not g["answerable"])
    abstain = QAResult("q", Answer(answerable=False, answer="The docs don't cover this.", citations=[]))
    assert score_answer(abstain, unans)["correct"] is True
    guessed = QAResult("q", Answer(answerable=True, answer="Yes, GPUs are supported.", citations=[]))
    assert score_answer(guessed, unans)["correct"] is False

    q = next(g for g in GOLDEN if g["id"] == "Q03")
    wrong_cite = QAResult(
        "q",
        Answer(answerable=True, answer="$0.40 per 1,000 runs.", citations=[1]),
        passages=[Chunk("x", "billing", "", "unrelated text")],
    )
    assert score_answer(wrong_cite, q) == {"id": "Q03", "answerable": True, "correct": True, "cited": False}


def test_results_table_handles_missing_metrics():
    # A --limit subset can lack unanswerable (or answerable) questions, which leaves that metric as None.
    from run_docsqa import to_markdown

    cell = {
        "model": "m",
        "answer_accuracy": 0.5,
        "citation_accuracy": None,
        "abstention_accuracy": None,
        "cost_per_1k_questions_usd": 0.1,
        "p50_latency_s": 1.0,
        "p95_latency_s": 2.0,
    }
    assert "| m | 50% | n/a | n/a | $0.10 | 1.0 | 2.0 |" in to_markdown([cell])


def test_rerank_cost_is_counted_in_the_question_total():
    q = next(g for g in GOLDEN if g["id"] == "Q21")
    base = build_retrievers(heading_chunks(DOCS))["bm25"]
    parsed = Answer(answerable=True, answer="Up to 500 runs per batch request.", citations=[1])
    # FakeClient answers in call order: the rerank call first, then the answer call.
    client = FakeClient([fake_message(parsed=RerankResult(ranking=[1])), fake_message(parsed=parsed)])
    llm = LLM(client=client)
    res = answer_question(llm, LLMReranker(base, llm), q["question"], k=3, model="fast")
    calls = llm.tracker.records
    assert [c.tag for c in calls] == ["rerank:fast", "docsqa:fast"]
    assert res.retrieval_cost_usd == pytest.approx(calls[0].cost_usd) and res.retrieval_cost_usd > 0
    assert res.cost_usd == pytest.approx(calls[1].cost_usd)
    assert res.total_cost_usd == pytest.approx(calls[0].cost_usd + calls[1].cost_usd)
    assert res.total_latency_s == pytest.approx(res.latency_s + res.retrieval_latency_s)


def test_plain_retriever_adds_no_retrieval_cost():
    q = next(g for g in GOLDEN if g["id"] == "Q21")
    parsed = Answer(answerable=True, answer="Up to 500 runs per batch request.", citations=[1])
    client = FakeClient([fake_message(parsed=parsed)])
    res = answer_question(LLM(client=client), build_retrievers(heading_chunks(DOCS))["bm25"], q["question"], k=3)
    assert res.retrieval_cost_usd == 0.0 and res.total_cost_usd == res.cost_usd
