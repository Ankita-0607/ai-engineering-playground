# Project 2: Tool Calling — Ops Concierge

> **Status:** ✅ code complete, offline tests passing · live results measured (`make p2`, 12 tasks, effort `low`)

**Question this project answers:** *what does it take for a model to use tools reliably, and how do you measure it?*

An assistant answers Nimbus customers' ops questions ("why did run_1002 fail?", "was I double charged?") by calling six read-only tools against a fake ops backend. The tool-use loop is **written by hand, with no framework**, so every step is visible. 12 golden tasks are scored automatically, on each model tier, **with and without injected tool failures**.

## Concepts

| Concept | Where it lives | Key idea |
|---|---|---|
| **Tool definitions** | `ops_tools.py` → `TOOLS` | Name + description + JSON Schema. The description is a prompt: it tells the model *when* to use the tool, not just what it does. |
| **Strict schemas** | `ops_tools.py` → `STRICT_TOOLS` | `strict: true` + `additionalProperties: false` + all properties `required` (optional ones are `["string", "null"]`). The API then guarantees `tool_use.input` matches the schema, so the executor never sees a misspelled argument. A test enforces the rules. |
| **The loop** | `concierge.py` → `run_agent` | Call the model → if it returned `tool_use` blocks, run them → send `tool_result`s back → repeat until it answers. Bounded by `max_turns`. |
| **Parallel tool calls** | `ops_tools.py` → `execute` | One assistant turn can request several tools. Run them concurrently and return **all** results in **one** user message. Splitting them across messages teaches the model to stop calling tools in parallel. |
| **Tool errors** | `ops_tools.py` → `ToolOutcome` | A failed tool becomes `tool_result` with `is_error: true` and an actionable message ("not found", "transient, safe to retry"). Never raise, never drop the result: the conversation must stay valid. |
| **Timeouts** | `execute(timeout_s=...)` | Each tool call has a deadline. A hung upstream turns into an error result, not a hung agent. |
| **Fault injection** | `ops_backend.py` → `fail_first` | Every tool a task needs fails once with a transient error. This measures whether the model retries, gives up, or makes something up. |
| **Deterministic scoring** | `concierge.py` → `score_task` | Each task lists the facts the answer must contain (as any-of groups) and the tools it needs. No LLM judge, so the eval is cheap, fast and repeatable. |

**Why a manual loop and not the SDK's Tool Runner?** The Anthropic SDK ships a Tool Runner (`client.beta.messages.tool_runner`) that runs this loop for you. It is the right default in production code. Here the loop is the lesson, and every call must go through `common.LLM` so cost and latency are tracked. The runner hides exactly the parts this project is about: message bookkeeping, parallel results, error results and turn limits.

## Architecture

```
tasks.jsonl ──► run_agent(question)                       model tier: fast | balanced | smart
                   │
                   ├─► common.LLM.complete(messages, tools=STRICT_TOOLS)   (cost + latency logged)
                   │        │
                   │   tool_use blocks? ── no ──► final answer ──► score_task(): facts + tool recall
                   │        │ yes
                   │        ▼
                   │   execute(): concurrent, per-call timeout, errors → is_error results
                   │        │            │
                   │        │            └─► OpsBackend (fake Nimbus API, optional fault injection)
                   │        │                search_docs (keyword search over data/corpus)
                   └────────┘ all tool_results in ONE user message, loop (max 8 turns)
```

**Tools** (all read-only): `get_account`, `get_run`, `list_runs`, `list_invoices`, `get_status`, `search_docs`.

**Tasks** (`tasks.jsonl`) cover single lookups, lookups combined with doc search (the fix for a failed run, the overage price), arithmetic over tool output (overage = 12,400 runs × $0.40 / 1K), independent lookups that can run in parallel, a missing ID (`run_9999`), and a write request (`delete workspace`) that the read-only assistant must decline.

## Run it

```bash
make p2                                                               # 12 tasks x 3 tiers x faults off/on
python 02-tool-calling/run_concierge.py --models fast --faults off   # quick, cheap smoke run
pytest 02-tool-calling                                                # offline tests, no API key
```

## Results

Measured with `make p2`: 12 tasks × 3 tiers × tool faults off/on, 0 errors. Total spend: **$1.01**. The Opus / faults-off row is a re-run ($0.28) after fixing the OPS11 grader; see the note below and `reruns` in `results/latest.json`.

| Model | Tool faults | Task success | Tool recall | Avg tool calls | Avg turns | Tasks w/ parallel calls | $ / 1K tasks | p50 s | p95 s |
|---|---|---|---|---|---|---|---|---|---|
| claude-haiku-5-5 | off | 100% | 100% | 2.08 | 2.33 | 6/12 | $0.57 | 3.27 | 5.16 |
| claude-haiku-5-5 | on | 100% | 100% | 3.08 | 3.25 | 6/12 | $0.78 | 5.38 | 6.02 |
| claude-sonnet-5-5 | off | 100% | 100% | 2.25 | 2.33 | 8/12 | $11.23 | 4.9 | 6.28 |
| claude-sonnet-5-5 | on | 100% | 100% | 3.33 | 3.17 | 8/12 | $14.78 | 6.15 | 7.98 |
| claude-opus-5-5 | off | 100% | 100% | 2.33 | 2.42 | 8/12 | $23.45 | 5.56 | 7.66 |
| claude-opus-5-5 | on | 100% | 100% | 3.5 | 3.5 | 8/12 | $33.42 | 8.84 | 11.69 |

**Reading guide:** *task success* is the headline. *Tool recall* (did it call the tools the task needs) separates "answered from memory" from "looked it up". Compare faults off vs on per model: the drop is the cost of unreliable upstreams. With 12 tasks, one task is 8 points.

