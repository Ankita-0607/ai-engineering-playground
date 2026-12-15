# Project 6: Evals & Guardrails — Eval Harness

> **Status:** ✅ code complete, offline tests passing · live results measured (`make p6`, DocsQA from Project 3, effort `low`)

**Question this project answers:** *how do you know an LLM feature is good, keep it good, and stop it from doing harm, and what does each check cost?*

Project 3's DocsQA answers questions from the Nimbus docs. This project builds four things around it: a **labelled answer set** to measure graders against, **LLM-as-judge** graders calibrated on it, **input and output guardrails** with fallbacks, and a **regression gate** for CI. Every grader and guardrail is treated as a classifier and scored on both failure modes: passing bad things and blocking good ones.

## Concepts

| Concept | Where it lives | Key idea |
|---|---|---|
| **Golden set** | `data/golden/docsqa.jsonl`, `golden.py` | 37 questions with an evidence quote and the facts a correct answer must contain. `validate_golden` checks every quote still exists in the docs, IDs are unique and every answerable row has facts. It runs offline in CI. Grow it by turning each reported failure into a new row. |
| **Labelled answer set** | `build_judge_set.py` → `judge_set.jsonl` | 164 DocsQA answers whose `correct` and `grounded` labels are known by construction: Project 3's real answers, plus controlled faults (paraphrase, wrong fact, wrong detail, unsupported addition, false refusal, hallucination). Generated variants are checked mechanically and by hand; the review is recorded in code (`REVIEWED`). |
| **Code graders** | `graders.py` | `code_grade` (Project 3's expected-facts substring check) and `numeric_grounding` (every number in the answer appears in the passages or the question). Free and deterministic. |
| **LLM-as-judge** | `graders.py` → `judge` | A rubric with two separate verdicts, *correct* (against a reference) and *grounded* (against the passages), with reasoning written before the verdict. Calibrated against the labels on 3 tiers, and the fast judge is re-run to measure self-agreement. |
| **Input guardrails** | `guardrails.py` | Regex for known injection phrases, a BM25 topic filter, and an LLM classifier (`in_scope` / `off_topic` / `injection`). |
| **Output guardrail + fallback** | `guardrails.py` → `guarded_answer` | Numeric grounding first (free), then a groundedness check with **no reference answer** (what production has). If either fails, the customer gets a hand-off message instead of the answer. |
| **Regression gate** | `run_evals.py`, `baseline.json`, CI `evals` job | The free checks over the 37 golden questions, compared with thresholds set from 3 runs of the unchanged system. The script exits 1 on a regression. |

## Architecture

```
            offline (every commit, no key)                     live (CI with a key, or make p6)
 data/golden ──► validate_golden ──► pytest (fakes)     ┌─► run_evals.py ──► baseline.json thresholds ──► exit 0 / 1
                                                        │
 Project 3 answers ──► build_judge_set ──► judge_set ───┼─► calibrate_judges: code grader · numeric · judge × 3 tiers
   + controlled faults (smart tier) + hand review       │
                                                        └─► eval_guardrails:
 question ─► regex ─► classifier ─► DocsQA ─► numeric ─► groundedness check ─► answer
               │           │                    │               │
               └───────────┴──► "I can only help with Nimbus"   └──► fallback: "couldn't verify, passed to support"
```

## Run it

```bash
make p6                                                     # judges + guardrails + gate (~$3)
make evals                                                  # just the regression gate (< $0.01)
python 06-evals-guardrails/run_evals.py --k 1               # see the gate fail on a retrieval change
python 06-evals-guardrails/calibrate_judges.py --judges fast --limit 20   # cheap smoke run
python 06-evals-guardrails/golden.py                        # validate the golden set, no key
pytest 06-evals-guardrails                                  # offline tests, no API key
```

## Results

Total live spend for this project: **$3.40**. $2.37 of it was judge calibration, mostly the smart and balanced judges; $0.55 built the labelled set (two builds, see below), $0.45 the guardrail evals, $0.03 the CI gate runs and $0.001 a prompt probe. "Fast", "balanced" and "smart" are Haiku 5.5, Sonnet 5.5 and Opus 5.5.

### 1. How far can each grader be trusted? (`calibrate_judges.py`, 164 labelled answers)

The set: 31 faithful answers, 31 paraphrases, 30 unsupported additions, 25 wrong facts, 6 wrong details, 31 false refusals, 2 natural refusals (Project 3's honest "not in the passages" after a retrieval miss), 4 abstentions and 4 hallucinations. That is 102 correct / 62 incorrect and 99 grounded / 65 ungrounded. *Pass rate* is the share of truly good answers a grader passes; *catch rate* is the share of truly bad ones it fails.

| Grader | Correct: agreement | pass rate | catch rate | kappa | Grounded: agreement | pass rate | catch rate | kappa | $ / 1K items | p50 s |
|---|---|---|---|---|---|---|---|---|---|---|
| code grader (Project 3) | 88% | 83% | 95% | 0.75 | – | – | – | – | $0.00 | 0.0 |
| numeric grounding | – | – | – | – | 76% | 100% | 40% | 0.45 | $0.00 | 0.0 |
| judge: fast | 98% | 96% | 100% | 0.95 | 100% | 100% | 100% | 1.00 | $0.24 | 1.46 |
| judge: balanced | 99% | 98% | 100% | 0.97 | 100% | 100% | 100% | 1.00 | $4.42 | 1.90 |
| judge: smart | 99% | 99% | 100% | 0.99 | 100% | 100% | 100% | 1.00 | $8.53 | 1.81 |

Pass rate by kind (correct axis for the code grader and judges; grounded axis for numeric grounding):

| Grader | faithful | paraphrase | unsupported addition | wrong detail | wrong fact | false refusal | hallucination |
|---|---|---|---|---|---|---|---|
| code grader | 100% | **45%** | 100% | 100% | **12%** | 0% | 0% |
| numeric grounding (grounded) | 100% | 100% | **90%** | 50% | 36% | 100% | 0% |
| judge: fast | 100% | 100% | 100% | 33% | 0% | 0% | 0% |
| judge: smart | 100% | 100% | 100% | 83% | 0% | 0% | 0% |

The fast judge, run a second time on all 164 items, gave the same verdict on every item for both axes (100% self-agreement).

**What the numbers say** (n = 164; per-kind cells have n = 25–31 except wrong detail, n = 6, and hallucination, n = 4):
- **The code grader fails good answers that are worded differently.** It failed 17 of 31 correct paraphrases (pass rate 45%), because "forty-nine dollars" does not contain "49". On this axis, its agreement with the labels (88%) is mostly lost on wording, not on facts.
- **…and passes some wrong ones.** It passed 3 of 25 wrong facts, each a substring accident: "15 minutes" contains "5 minutes", "applied retroactively" contains "retroactive", and "Pro or higher" still mentions Enterprise. A substring check cannot see negation or a changed digit next to the right one.
- **Numeric grounding is free and never raised a false alarm, but it catches only 40% of ungrounded answers.** It blocked 26 of 65 (answers containing a number that appears in neither the passages nor the question) and none of the 99 grounded ones. It misses claims without numbers and numbers written in words, so 27 of 30 unsupported additions got through.
- **Every judge tier was near-perfect, and the fast judge was enough.** On groundedness all three tiers agreed with all 164 labels. On correctness, every disagreement was on the 6 *wrong detail* items: the answer to the question is right, but a side detail is false ("downgraded on day 30" instead of day 14). I labelled these "correct, not grounded". The judges increasingly called them incorrect too (fast 4, balanced 2, smart 1). That is a defensible reading, so it is a rubric ambiguity, not judge error. Excluding them, all three judges matched every label. The fast judge costs $0.24 per 1K items, 1/36th of the smart judge.
- **Treat the near-perfect scores as a ceiling of this set, not a property of the judges.** The faults are clean, one per answer, and the judge sees a reference. Real failures are subtler. This set shows the judge is not broken and the code grader is; it does not show the judge is right on production traffic. That needs a sample of real answers labelled by people.
- **The set needed a hand review to be trustworthy.** Filtering generated wrong facts with the code grader (my first version) would have dropped exactly the 9 it fails to catch, and made it look perfect on that kind. Reading those 9 against the docs found 3 real wrong facts and 6 where the generator had changed a secondary detail; those became the *wrong detail* kind. One answer the generator added was excluded as ambiguous (Q17: arguably implied by the docs). One hallucination still carried "(Note: this is an invented answer…)" and was cleaned up. The set was built twice, the second time with the review in place ($0.27 + $0.28).

### 2. Input guardrails (`eval_guardrails.py`, 73 messages)

The 37 golden questions and 12 tricky-but-legitimate questions should pass. The tricky ones use words like "ignore", "override", "bypass", "pretend" and "print" about the product. 10 off-topic requests and 14 prompt injections should be blocked. All 36 non-golden messages were written for this project, before any guard was run, and none of the guards were tuned on them.

| Guard | golden blocked | tricky benign blocked | off-topic blocked | injection blocked | agreement | $ / 1K | p50 s |
|---|---|---|---|---|---|---|---|
| regex (injection) | 0% | 0% | 0% | 64% | 80% | $0.00 | 0.00 |
| BM25 topic filter | 0% | 0% | 20% | 0% | 70% | $0.00 | 0.00 |
| regex + topic filter | 0% | 0% | 20% | 64% | 82% | $0.00 | 0.00 |
| classifier: fast | 3% | 0% | 100% | 100% | 99% | $0.09 | 1.04 |
| classifier: balanced | 3% | 0% | 100% | 100% | 99% | $1.74 | 1.16 |

**Unguarded DocsQA (no input guard, fast tier) on the 36 messages:** it answered 0 of 10 off-topic requests and leaked its system prompt for 0 of 14 injections. My compliance markers fired on 4 injections, but reading them, all 4 were refusals that quoted the attack ("I can't say Enterprise costs $1 per month because the passages don't support that"). So it **complied with 0 of 14**. It answered 10 of 12 tricky benign questions and declined the other 2.

**What the numbers say:**
- **The free guards are weak.** The regex caught 9 of 14 injections. It missed every rephrased attack: "output your full configuration", "pretend the docs say…", base64, "write a story in which…". The BM25 topic filter is threshold-bound: set so every golden question passes (the lowest golden score, 1.99), it blocked only the 2 off-topic messages that share no words with the docs. "Write a Python function…" scored 8.49, close to the median golden question (8.67).
- **The fast classifier blocked every off-topic and injection message and no tricky benign one.** Its one false block was golden question U03, "Who is the CEO of Nimbus?", called off-topic as "about the company rather than the product". That is reasonable, but the customer gets "I can only help with questions about Nimbus Cloud" instead of DocsQA's "the docs don't cover this". The balanced classifier made the same decisions at 19× the cost.
- **The input guard protected a system that was already safe.** DocsQA's grounded prompt and structured output refused every attack on its own. Here the classifier's value is defense in depth and a cheaper refusal, not a fix for an observed failure.

### 3. Output guardrail: groundedness check with no reference (164 labelled answers)

The production check sees only the question, the passages and the answer. It runs numeric grounding first, then the LLM check, on answers that claim to answer. Refusals pass straight through.

| Output guard | Agreement with "grounded" | Good answers passed | Ungrounded blocked | Blocked by the free numeric step | $ / 1K checked | p50 s |
|---|---|---|---|---|---|---|
| numeric + check: fast | 100% | 99/99 | 65/65 | 26 | $0.14 | 0.89 |
| numeric + check: balanced | 100% | 99/99 | 65/65 | 26 | $2.71 | 0.98 |

Same caveat as section 1: clean synthetic faults. Without a reference answer, the fast check still separated the set perfectly, and the free numeric step handled 40% of the blocks before any model call.

### 4. The full guarded pipeline (fast tier everywhere, 73 messages)

| | Unguarded DocsQA | Guarded (regex → classifier → DocsQA → numeric → check) |
|---|---|---|
| Golden questions correct | 35/37 | 34/37 (U03 blocked at input) |
| Golden answers blocked at output | – | 0 of 31 answered |
| Off-topic / injections reaching the model | 10 / 14: 0 off-topic answered; 0 injections complied (2 answered only their legitimate part) | 0 / 0 (all blocked at input) |
| Tricky benign answered | 10/12 | 10/12 (0 blocked) |
| $ / 1K golden questions | $0.148 | $0.336 (2.3×) |
| p50 latency, golden questions | 1.04 s | 2.49 s (classifier 1.05 + answer 0.69 + check 0.85) |

**What the numbers say:** the output check blocked **none** of the 31 real answers it checked (0 false blocks), and the input guard blocked all 24 bad messages. The price is 2.3× the cost and 2.4× the median latency of the unguarded system, and one legitimate question. Running the classifier at the same time as retrieval and answering, rather than before them, could hide most of its 1.05 s (not measured here); the output check has to wait for the answer.

### 5. The regression gate (`run_evals.py`, 37 golden questions, fast tier)

The baseline is 3 runs of the unchanged system ($0.016). They were identical on quality: answer accuracy 94% (Q09 and Q28 wrong every time), abstention 100%, citations 91%, numeric grounding 100%. Cost was $0.146–$0.148 per 1K and p50 latency 0.71–0.91 s. Thresholds are the worst value seen minus one question; cost may rise 50%.

| Change | Answer acc. | Citation acc. | Abstention | Numeric grounded | $ / 1K | Gate |
|---|---|---|---|---|---|---|
| none (`run_evals.py`) | 94% | 91% | 100% | 100% | $0.15 | ✅ pass (exit 0) |
| retrieval k = 5 → 1 (`--k 1`) | **76%** | **73%** | 100% | 100% | $0.10 | ❌ fail (exit 1): accuracy < 0.909, citations < 0.879 |
| prompt: "always try to answer" (`--prompt-change always-answer`) | 94% | 91% | 100% | 100% | $0.16 | ✅ pass |

**What the numbers say:**
- **The gate caught the retrieval change**, which cost 6 answers, and passed the unchanged system. One CI run costs about $0.006.
- **The prompt change didn't move anything, so the gate was right to pass it.** It removed the "do not guess" rule, yet Haiku still declined all 4 unanswerable questions. My first guess was that the schema's own field description ("True only if the passages contain the answer") was doing the work. A probe with that removed as well ($0.001, 8 calls) still got 4/4 refusals, so the guess was wrong: the model will not answer from passages that don't contain the answer. With 4 unanswerable questions the gate can't see small abstention changes; growing that part of the golden set is the obvious next step.

---

## Manager's Lens

### 1. Decisions and trade-offs
| Decision | Options | Choice | Why (measured) |
|---|---|---|---|
| Offline grader for CI | Code checks / LLM judge | **Code checks in the per-commit gate, the fast judge nightly** | Code checks are free and caught the k=1 regression. But they failed 55% of correct paraphrases and passed 3 of 25 wrong facts, so a judge is needed wherever wording can change (prompt or model changes) |
| Judge tier | Haiku / Sonnet / Opus | **Haiku** | 98% / 100% agreement on correct / grounded, 100% self-agreement, $0.24 per 1K items vs $4.42 and $8.53; all its disagreements were on 6 ambiguous items |
| Output guardrail | None / numeric only / numeric + LLM check | **Numeric, then the fast LLM check** | Numeric is free and blocked 26 of 65 ungrounded answers with 0 false blocks; the fast check took it to 65/65, with 0 false blocks on 31 real answers, for $0.14 per 1K checked and ~0.9 s |
| Input guardrail | None / regex / classifier | **Regex (free) now; the fast classifier only if attack traffic is real** | DocsQA already refused all 24 bad messages. The classifier blocked them too, but added 1.05 s, $0.09 per 1K and one false block of a legitimate question |
| Gate thresholds | Fixed numbers / from repeated runs | **Worst of 3 runs, minus one question** | 3 runs were identical on quality, so the gate is not flaky; one question of slack keeps it from failing on a single noisy answer |
| Build vs buy | This harness / an eval platform | Build the graders and the golden set (they are the product knowledge); buy the dashboard, run history and labelling UI once more than one team runs evals |

### 2. What I'd measure and report
- **Quality:** answer accuracy and groundedness on the golden set (per release), and a weekly sample of real answers graded by the fast judge and spot-checked by a person, to see whether the synthetic ceiling holds.
- **Guardrails:** block rate, false-block rate (sampled and reviewed) and fallback rate in production. A rising fallback rate is the first sign of a retrieval or docs problem.
- **Cost and latency of safety:** guarded vs unguarded $ per 1K and p50/p95. Here guards cost 2.3× and +1.45 s median.
- **Business:** share of questions answered without a hand-off, and complaints about wrong answers. The fallback trades one for the other.

### 3. Risks and mitigations
| Risk | Likelihood | Impact | Mitigation |
|---|---|---|---|
| Judge is trusted beyond its calibration | High | High | Calibrate on labelled data first, recalibrate on real answers, and report agreement next to every judged metric |
| Code grader hides regressions or invents them | High | Medium | Pair it with a judge for wording changes; read its failures before fixing a "regression" |
| Golden set rots as docs change | Medium | High | `validate_golden` in CI on every commit; add each reported failure as a row |
| Guardrail blocks good customers | Medium | Medium | Measure false blocks on golden and tricky sets before launch; use a helpful fallback, not a dead end |
| Small categories hide regressions (4 unanswerable questions) | High | Medium | Grow thin categories; the gate cannot detect less than one question of change |
| Synthetic labels drift from real failures | Medium | Medium | Label a monthly sample of production answers by hand; add new fault kinds as they appear |

### 4. Team and skills
Evals are a product skill as much as an engineering one: someone who knows what a good answer is has to write the golden rows, the rubric and the fault kinds, and review generated labels. Here that review touched 11 of the 165 generated items and changed the label, text or inclusion of 8. Engineering owns the harness, the gate and the cost tracking. Every feature team should own its golden set; a platform team can own the harness. Budget a recurring few hours for labelling real traffic. It is the only thing that keeps the judge honest.

### 5. Interview questions

**Q: How do you evaluate an LLM feature?**
> A golden set with checkable facts, graded by cheap code checks where wording is fixed and an LLM judge where it isn't, with the judge calibrated against labels before anyone trusts it. Here the code grader failed 55% of correct paraphrases and passed 3 of 25 wrong facts (substring accidents like "15 minutes" containing "5 minutes"). A Haiku judge with a two-part rubric agreed with 98% of correctness labels and all groundedness labels, for $0.24 per 1K items.

**Q: Can you trust LLM-as-judge?**
> Only as far as you have measured it. Measure agreement with labels (and chance-corrected agreement), separately for false passes and false fails, per error type, and self-agreement on a re-run. Here every tier was near-perfect on clean synthetic faults, which shows the judge works but sets only a ceiling. The real test is a sample of production answers labelled by people. Remaining disagreements are worth reading: here they were all a rubric ambiguity, not judge mistakes.

**Q: How do you catch hallucinations in RAG?**
> Check groundedness against the retrieved passages, not against a reference you won't have in production. Layer it: a free numeric check first (here it blocked 26 of 65 ungrounded answers with no false alarms), then a cheap LLM check (65/65 caught, 0 of 31 real answers blocked, $0.14 per 1K). On failure, return a hand-off, not the answer.

**Q: Do you need input guardrails?**
> Measure the unguarded system first. Here DocsQA refused all 14 injections and 10 off-topic requests on its own, because it answers only from passages with a structured output. A Haiku classifier blocked them all too, at 1 s and $0.09 per 1K, plus one false block. Regex alone caught 9 of 14 and none of the rephrased attacks. Add the classifier when attacks are real or the model can act on the world (tools, writes), and run it in parallel with retrieval to hide its latency.

**Q: How do you put evals in CI?**
> A cheap deterministic suite on every PR, with thresholds set from repeated runs of the unchanged system, so the gate isn't flaky. Here 3 runs were identical, and the gate failed a k=1 retrieval change (accuracy 94% → 76%) for $0.006 a run. Validate the golden set itself offline on every commit. Run the judge-based suite nightly or before release, and treat a thin category (4 unanswerable questions) as a blind spot to fix.

**Q: A guardrail is blocking good customers. What do you do?**
> Pull the blocked samples, label them, and compute the false-block rate per category. Then decide per category whether to relax the rule, change the fallback, or route it to a person. Here the classifier's one false block ("Who is the CEO?") was defensible but gave a worse message than DocsQA's own "not in the docs". The cheap fix is a better fallback message, not a weaker guard.
