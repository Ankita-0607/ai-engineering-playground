# Leadership and team building

The other guides answer "how would you build it?". This one answers the questions an AI Engineering Manager gets about people: who you would hire, how you would organise the team, and "tell me about a time when…".

**How to read this guide.** Two kinds of content are mixed here, and they are marked so you never quote one as the other:

- Plain text with a project link is **drawn from this repo**: a team-and-skills note from a project README, or a measured result.
- Text marked **[Guess]** is my judgement, not something this repo measured: team sizes, ratios, interview loops and org stages. Replace it with your own experience, or say it is a judgement when you use it.

One more caveat: the eight projects were built by one person. The STAR stories below are real and measured, but they are stories about *engineering judgement*, not about managing people. Each story ends with a **Make it yours** note on how to pair it with a team story of your own.

---

## 1. Hiring for AI teams

### The roles the projects kept asking for

Every project README ends with a *Team and skills* section. Read together, they name six jobs. They are jobs, not necessarily six people.

| Job | What it owns | Where it came from |
|---|---|---|
| **AI product engineer** | A feature end to end: prompt, tools, retrieval, and the feature's golden set | [P1](../01-prompt-engineering), [P2](../02-tool-calling), [P4](../04-ai-agents) |
| **Retrieval / search engineer** | Chunking, ranking and recall@k as a search problem, not prompt plumbing | [P3](../03-rag) |
| **AI platform engineer** | The shared client, eval harness, CI gate, serving, limits, caching and cost tracking | [P6](../06-evals-guardrails), [P7](../07-deployment) |
| **Eval and labelling owner** | Rubrics, label definitions, review of generated labels, recurring labelling of real traffic | [P1](../01-prompt-engineering), [P6](../06-evals-guardrails) |
| **Security partner / red-teamer** | What each tool may do, the attack suite, the approval flow | [P8](../08-ai-security) |
| **Domain owners** | Support lead for labels, docs owners for content gaps, API owners for tool design | [P1](../01-prompt-engineering), [P2](../02-tool-calling), [P3](../03-rag) |

### What to screen for

The skills that decided outcomes in these projects were rarely "knows the latest model". They were:

1. **Eval design.** Can they write a test that tells right from wrong, and notice when the test itself is the bug? In three projects the grader, not the model, was wrong ([P2](../02-tool-calling), [P6](../06-evals-guardrails), [P8](../08-ai-security)).
2. **Debugging the system around the model.** Retrieval set the accuracy ceiling in [P3](../03-rag); tool permissions set the security ceiling in [P8](../08-ai-security). A candidate who reaches for a bigger model first is a flag.
3. **Tool design as API design.** Narrow, read-only, well-described tools; errors returned as results the model can act on ([P2](../02-tool-calling), [P4](../04-ai-agents)).
4. **Knowing what the framework does underneath.** Every framework bug in [P5](../05-agent-frameworks) (thinking-block replay, guardrail ordering, MCP cancel scopes) needed someone who understood the raw loop.
5. **Cost and latency instinct.** Do they ask what a request costs and what p95 is before they ask which model is best ([P7](../07-deployment))?
6. **Statistical honesty.** Do they report n, and treat a 1-item gap on 10 tasks as noise ([P1](../01-prompt-engineering), [P4](../04-ai-agents), [P5](../05-agent-frameworks))?

### An interview loop built from the projects

**[Guess]** This loop is my design, not something tested on candidates. Each exercise reuses a real situation from the repo, so you know the answer and the common wrong turns.

| Stage | Exercise | What a strong answer does | Source |
|---|---|---|---|
| Work sample (60 min) | "Here is a grader and 10 transcripts it failed. Which are real failures?" | Reads the transcripts, finds the substring grader rejecting correct paraphrases, proposes a fix with a regression test | [P2](../02-tool-calling), [P6](../06-evals-guardrails) |
| Debugging | "RAG answers are wrong on two questions on every model tier. What next?" | Checks whether the passages reached the prompt before touching the model | [P3](../03-rag) |
| Design | "Should this support assistant be an agent or a workflow? One agent or several?" | Asks whether the steps are known in advance; asks for the eval that would decide | [P4](../04-ai-agents) |
| Security | "The agent can issue refunds. Make it safe." | Scopes the tool and adds an approval queue, rather than adding prompt rules | [P8](../08-ai-security) |
| Values | "Tell me about a metric you stopped trusting." | Has a real story; says how they found out | — |

