# Project 1: Prompt Engineering — Ticket Triage

> **Status:** ✅ code complete, offline tests passing · live results measured (`make p1`, 40 tickets, effort `low`)

**Question this project answers:** *how much do prompt design and model choice actually change quality, cost and latency, and how would you know?*

Claude classifies each of the 40 labeled Nimbus support tickets by **category**, **priority** and **sentiment**. We run a grid of **3 prompt variants × 3 model tiers** and score each cell against the labels.

## Concepts

| Concept | Where it lives | Key idea |
|---|---|---|
| **System prompt** | `prompts.py` → `GUIDED_SYSTEM` | Role, label *definitions*, and **tie-break rules**. Most of the accuracy gain lives in the tie-break rules, because they encode the decisions your team already argued about. |
| **Few-shot prompting** | `prompts.py` → `FEW_SHOT_EXAMPLES` | Worked examples as alternating user/assistant turns. They are **synthetic and never taken from the eval set**; a test enforces this, because leaking eval data into prompts is the classic way to fool yourself. |
| **Structured outputs** | `triage.py` → `TriageResult` | A Pydantic schema with `Literal` labels, passed to `messages.parse()`. The API guarantees schema-valid JSON, so there is no regex parsing and no "the model said *Billing.*" bugs. `reasoning` comes first so the model explains before it commits. |
| **Context management** | `context.py` | Three strategies for long threads: truncate, **head + tail** (keep the problem statement and the newest messages), and **summarize the middle** with a cheap model. |
| **Model routing** | `--models fast balanced smart` | The same prompt on Haiku 5.5, Sonnet 5.5 and Opus 5.5. The question: *what is the cheapest model that meets the quality bar?* |

## Architecture

```
tickets.jsonl ──► prompt variant (naive | guided | few_shot)
                        │
                        ▼
              common.LLM.parse(TriageResult)  ── tier: fast | balanced | smart
                        │                         (cost + latency logged per call)
                        ▼
              score(): per-field accuracy, exact match, confusion pairs
                        │
                        ▼
              results/latest.json + markdown table
```

## Run it

```bash
make p1                                                                    # full grid: 3 variants x 3 models x 40 tickets
python 01-prompt-engineering/run_experiments.py --models fast --limit 10  # quick, cheap smoke run
pytest 01-prompt-engineering                                               # offline tests, no API key
```

## Results

Measured with `make p1`: 3 variants × 3 tiers × 40 tickets, 0 errors. Total spend for the grid: **$1.14**.

| Variant | Model | Category | Priority | Sentiment | All 3 exact | $ / 1K tickets | p50 s | p95 s |
|---|---|---|---|---|---|---|---|---|
| naive | claude-haiku-5-5 | 90% | 72.5% | 92.5% | 57.5% | $0.10 | 1.34 | 1.73 |
| guided | claude-haiku-5-5 | 100% | 82.5% | 80% | 62.5% | $0.16 | 1.0 | 1.69 |
| few_shot | claude-haiku-5-5 | 100% | 77.5% | 82.5% | 62.5% | $0.22 | 1.35 | 1.58 |
| naive | claude-sonnet-5-5 | 92.5% | 77.5% | 87.5% | 67.5% | $2.00 | 1.92 | 2.29 |
| guided | claude-sonnet-5-5 | 100% | 77.5% | 82.5% | 60% | $3.15 | 1.34 | 1.94 |
| few_shot | claude-sonnet-5-5 | 100% | 82.5% | 77.5% | 65% | $4.36 | 1.79 | 1.96 |
| naive | claude-opus-5-5 | 92.5% | 77.5% | 87.5% | 65% | $3.81 | 1.71 | 1.9 |
| guided | claude-opus-5-5 | 100% | 72.5% | 77.5% | 55% | $6.08 | 1.18 | 1.91 |
| few_shot | claude-opus-5-5 | 100% | 70% | 82.5% | 57.5% | $8.52 | 0.98 | 1.2 |

**Reading guide:** priority is usually the hardest field, because it is the most subjective. The label noise in that column is itself a finding: if two humans would disagree, no prompt will reach 100%.

