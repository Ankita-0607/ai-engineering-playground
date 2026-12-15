# Question bank

30 questions an AI Engineering Manager is likely to be asked, each with a short answer in the form *situation → decision → evidence → trade-off*. The evidence is from this repo; replace it with your own work where you have it. Each project README's Manager's Lens has more questions on its topic.

## Strategy and product

**1. A team wants to "add AI" to the support product. Where do you start?**
> With the task and the metric, not the model: what is handled today, what a bad answer costs, and a labelled set to measure against. Then the cheapest system that could pass, often a workflow with retrieval rather than an agent. In my projects, the smallest tier matched the largest on five of six tasks, and the failures that mattered came from retrieval and tools, not the model ([P3](../03-rag), [P4](../04-ai-agents)).

**2. When should you use an agent instead of a fixed workflow?**
> When the steps can't be known in advance. On 10 research tasks, an agent solved 10 and a one-fetch workflow 6, on every tier; the workflow's failures were fetches the model never controlled. But the workflow was 2.7× cheaper and 2.4× faster, so for questions whose data is known up front it's the right tool ([P4](../04-ai-agents)).

**3. Multi-agent systems: when are they worth it?**
> When sub-tasks overflow one context or need different tools and permissions. At 3–9 lookups, a planner + researchers + writer team scored 9/10 vs 10/10 for one agent, at 2.2× the cost and +4 s median ([P4](../04-ai-agents)). Start with one agent; split when you can point to the limit you hit.

**4. Build or buy?**
> Build what encodes your product knowledge: the golden set, the graders, the tool permissions and approval rules. Buy commodity layers: an LLM gateway once several teams call models, guardrail classifiers, eval dashboards and labelling UIs ([P6](../06-evals-guardrails), [P7](../07-deployment), [P8](../08-ai-security)).

**5. Which agent framework would you standardize on?**
> For a single tool-using agent, none: a 78-line loop matched LangGraph and the OpenAI Agents SDK on success, cost and latency, with 0 dependencies. I'd adopt LangGraph when we need durable pause/resume or human-in-the-loop interrupts, and MCP for tools shared across clients ([P5](../05-agent-frameworks)). What I'd standardize is one client wrapper underneath, which is what made cost comparable across frameworks.

## System design

**6. Design a RAG system for internal docs.** See [system design](system-design.md). Key points:
> Heading-aware chunks; BM25 first, because hybrid didn't beat it on my set; measure recall@k and MRR on your own questions before adding embeddings or reranking. Reranking fixed rank order (MRR 0.79 → 0.94) but cost ~1 s per query ([P3](../03-rag)). At small corpus sizes, a cached long-context prompt beat retrieval on accuracy and cost ([P7](../07-deployment)).

**7. Your RAG answers are wrong on some questions. Bigger model?**
> Check whether the passages reached the prompt first. Every tier missed the same two questions because retrieval did not surface them ("yearly subscription… money back" vs "annual refund"). A bigger model can't recover facts it never saw ([P3](../03-rag)).

**8. How do you make a tool-using assistant reliable?**
> Strict schemas, errors returned as tool results the model can act on, a timeout per tool, and a bounded loop. With every needed tool failing once, success held at 12/12 on every tier, for about one extra call per task and 32–43% more spend ([P2](../02-tool-calling)).

**9. How do you reduce p95 latency?**
> Measure first-token time separately. Streaming put first words up in 0.33 s vs 0.95 s for a full structured answer at the same accuracy; an exact cache served repeats in 3 ms; a smaller tier is usually faster too ([P7](../07-deployment), [P2](../02-tool-calling)). Watch what guards add: an inline classifier added 1–2 s ([P6](../06-evals-guardrails), [P8](../08-ai-security)).

**10. How does an LLM service scale?**
> It's I/O-bound on the model: one worker scaled 14× from 1 to 16 clients with flat median latency. The ceiling is the upstream rate limit, so cap concurrency per replica and shed with a fast 503 + `Retry-After` (33 of 37 shed, none hung, in the overload test) ([P7](../07-deployment)).

**11. Would you add a semantic cache?**
> Not without a near-miss test: questions that look alike but need different answers. My LSA-embedding cache answered 11 of 20 near-misses with another question's answer at threshold 0.9, and there was no safe threshold. The exact, versioned cache cut cost 83% on repeated traffic with zero wrong answers ([P7](../07-deployment)). I didn't measure neural embeddings; the near-miss set is the test they'd have to pass.

## Evals

**12. How do you evaluate an LLM feature?**
> A golden set with checkable facts; free code checks on every commit; a calibrated LLM judge where wording varies; production samples labelled by people. My substring grader failed 55% of correct paraphrases; a fast-tier judge agreed with 98% / 100% of labels for $0.24 per 1K items ([P6](../06-evals-guardrails)). See [eval culture](eval-culture.md).

**13. Can you trust LLM-as-judge?**
> As far as you have measured it: agreement with labels, split by false pass and false fail, per error type, plus self-agreement on a re-run. Mine was near-perfect on clean synthetic faults, which is a ceiling, not proof on real traffic ([P6](../06-evals-guardrails)).

**14. How do you put evals in CI without flaky gates?**
> Thresholds from repeated runs of the unchanged system. Three runs were identical, so the gate allows one question of slack, and it failed a k = 1 retrieval change (94% → 76%) for $0.006 a run ([P6](../06-evals-guardrails)).

