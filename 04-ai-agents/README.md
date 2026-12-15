# Project 4: AI Agents — Research Agent

> **Status:** ✅ code complete, offline tests passing · live results measured (`make p4`, 10 tasks, effort `low`)

**Question this project answers:** *when does an agent beat a plain workflow, and do memory or a team of agents make it better?*

A support engineer asks a research question that needs several lookups ("List every ws_acme run that did not succeed, why, and the fix for each"). Four ways of answering it get the **same tools and data**: Project 2's ops tools (account, runs, invoices, status page) and Project 3's docs retrieval (heading chunks + BM25). Only the orchestration and the model tier change.

## Concepts

| Concept | Where it lives | Key idea |
|---|---|---|
| **Workflow (not an agent)** | `workflow.py` | Code decides what to fetch: every record for the workspaces named, the status page and the top 5 doc sections. Then one model call writes the report. Predictable cost, no loop, but it cannot look again. |
| **ReAct: plan → act → observe** | `agent.py` → `run_agent` | A planning call writes up to 5 steps. Then the loop: the model requests tools (in parallel when independent), results go back in one message, repeat until it answers. |
| **Explicit state** | `agent.py` → `AgentState` | Plan, messages (as plain JSON), step count, tool calls and status live in one object, not in local variables. |
| **Limits and checkpoints** | `run_agent(max_steps=…, checkpoint=…)` | Hitting the step limit is a recorded outcome. State is written atomically after the plan and after every step; `resume=True` continues a crashed run **without repeating tool calls** (tested). |
| **Short-term memory** | the `messages` list | Everything the agent knows during one task. It ends with the task. |
| **Long-term memory** | `memory.py` | `save_note` / `recall` tools over a notes store that persists across tasks, searched with BM25. Notes are snapshots, so the agent is told to re-check live account data. |
| **Multi-agent orchestration** | `team.py` | A planner splits the question into 2–4 sub-questions, one researcher agent per sub-question runs in parallel, and a writer turns their findings into the report. |

## Architecture

```
                     ┌───────────────────── same Toolbox for every arm ─────────────────────┐
                     │  get_account · get_run · list_runs · list_invoices · get_status        │
                     │  search_docs (Project 3: heading chunks + BM25) · recall · save_note   │
                     └────────────────────────────────────────────────────────────────────────┘
question ─┬─► workflow:  code fetches everything ──► 1 model call ──► report
          ├─► agent:     plan ──► [model ⇄ tools]* ──► report        (state checkpointed every step)
          │              + memory: recall first, save durable facts last
          └─► team:      planner ──► researcher ‖ researcher ‖ … ──► writer ──► report
                                       (each a small agent loop)
```

Grading is deterministic, as in Project 2: a report passes when it mentions every expected fact (`tasks.jsonl`, any-of groups). Numbers must match whole, so "1000" is not found inside "100,000"; words match as prefixes, so "concurren" accepts "concurrent" or "concurrency".

## Run it

```bash
make p4                                                                           # full grid: 9 configurations x 10 tasks
python 04-ai-agents/run_research.py --configs workflow-fast agent-fast --limit 3  # quick, cheap smoke run
pytest 04-ai-agents                                                               # offline tests, no API key
```

## Results

Measured with `make p4`: 9 configurations × 10 tasks, effort `low`, 0 errors, no run hit the step limit. Total spend: **$1.39**. "Fast", "balanced" and "smart" are Haiku 5.5, Sonnet 5.5 and Opus 5.5. "LLM calls" counts the planning call; "team-smart-lead" uses Opus for the planner and writer and Haiku for the researchers.