### Red flags and green flags **[Guess]**

- 🚩 Talks about models and frameworks, never about the eval set.
- 🚩 Quotes a benchmark number without n, trials or how it was graded.
- 🚩 Would add multi-agent, a semantic cache or a framework "to be safe".
- ✅ Says "I'd measure the unguarded baseline first."
- ✅ Can name something they did *not* measure and why it matters.
- ✅ Has fixed a grader, a label set or a test, not only a prompt.

### Hiring order **[Guess]**

1. First hire: a strong **AI product engineer** who will build the eval set for the first feature themselves. Pair them with the domain owner who defines "correct".
2. Second: a **platform-minded engineer** once two features share a client, harness or serving path. In this repo the shared client (`common.LLM`) is what made cost comparable across every project and framework.
3. Third: a dedicated **eval and labelling owner** once labelling real traffic becomes a recurring job. [P6](../06-evals-guardrails) budgets "a recurring few hours" for it; at scale that becomes a role.
4. **Security** is a partner from day one for any tool with side effects, and a hire or contract once agents move money or data ([P8](../08-ai-security)).

---

## 2. Org design

### Who owns what

These ownership lines come straight from the project READMEs. The org chart is whatever makes each line true.

| Asset | Owner | Why it matters | Source |
|---|---|---|---|
| Golden set per feature | The feature team | It is a product asset; grow it from real failures | [P2](../02-tool-calling), [P3](../03-rag), [P6](../06-evals-guardrails) |
| Eval harness and CI gate | Platform | One harness, one gate, comparable numbers | [P6](../06-evals-guardrails) |
| Label definitions and rubric | Domain owner + eval owner | Two humans must agree before a judge can | [P1](../01-prompt-engineering), [P6](../06-evals-guardrails) |
| Shared client, tiers, cost tracking | Platform | Model switches and rollbacks become a config change | [P7](../07-deployment), [question bank #29](question-bank.md) |
| Service, limits, deploy | Backend / platform | Ordinary web-service work, which is the point | [P7](../07-deployment) |
| Cache safety test | Whoever owns evals | A cache that serves wrong answers is a quality bug | [P7](../07-deployment) |
| Tool permissions | Product + security together | The security ceiling is what the tools allow | [P8](../08-ai-security) |
| Approval queue | A named owner with a staffing plan | It is where the residual risk now lives | [P8](../08-ai-security) |
| On-call for the model path | Feature team, with platform | Runbooks for "wrong answer" and "bad action", not only "down" | [P2](../02-tool-calling), [P8](../08-ai-security) |

### How the org grows **[Guess]**

The stages and headcounts below are my judgement; the triggers for moving between them come from the projects.

| Stage | Shape | Move on when… |
|---|---|---|
| **1. One feature** (2–4 engineers) | One team owns everything; the eval set is part of the feature | A second team starts calling models |
| **2. Several features** (2–4 teams) | Feature teams own features and golden sets; a small platform team owns the client, harness, gate and serving | Cost, model choice or eval results stop being comparable across teams |
| **3. Many teams** | Platform adds a gateway (buy, see [question bank #4](question-bank.md)), shared red-team suite, labelling operations | Approval queues and labelling need their own staffing |

**Embedded vs central.** **[Guess]** Keep judgement about *what good looks like* in the feature teams (golden sets, rubrics, approval rules) and centralise only what must be comparable (client, harness, gate, cost tracking). A central "AI team" that owns every golden set becomes a bottleneck and loses the domain knowledge that makes labels right.

### Rituals that keep it honest

From [eval culture](eval-culture.md) and the projects:

- An eval diff in every PR that changes a prompt, model or retrieval setting ([P6](../06-evals-guardrails)).
- Every production incident becomes a golden row or an attack in the red-team suite ([P2](../02-tool-calling), [P8](../08-ai-security)).
- A weekly read of the worst answers, by people, not only a dashboard ([P8](../08-ai-security): reading transcripts is what caught the scoring errors).
- Build one agent from scratch before standardising on a framework ([P5](../05-agent-frameworks)).
- **[Guess]** Celebrate the gate that blocked a bad change as loudly as the feature that shipped.

---

## 3. STAR stories from the eight projects

Each story is told in Situation → Task → Action → Result, with the measured result. Practise them out loud at about 90 seconds each.

### P1 · The prompt change that didn't move the metric
- **Situation.** A support-ticket triage prompt on 40 labelled tickets, three model tiers ([P1](../01-prompt-engineering)).
- **Task.** Improve accuracy with better instructions and examples.
- **Action.** Compared naive, guided and few-shot prompts on the same set, and looked at *which* tickets flipped instead of only the total.
- **Result.** Guided definitions took category accuracy to 100% on every tier, but lowered sentiment (87.5–92.5% → 77.5–82.5%), so exact match didn't move. Few-shot added 35–40% cost for 0–2 tickets. I kept the shortest prompt and logged the sentiment definitions as the next fix.
- **Use it for:** "a time your idea didn't work", "how you avoid fooling yourself with metrics".
- **Make it yours.** Pair it with a time your team shipped a change that helped one metric and hurt another, and how you caught it.

### P2 · The test was wrong, not the model
- **Situation.** A tool-calling assistant scored 11/12 on the smart tier ([P2](../02-tool-calling)).
- **Task.** Find out why the most capable model failed a task.
- **Action.** Read the failing transcript before changing anything. The answer was right ("at its concurrency limit"); the grader required the substring `concurrent`. Fixed the grader, added a regression test on that answer, re-ran the cell.
- **Result.** 12/12. The re-run is recorded separately in the results, so the history stays honest.
- **Use it for:** "a time you found a bug in your own process", "attention to detail".
- **Make it yours.** A time a flaky or wrong test on your team was blamed on the code, and how you changed the habit (read the failure first).

### P3 · Saying no to a bigger model
- **Situation.** A docs Q&A system missed two of 33 answerable questions on every tier ([P3](../03-rag)).
- **Task.** Decide whether to pay for a larger model.
- **Action.** Split the pipeline: checked retrieval separately. Both misses were vocabulary gaps ("yearly subscription… money back" vs "annual refund") that never reached the prompt. Tested reranking end to end as a targeted fix.
- **Result.** Reranking fixed both misses but lost another question: 31 → 32/33, within noise, at ~3.6× cost and +1 s median. I made it opt-in where citations must be right, not the default. Later, putting all 9 docs in a cached prompt fixed both misses and was the cheapest variant ([P7](../07-deployment)).
- **Use it for:** "a decision with trade-offs", "pushing back on an obvious solution".
- **Make it yours.** A time someone senior wanted a bigger tool for a problem that was really upstream, and how you showed it with data.

### P4 · Pushing back on multi-agent
- **Situation.** Research tasks over a support system; the fashionable design was a planner + researchers + writer team ([P4](../04-ai-agents)).
- **Task.** Choose the architecture.
- **Action.** Built a fixed workflow, a single agent and a multi-agent team, and ran all three on the same 10 tasks and three tiers.
- **Result.** One agent: 10/10. Team: 9/10 at 2.2× the cost and +4 s median. The workflow solved 6/10 but was 2.7× cheaper, so it stays the right tool when the data needed is known up front. Long-term memory added 67% cost and no benefit, so it was left out.
- **Use it for:** "disagreeing with a popular direction", "keeping things simple".
- **Make it yours.** A time you talked a team out of a complex design. What evidence did you ask for, and how did you keep the person who proposed it on side?

### P5 · Choosing (not) to adopt a framework
- **Situation.** One agent task built four ways: from scratch, LangGraph, the OpenAI Agents SDK, and an MCP server ([P5](../05-agent-frameworks)).
- **Task.** Recommend what to standardise on.
- **Action.** Held prompts, tools, model, tasks and grader fixed, routed every call through one tracked client, and repeated the flaky task 5 times per implementation.
- **Result.** Same success, cost and latency on all four. Scratch: 78 lines, 0 new dependencies. LangGraph: +26 packages for 12 more lines. The Agents SDK needed an 86-line adapter for Claude's thinking blocks. Without the repeats, one framework would have looked 10 points better by luck. Recommendation: scratch for one agent; LangGraph when durable pause/resume is needed; MCP for tools shared across clients.
- **Use it for:** "a technology choice you made", "build vs buy".
- **Make it yours.** How you ran a fair bake-off on your team, and how you handled the engineer whose favourite option lost.

### P6 · Replacing a grader nobody questioned
- **Situation.** An eval harness for the docs assistant ([P6](../06-evals-guardrails)).
- **Task.** Make evals cheap enough to run in CI and trustworthy enough to gate merges.
- **Action.** Measured the grader itself: a substring check failed 55% of correct paraphrases. Calibrated a fast-tier LLM judge against labels, split by false pass and false fail. Reviewed generated labels by hand before trusting them. Set the CI threshold from repeated runs of the unchanged system.
- **Result.** The judge agreed with 98% / 100% of labels for $0.24 per 1K items. Hand review touched 11 of 165 generated items and changed 8. The gate failed a deliberate retrieval regression (94% → 76%) for $0.006 a run.
- **Use it for:** "how you build quality culture", "a process you introduced".
- **Make it yours.** A time you introduced a quality gate and got a team to trust it rather than route around it.

### P7 · The cost cut I didn't ship
- **Situation.** Deploying the docs assistant as a service, where repeated questions were common ([P7](../07-deployment)).
- **Task.** Cut cost and latency.
- **Action.** Built both an exact-match cache and an embedding-based "semantic" cache, and wrote a near-miss test: questions that look alike but need different answers.
- **Result.** The semantic cache answered 11 of 20 near-misses with another question's answer at threshold 0.9, and no threshold was safe. The exact, versioned cache cut cost 83% on repeated traffic with zero wrong answers. Streaming cut time to first words from 0.95 s to 0.33 s. I shipped those and not the semantic cache.
- **Use it for:** "a time you said no", "balancing speed and quality".
- **Make it yours.** A time you held back an optimisation the business wanted because the failure mode was invisible to users until it hurt them.

### P8 · The metric that overstated the risk 2–5×
- **Situation.** A red-team lab against a support agent with refund and email tools ([P8](../08-ai-security)).
- **Task.** Measure attack success and choose defences.
- **Action.** Read every "successful" attack. The scorer counted a legitimate $49 refund as an attack and a phishing *warning* as spreading the number. Because side effects were recorded, I fixed the checks and re-scored 774 runs without re-running anything. Then compared prompt rules, a classifier and least-privilege tools.
- **Result.** The smart tier went from 12.9% "compromised" to 0. The real risk was 6 of 36 plausible attacks on the vulnerable build. Least-privilege tools held at 0/93 even with a weak prompt; the classifier added 2.2 s and missed the attacks that worked. Six attack runs still reached the approval queue, so that queue needs an owner.
- **Use it for:** "a time a metric misled you", "handling risk", "communicating bad (or good) news accurately".
- **Make it yours.** A time you had to correct a number you had already reported. How did you tell people?

### Which story for which question

| If they ask about… | Lead with | Back-up |
|---|---|---|
| A decision with trade-offs | P3 | P7 |
| Disagreeing / pushing back | P4 | P3 |
| A failure or mistake | P8 (scoring error) | P2 |
| Raising the quality bar | P6 | P2 |
| A technology choice | P5 | P4 |
| Saying no to the business | P7 | P3 |
| Risk and security | P8 | P7 |
| Data-driven thinking | P1 | P6 |

---

## 4. What this repo can't give you

**[Guess]** These questions come up in almost every manager loop, and a solo project can't answer them. Prepare a real story for each, in the same STAR form:

- Managing an underperformer, or letting someone go.
- A hire that didn't work out, and what you changed in your process.
- Conflict between two engineers, or with a product partner.
- Growing someone into a senior or lead role.
- Delivering a hard message upward (a slipped date, a risk leadership didn't want to hear).
- Changing team process when people were attached to the old one.

A good pattern is to **pair** each repo story with one of these: the repo story shows the technical judgement, and the people story shows you can get a team to exercise it.
