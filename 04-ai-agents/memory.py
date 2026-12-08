"""Long-term memory: notes that outlive one task.

Short-term memory is the conversation itself: everything in `messages` is what
the model "remembers" during one task, and it is gone when the task ends.
Long-term memory is a store the agent writes to and searches across tasks.
Production systems use a vector database; this one uses Project 3's BM25 over
the notes, which is enough at this size and has no index to keep in sync.

The risk that comes with it is staleness: a note is a snapshot. The tool
description says so, and the agent is told to re-check live account data.
"""

from __future__ import annotations

import json
import threading
from datetime import UTC, datetime
from pathlib import Path

import _paths  # noqa: F401  (puts Project 3 on sys.path)
from chunking import Chunk
from retrieval import BM25

MEMORY_TOOLS: list[dict] = [
    {
        "name": "recall",
        "description": "Search your long-term notes from earlier tasks. Notes are snapshots: use them for "
        "policies, prices and limits, but re-check live account data (usage, runs, invoices) with the ops tools.",
        "input_schema": {
            "type": "object",
            "properties": {"query": {"type": "string", "description": "Keywords to search your notes for."}},
            "required": ["query"],
            "additionalProperties": False,
        },
    },
    {
        "name": "save_note",
        "description": "Save a durable fact for future tasks, e.g. a price, limit or policy with its source doc. "
        "Do not save account data that changes (usage, run status, invoices).",
        "input_schema": {
            "type": "object",
            "properties": {
                "topic": {"type": "string", "description": "Short topic, e.g. 'Pro overage price'."},
                "text": {"type": "string", "description": "The fact, with numbers and the source doc."},
            },
            "required": ["topic", "text"],
            "additionalProperties": False,
        },
    },
]


class LongTermMemory:
    def __init__(self, path: str | Path | None = None):
        self.path = Path(path) if path else None
        self.notes: list[dict] = []
        self._lock = threading.Lock()
        if self.path and self.path.exists():
            self.notes = json.loads(self.path.read_text())

    def save_note(self, topic: str, text: str) -> dict:
        note = {"id": f"note_{len(self.notes) + 1}", "topic": topic, "text": text, "saved_at": _now()}
        with self._lock:
            self.notes.append(note)
            if self.path:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                self.path.write_text(json.dumps(self.notes, indent=2))
        return {"saved": note["id"]}

    def recall(self, query: str, k: int = 3) -> list[dict]:
        with self._lock:
            notes = list(self.notes)
        if not notes:
            return []
        chunks = [Chunk(n["id"], "memory", n["topic"], n["text"]) for n in notes]
        by_id = {n["id"]: n for n in notes}
        return [by_id[c.chunk_id] for c, score in BM25(chunks).search(query, k) if score > 0]


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")
