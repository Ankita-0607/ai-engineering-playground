# Project 7: Deployment — DocsQA as a Service

> **Status:** ✅ code complete, offline tests passing · live results measured (`make p7`, `make p7-container`, fast tier, effort `low`)

**Question this project answers:** *what does it take to put an LLM feature behind an API that many people call at once, and what do caching, streaming and limits actually buy you?*

Project 3's DocsQA becomes an HTTP service: FastAPI with a streaming endpoint, a response cache, per-client rate limits, a concurrency cap that sheds load, a timeout and fallback for upstream failures, a metrics endpoint with a small dashboard, and a Docker image. Each piece is measured, mostly with a load test against a real server and real model calls.

## Concepts

| Concept | Where it lives | Key idea |
|---|---|---|
| **Streaming** | `qa.py` → `DocsQAService.stream`, `common/llm.py` → `LLM.stream`, `GET /v1/ask/stream` (SSE) | Tokens reach the client as they are generated. The answer is a plain-text prompt (cite as `[n]`, refuse with `NOT COVERED:`) instead of a structured tool call, so it can be streamed; the stream buffers until it knows whether the answer is a refusal, so a refusal is never half-sent. |
| **Prompt caching (long context)** | `qa.py` → `ask_long` | Instead of retrieval, all 9 docs (5,178 tokens) go in a cached system prompt. Later calls read the docs from the cache at a tenth of the input price. |
| **Response cache** | `cache.py` → `ResponseCache` | LRU + TTL, keyed on `service version | normalized question`. The version hashes the docs, prompts, model and k, so a docs or prompt change can never serve a stale answer. |
| **Semantic cache** | `cache.py` → `SemanticCache`, `eval_semantic_cache.py` | Serve a cached answer when a new question is *similar enough* to an old one. Measured, not shipped: see results. |
| **Rate limit** | `cache.py` → `RateLimiter`, middleware in `app.py` | A token bucket per client (API key, else IP): 429 with `Retry-After`. |
| **Load shedding** | `app.py` → `BoundedSemaphore` | At most `DOCSQA_MAX_CONCURRENCY` model calls per replica. A request that cannot get a slot within `DOCSQA_QUEUE_TIMEOUT_S` gets a fast 503 with `Retry-After`, instead of queueing until everyone times out. |
| **Timeout + fallback** | `qa.py` (`timeout_s`), `app.py` | An upstream error or timeout returns 503 with a fixed "temporarily unavailable" answer, never a 500 or a hung request. |
| **Observability** | `/metrics`, `/dashboard`, JSON logs with `X-Request-ID` | Counts by status, cost, latency p50/p95, first-token latency, cache hit rate. |
| **Packaging** | `Dockerfile`, `docker-compose.yml`, `cloudrun.sh` | Slim image, non-root user, the API key passed in at run time (never baked in), `/readyz` for health checks. |

## Architecture

```
 client ──► FastAPI (one uvicorn worker per container)
              │ middleware: X-Request-ID · API key (401) · token bucket per client (429) · JSON log line
              │
              ├─ POST /v1/ask ──► response cache ── HIT ──► answer (3 ms)
              │                       │ MISS
              │                       ▼
              │                 concurrency slot? ── no, within 2 s ──► 503 + Retry-After (load shed)
              │                       │ yes
              │                       ▼
              │                 DocsQA (BM25 k=5 → fast tier, structured) ── error/timeout ──► 503 fallback answer
              │
              ├─ GET /v1/ask/stream ──► same retrieval → plain-text prompt → SSE: token… token… done
              ├─ /healthz · /readyz · /metrics · /dashboard
              ▼
           common.LLM ──► Claude API (cost and latency logged to .runs/)

 Docker image (python:3.12-slim, user app) ──► docker compose locally · Cloud Run (reference script, not deployed)
```

## Run it

```bash
make install                         # includes the serve extra (fastapi, uvicorn, httpx)
make serve                           # http://localhost:8080/dashboard
curl -s localhost:8080/v1/ask -H 'content-type: application/json' -d '{"question":"How much does Pro cost?"}'
curl -N "localhost:8080/v1/ask/stream?question=How+much+does+Pro+cost%3F"
make p7                              # variants + semantic cache sweep + load test (~$0.08; the sweep is free)
make p7-container                    # build the image, time cold starts (needs Docker)
docker compose -f 07-deployment/docker-compose.yml up --build    # needs ANTHROPIC_API_KEY set
pytest 07-deployment                 # offline tests, no API key
```

