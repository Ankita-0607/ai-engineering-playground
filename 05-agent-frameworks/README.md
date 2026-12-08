# Project 5: Agent Frameworks — One Task, Three Ways

> **Status:** ✅ code complete, offline tests passing · live results measured (`make p5`, 10 tasks × 4 implementations, fast tier, effort `low`)

**Question this project answers:** *what does an agent framework give you, and what does it cost you, compared with the loop you wrote yourself?*

Project 4's research agent (plan, then a tool loop over the ops tools and docs search) is rebuilt three times: as a **LangGraph** graph, on the **OpenAI Agents SDK** running Claude, and with its tools moved behind an **MCP** server. All four versions use the same prompts, planner, tools, model tier and effort, and are graded on the same 10 research tasks, so any difference comes from the framework.

## Concepts

| Concept | Where it lives | Key idea |
|---|---|---|
| **Graph state** | `lg_agent.py` → `ResearchState` | Nodes return partial updates; LangGraph merges them (lists are appended through `operator.add` reducers). The loop becomes edges: `plan → agent ⇄ tools → review`. |
| **Checkpointing** | `build_graph(checkpointer=…)` | Every super-step is saved under a `thread_id`. `graph.get_state(config)` shows where a run is and what comes next. This replaces Project 4's hand-written `AgentState.save/load`. |
| **Human-in-the-loop** | `review` node → `interrupt()` | The run pauses mid-graph and the state is checkpointed. `graph.invoke(Command(resume="approved"), config)` continues it (tested with the in-memory checkpointer; a persistent one such as SQLite or Postgres lets another process resume it). |
| **Model adapter** | `oai_agent.py` → `ClaudeModel` | The Agents SDK speaks OpenAI's Responses item format. Rather than use a compatibility shim, we implement the SDK's `Model` interface on top of `common.LLM`, so cost tracking stays in one place. |
| **Guardrails** | `oai_agent.py` → `read_only` | An input guardrail (a regex, no model call) refuses write requests ("delete…", "refund…"). It is blocking, so the first model call is never made when it trips (tested). |
| **MCP server** | `mcp_server.py` | The ops tools, docs search and Project 3's DocsQA are published once over the Model Context Protocol. Any MCP client can list and call them: Claude Code, Claude Desktop, an IDE, or our agent. |
| **MCP client** | `mcp_agent.py` → `McpToolbox` | Has the same interface as Project 4's `Toolbox`, so `run_agent` runs **unchanged** with every tool call going to a stdio subprocess. |

## Architecture

```
                         Project 4's prompts + planner (make_plan) + tools — shared by all four
                                                    │
 ┌─────────────┬────────────────────────────────────┼─────────────────────────────┬──────────────────────────────┐
 scratch        langgraph                           openai-agents                 mcp
 run_agent      StateGraph:                         Agent + Runner                run_agent (unchanged)
 (Project 4)    plan ─► agent ⇄ tools ─► review     ClaudeModel adapter:          McpToolbox ──stdio──► mcp_server.py
                       │ interrupt() for approval     SDK items ⇄ Claude blocks      (subprocess per task)  get_account …
                       InMemorySaver checkpoints     read_only input guardrail                              search_docs, docs_qa
 └─────────────┴──────────────────────── every model call goes through common.LLM ─┴──────────────────────────────┘
```

## Run it

```bash
make p5                                                                    # 4 implementations x 10 tasks + framework costs
python 05-agent-frameworks/run_frameworks.py --configs langgraph --limit 2 # quick, cheap smoke run
python 05-agent-frameworks/mcp_server.py                                   # serve the tools over stdio for any MCP client
pytest 05-agent-frameworks                                                 # offline tests, no API key
```

To use the server from Claude Code, add it to `.mcp.json`:

```json
{"mcpServers": {"nimbus": {"command": "python", "args": ["05-agent-frameworks/mcp_server.py"]}}}
```

The frameworks are an optional extra (`pip install -e ".[frameworks]"`, included in `make install`), pinned at openai-agents 0.26.2, langgraph 1.2.25 and mcp 2.3.0.

## Results

Measured with `make p5`: 4 implementations × the 10 Project 4 research tasks, fast tier (Haiku 5.5), effort `low`, 4 tasks in parallel. 0 errors, no run hit the step limit, and the guardrail refused none of the tasks. Spend for the main run: **$0.06**. "LLM calls" includes the planning call. MCP latency includes starting the server subprocess and connecting (0.69 s on average per task).