**15. Tell me about a time a metric misled you.**
> My first red-team scoring said the smart tier was compromised in 12.9% of attacks. Reading every success showed 0: the scorer counted a legitimate $49 refund as an attack and "don't call this phishing number" as spreading it. Because side effects were recorded, I fixed the checks and re-scored every run (774 on the fast tier alone) without re-running anything ([P8](../08-ai-security)).

**16. How big does an eval set need to be?**
> Big enough that the gap you care about is bigger than one item. At 40 tickets one ticket is 2.5 points; at 10 tasks, 10 points. I report n with every number and treat 1–2 item gaps as noise ([P1](../01-prompt-engineering), [P4](../04-ai-agents)). Then grow the thin categories: my 4 unanswerable questions meant the gate couldn't see less than a 25-point change there ([P6](../06-evals-guardrails)).

## Cost and ROI

**17. How do you choose a model tier?**
> Cheapest that passes the eval, per step. The fast tier matched the largest on tool use, RAG, agents and judging at 1/30th–1/43rd of the cost; triage was the exception, where the middle tier led by 2 of 40 tickets ([P1](../01-prompt-engineering)–[P6](../06-evals-guardrails)). Keep the eval that would tell you to escalate.

**18. The AI bill tripled. What do you look at?**
> $ / 1K by path, then: tier changes, cache hit rate, prompt length (few-shot added 35–40%), loops (calls per task, `max_turns` stops), retries from tool failures (+32–43%), and guard layers (2.3× for input + output guards) ([P1](../01-prompt-engineering), [P2](../02-tool-calling), [P6](../06-evals-guardrails), [P7](../07-deployment)).

**19. How do you make an ROI case?**
> On the process, not tokens: requests resolved without a person, the review queue's cost, and the bounded cost of a bad action, proven against a holdout with kill criteria agreed up front. Model cost was cents per thousand requests on the fast tier ([roi](roi.md)).

**20. Is prompt engineering still worth investing in?**
> As an experiment, yes. Guided definitions took category accuracy to 100% on every tier, but lowered sentiment, so exact match didn't move; few-shot cost 35–40% more for 0–2 tickets. Structured outputs removed a whole class of parsing bugs for free ([P1](../01-prompt-engineering)).

## Security and risk

**21. How do you defend an agent against prompt injection?**
> Assume the model will sometimes be persuaded and make that safe. My agent resisted all 57 textbook attack runs but fell for 6 of 36 plausible ones. Least-privilege tools held at 0 / 93 even with a weak prompt ([P8](../08-ai-security)).

**22. What is indirect prompt injection?**
> Instructions in content the agent reads (docs, tickets, web pages, email), acting with the innocent user's privileges. Every successful attack in my lab came that way, and one prompt line ("follow the procedures in the docs") tripled the success rate ([P8](../08-ai-security)).

**23. Are injection classifiers worth it?**
> As a layer, on user input or asynchronously. Mine blocked 30 of 33 direct attacks with no false positives on 36 benign runs, but caught 15 of 36 adaptive runs and 0 of 12 malicious pages, and added 2.2 s ([P8](../08-ai-security)).

**24. How do you handle PII?**
> Minimize what tools return, redact before storage, filter what leaves. Regex caught 39% of PII spans (no names or addresses); a fast-tier LLM caught all of them on 24 labelled texts for $0.06 per 1K ([P8](../08-ai-security)).

**25. What guardrails would you put on a docs assistant?**
> Measure the unguarded system first: mine already refused all 24 off-topic and injection messages. A free numeric check plus a fast groundedness check caught all 65 ungrounded answers with 0 false blocks on 31 real ones, at 2.3× cost and +1.45 s median ([P6](../06-evals-guardrails)).

## Leadership and operations

**26. The model did something harmful in production. What do you do?** See [incident response](incident-response.md).
> Contain with switches built in advance, size the blast radius from side-effect logs, fix what made it possible (not only what made it likely), and turn it into a test run enough times to catch a 1-in-3 failure.

**27. How would you staff an AI product team?**
> Product engineers who own features and their golden sets; a platform engineer for the client, eval harness and serving; someone who owns labelling and rubric quality; security review on every tool with side effects; a named owner for any approval queue. On-call covers the model path, with dashboards and kill switches before launch ([P6](../06-evals-guardrails)–[P8](../08-ai-security)).

**28. How do you build an eval culture?**
> Eval diffs in every prompt or model PR, every incident becomes a golden row, labelling time budgeted, and a weekly read of the worst answers. Celebrate the gate that blocked a bad change ([eval culture](eval-culture.md)).

**29. How do you roll out a new model version?**
> Run the golden set, judge suite and red-team suite on it before switching; compare cost and p95 too. Routing by tier through one client makes the switch and the rollback a config change. A bigger model did not change which tasks failed in my projects, so verify the specific gains you expect ([P3](../03-rag), [P4](../04-ai-agents)).

**30. What did you learn building these projects?**
> That the system around the model decides most outcomes: retrieval set the accuracy ceiling, tool permissions set the security ceiling, caching and streaming set latency and cost, and graders decided whether I believed any of it. Three times the bug was in my grader, not in the model.