Settings come from the environment: `DOCSQA_MODEL` (tier, default `fast`), `DOCSQA_CACHE`, `DOCSQA_CACHE_TTL_S`, `DOCSQA_MAX_CONCURRENCY` (8), `DOCSQA_QUEUE_TIMEOUT_S` (2), `DOCSQA_TIMEOUT_S`, `DOCSQA_RATE_PER_MIN` (120), `DOCSQA_BURST` (20) and `SERVICE_API_KEYS` (comma-separated; unset means no auth, for local use).

## Results

Total live spend for this project: **about $0.16** from the `.runs/p7_*.jsonl` logs: $0.096 for the service (load tests, including one discarded run, and a smoke test), $0.050 generating the semantic-cache probes (balanced tier), $0.013 for the variant eval and $0.001 for a caching probe. The 4 requests sent through the container are not in these logs (the container writes its own `.runs/`). All answering was on the fast tier (Haiku 5.5).

### 1. Three ways to answer (`eval_variants.py`, 37 golden questions)

| Variant | Answer accuracy | Citation accuracy | Abstention | $ / 1K questions | Latency p50 / p95 | First token p50 |
|---|---|---|---|---|---|---|
| structured (Project 3, tool call) | 94% | 91% | 100% | $0.146 | 0.95 / 1.19 s | – |
| streamed (plain text, SSE) | 94% | 91% | 100% | $0.111 | 0.48 / 0.89 s | **0.33 s** |
| long context + prompt cache | **100%** | 100%* | 100% | **$0.089** | 0.59 / 1.04 s | – |

**What the numbers say:**
- **Streaming makes the first words appear in a third of a second**, versus waiting 0.95 s for a structured answer, at the same accuracy. It also cost 24% less, because there is no tool schema in the prompt and no JSON in the output. The trade: the answer is parsed from text (`[n]` citations, `NOT COVERED:` refusals) instead of validated by a schema.
- **Putting all the docs in a cached prompt fixed both retrieval misses (Q09, Q28) and was the cheapest variant.** The 9 docs are 5,178 tokens; read from cache they cost a tenth of the normal input price. *Caveat:* the cache was already warm from a probe, so this run had 0 cache writes and 37 reads. A write, measured in the probe, cost $0.00067, once per 5 minutes of idle cache.
- \***Its citation accuracy is coarser:** it cites whole documents, not passages. And it only works while the corpus fits in a prompt; at 9 docs it does, at 9,000 it does not, so retrieval stays the design for a growing corpus.

### 2. Is a semantic cache safe? (`eval_semantic_cache.py`)

The probes: 74 paraphrases of the golden questions (light and heavy rewording, generated on the balanced tier), which *should* hit the cache with the original's answer, and 20 hand-written near-misses that share most words with a golden question but ask something different ("How much does Pro cost *per year*?"), which *must not* hit. Embeddings are LSA (TF-IDF + SVD) fit on the docs, so the sweep is free and offline.

| Cache | Paraphrases served the right answer | Paraphrases served a wrong answer | Near-misses served a wrong answer |
|---|---|---|---|
| exact (normalized text) | 3% | 0 | 0 / 20 |
| semantic, threshold 0.5 | 78% | 10 | 19 / 20 |
| 0.6 | 72% | 6 | 18 / 20 |
| 0.7 | 60% | 4 | 16 / 20 |
| 0.8 | 50% | 3 | 15 / 20 |
| 0.85 | 40% | 2 | 14 / 20 |
| 0.9 | 35% | 1 | 11 / 20 |
| 0.95 | 24% | 1 | 8 / 20 |
| 0.99 | 19% | 1 | 1 / 20 |