| Implementation | Task success | Avg LLM calls | Avg tool calls | $ / 1K tasks | p50 s | p95 s |
|---|---|---|---|---|---|---|
| scratch (Project 4) | 100% | 4.2 | 5.5 | $1.58 | 11.27 | 12.13 |
| langgraph | 90% | 4.0 | 6.1 | $1.58 | 11.29 | 14.17 |
| openai-agents | 90% | 4.2 | 5.9 | $1.61 | 11.02 | 14.43 |
| mcp | 90% | 3.9 | 5.8 | $1.48 | 8.62 | 11.77 |

**What each one costs before the first model call** (measured by `run_frameworks.py`):

| Implementation | Code lines | New dependencies | Import time |
|---|---|---|---|
| scratch | 78 (`AgentState`, `block_to_dict`, `run_agent`) | 0 | 0.14 s |
| langgraph | 90 (`lg_agent.py`) | 26 (incl. `langchain-core`, `langsmith`, `httpx`, `requests`) | 0.61 s |
| openai-agents | 160 (`oai_agent.py`; 86 of them are the Claude adapter) | 21 (incl. `openai`, `mcp`, `starlette`, `uvicorn`) | 0.88 s |
| mcp | 132 (79 client + 53 server) | 13 (incl. `starlette`, `uvicorn`, `jsonschema`) | 0.67 s |

"Code lines" excludes blank lines, comments and docstrings. "New dependencies" are installed packages (on Linux, no extras) that the project's base install did not already have. Import time is the median of 5 fresh interpreters importing the implementation module; the Anthropic SDK loads lazily and is excluded from all four.

**Follow-up on R06** (`results/r06_repeats.json`, $0.03): the three framework misses were all R06, Project 4's ambiguous seat-pricing question. So I ran R06 five more times on each implementation. It passed **1/5 (scratch), 2/5 (langgraph), 1/5 (openai-agents) and 2/5 (mcp)**: 6 of 20 overall. Most misses priced all 7 seats at $70 and/or treated "Pro: up to 20 members" as a hard cap and pointed to Enterprise; one priced only the 2 seats under the cap. The expected answer is 5 extra seats at $50. These are the same readings Project 4's team runs produced. The scratch agent's pass in the main run was luck, and Project 4's single Haiku agent run on R06 should be read the same way.

**What the numbers say** (n = 10 per implementation, so one task is 10 points):
- **The framework did not change the outcome.** Apart from R06, every implementation solved every task. On R06 they were indistinguishable over 5 repeats (1–2 of 5 each). With the same prompts, tools and model, the framework is plumbing, and the model's behaviour is what you measure.
- **Nor did it change cost.** $1.48–$1.61 per 1K tasks and 3.9–4.2 model calls per task. That spread is within one run's noise: the call counts differ by fewer than 4 calls out of about 40 per implementation.
- **Latency was set by the model, not the framework.** The p50s for scratch, LangGraph and the Agents SDK were within 0.3 s of each other (11.0–11.3 s). MCP's p50 was lower (8.6 s) even though it pays 0.69 s per task to start the server, so the gap is run-to-run variation in model latency, not a speed-up. Framework overhead per step is negligible next to a 2 s model call.
- **The cost of a framework is code and dependencies, not tokens.** LangGraph added 26 packages for 12 more lines of code than the scratch loop. The Agents SDK needed twice the code of the scratch loop because it does not speak Claude's message format, and more than half of that code is the adapter. MCP added a process boundary and 13 packages, and in exchange the tools now work in any MCP client without changes.

### What I had to get right (found while building it; all but the tracing default are covered by a test)
- **Agents SDK + Claude:** Claude's thinking blocks have no Responses-API equivalent and must go back to the API unchanged. The adapter keeps each turn's original content blocks and replays them, rather than rebuilding the turn from SDK items.
- **Agents SDK defaults:** input guardrails run *in parallel* with the first model call, so a tripped guardrail still pays for that call. Use `run_in_parallel=False`. Tracing exports to OpenAI's servers by default. We turn it off (`set_tracing_disabled(True)`).
- **MCP errors:** an ordinary exception in a tool reaches the client as "Error executing tool X", which gives the model nothing to act on. Raise `ToolError` with a useful message ("Not found: run 'nope' not found").
- **MCP schemas:** schemas are generated from Python signatures, so optional arguments are not `required` and there is no `additionalProperties: false`. That rules out strict tool use; the scratch and SDK versions use strict schemas.
- **MCP client lifecycle:** the client's anyio cancel scopes must be entered and exited in the same task. A sync agent loop calling into it from different tasks crashed on close. One long-lived task now owns the connection and serves calls from a queue.

---

## Manager's Lens

