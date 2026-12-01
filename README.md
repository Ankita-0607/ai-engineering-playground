# AI Engineering Playground

**Eight small, runnable projects that cover modern AI engineering end to end: prompts, tools, RAG, agents, frameworks, evals, deployment and security. Built with Claude.**

Each project is small enough to read in one sitting. Each one reports **real measured numbers** (accuracy, cost, latency) rather than claims, and ends with a **Manager's Lens**: the trade-offs, risks, metrics and interview questions an AI Engineering Manager is expected to handle.

> Companion Medium series: *AI Engineering, Hands-On* (links will be added as parts are published, see [`articles/SERIES.md`](articles/SERIES.md)).

---

## The learning path

All projects share one fictional product, **Nimbus Cloud**: a job-scheduling SaaS with [9 docs](data/corpus) and [40 labeled support tickets](data/tickets.jsonl). Because the data is shared, later projects build on earlier ones. The RAG system from Project 3 becomes a tool for the agents, the target of the evals, the deployed service and the red-team target.

| # | Topic | Project | Key concepts | Status |
|---|---|---|---|---|
| 1 | [Prompt Engineering](01-prompt-engineering) | **Ticket Triage** | system prompts, zero vs few-shot, structured outputs, context budgets | 🔜 |
| 2 | [Tool Calling](02-tool-calling) | **Ops Concierge** | hand-written tool loop, JSON schemas, parallel calls, tool errors | 🔜 |
| 3 | [RAG](03-rag) | **DocsQA** | chunking, embeddings, hybrid BM25 + vector, reranking, recall@k / MRR | 🔜 |
| 4 | [AI Agents](04-ai-agents) | **Research Agent** | ReAct loop, planning, memory, state, multi-agent orchestration | 🔜 |
| 5 | [Agent Frameworks](05-agent-frameworks) | **One task, three ways** | OpenAI Agents SDK, LangGraph, MCP server | 🔜 |
| 6 | [Evals & Guardrails](06-evals-guardrails) | **Eval Harness** | golden sets, LLM-as-judge, groundedness, guardrails, CI evals | 🔜 |
| 7 | [Deployment](07-deployment) | **DocsQA as a Service** | FastAPI, streaming, Docker, Cloud Run, caching, cost & latency | 🔜 |
| 8 | [AI Security](08-ai-security) | **Red-Team Lab** | direct and indirect prompt injection, exfiltration, PII, least privilege | 🔜 |
| ★ | [AI EM Interview Playbook](docs/) | | system design, eval culture, ROI, AI incident response | 🔜 |

```
Prompting ─► Tool calling ─► RAG ─► Agents ─► Frameworks
                               │
                               └──► Evals ─► Deployment ─► Security
```

## Repository layout

```
common/            Shared Claude client: model tiers, cost/latency tracking, refusal handling
data/              Nimbus Cloud docs corpus + labeled tickets (+ golden eval sets, later)
01-…08-*/          One self-contained project per topic
docs/              Manager's Lens template + AI EM interview playbook
articles/          Medium series drafts
tests/             Offline tests (no API key needed)
```

## Quickstart

```bash
git clone https://github.com/Ankita-0607/ai-engineering-playground
cd ai-engineering-playground
python -m venv .venv && source .venv/bin/activate
make install
cp .env.example .env   # add your ANTHROPIC_API_KEY
make test              # offline tests, no key needed
```

## The shared Claude client

Every project calls Claude through [`common/llm.py`](common/llm.py), a thin wrapper over the official `anthropic` SDK:

```python
from common import LLM

llm = LLM(log_name="demo")                      # logs every call to .runs/demo.jsonl
r = llm.complete("Classify: 'I was charged twice'", model="fast")
print(r.text, r.cost_usd, r.latency_s)
print(llm.tracker.summary())                    # calls, tokens, total cost, p50/p95 latency
```

- **Model tiers:** `smart` (Claude Opus 5.5), `balanced` (Claude Sonnet 5.5) and `fast` (Claude Haiku 5.5). Projects route by tier, so a cost/quality experiment is a one-line change.
- **Cost and latency on every call.** This is how each README gets its numbers.
- **Safe defaults:** server-side refusal fallbacks on Opus and Sonnet, explicit refusal errors, and SDK-managed retries for 429 and 5xx responses.

## The Manager's Lens

Every project README ends with the same sections ([template](docs/manager-lens-template.md)):

1. **Decisions and trade-offs**: build vs buy, quality vs cost vs latency
2. **What I'd measure and report**: the metrics leadership sees
3. **Risks and mitigations**
4. **Team and skills**: who you'd hire and how you'd staff this
5. **Interview questions**, with strong answers

## License

MIT