**What the numbers say** (n = 40, so one ticket is 2.5 points; read gaps under ~5 points, i.e. 2 tickets, as noise):
- **The tiers are close.** Exact match runs from 55% (22/40, Opus guided) to 67.5% (27/40, Sonnet naive). The top five cells (Sonnet naive 67.5%, Sonnet few-shot 65%, Opus naive 65%, Haiku guided and few-shot 62.5%) sit within 2 tickets of each other. Cost across the grid varies 82×: $0.10 to $8.52 per 1K tickets.
- **The biggest model did not win.** Opus never beat Sonnet on exact match, at any prompt, and costs 1.9–2× more per ticket. Its guided cell is the lowest in the grid.
- **Guidance trades sentiment for category.** Guided and few-shot prompts lift category to 100% on every tier (naive: 90–92.5%) but lower sentiment on every tier (naive 87.5–92.5% → guided 77.5–82.5%). The net effect on exact match is within noise. The likely reason is that the guided prompt's sentiment definitions disagree with how the tickets were labeled; that is the next prompt fix to test.
- **Few-shot did not earn its tokens.** Compared with guided, it adds 35–40% to the cost per ticket and changes exact match by 0 to +2 tickets.
- **Priority is the hard field**, at 70–82.5% across all nine cells. All p95 latencies are under 2.3 s.

---

## Manager's Lens

### 1. Decisions and trade-offs
| Decision | Options | Choice | Why |
|---|---|---|---|
| Model tier | Haiku / Sonnet / Opus | **Sonnet** | Best exact match (67.5%, 27/40) at $2.00 / 1K tickets. Opus scored no higher with any prompt at 1.9–2× the cost. Haiku guided reached 62.5% at $0.16 / 1K: 2 tickets behind, which misses the ~2-point rule on this run but is at the noise line for n = 40. At 12× cheaper, it is the first thing to re-test on a larger labeled set |
| Prompt style | naive / guided / few-shot | **Naive** (with Sonnet) | Best exact match on Sonnet and Opus, and the shortest prompt. Few-shot added 35–40% cost per ticket for 0 to +2 tickets over guided. If category alone drives routing, guided's definitions reach 100% category on every tier, but fix its sentiment definitions first |
| Output format | free text + parsing / structured outputs | Structured outputs | Removes a whole class of production bugs at no extra cost |
| Build vs buy | Custom triage / helpdesk vendor's built-in AI | Custom when labels and routing are company-specific; buy when generic "urgent / not urgent" is enough |

### 2. What I'd measure and report
- **Quality:** per-field accuracy on a frozen, labeled set, plus *exact match* (what routing actually needs).
- **Cost:** $ per 1K tickets × monthly volume = monthly cost. Show it next to the cost of a human doing the triage.
- **Latency:** p95, not average. Triage runs async, so p95 matters less here than in chat.
- **Business:** % of tickets auto-routed without a human touch; time-to-first-response for urgent tickets.

### 3. Risks and mitigations
| Risk | Mitigation |
|---|---|
| Urgent security ticket misclassified as low | Asymmetric handling: a keyword + model double check for security terms; any "urgent" from either path wins |
| Label drift (new product, new ticket types) | Monthly sample of 50 tickets re-labeled by humans; alert when accuracy drops |
| Prompt edits silently regress quality | The eval grid runs in CI on every prompt change (Project 6) |
| Eval-set leakage into prompts | Automated test that few-shot examples are not in the eval set |

### 4. Team and skills
One engineer can own this. The scarce skill is not prompt-writing but **eval design and labeling discipline**: writing guidelines that make two humans agree. Pair the engineer with a support lead who owns the label definitions.

### 5. Interview questions

**Q: How do you decide between zero-shot and few-shot?**
> Measure both on a labeled set. Few-shot costs extra input tokens on every call and can over-anchor the model on the examples, so it has to earn a measurable gain. Use examples to teach the *edge cases and tie-breaks*, not the easy cases.

**Q: How do you get reliable JSON out of an LLM?**
> Use the API's structured outputs with a schema (here a Pydantic model with enum `Literal`s), not "please reply in JSON" followed by a regex. That moves validation from your code into a guarantee from the API.

**Q: Your prompt change raised accuracy from X to Y. How do you know it's real?**
> Fixed eval set, same model and settings, report the n. With 40 items, one ticket is 2.5 points, so I'd treat sub-5-point differences as noise until confirmed on a larger set or repeated runs. Then I look at *which* tickets flipped, not just the aggregate.

**Q: When would you use the most expensive model?**
> When the cheaper tier misses the quality bar on the cases that matter (e.g. security tickets), or as an escalation path: cheap model first, expensive model only when confidence is low or the category is high-risk.

**Q: How do you manage context in long conversations?**
> Keep the original problem statement plus the newest turns, and summarize the middle with a cheap model when facts in it matter. For very long agent sessions, use server-side compaction. Always watch for lost facts: IDs, amounts, promises made.

**Q: Who owns prompts in your team?**
> Prompts are code: versioned, reviewed, tested against the eval set in CI. The label definitions inside them are owned jointly with the business team that uses the output.
