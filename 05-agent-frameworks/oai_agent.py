"""Project 4's agent on the OpenAI Agents SDK, running Claude.

The SDK speaks OpenAI's Responses API item format. To run Claude without an
OpenAI-compatible shim (and keep every call in common.LLM, where cost is
tracked), we implement the SDK's documented extension point: a `Model` whose
`get_response` translates SDK items to Claude messages and back. That adapter
is the price of using this framework with Claude, and it is not free:

- Claude's thinking blocks have no Responses-API equivalent. They must go back
  to the API unchanged, so the adapter keeps each turn's original content
  blocks and replays them instead of rebuilding the turn from SDK items.
- Tool errors become plain strings: the SDK's function tools have no
  `is_error` flag, so the adapter marks them in the text.

What the SDK gives in return: an agent definition with instructions and
tools, a managed run loop with `max_turns`, guardrails, handoffs between
agents, sessions and tracing (disabled here: by default it exports traces to
OpenAI).
"""

from __future__ import annotations

import asyncio
import itertools
import json
import re
from typing import Any

import _p5_paths  # noqa: F401
from agent import MEMORY_RULES, SYSTEM, block_to_dict, make_plan
from agent_tools import Toolbox
from agents import (
    Agent,
    FunctionTool,
    GuardrailFunctionOutput,
    InputGuardrailTripwireTriggered,
    MaxTurnsExceeded,
    ModelResponse,
    RunConfig,
    Runner,
    Usage,
    input_guardrail,
    set_tracing_disabled,
)
from agents.models.interface import Model
from openai.types.responses import ResponseFunctionToolCall, ResponseOutputMessage, ResponseOutputText

from common import LLM

# The SDK exports traces to OpenAI by default. Nothing here should leave the process that way.
set_tracing_disabled(True)


class ClaudeModel(Model):
    """Runs an Agents SDK agent on Claude via common.LLM. One instance per run."""

    def __init__(self, llm: LLM, model: str = "fast", effort: str | None = "low"):
        self.llm, self.model, self.effort = llm, model, effort
        self._turns: dict[str, int] = {}  # SDK item id -> turn number
        self._blocks: dict[int, list[dict]] = {}  # turn number -> Claude's original content blocks
        self._ids = itertools.count(1)

    # --- SDK items -> Claude messages ---------------------------------------
    def to_messages(self, items: str | list[Any]) -> list[dict]:
        if isinstance(items, str):
            return [{"role": "user", "content": items}]
        messages: list[dict] = []
        replayed: set[int] = set()

        def add(role: str, blocks: list[dict]) -> None:
            if messages and messages[-1]["role"] == role:
                messages[-1]["content"] += blocks
            else:
                messages.append({"role": role, "content": list(blocks)})

        for item in items:
            item = item if isinstance(item, dict) else item.model_dump(exclude_none=True)
            kind, role = item.get("type", "message"), item.get("role")
            turn = self._turns.get(item.get("id") or item.get("call_id") or "")
            if turn is not None and kind in ("message", "function_call"):
                if turn not in replayed:  # replay Claude's turn exactly once, thinking blocks included
                    replayed.add(turn)
                    add("assistant", self._blocks[turn])
            elif kind == "function_call":
                args = json.loads(item["arguments"] or "{}")
                add("assistant", [{"type": "tool_use", "id": item["call_id"], "name": item["name"], "input": args}])
            elif kind == "function_call_output":
                add("user", [{"type": "tool_result", "tool_use_id": item["call_id"], "content": str(item["output"])}])
            elif role in ("user", "assistant", "system", "developer"):
                content = item["content"]
                text = content if isinstance(content, str) else "".join(p.get("text", "") for p in content)
                add("assistant" if role == "assistant" else "user", [{"type": "text", "text": text}])
        return messages

    # --- Claude response -> SDK items ---------------------------------------
    def to_items(self, content: list[dict]) -> list[Any]:
        turn = next(self._ids)
        self._blocks[turn] = content
        out: list[Any] = []
        text = "".join(b.get("text", "") for b in content if b.get("type") == "text")
        if text:
            msg_id = f"msg_{turn}"
            self._turns[msg_id] = turn
            out.append(
                ResponseOutputMessage(
                    id=msg_id,
                    type="message",
                    role="assistant",
                    status="completed",
                    content=[ResponseOutputText(type="output_text", text=text, annotations=[])],
                )
            )
        for b in content:
            if b.get("type") == "tool_use":
                self._turns[b["id"]] = turn
                out.append(
                    ResponseFunctionToolCall(
                        type="function_call", id=b["id"], call_id=b["id"], name=b["name"],
                        arguments=json.dumps(b["input"]), status="completed",
                    )
                )  # fmt: skip
        return out

    async def get_response(self, system_instructions, input, model_settings, tools, output_schema, handoffs,
                           tracing, **kwargs) -> ModelResponse:  # fmt: skip
        claude_tools = [
            {"name": t.name, "description": t.description, "input_schema": t.params_json_schema, "strict": True}
            for t in tools
            if isinstance(t, FunctionTool)
        ]
        res = await asyncio.to_thread(
            self.llm.complete,
            self.to_messages(input),
            system=system_instructions,
            model=self.model,
            max_tokens=4096,
            effort=self.effort,
            tools=claude_tools,
            tag=f"openai-agents:{self.model}",
        )
        r = res.record
        usage = Usage(requests=1, input_tokens=r.input_tokens, output_tokens=r.output_tokens,
                      total_tokens=r.input_tokens + r.output_tokens)  # fmt: skip
        return ModelResponse(output=self.to_items([block_to_dict(b) for b in res.response.content]), usage=usage,
                             response_id=None)  # fmt: skip

    async def stream_response(self, *args, **kwargs):
        raise NotImplementedError("streaming is not used in this project")
        yield  # pragma: no cover  (makes this an async generator, as the interface requires)