**What the numbers say:**
- **There is no safe threshold.** At every setting the cache serves wrong answers: at 0.9 it answers 11 of 20 near-misses with the answer to a different question, and at 0.99, where it is finally almost safe on near-misses, it catches only 19% of paraphrases.
- **A wrong cached answer is worse than a miss.** A miss costs ~$0.00015 and 1 s; a wrong hit is served confidently, with citations, and the model never saw the question.
- **The exact cache barely helps with paraphrases (3%)** but never served a wrong answer, so it is what the service ships. Its value comes from repeated questions (next section), not reworded ones.
- **Limits:** these are LSA embeddings. A neural embedding model would separate paraphrases from near-misses better; that was not measured here. The near-miss set is the test any embedding has to pass before a semantic cache ships.

### 3. Load test (`loadtest.py`, real uvicorn server, real model calls)

Golden traffic is the 37 golden questions; Zipf traffic is 240 requests drawn from them with a Zipf distribution (s = 1.1, seed 7), a third with surface changes (case, punctuation, spacing). The Zipf traffic is synthetic: real traffic's repeat rate has to be measured from logs.

| Scenario | Responses | Throughput | Latency p50 / p95 | Other | $ / 1K requests |
|---|---|---|---|---|---|
| 1 client, no cache | 37 × 200 | 1.04 req/s | 0.99 / 1.27 s | | $0.147 |
| 4 clients, no cache | 37 × 200 | 4.38 req/s | 0.90 / 1.24 s | | $0.146 |
| 16 clients, no cache | 37 × 200 | 14.5 req/s | 1.02 / 1.23 s | | $0.146 |
| 4 clients, streaming | 37 × 200 | 6.87 req/s | 0.45 / 0.90 s | first token p50 0.34 s | $0.113 |
| Zipf, 16 clients, no cache | 240 × 200 | 4.68 req/s | 0.86 / 1.25 s | | $0.146 |
| Zipf, 16 clients, cache | 240 × 200 | **26.2 req/s** | **0.003** / 1.10 s | hit rate 83% (hit p50 0.003 s, miss p50 0.95 s) | **$0.025** |
| overload: 2 slots, 0.5 s queue, 16 clients | 4 × 200, 33 × 503 | | | every 503 fast, with `Retry-After` | |
| rate limit: 30/min, burst 5 | 9 × 200, 11 × 429 | | | | |

**What the numbers say:**
- **The service is I/O-bound on the model, so one worker scales with concurrency.** Going from 1 to 16 clients raised throughput 14× with no rise in p50 latency; the server spends its time waiting on the API.
- **On repeated traffic, the exact cache cut cost by 83% and served hits in 3 ms.** Cost per 1K requests fell from $0.146 to $0.025, and throughput rose 5.6×.
- **Cache stampede:** 32 distinct questions produced 40 misses. The 8 extra misses were concurrent requests for the same question arriving before the first answer was cached. At this scale it costs 8 calls; for an expensive call it is worth coalescing in-flight requests.
- **Load shedding works as designed:** with 2 slots and 16 clients, 4 requests got answers and 33 got a fast 503 with `Retry-After`, rather than a queue of requests that all time out. The client (or a load balancer) can retry elsewhere.
- **The rate limiter is per client, and "client" matters.** The first load run was throttled by it: the load generator is one IP, so 16 "clients" shared one bucket. Behind a NAT or a corporate proxy, real users can too; key limits on the API key, not the IP. That run was discarded and the load scenarios run with the limit off (except the rate-limit scenario).

### 4. Container (`measure_container.py`, Docker 29.9)

| Measure | Value |
|---|---|
| Build, no cache | 20.4 s |
| Image size | 345.1 MB (base image 179 MB) |
| Cold start to `/readyz` = 200, 5 runs | 2.77, 2.36, 2.97, 3.50, 2.32 s (p50 2.77 s) |
| Memory after 4 requests | 100.4 MiB |
| 4 requests through the container | 200 in 1.19, 1.15, 0.84, 1.40 s; answers correct, the GPU question declined |

**What the numbers say:**
- **A cold start is ~2.8 s**, about 3 model calls' worth. On a scale-to-zero platform, the first user after an idle period waits that long on top of the answer; `--min-instances 1` in `cloudrun.sh` removes it for the cost of one idle instance.
- **100 MiB of memory per replica**: the smallest serverless size is plenty. The bottleneck is model latency and rate limits, not the container.
- **A bug the container found:** the first image crashed at start with a `ZeroDivisionError` in BM25. `pip install .` had put `common` in site-packages, where it looked for `data/` next to itself and found no docs. Fixed with `PYTHONPATH=/app`, and the service now refuses to start with "No docs found" instead of crashing later. Tests on the host could not catch it.

