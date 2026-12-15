"""The Nimbus ops tools and DocsQA as an MCP server.

    python 05-agent-frameworks/mcp_server.py        # serves over stdio

MCP (Model Context Protocol) standardizes the tool side: a server publishes
tools with JSON schemas, and any MCP client (Claude Code, Claude Desktop, an
IDE, or our own agent in mcp_agent.py) can list and call them. You write the
tools once instead of once per framework.

To use it from Claude Code, add to `.mcp.json`:

    {"mcpServers": {"nimbus": {"command": "python", "args": ["05-agent-frameworks/mcp_server.py"]}}}

`docs_qa` makes its own model call (Project 3's grounded answerer). That cost
is logged by the server process (.runs/p5_mcp_server.jsonl), not by the client:
a tool that spends money on the server side is invisible to the caller's
cost tracking unless you report it back.
"""

from __future__ import annotations

import _p5_paths  # noqa: F401
from agent_tools import search_docs
from chunking import heading_chunks
from docsqa import answer_question
from eval_retrieval import build_retrievers
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from ops_backend import NotFoundError, OpsBackend, TransientToolError

from common import LLM, load_corpus


def _expected_errors(fn, *args):
    """Turn the backend's expected failures into ToolErrors, which MCP returns to the
    client with their message ("not found", "transient, retry"). Any other exception
    comes back as a generic "Error executing tool", which gives the model nothing to act on."""
    try:
        return fn(*args)
    except NotFoundError as exc:
        raise ToolError(f"Not found: {exc}") from exc
    except TransientToolError as exc:
        raise ToolError(str(exc)) from exc


def build_server(backend: OpsBackend | None = None, llm: LLM | None = None) -> MCPServer:
    backend = backend or OpsBackend()
    server = MCPServer("nimbus-ops", instructions="Read-only Nimbus Cloud account data and product docs.")
    state = {"llm": llm}

    @server.tool()
    def get_account(workspace_id: str) -> dict:
        """Get a workspace's plan, region, member count and limit, runs used this month vs included runs,
        concurrent runs active vs limit, and spend cap."""
        return _expected_errors(backend.get_account, workspace_id)

    @server.tool()
    def get_run(run_id: str) -> dict:
        """Get one run by ID (run_...): job, status, duration, start time, error and log tail."""
        return _expected_errors(backend.get_run, run_id)

    @server.tool()
    def list_runs(workspace_id: str, job: str | None = None, status: str | None = None) -> list[dict]:
        """List a workspace's recent runs, optionally filtered by job name and/or status
        (SUCCEEDED, FAILED, TIMED_OUT, QUEUED, REJECTED)."""
        return _expected_errors(backend.list_runs, workspace_id, job, status)

    @server.tool()
    def list_invoices(workspace_id: str) -> list[dict]:
        """List a workspace's invoices: ID, date, amount, description, status."""
        return _expected_errors(backend.list_invoices, workspace_id)

    @server.tool()
    def get_status() -> dict:
        """Get the Nimbus platform status page: overall status and open incidents with their region."""
        return _expected_errors(backend.get_status)

    @server.tool(name="search_docs")
    def search_docs_tool(query: str) -> list[dict]:
        """Search the Nimbus product docs (plans, prices, limits, billing and refund policy, troubleshooting,
        support, security). Returns the best-matching doc sections. Use it for any policy, price, limit or fix."""
        return search_docs(query)

    @server.tool()
    def docs_qa(question: str) -> dict:
        """Answer a question about Nimbus Cloud from the product docs, with citations (Project 3's DocsQA:
        heading chunks + BM25, k=5, answered by the fast model tier)."""
        if state["llm"] is None:
            state["llm"] = LLM(log_name="p5_mcp_server")
        retriever = build_retrievers(heading_chunks(load_corpus()))["bm25"]
        res = answer_question(state["llm"], retriever, question, k=5, model="fast")
        return {
            "answerable": res.answer.answerable,
            "answer": res.answer.answer,
            "sources": [c.context for c in res.cited_chunks],
        }

    return server


if __name__ == "__main__":
    build_server().run("stdio")