| Configuration | Task success | Avg LLM calls | Avg tool calls | $ / 1K tasks | p50 s | p95 s |
|---|---|---|---|---|---|---|
| workflow-fast | 60% | 1.0 | 0.0 | $0.57 | 3.74 | 5.65 |
| workflow-balanced | 60% | 1.0 | 0.0 | $8.89 | 4.04 | 4.57 |
| workflow-smart | 60% | 1.0 | 0.0 | $21.03 | 6.08 | 8.12 |
| agent-fast | 100% | 4.1 | 5.5 | $1.53 | 9.09 | 15.16 |
| agent-balanced | 100% | 3.4 | 5.4 | $24.02 | 10.72 | 14.23 |
| agent-smart | 100% | 3.4 | 4.6 | $46.14 | 13.31 | 16.2 |
| agent-fast+memory | 100% | 5.3 | 8.5 | $2.55 | 13.28 | 20.27 |
| team-fast | 90% | 10.3 | 10.0 | $3.44 | 13.27 | 15.91 |
| team-smart-lead | 90% | 11.5 | 10.1 | $31.20 | 16.85 | 20.55 |

**What the numbers say** (n = 10, so one task is 10 points; a one-task gap is noise):
- **The agent beat the workflow by 4 tasks, on every tier.** The workflow failed the same 4 tasks (R02, R03, R04, R09) on Haiku, Sonnet and Opus. Each time, its one fixed docs fetch missed the section it needed (the refund policy, the `requirements.txt` fix, Pro pricing, the Enterprise price), and it said the information was missing rather than inventing it. The agent saw what it had found and searched again. A better model could not fix a fetch the model never controlled, which is the same lesson as Project 3.
- **The cheapest agent was enough.** All three agent tiers solved 10/10. Haiku cost $1.53 per 1K tasks against $24.02 (Sonnet, ~16×) and $46.14 (Opus, ~30×), and had the lowest median latency (9.1 s vs 10.7 s and 13.3 s). It made slightly more calls (4.1 vs 3.4), which did not matter at its price.
- **The agent costs ~2.7× the workflow and ~2.4× its median latency** ($1.53 vs $0.57 per 1K; 9.1 s vs 3.7 s) on the fast tier. For these questions that bought 4 more correct reports out of 10.
- **Long-term memory added cost and saved nothing.** With memory, the fast agent still solved 10/10, but cost 67% more ($2.55 vs $1.53) and made 8.5 tool calls per task instead of 5.5. It searched the docs about as often as without memory (25 vs 24 searches across the 10 tasks), so recalled notes did not replace lookups. It also saved near-duplicates: 14 notes, including the Pro overage price 3 times and the plan table 3 times (`results/memory_notes.json`). On a 9-document corpus where search is cheap and fast, memory has nothing to save.
- **The team was slower and more expensive, not better.** The all-Haiku team made 10.3 model calls per task vs 4.1, cost 2.2× more ($3.44 vs $1.53) and had a higher median latency (13.3 s vs 9.1 s) despite running researchers in parallel. Putting Opus in the lead cost $31.20 per 1K and scored the same.
- **The teams' one miss is a hand-off problem on an ambiguous doc.** Both teams failed R06 (adding 7 members to a 20-member Pro workspace at 18). The docs say "Pro: up to 20 members. Additional seats cost $10 per member per month." Every single agent read that as 5 seats over the cap × $10 = $50; both teams' writers, who saw the researchers' summaries rather than the doc text, priced all 7 seats ($70) or concluded Enterprise was required. The wording supports more than one reading, so treat this as one task, not a pattern. It does show the lossy hand-off a team adds. (Follow-up in [Project 5](../05-agent-frameworks#results): the same Haiku agent, run on R06 5 times in each of 4 frameworks, passed only 6 of 20 times, so the agents' pass here was partly luck too.)

---

## Manager's Lens

### 1. Decisions and trade-offs
| Decision | Options | Choice | Why (measured) |
|---|---|---|---|
| Agent or workflow | Fixed workflow / agent loop | **Agent, for open research questions** | 10/10 vs 6/10 on every tier. The workflow is still the right tool when the data a question needs is known in advance: it is 2.7× cheaper and 2.4× faster |
| Model tier | Haiku / Sonnet / Opus | **Haiku** | All tiers 10/10; Haiku at $1.53 per 1K tasks vs $24.02 and $46.14, and the fastest median |
| Single agent or team | One agent / planner + researchers + writer | **One agent** | Team: 9/10 at 2.2× the cost and +4 s median latency (all-Haiku). A team earns its place when sub-tasks are large enough to overflow one context or need different tools and permissions, not at 3–9 lookups |
| Long-term memory | None / notes store | **None, for now** | +67% cost, +3 tool calls per task, no fewer doc searches, and duplicate notes. Revisit when lookups are slow or expensive (a paid API, a human), and add de-duplication and expiry first |
| Checkpointing | None / per-step state on disk | **Per-step checkpoints** | Cheap (one small JSON write per step) and what makes retries safe once tools have side effects |
| Build vs buy | Hand-written loop / Tool Runner / Managed Agents | Hand-written here to learn the parts; in production, the SDK Tool Runner for a self-hosted loop, or Managed Agents when you want Anthropic to host the loop, sandbox and session state |

