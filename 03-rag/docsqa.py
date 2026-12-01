"""DocsQA: retrieve, then answer with citations, or say "I don't know".

Generation is scored on three things, each checked without an LLM judge:

    correct    - the answer contains the expected facts (answerable questions)
    cited      - at least one cited passage contains the evidence text
    abstained  - for questions the docs don't cover, the model says so
                 (answerable=false) instead of inventing an answer
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from pydantic import BaseModel, Field
from retrieval import Retriever, is_relevant

from common import LLM

SYSTEM = """You answer questions about Nimbus Cloud using ONLY the numbered passages from the Nimbus docs that are provided with each question.

- If the passages contain the answer, set answerable=true, answer in 1-3 sentences, and cite the passage numbers you used.
- If they do not, set answerable=false, say the docs don't cover it, and cite nothing. Do not use outside knowledge, and do not guess.
- Quote numbers, limits and prices exactly as the passages state them."""


class Answer(BaseModel):
    answerable: bool = Field(description="True only if the passages contain the answer.")
    answer: str
    citations: list[int] = Field(description="Numbers of the passages the answer relies on.")


@dataclass
class QAResult:
    question: str
    answer: Answer
    passages: list = field(default_factory=list)  # list[Chunk], in prompt order
    cost_usd: float = 0.0  # answer call only
    latency_s: float = 0.0  # answer call only
    retrieval_cost_usd: float = 0.0  # LLM calls inside retrieval (e.g. rerank); 0 for BM25/dense/hybrid
    retrieval_latency_s: float = 0.0

    @property
    def total_cost_usd(self) -> float:
        return self.cost_usd + self.retrieval_cost_usd

    @property
    def total_latency_s(self) -> float:
        # The rerank call runs before the answer call, so their latencies add.
        # First-stage retrieval is under 1 ms on this corpus and not counted.
        return self.latency_s + self.retrieval_latency_s

    @property
    def cited_chunks(self) -> list:
        return [self.passages[i - 1] for i in self.answer.citations if 1 <= i <= len(self.passages)]


def format_passages(chunks: list) -> str:
    return "\n\n".join(f"[{i}] ({c.context or c.doc_id})\n{c.text}" for i, c in enumerate(chunks, start=1))


def answer_question(
    llm: LLM,
    retriever: Retriever,
    question: str,
    k: int = 5,
    model: str = "balanced",
    effort: str | None = "low",
) -> QAResult:
    if hasattr(retriever, "search_with_usage"):
        results, retrieval_cost, retrieval_latency = retriever.search_with_usage(question, k)
    else:
        results, retrieval_cost, retrieval_latency = retriever.search(question, k), 0.0, 0.0
    chunks = [c for c, _ in results]
    parsed, res = llm.parse(
        f"<passages>\n{format_passages(chunks)}\n</passages>\n\nQuestion: {question}",
        Answer,
        system=SYSTEM,
        model=model,
        max_tokens=2048,
        effort=effort,
        tag=f"docsqa:{model}",
    )
    return QAResult(question, parsed, chunks, res.cost_usd, res.latency_s, retrieval_cost, retrieval_latency)


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[_\-]", " ", text.lower().replace("**", "")))


def score_answer(result: QAResult, gold: dict) -> dict:
    a = result.answer
    if not gold["answerable"]:
        return {"id": gold["id"], "answerable": False, "correct": not a.answerable, "cited": None}
    text = _norm(a.answer)
    correct = a.answerable and all(any(_norm(alt) in text for alt in group) for group in gold["expect"])
    cited = any(is_relevant(c, gold["evidence"]) for c in result.cited_chunks)
    return {"id": gold["id"], "answerable": True, "correct": correct, "cited": cited}
