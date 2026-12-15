"""The research agent's toolbox: Project 2's ops tools + Project 3's retrieval + memory.

Reuse is the point. The agent does not get new capabilities in this project;
it gets the same tools, a planner, explicit state and memory. That keeps the
comparison honest: any difference between a workflow, an agent and a team of
agents comes from orchestration, not from better tools.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

import _paths  # noqa: F401  (puts Project 2 and 3 on sys.path)
from chunking import heading_chunks
from memory import MEMORY_TOOLS, LongTermMemory
from ops_backend import OpsBackend
from ops_tools import TOOLS as OPS_TOOLS
from ops_tools import ToolOutcome, execute
from retrieval import BM25

from common import load_corpus

# Project 3's best measured first stage: heading-aware chunks + BM25.
_CHUNKS = heading_chunks(load_corpus())
_BM25 = BM25(_CHUNKS)

SEARCH_DOCS_TOOL = {
    "name": "search_docs",
    "description": "Search the Nimbus product docs (plans, prices, limits, billing and refund policy, "
    "troubleshooting, support, security). Returns the best-matching doc sections. Use it for any policy, "
    "price, limit or fix; never answer those from memory.",
    "input_schema": {
        "type": "object",
        "properties": {"query": {"type": "string", "description": "Keywords to search for."}},
        "required": ["query"],
        "additionalProperties": False,
    },
}


def search_docs(query: str, k: int = 3) -> list[dict]:
    return [{"doc": c.doc_id, "section": c.context, "text": c.text} for c, s in _BM25.search(query, k) if s > 0]


@dataclass
class Toolbox:
    """Everything one task may touch. One instance per task, like Project 2's backend."""

    backend: OpsBackend = field(default_factory=OpsBackend)
    memory: LongTermMemory | None = None
    timeout_s: float = 10.0

    @property
    def tools(self) -> list[dict]:
        ops = [t for t in OPS_TOOLS if t["name"] != "search_docs"]  # replaced by Project 3 retrieval
        tools = ops + [SEARCH_DOCS_TOOL] + (MEMORY_TOOLS if self.memory is not None else [])
        return [{**t, "strict": True} for t in tools]

    @property
    def funcs(self) -> dict[str, Callable[..., object]]:
        b = self.backend
        funcs: dict[str, Callable[..., object]] = {
            "get_account": b.get_account,
            "get_run": b.get_run,
            "list_runs": b.list_runs,
            "list_invoices": b.list_invoices,
            "get_status": b.get_status,
            "search_docs": search_docs,
        }
        if self.memory is not None:
            funcs |= {"save_note": self.memory.save_note, "recall": self.memory.recall}
        return funcs

    def run(self, calls: list[tuple[str, str, dict]]) -> list[ToolOutcome]:
        """Run tool calls concurrently with timeouts; errors come back as results (Project 2)."""
        return execute(calls, self.funcs, self.timeout_s)
