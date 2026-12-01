# Project 1: Prompt Engineering — Ticket Triage

> **Status:** 🧪 code complete, offline tests passing · live results pending (`make p1`)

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

_Pending the first live run. This table will hold measured numbers only._

| Variant | Model | Category | Priority | Sentiment | All 3 exact | $ / 1K tickets | p50 s | p95 s |
|---|---|---|---|---|---|---|---|---|
| | | | | | | | | |

**Reading guide:** priority is usually the hardest field, because it is the most subjective. The label noise in that column is itself a finding: if two humans would disagree, no prompt will reach 100%.

---

## Manager's Lens

### 1. Decisions and trade-offs
| Decision | Options | Choice | Why |
|---|---|---|---|
| Model tier | Haiku / Sonnet / Opus | _after results_ | Pick the cheapest tier within ~2 points of the best exact-match score |
| Prompt style | naive / guided / few-shot | _after results_ | Few-shot adds input tokens on every call; it must earn its cost |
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
