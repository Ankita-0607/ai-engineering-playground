# AI system design

The prompt is usually some version of: *"Design an AI assistant that answers customers' questions from our docs and can look up and act on their account."* The interviewer is testing whether you treat the model as one component in a system you can measure, not whether you know the latest framework.

## The framework: seven questions, in this order

| # | Question | Why it comes here | What this repo measured |
|---|---|---|---|
| 1 | **What does "good" mean, and how will we measure it?** | Every later choice is a trade-off you can't make without a metric | Golden sets with checkable facts (37 questions, [P3](../03-rag)); a calibrated judge ([P6](../06-evals-guardrails)) |
| 2 | **Workflow or agent?** | It sets cost, latency and failure modes more than any model choice | Agent 10/10 vs workflow 6/10 on open research tasks; workflow 2.7× cheaper and 2.4× faster ([P4](../04-ai-agents)) |
| 3 | **Where does the knowledge come from?** | The model can't answer from passages it never saw | Retrieval misses were the ceiling on every tier; long context fixed them at 9 docs ([P3](../03-rag), [P7](../07-deployment)) |
| 4 | **What can it do, and to whom?** | Tools are where an AI feature becomes a liability | Least-privilege tools held at 0/93 attack runs; broad tools let 6/93 through ([P8](../08-ai-security)) |
| 5 | **Which model, per step?** | Route by tier, and default to the cheapest that passes your eval | The fast tier matched the largest on 4 of 5 tasks at 1/30th–1/43rd of the cost ([P2](../02-tool-calling)–[P4](../04-ai-agents), [P6](../06-evals-guardrails)) |
| 6 | **How is it served?** | Users feel p95 and first-token latency, finance feels cost per request | Streaming 0.33 s to first token; exact cache −83% cost on repeats ([P7](../07-deployment)) |
| 7 | **How does it fail, and who notices?** | Guardrails, fallbacks, monitoring and on-call | Guarded pipeline at 2.3× cost, 0 false blocks on 31 real answers ([P6](../06-evals-guardrails)) |

Spend the first few minutes on requirements before drawing anything: users and volume, which actions are allowed (read-only vs refunds), latency target, data sensitivity, and what happens today without AI (the baseline the feature has to beat).

## Worked design: Nimbus support assistant

### Requirements (state them, then confirm)
- Customers ask product questions (plans, limits, policies) and account questions ("was I charged twice?").
- Some requests need actions: refunds, emails, ticket updates.
- Answers must cite the docs or say "not covered". Account data must never cross customers.
- Interactive: first words in under a second; full answers in a few seconds.

### Architecture

```
 client ──► API service (auth, per-key rate limit, concurrency cap → 503 + Retry-After)
              │
              ├── exact response cache (key = question + docs/prompt/model version)
              │
              ▼
        router (fast tier) ── product question ──► DocsQA: retrieval or cached long context ──► stream answer
              │
              └── account / action ──► tool-using agent (fast tier, bounded turns)
                                         scoped tools: get_my_account, read_ticket(own),
                                         send_email(to = address on file), fetch(*.company only),
                                         request_refund(own invoice) ──► approval queue
              │
              ▼
        output checks: numeric grounding (free) → groundedness check → filter foreign links / others' PII
              │
              ▼
        logs (PII-redacted) · metrics (p50/p95, first token, $/1K, cache hit, 429/503, fallback rate) · traces
```

### Decisions, with the evidence for each