**Not done:** Cloud Run was not deployed. This environment has no GCP credentials, so `cloudrun.sh` is a reference script (Secret Manager for the key, `--concurrency 8` to match `DOCSQA_MAX_CONCURRENCY`, `--min-instances 1`, no unauthenticated access) and has not been run. Locust, in the original plan, was replaced by a small async httpx load tester that starts the real server per scenario and writes its results as JSON.

## Manager's Lens

**Decisions this project informs**
- *Stream user-facing answers.* First words in 0.33 s instead of 0.95 s, same accuracy, 24% cheaper. Keep the structured endpoint for machine consumers who need a schema.
- *Ship the exact cache; do not ship a semantic cache without a near-miss test.* The exact cache cut cost 83% on repeated traffic with zero wrong answers. The LSA semantic cache served wrong answers at every threshold.
- *Long context with prompt caching beats retrieval while the corpus is small.* 100% accuracy and cheapest at 9 docs. Re-evaluate when the corpus grows; the decision has a size limit.
- *Cap concurrency per replica and shed load with 503 + `Retry-After`.* A fast refusal beats a slow timeout for both the user and the upstream rate limit.

**Metrics to watch in production**
- Time to first token and total latency, p50 and p95, per endpoint.
- Cache hit rate and cost per 1K requests (the cache's value depends on real repeat rates, not the Zipf assumption).
- 503 and 429 rates: rising 503s mean add replicas or raise the upstream limit; 429s on one key mean a misbehaving client, on many keys mean the limit is wrong.
- Upstream error rate and fallback count.
- Cold starts per hour, if scaling to zero.

**Risks**
- *Stale answers* if the cache key ignores a docs or prompt change. Mitigated: the key includes a hash of both.
- *Wrong cached answers* from a semantic cache: measured, which is why it is off.
- *Upstream rate limits* are the real ceiling. Replicas × concurrency must stay under the API's limit, or the 503s just move upstream.
- *Per-IP limits* punish users behind a NAT; per-key limits need key management.
- *Streaming hides errors:* a stream that fails halfway has already sent part of an answer. The `error` SSE event exists for that, and clients must handle it.
- *Cost of an idle instance* with `--min-instances 1`, traded against a ~2.8 s cold start.

**Team and skills**
- Backend engineers own the service, limits and deploy; this is ordinary web-service work, which is the point.
- Whoever owns evals (Project 6) owns the cache safety test and the variant comparison.
- On-call needs the dashboard and the 503/429/fallback alerts before launch, not after.

**Build vs buy: where to run it**

| | Cloud Run | ECS (Fargate) | Kubernetes |
|---|---|---|---|
| Fit for this service | Best: one stateless container, bursty traffic, scale to zero | Good if the company is on AWS | Only if a platform team already runs a cluster |
| Ops burden | Lowest | Low–medium (task defs, ALB, IAM) | Highest |
| Cold start | Yes, unless min instances ≥ 1 (measured ~2.8 s for this image) | Tasks stay warm; scaling is slower | Pods stay warm; HPA scaling |
| Concurrency control | Per-instance `--concurrency` | Your own (as in this app) | Your own |
| When to move off | Long-running jobs, GPUs, custom networking | Cross-cloud, heavy service mesh | — |

A managed LLM gateway (caching, rate limits, key management, logging in front of the API) is the "buy" alternative to most of `app.py`. It is worth it once several teams call models; for one service, the ~260 lines here are cheaper to own and easier to debug.

**Interview questions this prepares you for**
- "Your LLM feature's p95 latency is 4 s. What do you do?" (stream; cache; smaller tier; long context vs retrieval; measure first-token latency separately.)
- "How would you add caching to an LLM service, and how would you know it is safe?" (exact first; version the key; a near-miss test set before any semantic cache.)
- "Traffic triples on launch day. What breaks first?" (the upstream rate limit, not the container; shed load early with 503 + `Retry-After`.)
- "Cloud Run, ECS or Kubernetes for a new AI service?"
- "How do you rate-limit fairly?" (per key, token bucket, and why per IP fails behind a NAT.)
