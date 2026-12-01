# Project 3: RAG — DocsQA

> **Status:** 🧪 code complete, offline tests passing · retrieval results measured · answer-quality results pending (`make p3`)

**Question this project answers:** *which part of a RAG system is failing, and how would you know?*

DocsQA answers questions about the 9 Nimbus docs with citations, or says the docs don't cover it. Retrieval and generation are **evaluated separately** against a golden set of 37 questions (`data/golden/docsqa.jsonl`). 33 are answerable; 4 are deliberately *not* covered by the docs, to test whether the model abstains or invents an answer.

## Concepts

| Concept | Where it lives | Key idea |
|---|---|---|
| **Chunking** | `chunking.py` | `fixed-N`: sliding word windows with overlap. `heading`: one chunk per markdown section, prefixed with a breadcrumb (`Billing and Invoices > Refunds`) so each chunk carries its own context. Two fixed sizes, so *structure* and *size* can be compared separately. |
| **Lexical search (BM25)** | `retrieval.py` → `BM25` | Term frequency (saturated by k1), inverse document frequency, length normalization (b). Unbeatable on exact terms: error codes, IDs, prices. |
| **Dense vectors** | `retrieval.py` → `DenseRetriever`, `LSAEmbedder` | Chunks and queries become vectors, ranked by cosine similarity. The default embedder is **LSA** (TF-IDF + truncated SVD) built on numpy, so the eval runs offline and is reproducible. A neural embedder (`SentenceTransformerEmbedder`) plugs into the same interface. |
| **Hybrid search** | `retrieval.py` → `Hybrid` | **Reciprocal rank fusion**: `Σ 1/(60 + rank)` across retrievers. It fuses ranks, not scores, so no tuning is needed to mix BM25 scores with cosine similarities. |
| **Reranking** | `retrieval.py` → `LLMReranker` | Second stage: a cheap model (`fast` tier, structured output) reads the top 10 candidates *together with the question* and reorders them. |
| **Retrieval metrics** | `retrieval.py` → `retrieval_metrics` | **recall@k**: share of questions with a relevant chunk in the top k. **MRR**: mean of 1/rank of the first relevant chunk. A chunk is relevant if it contains the question's evidence string, which is copied verbatim from the docs. So the labels hold for *any* chunking, and a test checks each string appears exactly once. |
| **Grounded answers** | `docsqa.py` | Numbered passages in, a structured `Answer {answerable, answer, citations}` out. Scored on correctness, **citation accuracy** (does a cited passage contain the evidence?) and **abstention** on the 4 unanswerable questions. |

**Vector database?** At 9 documents (54 chunks) the vector index is a numpy matrix, and a query takes well under a millisecond. The `Retriever` interface is where Chroma, pgvector or a managed store would plug in once the corpus needs one. The concepts and metrics above don't change.

## Architecture

```
data/corpus/*.md ──► chunker (fixed-120 | fixed-40 | heading)
                          │
            ┌─────────────┼──────────────┐
            ▼             ▼              │
          BM25      Dense (LSA)          │
            └──── RRF hybrid ────┘       │
                      │                  │
              [optional] LLM rerank      │
                      │                  │
   eval_retrieval.py ◄┤  recall@k, MRR   │   (no API key needed)
                      ▼                  │
          top-k passages, numbered       │
                      │                  │
   common.LLM.parse(Answer) ── tier: fast | balanced | smart
                      │
   run_docsqa.py: answer accuracy, citation accuracy, abstention, $ / 1K, p50/p95
```

## Run it

```bash
make p3-retrieval                                     # retrieval eval: offline, deterministic, no key
make p3                                               # end-to-end answers: 37 questions x 3 tiers
python 03-rag/eval_retrieval.py --rerank              # add the LLM rerank stage (needs a key)
python 03-rag/run_docsqa.py --models fast --limit 8   # quick, cheap smoke run
pytest 03-rag                                         # offline tests, no API key
```

## Results

### Retrieval (measured: `make p3-retrieval`, 33 answerable questions)

| Chunking | Chunks (avg words) | Retriever | recall@1 | recall@3 | recall@5 | MRR |
|---|---|---|---|---|---|---|
| fixed-120 | 24 (101) | bm25 | 70% | 88% | 88% | 0.79 |
| fixed-120 | 24 (101) | dense | 73% | 88% | 91% | 0.81 |
| fixed-120 | 24 (101) | hybrid | 70% | 88% | 88% | 0.79 |
| fixed-40 | 68 (38) | bm25 | 58% | 79% | 82% | 0.69 |
| fixed-40 | 68 (38) | dense | 58% | 82% | 82% | 0.69 |
| fixed-40 | 68 (38) | hybrid | 58% | 79% | 82% | 0.69 |
| heading | 54 (36) | bm25 | 73% | 79% | 91% | 0.79 |
| heading | 54 (36) | dense | 67% | 79% | 82% | 0.75 |
| heading | 54 (36) | hybrid | 73% | 79% | 88% | 0.79 |

Every query took under 0.2 ms on this corpus. LLM reranking (`--rerank`) is not measured yet.

