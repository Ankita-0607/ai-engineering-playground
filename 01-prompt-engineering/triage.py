"""Ticket triage: classification with structured outputs, plus scoring helpers."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from typing import Literal

from prompts import VARIANTS
from pydantic import BaseModel, Field

from common import LLM
from common.data import Ticket


class TriageResult(BaseModel):
    """The schema Claude must fill. `reasoning` comes first so the model explains
    before it commits to labels."""

    reasoning: str = Field(description="One short sentence justifying the labels.")
    category: Literal["billing", "technical", "account", "feature_request", "security"]
    priority: Literal["low", "medium", "high", "urgent"]
    sentiment: Literal["positive", "neutral", "negative"]


FIELDS = ("category", "priority", "sentiment")


@dataclass
class Prediction:
    ticket_id: str
    result: TriageResult | None
    cost_usd: float
    latency_s: float
    error: str | None = None


def classify(
    llm: LLM,
    ticket: Ticket,
    variant: str = "guided",
    model: str = "fast",
    effort: str | None = "low",
) -> Prediction:
    system, messages = VARIANTS[variant](ticket.subject, ticket.body)
    try:
        parsed, res = llm.parse(
            messages,
            TriageResult,
            system=system,
            model=model,
            max_tokens=1024,
            effort=effort,
            tag=f"{variant}:{model}",
        )
        return Prediction(ticket.ticket_id, parsed, res.cost_usd, res.latency_s)
    except Exception as exc:  # one bad call must not kill a 40-ticket experiment
        return Prediction(ticket.ticket_id, None, 0.0, 0.0, error=f"{type(exc).__name__}: {exc}")


def score(predictions: list[Prediction], gold: list[Ticket]) -> dict:
    """Per-field accuracy, all-three exact match, and category confusion pairs."""
    by_id = {t.ticket_id: t for t in gold}
    n = len(predictions)
    correct = Counter()
    exact = 0
    confusions: Counter[tuple[str, str]] = Counter()
    errors = 0
    for p in predictions:
        if p.result is None:
            errors += 1
            continue
        t = by_id[p.ticket_id]
        hits = {f: getattr(p.result, f) == getattr(t, f) for f in FIELDS}
        for f, ok in hits.items():
            correct[f] += ok
        exact += all(hits.values())
        if not hits["category"]:
            confusions[(t.category, p.result.category)] += 1
    return {
        "n": n,
        "errors": errors,
        **{f"{f}_acc": round(correct[f] / n, 3) if n else 0.0 for f in FIELDS},
        "exact_match": round(exact / n, 3) if n else 0.0,
        "category_confusions": [{"gold": g, "pred": pr, "count": c} for (g, pr), c in confusions.most_common()],
    }
