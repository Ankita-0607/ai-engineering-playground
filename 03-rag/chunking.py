"""Chunking strategies.

Retrieval quality is decided before any embedding is computed: if the fact a
question needs is split across two chunks, or buried in a chunk about five
other things, no retriever can rank it well.

    fixed    - sliding windows of N words with overlap. Ignores document structure.
               Two sizes, so "structure" and "chunk size" can be compared separately.
    heading  - one chunk per markdown section, prefixed with "Doc > Section" so the
               chunk carries its own context. Long sections are split further.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from common.data import Doc


@dataclass(frozen=True)
class Chunk:
    chunk_id: str
    doc_id: str
    context: str  # breadcrumb, e.g. "Billing and Invoices > Refunds" ("" for fixed chunks)
    text: str  # the raw document text of this chunk

    @property
    def indexed_text(self) -> str:
        """What retrievers see: breadcrumb + text."""
        return f"{self.context}\n{self.text}" if self.context else self.text


def _windows(words: list[str], size: int, overlap: int) -> list[list[str]]:
    if len(words) <= size:
        return [words]
    step = max(1, size - overlap)
    out = []
    for start in range(0, len(words), step):
        out.append(words[start : start + size])
        if start + size >= len(words):
            break
    return out


def _tokens(text: str) -> list[str]:
    """Words with their trailing whitespace, so joining a window restores the exact text."""
    return re.findall(r"\S+\s*", text)


def fixed_chunks(docs: list[Doc], size: int = 120, overlap: int = 30) -> list[Chunk]:
    chunks = []
    for doc in docs:
        for i, win in enumerate(_windows(_tokens(doc.text), size, overlap)):
            chunks.append(Chunk(f"{doc.doc_id}#f{i}", doc.doc_id, "", "".join(win).strip()))
    return chunks


def heading_chunks(docs: list[Doc], max_words: int = 220, overlap: int = 40) -> list[Chunk]:
    chunks = []
    for doc in docs:
        parents: dict[int, str] = {}
        for i, section in enumerate(re.split(r"\n(?=#{2,3} )", doc.text)):
            first = section.splitlines()[0]
            level = len(first) - len(first.lstrip("#")) if first.startswith("#") else 1
            heading = first.lstrip("# ").strip()
            parents = {lvl: h for lvl, h in parents.items() if lvl < level}
            parents[level] = heading
            crumb = " > ".join([doc.title] + [parents[lvl] for lvl in sorted(parents) if lvl > 1])
            for j, piece in enumerate(_windows(_tokens(section.strip()), max_words, overlap)):
                chunks.append(Chunk(f"{doc.doc_id}#h{i}.{j}", doc.doc_id, crumb, "".join(piece).strip()))
    return chunks


CHUNKERS = {
    "fixed-120": lambda docs: fixed_chunks(docs, size=120, overlap=30),
    "fixed-40": lambda docs: fixed_chunks(docs, size=40, overlap=10),  # size-matched to heading chunks
    "heading": heading_chunks,
}
