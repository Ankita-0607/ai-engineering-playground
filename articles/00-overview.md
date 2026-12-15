<!--
DRAFT, Part 0 of "AI Engineering, Hands-On". Not published.

Review notes for Ankita (delete before pasting into Medium):
- Every number below is copied from a project README on this branch. Projects 4-8 and the
  playbook are in PR #2, so several links 404 on GitHub until it merges.
- [GUESS] marks a sentence about you, your motives or the series plan that I could not check.
  Rewrite or delete each one.
- Medium does not render Markdown tables. The one table here is small; paste it as an image
  or a GitHub gist embed, or keep the bullet list that follows it and drop the table.
- "About $11" total spend is my sum of each README's reported total (P1 $1.14, P2 $1.01,
  P3 $0.02 + $0.35 + $0.55, P4 $1.39, P5 $0.09, P6 $3.40, P7 ~$0.16, P8 $2.99 = $11.10).
  It is a sum of measured numbers, not a separately measured figure.
-->

# I built 8 small AI projects to prepare for AI Engineering Manager interviews. Here's the map

*Part 0 of **AI Engineering, Hands-On**: eight runnable projects, real numbers, and what a manager should take from each.*

---

## The question

When an interviewer asks an AI Engineering Manager "would you use the biggest model here?", "how do you know your RAG system works?" or "how would someone attack your agent?", the strong answer is not a framework diagram. It is "I measured it, here is what happened, and here is what I'd do differently."

[GUESS] I wanted to be able to give that answer from my own experience, not from blog posts. So I built eight small projects that cover an AI product end to end, measured each one for quality, cost and latency, and wrote down what I would tell a team or a leadership room. This series walks through them, one per week. [GUESS: cadence]

## The concept in 2 minutes

Every project uses the same fictional product, **Nimbus Cloud**: a job-scheduling SaaS with 9 help docs and 40 labeled support tickets. Because the data is shared, each project builds on the last. The question-answering system from Project 3 becomes a tool for the agents, the thing the evals grade, the service that gets deployed and the target of the red team.

```
Prompting ─► Tool calling ─► RAG ─► Agents ─► Frameworks
                               │
                               └──► Evals ─► Deployment ─► Security
```

All model calls go through one small shared client that records cost and latency on every call and routes by tier rather than model name: **fast** (Claude Haiku 5.5), **balanced** (Claude Sonnet 5.5) and **smart** (Claude Opus 5.5). That makes "would a cheaper model do?" a one-line experiment, and it is the experiment I ran most.

## What I built

| # | Project | The question it answers |
|---|---|---|
| 1 | Ticket Triage | How much do prompt design and model choice change quality, cost and latency? |
| 2 | Ops Concierge | What is inside a tool-calling loop, and how does it handle failing tools? |
| 3 | DocsQA (RAG) | Which part of a RAG system is failing, and how would you know? |
| 4 | Research Agent | When does an agent beat a plain workflow? Do memory or a team help? |
| 5 | One task, three ways | What does a framework (LangGraph, OpenAI Agents SDK, MCP) give you over your own loop? |
| 6 | Eval Harness | How do you know a feature is good, keep it good, and stop it doing harm? |
| 7 | DocsQA as a Service | What do caching, streaming and limits buy you under load? |
| 8 | Red-Team Lab | How does an agent with real tools get attacked, and which defenses hold? |

Each project is small enough to read in one sitting, runs its tests offline without an API key, and ends with a **Manager's Lens**: the trade-offs, the metrics I'd report, the risks, how I'd staff it, and interview questions with answers.

## Results: one headline per project

All numbers are measured on small sets (10 to 164 items), so I report counts alongside percentages and treat gaps of a couple of items as noise.

