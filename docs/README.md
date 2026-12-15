# AI Engineering Manager Interview Playbook

Eight projects in this repo built and measured the parts of an AI product: prompts, tools, retrieval, agents, frameworks, evals, deployment and security. This playbook turns their results into what an AI Engineering Manager is asked in interviews: how to design these systems, how to know they work, what they cost and are worth, and what to do when they fail.

**Every number here was measured in this repo**, and each links to the project that measured it. They come from one fictional product (Nimbus Cloud), small eval sets (12–164 items) and the Claude 5.5 tiers, so quote them as *what I measured and how*, not as industry benchmarks. The method transfers; the exact numbers will not.

| Guide | Use it for |
|---|---|
| [System design](system-design.md) | "Design an AI support assistant / RAG system / agent." A framework, a worked design with measured trade-offs, and the questions to ask first |
| [Eval culture](eval-culture.md) | "How do you know it works?" Golden sets, judges, CI gates, and how to make a team care |
| [ROI and unit economics](roi.md) | "Is it worth it?" Cost per request from measured numbers, the levers that move it, and how to frame value |
| [AI incident response](incident-response.md) | "The model did something bad in production." Severity, runbook, postmortem, and a tabletop exercise from Project 8 |
| [Leadership and team building](leadership.md) | "Who would you hire? How would you organise the team? Tell me about a time…" Roles, an interview loop, ownership lines, and eight STAR stories from the projects |
| [Question bank](question-bank.md) | 30 questions with short answers in situation → decision → evidence → trade-off form, each backed by a project |

## Seven lessons that held across the projects

**1. The cheapest tier was enough almost everywhere. Measure before you pay for a bigger model.**
Haiku matched Sonnet and Opus on tool use (12/12 tasks, [P2](../02-tool-calling)), RAG answers (31/33 at $0.15 vs $6.21 per 1K, [P3](../03-rag)), research agents (10/10 at $1.53 vs $46.14 per 1K, [P4](../04-ai-agents)) and judging (98% / 100% agreement at $0.24 vs $8.53 per 1K, [P6](../06-evals-guardrails)). The exception was ticket triage, where Sonnet led by 2 of 40 tickets ([P1](../01-prompt-engineering)), which is at the noise line for that set.

**2. Quality ceilings come from the system around the model, not the model.**
Every tier missed the same two RAG questions, because retrieval never surfaced the passages ([P3](../03-rag)). Putting all 9 docs in a cached prompt fixed both and was the cheapest variant ($0.089 vs $0.146 per 1K, [P7](../07-deployment)).

**3. Your grader is a product too, and it is often the bug.**
A substring grader failed 55% of correct paraphrases ([P6](../06-evals-guardrails)). A tool-calling grader had to be fixed and re-run ([P2](../02-tool-calling)). In [P8](../08-ai-security), the first scoring overstated attack success 2–5×: it counted a legitimate refund as an attack and a phishing *warning* as spreading the number. Read the failures before acting on a metric.

**4. Simple beats sophisticated until your own eval says otherwise.**
BM25 matched hybrid retrieval ([P3](../03-rag)). One agent beat a multi-agent team (10/10 vs 9/10; the team cost 2.2× as much, [P4](../04-ai-agents)). Long-term memory added 67% cost and no benefit ([P4](../04-ai-agents)). A 78-line hand-written loop matched LangGraph and the OpenAI Agents SDK on success, cost and latency ([P5](../05-agent-frameworks)).

**5. Agents beat workflows on open questions, and cost more.**
The agent solved 10/10 research tasks vs 6/10 for a fixed workflow; the workflow was 2.7× cheaper and 2.4× faster when the data needed was known in advance ([P4](../04-ai-agents)).

**6. Latency and cost are design choices: streaming, caching and context.**
Streaming put first words on screen in 0.33 s instead of a full answer in 0.95 s, 24% cheaper. An exact-match cache cut cost 83% on repeated traffic with zero wrong answers, while an embedding-based cache served wrong answers at every threshold ([P7](../07-deployment)).

**7. Security comes from what the tools allow, not from what the prompt says.**
The model resisted every textbook injection, but plausible ones got through on the vulnerable build (6 of 93 runs: an extra refund, customer data emailed to a lookalike domain). Least-privilege tools held at 0/93 even with the weak prompt, and the injection classifier added 2.2 s while missing the attacks that worked ([P8](../08-ai-security)).

## How to use this in an interview

- **Lead with the decision, then the number, then the trade-off.** "I'd start with the smallest tier, because on four of five tasks it matched the largest at 1/30th to 1/43rd of the cost, and I'd keep an eval that tells me when that stops being true."
- **Say how you measured it.** n, trials, what the grader was, and what you'd distrust. Interviewers for this role probe the method more than the result.
- **Name what you didn't measure.** Neural embeddings (P3, P7), production traffic (all), a real deployment (P7: Cloud Run is a reference script). Saying so is a strength, not a gap.
- **Bring it back to the team.** Who owns the golden set, who reviews the approval queue, who is on call for the model. See the *Team and skills* section of every project README.
