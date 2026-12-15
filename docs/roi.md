# ROI and unit economics

"Is this worth building?" is a question about the whole process the AI changes, not about token prices. The model bill is usually the smallest line. This guide gives the measured unit costs from this repo, the levers that move them, and a way to frame value that survives a finance review.

Everything in the tables is measured. Anything about *your* business (volume, cost of a human-handled ticket, error cost) is an input: the formulas show where to plug it in.

## 1. Unit costs measured in this repo ($ per 1K requests)

| Task | Fast (Haiku 5.5) | Balanced (Sonnet 5.5) | Smart (Opus 5.5) | Quality across tiers | Source |
|---|---|---|---|---|---|
| Ticket triage (classification), best prompt per tier | $0.16 (guided) | $2.00 (naive) | $3.81 (naive) | 62.5% / 67.5% / 65% exact match: Haiku 2 of 40 tickets behind Sonnet, at the noise line | [P1](../01-prompt-engineering) |
| Tool-using ops assistant (with tool faults) | $0.78 | $14.78 | $33.42 | 12/12 on every tier | [P2](../02-tool-calling) |
| RAG answer (BM25, k = 5) | $0.15 | $2.98 | $6.21 | 31/33 on every tier | [P3](../03-rag) |
| Research agent (3–9 lookups) | $1.53 | $24.02 | $46.14 | 10/10 on every tier | [P4](../04-ai-agents) |
| LLM-as-judge, per item graded | $0.24 | $4.42 | $8.53 | 98–99% / 100% agreement on every tier | [P6](../06-evals-guardrails) |
| Support agent with scoped tools (benign tasks) | $0.50–0.54 | $8.64–9.71 | $18.25–19.09 | 100% of benign tasks on every tier | [P8](../08-ai-security) |

**The tier is the biggest cost lever, 12–43× between the fast and larger tiers here, and on five of these six tasks it bought no measurable quality.** Default to the smallest tier that passes your eval, and keep the eval that would tell you when to escalate.

## 2. What else moves cost (fast tier unless noted)

| Lever | Effect measured | Quality effect | Source |
|---|---|---|---|
| Exact response cache, repeated (Zipf) traffic | $0.146 → $0.025 per 1K (−83%) | 0 wrong answers; hits in 3 ms | [P7](../07-deployment) |
| Streaming text instead of structured tool output | $0.146 → $0.111 per 1K (−24%) | Same accuracy | [P7](../07-deployment) |
| All docs in a cached prompt instead of retrieval (9 docs) | $0.146 → $0.089 per 1K (−39%) | 94% → 100% accuracy | [P7](../07-deployment) |
| Few-shot examples | +35–40% per ticket | 0 to +2 tickets of 40 | [P1](../01-prompt-engineering) |
| LLM reranking | ~3.6× ($0.15 → $0.53 per 1K) | Citations 30 → 32/33; +1 s median | [P3](../03-rag) |
| Agent instead of fixed workflow | 2.7× ($0.57 → $1.53 per 1K) | 6/10 → 10/10 | [P4](../04-ai-agents) |
| Multi-agent team instead of one agent | 2.2× | 10/10 → 9/10 | [P4](../04-ai-agents) |
| Long-term memory for the agent | +67% | No gain | [P4](../04-ai-agents) |
| Input + output guardrails | 2.3× ($0.148 → $0.336 per 1K) | 0 false blocks on 31 real answers; all 24 bad inputs blocked | [P6](../06-evals-guardrails) |
| Injection classifier on every tool result | +36% ($0.54 → $0.73 per 1K) and +2.2 s median | Missed the attacks that worked | [P8](../08-ai-security) |
| Transient tool failures | +32–43% spend, ~1 extra tool call per task | No loss in success | [P2](../02-tool-calling) |

## 3. Monthly model cost: the arithmetic

```
monthly model cost = Σ over paths ( requests per month on the path / 1,000 × $ per 1K for the path )
```

For example, *arithmetic on the measured unit costs, not a measurement*: 1M docs answers a month on the fast tier with input and output guards ($0.336 / 1K) is about $336; with an 83% exact-cache hit rate on the unguarded path ($0.025 / 1K) it is about $25; the same 1M on the smart tier's RAG path ($6.21 / 1K) is about $6,210. Your cache hit rate has to come from your logs: the 83% here is from synthetic Zipf traffic.

## 4. The full cost of ownership

The model bill is one line of five. The other four are people and process:

| Cost | What drives it | What this repo shows |
|---|---|---|
| Model and infrastructure | Volume × tier × path; replicas | Above; a replica used 100 MiB and scaled 14× on one worker ([P7](../07-deployment)) |
| Evals | Golden set upkeep, judge runs, red-team runs | Model cost is small: a CI gate run cost $0.006; 774 red-team runs cost $0.48. Labelling time is the real cost |
| Human in the loop | Approval queues, hand-offs, fallbacks | 6 of 93 attack runs left a refund request a human must reject ([P8](../08-ai-security)); every fallback is a hand-off ([P6](../06-evals-guardrails)) |
| Incidents | A wrong refund, leaked data, a phishing number repeated | Bounded by architecture: scoped tools held at 0/93 ([P8](../08-ai-security)) |
| Engineering and on-call | Building, owning, upgrading | Each project here cost under $3.50 in API calls to build and measure; the time was the expense |

## 5. Framing value

```
monthly value = (requests handled without a person × cost per human-handled request)
              + (minutes saved per assisted request × requests × loaded cost per minute)
              − monthly model + infrastructure cost
              − human review cost (approvals, fallbacks, labelling)
              − expected incident cost (rate × impact)
```

- **Pick one business metric before you build**: resolved without hand-off, handle time, time to first response, refunds issued in error. Agree with finance on how it is counted.
- **Measure against a holdout**, not a before/after: a share of traffic stays on the current process so seasonality doesn't masquerade as impact.
- **Count the fallbacks honestly.** A guardrail that hands off a question is a cost, not a saving. In [P6](../06-evals-guardrails), guarding cost one legitimate question out of 37 and 2.3× the model spend.
- **Price the risk side with the architecture, not the model.** "How much can one bad answer cost?" has a bounded answer when refunds go through an approval queue and email can only reach the customer.

## 6. Pilot plan and kill criteria
1. **Baseline:** current cost per request and the business metric, for 2–4 weeks.
2. **Offline gate:** golden set and red-team suite pass on the cheapest tier that can pass them.
3. **Pilot:** 5–10% of traffic, read-only first, with a holdout.
4. **Decide on numbers set in advance**, for example: resolved-without-hand-off above the agreed bar, wrong-answer rate on sampled answers below the bar, $ per resolved request below the human cost.
5. **Kill or narrow** if the eval can't be made to pass on any tier, if the human-review load erases the saving, or if the only path to quality is a tier whose cost breaks the unit economics.

## Interview soundbite
> "Model cost was cents per thousand requests on the fast tier, and the fast tier matched the larger ones on five of six tasks I measured. So my ROI case rests on the process: what share of requests resolve without a person, what the review queue costs, and what one bad action can cost, which I bound with architecture. Then I prove it against a holdout, with kill criteria agreed before the pilot starts."