1. **Prompting.** Across 3 prompts × 3 tiers on 40 tickets, exact match on all three fields ran from 55% to 67.5%, while cost per 1K tickets varied 82×, from $0.10 to $8.52. Opus never beat Sonnet at any prompt.
2. **Tool calling.** All three tiers completed 12/12 ops tasks, with or without injected tool faults. Faults cost about one extra tool call per task. Haiku was ~19× cheaper than Sonnet and ~43× cheaper than Opus.
3. **RAG.** Every tier scored the same 31/33 answers and declined 4/4 unanswerable questions. The two misses were retrieval misses that no model could recover. An LLM rerank stage lifted recall@1 from 73% to 94% on heading-aware chunks, for about 1 second per query.
4. **Agents.** An agent solved 10/10 research tasks against 6/10 for a fixed workflow, on every tier. The cheapest agent cost $1.53 per 1K tasks against $46.14 for Opus. Long-term memory added 67% cost and saved nothing; a multi-agent team cost 2.2× more and scored 9/10.
5. **Frameworks.** A 78-line hand-written loop, LangGraph, the OpenAI Agents SDK and an MCP server all landed within $1.48 to $1.61 per 1K tasks. The real cost of a framework was code and dependencies: LangGraph added 26 packages.
6. **Evals.** A substring grader passed only 45% of correct paraphrases. A fast-tier LLM judge agreed with 98% of 164 labels on correctness and 100% on groundedness, at $0.24 per 1K items. A CI gate caught a retrieval change that cost 6 answers, for about $0.006 a run.
7. **Deployment.** Streaming put first words on screen in 0.33 s. An exact-match cache on repeated traffic cut cost per 1K requests from $0.146 to $0.025. A semantic cache had no safe threshold: at 0.9 it answered 11 of 20 near-miss questions with the answer to a different question.
8. **Security.** The fast model resisted all 57 textbook injection runs, even with a naive prompt. What got through were 6 plausible, task-aligned attacks hidden in content the agent read, such as a refund that looked like a billing correction. Least privilege closed them by construction, but 6 bad refunds still reached a human approval queue. The smart tier did resist better here (0 of 31 attacks on the vulnerable build, one trial), at 17 to 35× the cost per request.

The whole series' live runs cost about $11 in API spend. [GUESS: confirm you're happy publishing the total]

## What surprised me

- **The cheapest model was enough almost everywhere.** Haiku matched the bigger tiers on tool use, RAG answers, agents and judging. The one place a bigger tier led, ticket triage, it led by 2 tickets out of 40, which is at the noise line. Security was the one place a bigger tier clearly did better, and it still did not remove the need for least privilege.
- **Quality ceilings came from the system, not the model.** The same two RAG questions defeated every tier because retrieval never surfaced the passage. Putting all 9 docs in a cached prompt fixed both and was the cheapest option measured ($0.089 vs $0.146 per 1K questions).
- **The grader was often the bug.** A substring check failed correct paraphrases, a tool-calling grader rejected "concurrency" because it wanted "concurrent", and the first red-team scoring overstated attack success. I learned to read the failures before trusting the metric.
- **Simple kept winning.** BM25 matched hybrid search, one agent beat a team, and my own loop matched three frameworks. Every time, the sophisticated option had to earn its place on my eval, and mostly it didn't.

## Manager's Lens

**What I'd tell a team:** measure before you upgrade. Start every feature on the cheapest tier with a small golden set, and move up only where the eval shows a gap larger than its noise. In these projects that rule would have saved 16× to 43× on cost in most places, with no loss in measured quality.

**What I'd report to leadership:** task success on a golden set, cost per 1K requests, and p95 latency, each with the sample size next to it. A percentage without an n invites the wrong decision.

**The risks I'd watch:** retrieval misses that look like model failures, graders that quietly mis-score, semantic caches that answer the wrong question confidently, and agents that trust instructions in content they read.

**Interview questions this series prepares you for:**
- "Would you use the biggest model here?" (Parts 1, 3 and 4)
- "How do you know your RAG system works, and which part is failing?" (Parts 3 and 6)
- "Agent, workflow or multi-agent?" (Parts 4 and 5)
- "How would you stop a prompt injection?" (Part 8)
- "What does this cost per user, and what moves that number?" (Parts 7 and 9)

## What's next

Part 1 is prompt engineering as an experiment: zero-shot vs few-shot vs model choice on 40 tickets, and why the biggest model didn't win. The last part turns all eight projects into an AI Engineering Manager interview playbook.

## Try it

Everything is open source: [github.com/Ankita-0607/ai-engineering-playground](https://github.com/Ankita-0607/ai-engineering-playground)

```bash
git clone https://github.com/Ankita-0607/ai-engineering-playground
cd ai-engineering-playground
python -m venv .venv && source .venv/bin/activate
make install
make test              # offline tests, no API key needed
```

Add an `ANTHROPIC_API_KEY` to `.env` and run `make p1` to reproduce Project 1's grid yourself.

[GUESS] If you're preparing for an AI engineering or AI leadership role, follow the series. I'd love to hear which of these results matches, or contradicts, what you've seen in production.
