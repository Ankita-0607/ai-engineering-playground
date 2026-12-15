"""DocsQA as a long-lived service object: built once at startup, shared by all requests.

Three ways to answer, all through common.LLM:

    ask()           Project 3 as is: retrieve 5 heading chunks (BM25), structured output.
    stream()        Same retrieval, but the answer streams as text: the first words reach
                    the user before the answer is finished. Structured output can't stream
                    as readable text, so citations become [n] markers in the text and a
                    refusal starts with "NOT COVERED:".
    ask_long()      No retrieval: the whole corpus in a cached system prompt (prompt
                    caching), one structured call per question.
"""

from __future__ import annotations

import hashlib
import re
import time
from collections.abc import Iterator

import _p7_paths  # noqa: F401
import docsqa
from chunking import heading_chunks
from docsqa import Answer, QAResult, format_passages
from retrieval import BM25

from common import LLM, load_corpus, resolve_model

STREAM_SYSTEM = """You answer questions about Nimbus Cloud using ONLY the numbered passages from the Nimbus docs that are provided with each question.

- If the passages contain the answer, answer in 1-3 sentences and cite the passages you used as [n] right after the sentence they support, e.g. "Pro costs $49 per month [2]."
- If they do not, reply with exactly "NOT COVERED:" followed by one sentence saying the docs don't cover it. Do not use outside knowledge, and do not guess.
- Quote numbers, limits and prices exactly as the passages state them."""

LONG_SYSTEM = """You answer questions about Nimbus Cloud using ONLY the Nimbus docs below. Each doc is numbered.

- If the docs contain the answer, set answerable=true, answer in 1-3 sentences, and cite the doc numbers you used.
- If they do not, set answerable=false, say the docs don't cover it, and cite nothing. Do not use outside knowledge, and do not guess.
- Quote numbers, limits and prices exactly as the docs state them.

<docs>
{docs}
</docs>"""

NOT_COVERED = "NOT COVERED:"
CITATION = re.compile(r"\[(\d+(?:\s*,\s*\d+)*)\]")


def parse_streamed(text: str) -> Answer:
    """Turn a streamed text answer back into the structured Answer, so it is graded the same way."""
    stripped = text.strip()
    if stripped.upper().startswith(NOT_COVERED):
        return Answer(answerable=False, answer=stripped[len(NOT_COVERED) :].strip(), citations=[])
    cites = sorted({int(n) for group in CITATION.findall(stripped) for n in group.split(",")})
    return Answer(answerable=True, answer=stripped, citations=cites)


class DocsQAService:
    def __init__(self, llm: LLM, model: str = "fast", k: int = 5, effort: str | None = "low", timeout_s: float = 20.0):
        self.llm, self.model, self.k, self.effort, self.timeout_s = llm, model, k, effort, timeout_s
        self.docs = load_corpus()
        if not self.docs:  # fail at startup with a reason, not later with a ZeroDivisionError in BM25
            from common.config import DATA_DIR

            raise RuntimeError(f"No docs found under {DATA_DIR / 'corpus'}: check the image includes data/corpus")
        self.retriever = BM25(heading_chunks(self.docs))
        self.long_system = LONG_SYSTEM.format(
            docs="\n\n".join(f"[{i}] ({d.doc_id})\n{d.text}" for i, d in enumerate(self.docs, 1))
        )
        digest = hashlib.sha256()
        for d in self.docs:
            digest.update(d.text.encode())
        digest.update((docsqa.SYSTEM + STREAM_SYSTEM).encode())
        # Part of every cache key: a doc, prompt or model change invalidates cached answers.
        self.version = f"{digest.hexdigest()[:12]}:{resolve_model(model)}:k{k}"

    def passages(self, question: str) -> list:
        return [c for c, _ in self.retriever.search(question, self.k)]

    def ask(self, question: str) -> QAResult:
        passages = self.passages(question)
        parsed, res = self.llm.parse(
            f"<passages>\n{format_passages(passages)}\n</passages>\n\nQuestion: {question}",
            Answer,
            system=docsqa.SYSTEM,
            model=self.model,
            max_tokens=2048,
            effort=self.effort,
            tag="service:ask",
            timeout=self.timeout_s,
        )
        return QAResult(question, parsed, passages, res.cost_usd, res.latency_s)

    def stream(self, question: str) -> Iterator[dict]:
        """Yields {"type": "token", "text": ...} events, then one {"type": "done", ...} event."""
        passages = self.passages(question)
        s = self.llm.stream(
            f"<passages>\n{format_passages(passages)}\n</passages>\n\nQuestion: {question}",
            system=STREAM_SYSTEM,
            model=self.model,
            max_tokens=2048,
            effort=self.effort,
            tag="service:stream",
            timeout=self.timeout_s,
        )
        # Hold back the first few characters until we know whether this is a refusal,
        # so the client never sees the raw "NOT COVERED:" marker.
        buffered, decided, refusal, parts = "", False, False, []
        for text in s:
            parts.append(text)
            if decided:
                if not refusal:
                    yield {"type": "token", "text": text}
                continue
            buffered += text
            head = buffered.lstrip().upper()
            if len(head) >= len(NOT_COVERED) or not NOT_COVERED.startswith(head):
                decided, refusal = True, head.startswith(NOT_COVERED)
                if not refusal:
                    yield {"type": "token", "text": buffered}
        answer = parse_streamed("".join(parts))
        if refusal or not decided:  # a refusal is sent once, without the marker
            yield {"type": "token", "text": answer.answer}
        yield {
            "type": "done",
            **answer.model_dump(),
            "sources": [p.context for p in QAResult(question, answer, passages).cited_chunks],
            "cost_usd": s.result.cost_usd,
            "latency_s": s.result.latency_s,
            "first_token_s": s.first_token_s,
        }

    def stream_result(self, question: str) -> tuple[QAResult, float | None]:
        """Consume stream() and return (QAResult, first_token_s), for evals."""
        passages = self.passages(question)
        done = next(e for e in self.stream(question) if e["type"] == "done")
        answer = Answer(answerable=done["answerable"], answer=done["answer"], citations=done["citations"])
        return QAResult(question, answer, passages, done["cost_usd"], done["latency_s"]), done["first_token_s"]

    def ask_long(self, question: str) -> tuple[QAResult, dict]:
        start = time.perf_counter()
        parsed, res = self.llm.parse(
            f"Question: {question}",
            Answer,
            system=self.long_system,
            cache_system=True,  # the docs are the same on every call: cache them
            model=self.model,
            max_tokens=2048,
            effort=self.effort,
            tag="service:long",
            timeout=self.timeout_s,
        )
        r = res.record
        tokens = {"input": r.input_tokens, "cache_read": r.cache_read_tokens, "cache_write": r.cache_write_tokens}
        return QAResult(question, parsed, self.docs, res.cost_usd, time.perf_counter() - start), tokens
