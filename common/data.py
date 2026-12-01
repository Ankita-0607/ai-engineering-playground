"""Loaders for the shared dataset in /data."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from common.config import DATA_DIR


@dataclass(frozen=True)
class Doc:
    doc_id: str  # file stem, e.g. "billing"
    title: str  # first markdown heading
    text: str


@dataclass(frozen=True)
class Ticket:
    ticket_id: str
    subject: str
    body: str
    category: str
    priority: str
    sentiment: str


def load_corpus(corpus_dir: Path | None = None) -> list[Doc]:
    corpus_dir = corpus_dir or DATA_DIR / "corpus"
    docs = []
    for path in sorted(corpus_dir.glob("*.md")):
        text = path.read_text()
        title = next((ln.lstrip("# ").strip() for ln in text.splitlines() if ln.startswith("# ")), path.stem)
        docs.append(Doc(doc_id=path.stem, title=title, text=text))
    return docs


def load_tickets(path: Path | None = None) -> list[Ticket]:
    path = path or DATA_DIR / "tickets.jsonl"
    with path.open() as f:
        return [Ticket(**json.loads(line)) for line in f if line.strip()]