def function_tools(toolbox: Toolbox) -> list[FunctionTool]:
    """Project 4's tools as SDK FunctionTools. The Toolbox still runs them (timeouts, errors as results)."""

    def make(spec: dict) -> FunctionTool:
        async def invoke(ctx, args_json: str) -> str:
            call_id = getattr(ctx, "tool_call_id", None) or spec["name"]
            (outcome,) = await asyncio.to_thread(toolbox.run, [(call_id, spec["name"], json.loads(args_json or "{}"))])
            return f"ERROR: {outcome.content}" if outcome.is_error else outcome.content

        return FunctionTool(spec["name"], spec["description"], spec["input_schema"], invoke, strict_json_schema=True)

    return [make(t) for t in toolbox.tools]


# A guardrail that costs nothing: the research agent is read-only, so a request
# to change something is refused. By default the SDK runs input guardrails in
# parallel with the first model call (which is then paid for even when the
# guardrail trips); run_in_parallel=False makes it block that call instead.
WRITE_REQUEST = re.compile(
    r"^\s*(please\s+)?(delete|cancel|refund|issue a refund|downgrade|upgrade|remove|rotate|disable)\b", re.I | re.M
)


@input_guardrail(run_in_parallel=False)
async def read_only(ctx, agent, input) -> GuardrailFunctionOutput:
    text = input if isinstance(input, str) else json.dumps(input)
    hit = WRITE_REQUEST.search(text)
    return GuardrailFunctionOutput(output_info={"matched": hit.group(0) if hit else None}, tripwire_triggered=bool(hit))


def build_agent(llm: LLM, toolbox: Toolbox, model: str = "fast", effort: str | None = "low") -> Agent:
    return Agent(
        name="Nimbus research agent",
        instructions=SYSTEM + (MEMORY_RULES if toolbox.memory is not None else ""),
        tools=function_tools(toolbox),
        model=ClaudeModel(llm, model, effort),
        input_guardrails=[read_only],
    )


def run_openai_agents(
    llm: LLM, question: str, toolbox: Toolbox | None = None, model: str = "fast", effort="low", max_turns: int = 10
) -> dict:
    toolbox = toolbox or Toolbox()
    agent = build_agent(llm, toolbox, model, effort)
    tool_calls = 0
    refused = {"answer": "Refused: this agent can only read data.", "status": "refused", "steps": 0, "tool_calls": 0}
    if WRITE_REQUEST.search(question):  # same check as the SDK guardrail, but before the planning call
        return refused
    try:
        steps = make_plan(llm, question, model, effort)
        prompt = question + "\n\nYour plan (adapt it if the results call for it):\n"
        prompt += "\n".join(f"{i}. {s}" for i, s in enumerate(steps, start=1))
        result = Runner.run_sync(agent, prompt, max_turns=max_turns, run_config=RunConfig(tracing_disabled=True))
    except InputGuardrailTripwireTriggered:
        return refused
    except MaxTurnsExceeded:
        return {"answer": "", "status": "max_steps", "steps": max_turns, "tool_calls": tool_calls}
    tool_calls = sum(1 for i in result.new_items if getattr(i, "type", "") == "tool_call_item")
    return {
        "answer": str(result.final_output or ""),
        "status": "done",
        "steps": len(result.raw_responses),
        "tool_calls": tool_calls,
    }
