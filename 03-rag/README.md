# Project 3: RAG — DocsQA

> **Status:** ✅ code complete, offline tests passing · retrieval (incl. LLM rerank) and answer-quality results measured (`make p3`, 37 questions, effort `low`)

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

### Retrieval (measured: `python 03-rag/eval_retrieval.py --rerank`, 33 answerable questions)

| Chunking | Chunks (avg words) | Retriever | recall@1 | recall@3 | recall@5 | MRR | ms / query |
|---|---|---|---|---|---|---|---|
| fixed-120 | 24 (101) | bm25 | 70% | 88% | 88% | 0.79 | 0.0 |
| fixed-120 | 24 (101) | dense | 73% | 88% | 91% | 0.81 | 0.0 |
| fixed-120 | 24 (101) | hybrid | 70% | 88% | 88% | 0.79 | 0.1 |
| fixed-120 | 24 (101) | hybrid+rerank | 91% | 97% | 97% | 0.94 | 1071.8 |
| fixed-40 | 68 (38) | bm25 | 58% | 79% | 82% | 0.69 | 0.1 |
| fixed-40 | 68 (38) | dense | 58% | 82% | 82% | 0.69 | 0.1 |
| fixed-40 | 68 (38) | hybrid | 58% | 79% | 82% | 0.69 | 0.1 |
| fixed-40 | 68 (38) | hybrid+rerank | 82% | 85% | 85% | 0.83 | 938.0 |
| heading | 54 (36) | bm25 | 73% | 79% | 91% | 0.79 | 0.1 |
| heading | 54 (36) | dense | 67% | 79% | 82% | 0.75 | 0.1 |
| heading | 54 (36) | hybrid | 73% | 79% | 88% | 0.79 | 0.2 |
| heading | 54 (36) | hybrid+rerank | 94% | 94% | 94% | 0.94 | 941.9 |

BM25, dense and hybrid each took 0.2 ms per query or less on this corpus. `hybrid+rerank` sends the top 10 hybrid candidates to the fast tier to reorder: 938–1072 ms per query, and $0.0196 for 99 rerank calls (33 questions × 3 chunkings), about $0.20 per 1K queries.

**What the numbers say** (n = 33, so one question is 3 points; read gaps under ~6 points as noise):
- **Reranking fixes the ranking.** On heading chunks, reranking lifts recall@1 from 73% to 94% and MRR from 0.79 to 0.94; recall@5 moves 91% → 94% (one question, Q02). On fixed-120 chunks it lifts recall@5 from 88% to 97%, the best in the table, and is the only configuration that retrieves Q09 and Q28. The price is ~1 s of latency per query, against 0.2 ms or less for the first stage alone.
- **Structure beats size-matched windows.** At about the same chunk size (36 vs 38 words), heading-aware chunking beats fixed windows on every metric: MRR 0.79 vs 0.69, recall@1 73% vs 58%. Fixed windows cut sections in half and drop the heading that says what a passage is about.
- **Big chunks buy recall with tokens.** `fixed-120` matches `heading` on recall@5 (88–91%) with chunks ~2.8× longer. At k = 5, that is ~2.8× more passage tokens in every prompt, paid on every question.
- **Hybrid did not help here.** On this small, consistently worded corpus, BM25 alone is as good as or better than hybrid. LSA "embeddings" are themselves built from word counts, so they add little that BM25 lacks. A neural embedder is the real test for hybrid, and it is the first follow-up experiment.
- **The misses are vocabulary gaps.** Q28 ("my job never starts and just sits waiting") is missed by every configuration except fixed-120 + rerank: the doc says "stuck in `QUEUED`". Q09 ("yearly subscription… money back") needs "annual" and "refund". These are the cases neural embeddings and reranking exist for.

### End-to-end answers

Measured with `make p3` (retrieval = heading + BM25, k = 5): 37 questions (33 answerable, 4 unanswerable) × 3 tiers, 0 errors. Total spend: **$0.35**.

| Model | Answer accuracy | Citation accuracy | Abstention (unanswerable) | $ / 1K questions | p50 s | p95 s |
|---|---|---|---|---|---|---|
| claude-haiku-5-5 | 94% | 91% | 100% | $0.15 | 0.96 | 1.4 |
| claude-sonnet-5-5 | 94% | 91% | 100% | $2.98 | 1.45 | 1.78 |
| claude-opus-5-5 | 94% | 91% | 100% | $6.21 | 1.74 | 2.16 |

