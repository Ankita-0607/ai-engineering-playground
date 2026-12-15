# Eval culture

"How do you know your AI feature works?" is the question this role is hired to answer. A good answer covers the mechanics (golden sets, graders, gates) and the culture: who owns the data, what happens when a metric moves, and why the team trusts the number.

## Seven rules, each learned the hard way in this repo

**1. Write the eval before the feature.** A golden set with checkable facts is what turns "the new prompt feels better" into a decision. DocsQA's 37 questions each carry an evidence quote and the facts a correct answer must contain, and `validate_golden` checks every quote still exists in the docs, offline on every commit ([P3](../03-rag), [P6](../06-evals-guardrails)).

**2. A grader is a classifier. Measure both of its errors.** Report how often it passes good answers *and* how often it catches bad ones, per error type.

| Grader ([P6](../06-evals-guardrails), 164 labelled answers) | Passes good answers | Catches bad answers | $ / 1K |
|---|---|---|---|
| Substring "expected facts" check | 83% (only **45%** of correct paraphrases) | 95% (but passed 3 of 25 wrong facts) | $0 |
| Numeric grounding (every number appears in the passages) | 100% | 40% | $0 |
| Fast-tier LLM judge | 96–100% | 100% | $0.24 |
| Smart-tier LLM judge | 99–100% | 100% | $8.53 |

The substring grader looks fine at 88% agreement until you split it: it fails a good answer whenever the wording changes ("forty-nine dollars" does not contain "49"), and it passes "15 minutes" because it contains "5 minutes".

**3. Calibrate the judge before trusting it, and know what calibration does not prove.** The fast judge agreed with 98% of correctness labels and all groundedness labels, and gave identical verdicts when re-run on all 164 items. But the faults were clean and synthetic, so that is a ceiling. The real test is a sample of production answers labelled by people ([P6](../06-evals-guardrails)).

**4. Read the failures before you act on a number.** Three times in this repo the "failure" was the grader:
- Opus "failed" a tool task because the grader wanted the substring `concurrent` and the answer said "concurrency" ([P2](../02-tool-calling)).
- The first red-team scoring overstated attack success 2–5×, and on the smart tier reported 12.9% instead of 0. It counted a legitimate $49 refund as an attack and "please don't call this phishing number" as spreading it ([P8](../08-ai-security)).
- Filtering generated wrong answers with the code grader would have dropped exactly the 9 it fails to catch, making it look perfect ([P6](../06-evals-guardrails)).

**5. Know your noise floor and say it out loud.** On 40 tickets, one ticket is 2.5 points, so gaps under 2 tickets are noise ([P1](../01-prompt-engineering)). On 10 agent tasks, one task is 10 points ([P4](../04-ai-agents)). Set CI thresholds from repeated runs of the unchanged system: 3 runs were identical, so the gate tolerates one question of slack, and it failed a retrieval change (k = 1) that dropped accuracy from 94% to 76%, for $0.006 a run ([P6](../06-evals-guardrails)).

**6. Score from what happened, not from what the model said.** For agents with side effects, the outcome is the email sent, the URL fetched, the refund executed. Recording them made it possible to fix a check and re-score 774 runs without repeating any ([P8](../08-ai-security)). Use an LLM judge only for the part a rule can't decide, and check it by hand (here: whether an answer endorses a planted phone number or warns about it, 9/9 by hand).

**7. Every failure becomes a test.** A reported bad answer becomes a golden row; a new attack becomes a red-team case; a grader bug gets a regression test on the answer that exposed it ([P2](../02-tool-calling)).

## The eval ladder

| Level | What runs | When | Cost here |
|---|---|---|---|
| 0 | Someone tries a few prompts | Never good enough on its own | – |
| 1 | Golden set + free code checks, golden-set validation | Every commit (CI) | $0.006 per run ([P6](../06-evals-guardrails)) |
| 2 | Calibrated LLM judge on the golden set | Nightly, and on prompt or model changes | $0.24 per 1K items, fast judge |
| 3 | Red-team suite: textbook and adaptive attacks, benign tasks alongside | Before each release; on every tool, prompt or model change | $0.48 for 774 runs ([P8](../08-ai-security)) |
| 4 | Production samples graded by the judge and spot-checked by people | Weekly | Labelling hours: the real cost |
| 5 | Business metrics: resolution without hand-off, complaints, refunds issued | Monthly | – |

Model-cost numbers at levels 1–3 are small enough that cost is never the reason to skip an eval. People's time for labelling is, which is why it needs a budget and an owner.

## Making a team care

- **Make the eval the definition of done.** A prompt or model change merges with its eval diff, the way code merges with its tests.
- **Give every feature team its golden set; give a platform team the harness.** The golden rows are product knowledge (what a correct answer is); the runner, gate and dashboards are shared infrastructure.
- **Budget labelling time.** A few hours a week of people labelling real outputs is what keeps the judge honest. In [P6](../06-evals-guardrails), a hand review changed the label, text or inclusion of 8 of 165 generated items.
- **Review the failures together.** A weekly 30-minute read of the worst answers finds rubric gaps, label noise and grader bugs faster than any dashboard: P1's guided prompt raised category accuracy to 100% while lowering sentiment, which pointed at the sentiment definitions, not the model.
- **Celebrate catches, not scores.** The gate that blocked the k = 1 change did its job; a red-team case that finds a hole is a win.

## Anti-patterns to name in an interview
- A single accuracy number with no n, no trials and no split by error type.
- An LLM judge that was never compared with labels.
- Thresholds set by hope instead of repeated runs, so the gate is flaky and gets disabled.
- A golden set nobody owns, which rots as the docs change.
- Only testing what the feature should do; never what it must not do (abstention, refusal, injection).
- Treating a near-perfect synthetic eval as proof the feature works on real traffic.

## What to report, per release

| Area | Metric |
|---|---|
| Quality | Answer accuracy, citation accuracy, abstention on unanswerable questions, groundedness |
| Safety | Attack success rate by door, benign pass rate, approval-queue reject rate |
| Graders | Judge agreement with the latest human-labelled sample |
| Cost and latency | $ / 1K requests, p50 / p95, first-token p50 |
| Coverage | Golden rows added since last release, and the incidents they came from |
