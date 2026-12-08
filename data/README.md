# Shared dataset: Nimbus Cloud

**Nimbus Cloud** is a *fictional* SaaS for running background jobs, scheduled tasks and webhook-driven workflows. Every project in this repo uses this dataset so that later projects can build on earlier ones.

| File | Used by | Description |
|---|---|---|
| `corpus/*.md` | RAG, agents, evals, deployment, security | 9 product docs, dense with checkable facts (prices, limits, timeouts, policies) |
| `tickets.jsonl` | Prompt engineering, evals | 40 support tickets labeled with `category`, `priority`, `sentiment` |
| `golden/docsqa.jsonl` | RAG, evals | 37 questions: 33 answerable (with a verbatim evidence string from the docs + expected facts) and 4 the docs don't cover |

## Ticket labels

- **category**: `billing` · `technical` · `account` · `feature_request` · `security`
- **priority**: `low` · `medium` · `high` · `urgent`
- **sentiment**: `positive` · `neutral` · `negative`

The last few tickets are **deliberately ambiguous**. For example, a refund demand caused by a technical problem is labeled `billing` because the customer's *ask* is a refund. Ambiguous cases like these are where prompt changes and model choices show real differences, and labeling rules like this one are what a team writes down in its labeling guidelines.

Labels were written by hand. As in real life, you could argue with some of them, and the evals in Project 6 discuss how to measure label noise.
