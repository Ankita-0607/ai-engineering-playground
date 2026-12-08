"""Retrieval eval: chunking strategy x retriever, scored with recall@k and MRR.

    python 03-rag/eval_retrieval.py              # offline, no API key, deterministic
    python 03-rag/eval_retrieval.py --rerank     # adds hybrid + LLM rerank (needs a key)

Measuring retrieval separately from generation is the single most useful habit
in RAG work: if the right chunk never reaches the prompt, no prompt or model
can fix the answer, and you will waste days tuning the wrong stage.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from chunking import CHUNKERS  # noqa: E402
from retrieval import BM25, DenseRetriever, Hybrid, LLMReranker, first_relevant_rank, retrieval_metrics  # noqa: E402

from common import DATA_DIR, LLM, load_corpus  # noqa: E402

GOLDEN = DATA_DIR / "golden" / "docsqa.jsonl"


def load_golden(path: Path = GOLDEN) -> list[dict]:
    with path.open() as f:
        return [json.loads(line) for line in f if line.strip()]


def build_retrievers(chunks, llm: LLM | None = None) -> dict:
    bm25, dense = BM25(chunks), DenseRetriever(chunks)
    hybrid = Hybrid([bm25, dense])
    out = {"bm25": bm25, "dense": dense, "hybrid": hybrid}
    if llm is not None:
        out["hybrid+rerank"] = LLMReranker(hybrid, llm)
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--rerank", action="store_true", help="add an LLM reranking stage (calls Claude)")
    ap.add_argument("--out", default=str(HERE / "results" / "retrieval.json"))
    args = ap.parse_args()

    questions = [q for q in load_golden() if q["answerable"]]
    docs = load_corpus()
    llm = LLM(log_name="p3_rerank") if args.rerank else None
    rows = []
    for chunker_name, chunker in CHUNKERS.items():
        chunks = chunker(docs)
        avg_words = sum(len(c.text.split()) for c in chunks) / len(chunks)
        for name, retriever in build_retrievers(chunks, llm).items():
            start = time.perf_counter()
            ranks = [first_relevant_rank(retriever.search(q["question"], 10), q["evidence"]) for q in questions]
            ms = 1000 * (time.perf_counter() - start) / len(questions)
            rows.append(
                {
                    "chunking": chunker_name,
                    "chunks": len(chunks),
                    "avg_words": round(avg_words),
                    "retriever": name,
                    **retrieval_metrics(ranks),
                    "ms_per_query": round(ms, 1),
                    "misses@5": [q["id"] for q, r in zip(questions, ranks, strict=True) if r is None or r > 5],
                }
            )

    print("| Chunking | Chunks (avg words) | Retriever | recall@1 | recall@3 | recall@5 | MRR | ms / query |")
    print("|---|---|---|---|---|---|---|---|")
    for r in rows:
        print(
            f"| {r['chunking']} | {r['chunks']} ({r['avg_words']}) | {r['retriever']} | {r['recall@1']:.0%} | "
            f"{r['recall@3']:.0%} | {r['recall@5']:.0%} | {r['mrr']:.2f} | {r['ms_per_query']} |"
        )
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    payload = {"n_questions": len(questions), "rows": rows}
    if llm:
        payload["usage"] = llm.tracker.summary()
    out.write_text(json.dumps(payload, indent=2))
    print(f"\n{len(questions)} questions -> {out}", file=sys.stderr)


if __name__ == "__main__":
    main()