**What the numbers say** (n = 33, so one question is 3 points; read gaps under ~6 points as noise):
- **Structure beats size-matched windows.** At about the same chunk size (36 vs 38 words), heading-aware chunking beats fixed windows on every metric: MRR 0.79 vs 0.69, recall@1 73% vs 58%. Fixed windows cut sections in half and drop the heading that says what a passage is about.
- **Big chunks buy recall with tokens.** `fixed-120` matches `heading` on recall@5 (88–91%) with chunks ~2.8× longer. At k = 5, that is ~2.8× more passage tokens in every prompt, paid on every question.
- **Hybrid did not help here.** On this small, consistently worded corpus, BM25 alone is as good as or better than hybrid. LSA "embeddings" are themselves built from word counts, so they add little that BM25 lacks. A neural embedder is the real test for hybrid, and it is the first follow-up experiment.
- **The misses are vocabulary gaps.** Q28 ("my job never starts and just sits waiting") is missed by every configuration: the doc says "stuck in `QUEUED`". Q09 ("yearly subscription… money back") needs "annual" and "refund". These are the cases neural embeddings and reranking exist for.

### End-to-end answers

_Pending the first live run (`make p3`, retrieval = heading + BM25, k = 5). This table will hold measured numbers only._

| Model | Answer accuracy | Citation accuracy | Abstention (unanswerable) | $ / 1K questions | p50 s | p95 s |
|---|---|---|---|---|---|---|
| | | | | | | |

---

## Manager's Lens

### 1. Decisions and trade-offs
| Decision | Options | Choice | Why (measured) |
|---|---|---|---|
| Chunking | fixed windows / heading-aware | **Heading-aware** | MRR 0.79 vs 0.69 against size-matched fixed windows; ~2.8× fewer prompt tokens than 120-word windows at equal recall@5 |
| First-stage retriever | BM25 / dense / hybrid | **BM25 now; re-test hybrid with neural embeddings** | Hybrid did not beat BM25 here (recall@5 88% vs 91%, within noise). Don't pay for an embedding pipeline until it wins on your own eval |
| Reranking | none / LLM / cross-encoder | _after results_ | Worth it only if it fixes the vocabulary-gap misses at an acceptable $/query and latency |
| Answer model | Haiku / Sonnet / Opus | _after results_ | Cheapest tier with high citation accuracy **and** reliable abstention |
| Build vs buy | Custom RAG / managed search + RAG product | Custom when retrieval quality *is* the product or data can't leave; buy for a generic internal-docs bot |

### 2. What I'd measure and report
- **Retrieval:** recall@5 and MRR on a golden set, tracked per release. This is the ceiling on answer quality.
- **Generation:** answer accuracy, citation accuracy (is the answer supported?), abstention rate on unanswerable questions.
- **Cost:** $ per 1K questions, driven mostly by passage tokens (chunk size × k).
- **Latency:** p95 end to end. Retrieval is sub-millisecond here; generation dominates.
- **Business:** deflection rate (questions answered without a ticket), thumbs-down rate, and "no answer" rate. A rising no-answer rate means doc gaps to fill.

### 3. Risks and mitigations
| Risk | Mitigation |
|---|---|
| Confident wrong answers when retrieval misses | Abstention instructions + unanswerable questions in the golden set; show citations in the UI |
| Stale docs → stale answers | Re-index on doc change; eval runs in CI on every doc or chunking change (Project 6) |
| Vocabulary gap (users don't speak in doc terms) | Track misses by question; add synonyms or neural embeddings or reranking; fix the docs themselves |
| Prompt injection inside documents | Treat passages as data; restrict who can edit indexed content (Project 8) |
| Leaking restricted docs | Filter by user permissions *at retrieval time*, never after generation |

### 4. Team and skills
A RAG system needs one engineer who owns retrieval *as a search problem* (chunking, ranking, metrics), not just prompt plumbing. Docs owners must be in the loop: half of RAG failures are content gaps. The golden set is a product asset; grow it from real user questions, especially the ones that failed.

### 5. Interview questions

**Q: Your RAG bot gives wrong answers. How do you debug it?**
> Split the pipeline. First check retrieval: for the failing questions, was the evidence in the top k? If not, it's a chunking, ranking or vocabulary problem, and no prompt will fix it. If it was, it's a generation problem: the prompt, the model, or the citations. That's why I keep recall@k and answer accuracy as separate metrics.

**Q: How do you choose a chunking strategy?**
> Measure it. Here, heading-aware chunks beat size-matched fixed windows (MRR 0.79 vs 0.69), because a section is a natural unit of meaning and the breadcrumb tells the retriever what the chunk is about. Bigger chunks can match recall but multiply prompt tokens on every query.

**Q: BM25 or embeddings?**
> Both have failure modes: BM25 misses paraphrases, embeddings miss exact identifiers like error codes. Hybrid with reciprocal rank fusion is the robust default at scale. But on this corpus BM25 alone was as good, so I'd only add complexity once the eval shows a gain.

**Q: What is reranking and when is it worth it?**
> A second stage that reads the question with each candidate passage, instead of scoring them separately, and reorders the top results. It costs a model call per query, so it's worth it when recall@10 is high but MRR is low: the right chunk is retrieved but ranked too low.

**Q: How do you stop a RAG system from making things up?**
> Answer only from passages, require citations, allow and *reward* "the docs don't cover this", and test it with questions the docs can't answer. Then measure citation accuracy: an answer with a citation that doesn't support it is still a hallucination.

**Q: How would you evaluate retrieval without labeling every chunk?**
> Label each question with a short evidence string copied from the source doc. A chunk is relevant if it contains that string. The labels survive any change of chunking, which is exactly what you need to compare chunking strategies fairly.