**What the numbers say** (n = 12, so one task is ~8 points; any single-task gap is noise):
- **Every cell passed 12/12**, and tool recall is 100% in all six cells. The task set is at ceiling, so it cannot separate the tiers yet.
- **One first-run failure was a grading artifact.** In the first run, Opus with faults off scored 11/12 (91.7%): it failed OPS11 although its answer was right ("…at its concurrency limit: 25 of 25 runs"), because the grader required the substring `concurrent`, which "concurrency" does not contain. The grader now accepts either word (with a regression test on that answer), and the cell was re-run: 12/12. The re-run answer happened to say "concurrent", so it would have passed the old grader too.
- **Faults cost about one extra tool call per task** (+1.00 to +1.17 calls on every tier) and 32–43% more spend, with no loss in success.
- **Haiku is ~19× cheaper than Sonnet and ~43× cheaper than Opus** per task with faults on ($0.78 vs $14.78 vs $33.42 per 1K), and the fastest (p95 6.0 s vs 8.0 s and 11.7 s).
- **Sonnet and Opus parallelized more** (8/12 tasks vs Haiku's 6/12), but turns were about equal (2.33–2.42 with faults off), so it did not shorten the loop here.

---

## Manager's Lens

### 1. Decisions and trade-offs
| Decision | Options | Choice | Why |
|---|---|---|---|
| Model tier | Haiku / Sonnet / Opus | **Haiku** | 12/12 tasks and 100% tool recall with faults on, at $0.78 / 1K tasks (Sonnet $14.78, Opus $33.42) and the lowest p95 (6.0 s). Every tier hit the ceiling, so add harder multi-step tasks before ruling out an escalation tier |
| Loop | Hand-written / SDK Tool Runner / agent framework | Hand-written here; Tool Runner in production | Same behaviour; the runner removes boilerplate. A framework earns its place only with multi-agent state or durable execution (Project 5) |
| Tool granularity | Few broad tools / many narrow tools | Six narrow, read-only tools | Narrow tools are easier to describe, permission and test. Too many tools dilute selection; past ~20, use tool search |
| Write access | Read-only / read + write | Read-only | Writes (refund, delete) need confirmation flows and audit logs. Ship read-only first and measure trust |
| Build vs buy | Custom tools / vendor copilots | Custom when the data is your own API; buy for generic SaaS ops (status pages, ticketing) |

### 2. What I'd measure and report
- **Quality:** task success on a frozen golden set, with faults off **and** on; tool recall; % of answers that cite a looked-up ID.
- **Efficiency:** tool calls and model turns per task, since each turn is a billed call. Watch for loops that hit `max_turns`.
- **Cost:** $ per 1K tasks. Tool loops multiply input tokens: every turn re-sends the conversation so far.
- **Latency:** p95 per task, which is (model turns × model latency) + slowest tool per turn. Parallel calls cut the second term.
- **Business:** % of ops questions resolved without a human; escalations; time-to-answer vs today's on-call engineer.

### 3. Risks and mitigations
| Risk | Mitigation |
|---|---|
| Model invents data instead of calling a tool | System prompt rule + tool-recall metric in the eval; answers must include looked-up IDs |
| Runaway loops (cost incident) | `max_turns`, per-task cost budget, alert on tasks hitting the cap |
| Prompt injection via tool output (e.g. a log line that says "ignore previous instructions") | Treat tool output as data; least-privilege read-only tools; red-teamed in Project 8 |
| Over-privileged tools | Read-only by default; writes behind explicit user confirmation and per-tool scopes |
| Upstream outage makes the assistant wrong, not just slow | `is_error` results with retry guidance; fault-injection eval in CI |
| Schema drift between tool and backend | Strict schemas + a test that every tool has an implementation |

### 4. Team and skills
One engineer for the loop and tools, but **tool design is API design**: pair them with the owners of the backend APIs. Someone must own the golden task set and add a task for every production failure. On-call needs runbooks for "assistant gave a wrong answer" (check the trace: which tool returned what) as well as for "assistant is down".

### 5. Interview questions

**Q: Walk me through how tool calling works.**
> The model never runs anything. You send tool definitions (name, description, JSON Schema). The model replies with `tool_use` blocks naming a tool and its arguments. Your code runs the tool and sends back `tool_result` blocks with matching IDs, and the model continues. An agent is this loop, run until the model stops asking for tools.

**Q: How do you make tool arguments reliable?**
> Strict mode: `strict: true` with `additionalProperties: false`, so the API guarantees the input matches the schema. Then validate business rules in the tool itself (does this run ID exist?) and return a clear error the model can act on.

**Q: A tool fails. What should happen?**
> Return a `tool_result` with `is_error: true` and a message that says what kind of failure it is: transient (retry), not found (tell the user), or permission (stop). Never drop the result or crash the loop. I measure recovery with fault injection: the same tasks with every tool failing once.

**Q: How do you keep an agent from running up a bill?**
> Bound the loop (max turns), budget cost per task, alert on tasks that hit the cap, and keep tool output small, because each turn re-sends the history. Parallel tool calls also reduce turns.

**Q: When would you give an assistant write access?**
> After the read-only version has measured accuracy and user trust. Then add writes one at a time, behind explicit user confirmation, with scoped credentials, idempotency keys and an audit log. Destructive actions stay human-approved.

**Q: Framework or hand-written loop?**
> Start with the SDK's tool runner or a 40-line loop. Reach for a framework when you need what it actually provides, such as durable state, multi-agent handoffs or human-in-the-loop checkpoints, and accept that it adds an abstraction you must debug through.
