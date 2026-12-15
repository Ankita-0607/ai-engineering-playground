"""Golden sets: load them, and check them before trusting any score built on them.

A golden set rots quietly: a doc is edited and an evidence quote no longer
exists, two questions get the same ID, an answerable question loses its
expected facts. `validate_golden` catches those offline, in CI, before a
single model call is paid for.

Growing the set: every production failure that a user or reviewer reports
becomes a new row (question, the evidence quote that answers it, the facts a
correct answer must contain), and is validated the same way.
"""

from __future__ import annotations

import json
from pathlib import Path

import _p6_paths  # noqa: F401
from eval_retrieval import load_golden

from common import load_corpus

HERE = Path(__file__).resolve().parent


def load_jsonl(path: Path) -> list[dict]:
    with path.open() as f:
        return [json.loads(line) for line in f if line.strip()]


def validate_golden(golden: list[dict] | None = None, corpus: list | None = None) -> list[str]:
    """Returns a list of problems; empty means the set is usable."""
    golden = golden if golden is not None else load_golden()
    text = "\n".join(d.text for d in (corpus if corpus is not None else load_corpus()))
    problems, seen = [], set()
    for q in golden:
        qid = q.get("id", "?")
        if qid in seen:
            problems.append(f"{qid}: duplicate id")
        seen.add(qid)
        if not q.get("question", "").strip():
            problems.append(f"{qid}: empty question")
        if q.get("answerable"):
            if not q.get("evidence"):
                problems.append(f"{qid}: answerable but no evidence")
            if not q.get("expect") or not all(q["expect"]):
                problems.append(f"{qid}: answerable but no expected facts")
            for e in q.get("evidence", []):
                if e not in text:
                    problems.append(f"{qid}: evidence not found in the docs: {e!r}")
        elif q.get("evidence") or q.get("expect"):
            problems.append(f"{qid}: unanswerable but has evidence or expected facts")
    return problems


if __name__ == "__main__":
    import sys

    found = validate_golden()
    print("\n".join(found) or f"Golden set OK: {len(load_golden())} questions")
    sys.exit(1 if found else 0)