### 2. What I'd measure and report
- **Quality:** task success on a frozen set of research questions with deterministic checks; a human review of a sample for what the checks miss (tone, wrong emphasis, hedging).
- **Cost:** $ per completed task, not per call. Agents vary call counts per task, so also report the distribution of calls and the step-limit hit rate.
- **Latency:** p50 and p95 per task. Agents trade latency for adaptivity: here 9.1 s vs 3.7 s median.
- **Business:** share of research tickets an engineer can answer from the report without re-doing the lookups; time saved per ticket.

### 3. Risks and mitigations
| Risk | Likelihood | Impact | Mitigation |
|---|---|---|---|
| Runaway loop (cost incident) | Medium | Medium | Step limit as a recorded outcome; alert on the step-limit hit rate and on cost per task |
| Agent acts on stale memory | Medium | High | Notes are snapshots: never store live account data, re-check before acting, expire notes |
| Crash mid-task repeats a side effect | Low today (read-only tools) | High once tools write | Per-step checkpoints; idempotency keys on any write tool |
| Lossy hand-offs in a team | Medium | Medium | Pass evidence (quotes, IDs), not just conclusions, to the writer; measure team vs single agent before adopting |
| Confident report from partial data | Medium | High | Prompt and grade for "say what is missing"; the workflow here did this correctly on all 12 of its misses |

### 4. Team and skills
One engineer can own a single agent like this. The scarce skills are **tool design** (narrow, read-only, well-described tools), **eval design** (tasks with checkable facts) and **cost observability** per task. A multi-agent system adds a distributed-systems problem: state, retries, partial failures and tracing across agents. Staff it like one.

### 5. Interview questions

**Q: When should you NOT build an agent?**
> When you can write down what to fetch. A workflow is cheaper, faster and testable: here it cost $0.57 per 1K tasks vs $1.53 and answered in 3.7 s vs 9.1 s. It lost because these research questions needed a second look (it missed the right doc section on 4 of 10 tasks), and no model tier could fix that. Start with a workflow; move to an agent when the failures are "it didn't look in the right place".

**Q: How do you stop an agent from running forever?**
> A step limit that is a recorded outcome (not an exception), a per-task cost budget, and monitoring on both. Make the limit generous enough that a healthy run never hits it (0 of 90 runs here), so any hit is a signal.

**Q: What state does an agent need, and why make it explicit?**
> The plan, the full message history including the model's own tool requests, the tool results, the step count and the status. Keeping it in one serializable object is what makes checkpoints, resumption, debugging and replay possible. Here a crashed run resumes from the last step without repeating its tool calls, which matters as soon as a tool has a side effect.

**Q: Short-term vs long-term memory?**
> Short-term memory is the context window for one task. Long-term memory is a store the agent writes and searches across tasks. It is not free: here it added 67% cost and saved no lookups, because search was already cheap. It pays off when lookups are slow or costly, and it needs de-duplication, expiry and a rule against storing data that changes.

**Q: Single agent or multi-agent?**
> Start with one. Split when the work overflows one context, sub-tasks need different tools or permissions, or parallel research saves real wall-clock time. Measure it: here a three-role team cost 2.2× more, was 4 s slower at the median, and its writer, working from researcher summaries rather than the doc itself, priced one seat question differently from every single agent.

**Q: Which model would you use for the agent?**
> The cheapest tier that passes the eval at the task level. Here Haiku solved 10/10 at about 1/30th of Opus's cost. Re-test when the tasks get harder; a mixed setup (strong planner, cheap workers) is worth measuring, but it did not beat all-Haiku here.
