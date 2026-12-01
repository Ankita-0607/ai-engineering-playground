"""Context management: fitting a long conversation into a token budget.

Long support threads (or agent histories) eventually exceed what you want to pay
for - or what fits. The three standard strategies, in order of sophistication:

1. Truncate      - keep the newest N messages. Cheap; loses the original problem.
2. Head + tail   - keep the first message (the problem statement) and the newest
                   messages, drop the middle with a visible marker. Implemented below.
3. Summarize     - replace the dropped middle with an LLM-written summary
                   (`summarize_middle`). Costs one extra call; keeps the facts.

Server-side alternatives exist too (Claude's compaction and context editing), but
building it once by hand is the best way to understand what they do.
"""

from __future__ import annotations

from collections.abc import Callable

from common import LLM


def estimate_tokens(text: str) -> int:
    """Rough offline estimate (~4 characters per token for English).
    For exact counts, use the token-counting endpoint: client.messages.count_tokens(...)."""
    return max(1, len(text) // 4)


def head_tail_budget(
    messages: list[str],
    budget_tokens: int,
    count: Callable[[str], int] = estimate_tokens,
) -> tuple[list[str], list[str]]:
    """Keep messages[0] plus as many of the newest messages as fit in the budget.

    Returns (kept_messages_with_marker, dropped_messages)."""
    if not messages:
        return [], []
    head = messages[0]
    used = count(head)
    tail: list[str] = []
    for msg in reversed(messages[1:]):
        cost = count(msg)
        if used + cost > budget_tokens:
            break
        tail.insert(0, msg)
        used += cost
    dropped = messages[1 : len(messages) - len(tail)]
    kept = [head]
    if dropped:
        kept.append(f"[... {len(dropped)} earlier messages omitted ...]")
    kept.extend(tail)
    return kept, dropped


def summarize_middle(llm: LLM, dropped: list[str], model: str = "fast") -> str:
    """Strategy 3: compress the dropped messages into a short factual summary."""
    joined = "\n---\n".join(dropped)
    res = llm.complete(
        f"Summarize these support-thread messages in at most 3 bullet points. "
        f"Keep facts (IDs, numbers, errors, promises made); drop pleasantries.\n\n{joined}",
        model=model,
        max_tokens=512,
        effort="low",
        tag="summarize",
    )
    return res.text