**What the numbers say** (n = 37: 33 answerable, where one question is 3 points, and 4 unanswerable):
- **All three tiers scored identically:** 31/33 answers correct, 30/33 citations correct, 4/4 unanswerable questions correctly declined.
- **Retrieval is the ceiling, not the model.** Every tier missed the same two questions, Q09 and Q28, which are the two that heading + BM25 does not retrieve at k = 5. A larger model did not recover facts that never reached the prompt.
- **So the cheapest tier wins outright:** Haiku costs $0.15 per 1K questions vs $2.98 (Sonnet, ~20×) and $6.21 (Opus, ~42×), and is the fastest (p95 1.4 s vs 1.8 s and 2.2 s).

#### Variant: fixed-120 chunks + hybrid + LLM rerank

Measured with `python 03-rag/run_docsqa.py --chunking fixed-120 --retriever hybrid --rerank --out 03-rag/results/docsqa_fixed120_rerank.json` (k = 5, same 37 questions × 3 tiers, 0 errors). Total spend: **$0.55**.

| Model | Answer accuracy | Citation accuracy | Abstention (unanswerable) | $ / 1K questions | of which rerank | p50 s | p95 s |
|---|---|---|---|---|---|---|---|
| claude-haiku-5-5 | 97% | 97% | 100% | $0.53 | $0.30 | 2.02 | 3.08 |
| claude-sonnet-5-5 | 97% | 97% | 100% | $4.75 | $0.30 | 2.38 | 2.95 |
| claude-opus-5-5 | 97% | 97% | 100% | $9.46 | $0.30 | 2.64 | 3.22 |

Cost and latency are end to end per question: the rerank call (fast tier, top 10 hybrid candidates), then the answer call. They compare directly with the baseline table above, which has no rerank call.

**What the numbers say** (n = 33 answerable, so one question is 3 points; gaps under ~6 points are noise):
- **It fixed the two targeted misses and lost one.** Every tier now answers and cites Q09 and Q28 correctly, but misses Q06, the one question this retrieval setup does not find (see the retrieval table). The net change is +1 answer (31 → 32/33) and +2 citations (30 → 32/33): within noise for answers, at the edge of it for citations. A repeat run gave exactly the same per-question results.
- **Abstention held** at 4/4 on every tier.
- **The tiers are still identical**, so retrieval still sets the ceiling.
- **It costs more and is slower.** With Haiku, a question costs $0.53 per 1K instead of $0.15 (~3.6×): $0.30 of that is the rerank, and the answer call itself costs 1.5× more because the chunks are longer. On Sonnet and Opus the rerank is a small share and the total rises ~1.5–1.6×. Median latency rises by about 1 s on every tier (Haiku 0.96 → 2.02 s), because the rerank call runs before the answer.

---

## Manager's Lens

### 1. Decisions and trade-offs
| Decision | Options | Choice | Why (measured) |
|---|---|---|---|
| Chunking | fixed windows / heading-aware | **Heading-aware** | MRR 0.79 vs 0.69 against size-matched fixed windows; ~2.8× fewer prompt tokens than 120-word windows at equal recall@5 |
| First-stage retriever | BM25 / dense / hybrid | **BM25 now; re-test hybrid with neural embeddings** | Hybrid did not beat BM25 here (recall@5 88% vs 91%, within noise). Don't pay for an embedding pipeline until it wins on your own eval |
| Reranking | none / LLM / cross-encoder | **None by default; fixed-120 + LLM rerank as an opt-in where citations must be right** | Measured end to end: fixed-120 + rerank lifts answers 31 → 32/33 and citations 30 → 32/33 on every tier (fixes Q09 and Q28, loses Q06). The answer gain is within noise for n = 33. It costs ~3.6× more per question with Haiku ($0.15 → $0.53 per 1K) and adds about 1 s to median latency (0.96 → 2.02 s). On heading chunks, rerank alone does not fix Q09 or Q28, so it is not worth adding there |
| Answer model | Haiku / Sonnet / Opus | **Haiku** | Same answer accuracy (31/33), citation accuracy (30/33) and abstention (4/4) as Sonnet and Opus, at $0.15 / 1K questions vs $2.98 and $6.21, and the lowest p95 (1.4 s) |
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