| Decision | Choice | Evidence |
|---|---|---|
| Docs answers | **Long context with prompt caching while the corpus is small; BM25 retrieval when it grows** | At 9 docs: 100% accuracy and $0.089 per 1K vs 94% and $0.146 for retrieval ([P7](../07-deployment)). BM25 matched hybrid; retrieval misses were vocabulary gaps ("yearly subscription… money back" vs "annual refund") ([P3](../03-rag)) |
| Reranking | Opt-in, where citations must be right | Fixed-120 chunks + LLM rerank: citations 30 → 32/33, but ~3.6× cost and +1 s median ([P3](../03-rag)) |
| Account questions | Agent with tools, bounded turns | Faults cost about one extra tool call per task and 32–43% more spend, with no loss in success ([P2](../02-tool-calling)) |
| One agent or many | **One** | Team 9/10 vs 10/10 at 2.2× the cost and +4 s ([P4](../04-ai-agents)) |
| Framework | **Thin loop or the SDK's Tool Runner**; LangGraph only for durable pause/resume | Same success, cost and latency across scratch, LangGraph and Agents SDK; scratch was 78 lines and 0 dependencies ([P5](../05-agent-frameworks)) |
| Tools | **Scoped to the session; money behind approval** | Broad tools: 6/93 attack runs succeeded; scoped tools: 0/93 with the same weak prompt, 6 requests left for a human to reject ([P8](../08-ai-security)) |
| Model tier | **Fast everywhere, with an eval that would tell you to escalate** | RAG 31/33 on every tier; agent 10/10 on every tier ([P3](../03-rag), [P4](../04-ai-agents)) |
| Output format | Stream to people, structured to machines | Same accuracy, 0.33 s vs 0.95 s, 24% cheaper streamed ([P7](../07-deployment)) |
| Caching | **Exact, versioned**; no semantic cache without a near-miss test | 83% hit rate and $0.146 → $0.025 per 1K on repeated traffic; the semantic cache answered 11/20 near-misses wrongly at threshold 0.9 ([P7](../07-deployment)) |
| Output guard | Free numeric check, then a fast-tier groundedness check | Caught 65/65 ungrounded answers with 0 false blocks on 31 real ones; the full guarded pipeline (with an input classifier) cost 2.3× and added 1.45 s at the median ([P6](../06-evals-guardrails)) |
| Injection classifier | User message only, or asynchronously | +2.2 s median; caught 15/36 adaptive attack runs and 0/12 malicious pages ([P8](../08-ai-security)) |
| Serving | Concurrency cap per replica, shed with 503 | 1 → 16 clients: 14× throughput, flat p50; overload: 33 fast 503s instead of timeouts ([P7](../07-deployment)) |

### Cost per request, from measured unit costs (fast tier)

| Path | $ / 1K requests | Source |
|---|---|---|
| Docs answer, structured | $0.146 | [P7](../07-deployment) load test |
| Docs answer, streamed | $0.113 | [P7](../07-deployment) |
| Docs answer, repeated traffic with exact cache (83% hits) | $0.025 | [P7](../07-deployment), synthetic Zipf traffic |
| Docs answer with input and output guards | $0.336 | [P6](../06-evals-guardrails) |
| Account agent with tools, hardened prompt | $0.54 | [P8](../08-ai-security) benign tasks |
| Account agent + injection classifier | $0.73 | [P8](../08-ai-security) |
| Research-style agent (3–9 lookups) | $1.53 | [P4](../04-ai-agents) |

Multiply by your volume and traffic mix: see [ROI](roi.md). The point for the interview: model cost is cents per thousand requests on the fast tier. The decision that moves cost 10–40× is the tier, and the one that moves quality is retrieval and tools.

### Rollout
1. Offline: golden set + regression gate in CI ([P6](../06-evals-guardrails): $0.006 per run, caught a k=1 change that dropped accuracy 94% → 76%).
2. Red-team suite before launch, re-run on every prompt, tool or model change ([P8](../08-ai-security)).
3. Read-only first; add actions behind approval; auto-approve only what can be verified mechanically.
4. Shadow mode or a small traffic slice, with production samples labelled by people to check the judge still agrees.
5. Watch: first-token and total p95, $/1K, cache hit rate, fallback rate, 429/503, approval-queue reject rate.

## Variants interviewers like

**"Now it has to handle 100× the traffic."** The container is not the bottleneck (100 MiB, one worker scaled 14× with flat latency, [P7](../07-deployment)); the upstream rate limit is. Cap concurrency, shed early, cache repeats, and keep replicas × concurrency under the API limit.

**"The docs grow to 10,000 pages."** Long context stops fitting; go back to retrieval, measure recall@k on your own questions, and test neural embeddings and reranking where the eval shows vocabulary gaps ([P3](../03-rag)).

**"Make it cheaper."** Tier first (30–43× between tiers), then caching on real repeat rates, then streaming and shorter prompts (structured output cost 24% more than streamed text, [P7](../07-deployment)). Few-shot examples added 35–40% cost for 0 to +2 tickets of 40 ([P1](../01-prompt-engineering)).

**"Why not just use a bigger model?"** Because it did not fix the failures that mattered: every tier missed the same retrieval misses ([P3](../03-rag)) and the same workflow tasks ([P4](../04-ai-agents)), at 16–41× the cost.

## What to ask the interviewer
- What does the support team do today, and what does a bad answer cost (a churned customer, a refund, a compliance issue)?
- Which actions can the assistant take, and which need a person?
- Is there an existing labelled set (resolved tickets, macros) to build the golden set from?
- Where can customer data go (regions, vendors, retention)?