### 1. Decisions and trade-offs
| Decision | Options | Choice | Why (measured) |
|---|---|---|---|
| Framework for a single tool-using agent | Scratch / LangGraph / OpenAI Agents SDK | **Scratch (or the Anthropic SDK's Tool Runner)** | Same success, cost and latency on all four. Scratch: 78 lines, 0 new dependencies, 0.14 s import |
| When to adopt LangGraph | — | **When you need durable pause/resume or branching** | It gives checkpointing, `interrupt()` and inspectable state for 12 more lines; it costs 26 dependencies (including LangSmith) |
| OpenAI Agents SDK with Claude | Adapter / compatibility shim / don't | **Don't, unless the org is already standardised on it** | Needed an 86-line adapter for thinking blocks and tool results; tracing and guardrail defaults had to be changed |
| Expose tools over MCP | In-process / MCP server | **MCP for tools shared across clients or teams** | 0.69 s per session to start the server, no measurable per-call cost, and the same server works in Claude Code and Desktop. It loses strict schemas unless you write them yourself |
| Where cost is tracked | Framework / one client wrapper | **One wrapper (`common.LLM`) under every framework** | That is what made this comparison possible. A server-side tool that calls a model (`docs_qa`) is invisible to the caller's costs unless it reports them |

### 2. What I'd measure and report
- **Quality:** task success on a frozen set, per implementation, with repeats on the flaky tasks (here R06 needed 5 repeats to show it was a model issue, not a framework one).
- **Cost:** $ per task and model calls per task. A framework that adds hidden calls (a guardrail or summariser model) shows up here.
- **Latency:** p50/p95 per task, plus one-off costs (import time, server start), which matter for serverless cold starts.
- **Engineering cost:** lines you own, dependency count and the CVE surface it brings, and the time to upgrade when the framework changes (the MCP SDK renamed `FastMCP` to `MCPServer` in 2.x).

### 3. Risks and mitigations
| Risk | Likelihood | Impact | Mitigation |
|---|---|---|---|
| Framework default leaks data (tracing to a vendor) | Medium | High | Review defaults before adoption; turn telemetry off in code, not via env vars someone can forget |
| Framework upgrade breaks the agent | High (fast-moving APIs) | Medium | Pin versions; keep the agent logic (prompts, tools, grading) framework-independent, as here |
| Adapter drops provider features (thinking, caching, strict tools) | Medium | Medium | Test the adapter round trip; prefer frameworks that support the provider natively |
| Guardrail runs after the money is spent | Medium | Low–Medium | Make cheap guardrails blocking; test that a tripped guardrail makes zero model calls |
| An MCP server becomes an unreviewed tool surface | Medium | High | Treat MCP tools like an API: auth, least privilege, read-only by default, audit logs (Project 8) |

### 4. Team and skills
A framework does not remove the need to understand the loop: every bug found here (thinking replay, guardrail ordering, cancel scopes, error messages) needed someone who knew what the loop does underneath. Have the team build one agent from scratch before standardising on a framework. Pick a framework for the features you will use (durable state, human approval, multi-agent hand-offs), not for the first demo.

### 5. Interview questions

**Q: Should we use an agent framework?**
> Decide on the features you need, not on productivity claims. Here the same agent on LangGraph, the OpenAI Agents SDK and MCP matched the hand-written loop on success (9–10/10), cost ($1.48–$1.61 per 1K tasks) and latency. What differed was code you own and dependencies: 78 lines and 0 new packages from scratch vs 90 lines and 26 packages for LangGraph. Adopt one when you need durable checkpoints, human approval steps or multi-agent hand-offs, and you'd rather not build them.

**Q: What is MCP and when does it pay off?**
> A standard protocol for publishing tools (and resources and prompts) to any model client. You write the tools once and Claude Code, Desktop, IDEs and your own agents can all use them. Here the agent ran unchanged over it, at the cost of about 0.7 s to start a server per session. It pays off when several clients or teams need the same tools. For one agent in one process, a function call is simpler.

**Q: How do you compare frameworks fairly?**
> Hold everything else fixed: prompts, tools, model, effort, tasks and grader. Route every model call through one tracked client so costs are comparable. Repeat the flaky tasks. Here the only failures were on one ambiguous task, and 5 repeats each showed every implementation passing it 1–2 times in 5. Without repeats, one framework would have looked 10 points better by luck.

**Q: What's the hidden cost of a framework?**
> Its defaults and its abstractions. The Agents SDK sent traces to OpenAI and ran guardrails in parallel with the paid model call unless told otherwise. MCP turned exceptions into generic errors and gave up strict schemas. With Claude, a non-native framework also needs an adapter that preserves thinking blocks. None of this shows up in a demo; all of it shows up in production.
