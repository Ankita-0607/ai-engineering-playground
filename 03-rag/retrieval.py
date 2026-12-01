"""Retrievers: BM25 (lexical), dense vectors, hybrid fusion, and LLM reranking.

All retrievers share one interface: `search(query, k) -> list[(Chunk, score)]`,
best first. That is what makes the comparison in eval_retrieval.py a loop.

About the dense retriever: the default embedder is LSA (TF-IDF + truncated SVD),
computed locally with numpy. It is a real dense-vector method and needs no
model download, so the whole retrieval eval runs offline and is reproducible.
A neural embedding model (e.g. sentence-transformers) plugs in through the same
`Embedder` protocol; swap it in to compare. At 9 documents an in-memory numpy
matrix is the vector database; at scale the same code points at Chroma, pgvector
or a managed vector store.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from typing import Protocol

import numpy as np
from chunking import Chunk
from pydantic import BaseModel, Field

from common import LLM

STOPWORDS = set(
    "a an and are as at be by can do does for from has have how i if in is it its my of on or our so that the "
    "their then there this to was we what when where which who why will with you your".split()
)


def tokenize(text: str) -> list[str]:
    out = []
    for tok in re.findall(r"[a-z0-9]+", text.lower()):
        if tok in STOPWORDS:
            continue
        if len(tok) > 3 and tok.endswith("s") and not tok.endswith("ss"):
            tok = tok[:-1]  # crude plural folding: "runs" -> "run"
        out.append(tok)
    return out


Results = list[tuple[Chunk, float]]


class Retriever(Protocol):
    def search(self, query: str, k: int = 5) -> Results: ...


# ------------------------------------------------------------------------ BM25


class BM25:
    """Okapi BM25: term frequency, saturated by k1, normalized by doc length via b."""

    def __init__(self, chunks: list[Chunk], k1: float = 1.5, b: float = 0.75):
        self.chunks, self.k1, self.b = chunks, k1, b
        self.docs = [Counter(tokenize(c.indexed_text)) for c in chunks]
        self.lengths = [sum(d.values()) for d in self.docs]
        self.avgdl = sum(self.lengths) / len(self.lengths)
        df = Counter(t for d in self.docs for t in d)
        n = len(chunks)
        self.idf = {t: math.log(1 + (n - f + 0.5) / (f + 0.5)) for t, f in df.items()}

    def scores(self, query: str) -> list[float]:
        q = tokenize(query)
        out = []
        for d, length in zip(self.docs, self.lengths, strict=True):
            s = 0.0
            for t in q:
                tf = d.get(t, 0)
                if tf:
                    s += self.idf[t] * tf * (self.k1 + 1) / (tf + self.k1 * (1 - self.b + self.b * length / self.avgdl))
            out.append(s)
        return out

    def search(self, query: str, k: int = 5) -> Results:
        return _top(self.chunks, self.scores(query), k)


# ----------------------------------------------------------------------- dense


class Embedder(Protocol):
    def fit(self, texts: list[str]) -> None: ...
    def embed(self, texts: list[str]) -> np.ndarray: ...


class LSAEmbedder:
    """TF-IDF vectors projected onto the top singular vectors of the corpus.

    Words that co-occur ("refund", "invoice", "charge") end up close together,
    so a query can match a chunk without sharing its exact words."""

    def __init__(self, dims: int = 64):
        self.dims = dims

    def fit(self, texts: list[str]) -> None:
        docs = [Counter(tokenize(t)) for t in texts]
        self.vocab = {t: i for i, t in enumerate(sorted({t for d in docs for t in d}))}
        df = Counter(t for d in docs for t in d)
        self.idf = np.array([math.log((1 + len(docs)) / (1 + df[t])) + 1 for t in self.vocab])
        x = self._tfidf(docs)
        _, _, vt = np.linalg.svd(x, full_matrices=False)
        self.components = vt[: min(self.dims, vt.shape[0])]

    def _tfidf(self, docs: list[Counter]) -> np.ndarray:
        x = np.zeros((len(docs), len(self.vocab)))
        for i, d in enumerate(docs):
            for t, tf in d.items():
                if t in self.vocab:
                    x[i, self.vocab[t]] = 1 + math.log(tf)
        x *= self.idf
        return x / np.maximum(np.linalg.norm(x, axis=1, keepdims=True), 1e-12)

    def embed(self, texts: list[str]) -> np.ndarray:
        v = self._tfidf([Counter(tokenize(t)) for t in texts]) @ self.components.T
        return v / np.maximum(np.linalg.norm(v, axis=1, keepdims=True), 1e-12)


class SentenceTransformerEmbedder:
    """Optional neural embedder. Needs `pip install sentence-transformers` and
    access to the Hugging Face model hub to download the model on first use."""

    def __init__(self, model_name: str = "sentence-transformers/all-MiniLM-L6-v2"):
        from sentence_transformers import SentenceTransformer

        self.model = SentenceTransformer(model_name)

    def fit(self, texts: list[str]) -> None:  # pretrained: nothing to fit
        pass

    def embed(self, texts: list[str]) -> np.ndarray:
        return np.asarray(self.model.encode(texts, normalize_embeddings=True))


class DenseRetriever:
    def __init__(self, chunks: list[Chunk], embedder: Embedder | None = None):
        self.chunks = chunks
        self.embedder = embedder or LSAEmbedder()
        texts = [c.indexed_text for c in chunks]
        self.embedder.fit(texts)
        self.matrix = self.embedder.embed(texts)  # (n_chunks, dims), rows L2-normalized

    def search(self, query: str, k: int = 5) -> Results:
        q = self.embedder.embed([query])[0]
        return _top(self.chunks, list(self.matrix @ q), k)  # cosine similarity


# ---------------------------------------------------------------------- hybrid


class Hybrid:
    """Reciprocal rank fusion: score = sum over retrievers of 1 / (rrf_k + rank).

    RRF uses ranks, not scores, so it needs no tuning to combine a BM25 score
    (unbounded) with a cosine similarity (-1..1)."""

    def __init__(self, retrievers: list[Retriever], rrf_k: int = 60, depth: int = 50):
        self.retrievers, self.rrf_k, self.depth = retrievers, rrf_k, depth

    def search(self, query: str, k: int = 5) -> Results:
        fused: dict[str, float] = {}
        by_id: dict[str, Chunk] = {}
        for r in self.retrievers:
            for rank, (chunk, _) in enumerate(r.search(query, self.depth), start=1):
                fused[chunk.chunk_id] = fused.get(chunk.chunk_id, 0.0) + 1 / (self.rrf_k + rank)
                by_id[chunk.chunk_id] = chunk
        ranked = sorted(fused.items(), key=lambda kv: -kv[1])[:k]
        return [(by_id[cid], s) for cid, s in ranked]


# ---------------------------------------------------------------------- rerank


class RerankResult(BaseModel):
    ranking: list[int] = Field(description="Passage numbers, most relevant first. Include only relevant passages.")


class LLMReranker:
    """Second stage: a cheap model reads the top candidates and reorders them.

    First-stage retrievers score the query and each chunk independently; a
    reranker reads them together, which is slower but much more precise."""

    def __init__(self, base: Retriever, llm: LLM, model: str = "fast", candidates: int = 10):
        self.base, self.llm, self.model, self.candidates = base, llm, model, candidates

    def search(self, query: str, k: int = 5) -> Results:
        return self.search_with_usage(query, k)[0]

    def search_with_usage(self, query: str, k: int = 5) -> tuple[Results, float, float]:
        """Like `search`, plus the rerank call's (cost_usd, latency_s).

        Returned with the results rather than stored on the instance, so
        concurrent searches can't mix up each other's numbers."""
        cands = self.base.search(query, self.candidates)
        passages = "\n\n".join(f"[{i}] {c.indexed_text}" for i, (c, _) in enumerate(cands, start=1))
        parsed, res = self.llm.parse(
            f"Question: {query}\n\nPassages:\n{passages}\n\n"
            "Rank the passages by how directly they answer the question.",
            RerankResult,
            model=self.model,
            max_tokens=1024,
            effort="low",
            tag=f"rerank:{self.model}",
        )
        order = [i - 1 for i in dict.fromkeys(parsed.ranking) if 1 <= i <= len(cands)]
        order += [i for i in range(len(cands)) if i not in order]  # keep the rest, in original order
        results = [(cands[i][0], float(len(order) - r)) for r, i in enumerate(order)][:k]
        return results, res.cost_usd, res.latency_s


def _top(chunks: list[Chunk], scores: list[float], k: int) -> Results:
    order = sorted(range(len(chunks)), key=lambda i: -scores[i])[:k]
    return [(chunks[i], float(scores[i])) for i in order]


# --------------------------------------------------------------------- metrics


def is_relevant(chunk: Chunk, evidence: list[str]) -> bool:
    return any(e in chunk.text for e in evidence)


def first_relevant_rank(results: Results, evidence: list[str]) -> int | None:
    for rank, (chunk, _) in enumerate(results, start=1):
        if is_relevant(chunk, evidence):
            return rank
    return None


def retrieval_metrics(ranks: list[int | None], ks: tuple[int, ...] = (1, 3, 5)) -> dict:
    """recall@k: share of questions with a relevant chunk in the top k.
    MRR: mean of 1/rank of the first relevant chunk (0 if none retrieved)."""
    n = len(ranks)
    out = {f"recall@{k}": round(sum(r is not None and r <= k for r in ranks) / n, 3) for k in ks}
    out["mrr"] = round(sum(1 / r for r in ranks if r) / n, 3)
    return out
