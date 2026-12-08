"""Project 4's agent, unchanged, using tools served over MCP.

`McpToolbox` has the same interface as Project 4's `Toolbox` (`tools`, `run`,
`memory`), but every tool call goes to an MCP server: by default a subprocess
running mcp_server.py over stdio. So `run_agent` from Project 4 runs as is,
and the only thing this measures is what moving tools behind a protocol costs.

The MCP client is async; the agent loop is not. A private event loop on a
background thread bridges the two.
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import json
import os
import sys
import threading
import time
from pathlib import Path

import _p5_paths  # noqa: F401
from agent import run_agent
from mcp import Client, StdioServerParameters
from ops_tools import ToolOutcome

from common import LLM

SERVER = Path(__file__).resolve().parent / "mcp_server.py"
# The tools Project 4's agent uses. docs_qa is also served, but it makes its own
# model call on the server side, so it is left out of the comparison.
AGENT_TOOLS = ["get_account", "get_run", "list_runs", "list_invoices", "get_status", "search_docs"]


class McpToolbox:
    memory = None  # no long-term memory tools over MCP in this project

    def __init__(self, server=None, tool_names: list[str] | None = AGENT_TOOLS, timeout_s: float = 10.0):
        """`server`: an MCPServer instance (in-process, for tests) or None to launch mcp_server.py over stdio."""
        self.timeout_s = timeout_s
        self._target = server or StdioServerParameters(command=sys.executable, args=[str(SERVER)], env=dict(os.environ))
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._loop.run_forever, daemon=True)
        self._thread.start()
        self._ready: concurrent.futures.Future = concurrent.futures.Future()
        # The client's anyio cancel scopes must be entered and exited in the same task,
        # so one long-lived task owns the connection and serves calls sent to it.
        self._owner = asyncio.run_coroutine_threadsafe(self._serve(), self._loop)
        start = time.perf_counter()
        listed = self._ready.result(timeout=60)
        self.connect_s = time.perf_counter() - start
        self.tools = [
            # MCP schemas are generated from Python signatures: optional arguments are not
            # "required" and there is no additionalProperties: false, so strict mode can't be used.
            {"name": t.name, "description": t.description or "", "input_schema": t.input_schema}
            for t in listed
            if tool_names is None or t.name in tool_names
        ]

    async def _serve(self) -> None:
        self._queue: asyncio.Queue = asyncio.Queue()
        try:
            async with Client(self._target) as client:
                self._ready.set_result((await client.list_tools()).tools)
                while (job := await self._queue.get()) is not None:
                    calls, fut = job
                    fut.set_result(await asyncio.gather(*(self._one(client, *c) for c in calls)))
        except BaseException as exc:
            if not self._ready.done():
                self._ready.set_exception(exc)
            raise

    async def _one(self, client, tid: str, name: str, args: dict) -> ToolOutcome:
        try:
            res = await client.call_tool(name, args, read_timeout_seconds=self.timeout_s)
        except Exception as exc:  # timeout, protocol or transport failure: report it, don't crash the loop
            return ToolOutcome(tid, name, args, f"{type(exc).__name__}: {exc}", True)
        text = "\n".join(getattr(c, "text", "") for c in res.content)
        if res.structured_content is not None and not res.is_error:
            text = json.dumps(res.structured_content)
        return ToolOutcome(tid, name, args, text, bool(res.is_error))

    def run(self, calls: list[tuple[str, str, dict]]) -> list[ToolOutcome]:
        """Runs the calls in parallel on the server; results come back in call order."""
        fut: concurrent.futures.Future = concurrent.futures.Future()
        self._loop.call_soon_threadsafe(self._queue.put_nowait, (calls, fut))
        return fut.result()

    def close(self) -> None:
        try:
            self._loop.call_soon_threadsafe(self._queue.put_nowait, None)
            self._owner.result(timeout=10)
        finally:
            self._loop.call_soon_threadsafe(self._loop.stop)
            self._thread.join(timeout=5)


def run_mcp(llm: LLM, question: str, model: str = "fast", effort="low", server=None) -> dict:
    toolbox = McpToolbox(server)
    try:
        st = run_agent(llm, question, toolbox, model=model, effort=effort)
    finally:
        toolbox.close()
    return {
        "answer": st.answer,
        "status": st.status,
        "steps": st.steps,
        "tool_calls": len(st.tool_calls),
        "connect_s": round(toolbox.connect_s, 3),
    }
