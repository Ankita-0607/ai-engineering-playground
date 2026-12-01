"""Central configuration: model tiers, pricing, and environment loading.

Every project imports from here so that a model change or price change is a
one-line edit. In interviews this is the "single source of truth for model
routing" talking point: teams that scatter model IDs across code can't do
cost/quality experiments quickly.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:  # dotenv is optional
    pass

REPO_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = REPO_ROOT / "data"
RUNS_DIR = REPO_ROOT / ".runs"


# --- Model tiers -------------------------------------------------------------
# "smart"    -> hardest reasoning, agents, final answers
# "balanced" -> high-volume production generation
# "fast"     -> classification, routing, guardrails, cheap LLM-as-judge
# Override any tier with an env var, e.g. MODEL_SMART=claude-sonnet-5-5
MODEL_TIERS: dict[str, str] = {
    "smart": os.getenv("MODEL_SMART", "claude-opus-5-5"),
    "balanced": os.getenv("MODEL_BALANCED", "claude-sonnet-5-5"),
    "fast": os.getenv("MODEL_FAST", "claude-haiku-5-5"),
}


@dataclass(frozen=True)
class Price:
    """USD per 1M tokens."""

    input: float
    output: float
    cache_read: float
    cache_write: float  # 5-minute TTL write (1.25x input)


# Anthropic first-party list prices (USD / 1M tokens). Verify against
# https://platform.claude.com/docs/en/about-claude/pricing before quoting.
PRICING: dict[str, Price] = {
    "claude-opus-5-5": Price(input=4.00, output=20.00, cache_read=0.20, cache_write=5.00),
    "claude-sonnet-5-5": Price(input=2.00, output=10.00, cache_read=0.10, cache_write=2.50),
    # Haiku 5.5 prices apply to prompts up to 100K tokens.
    "claude-haiku-5-5": Price(input=0.10, output=0.50, cache_read=0.01, cache_write=0.125),
}

# Models that support the server-side refusal fallback (`fallbacks: "default"`).
FALLBACK_CAPABLE = {"claude-opus-5-5", "claude-sonnet-5-5"}
FALLBACK_BETA = "server-side-fallback-2026-07-01"


def resolve_model(model_or_tier: str) -> str:
    """Accept either a tier name ("fast") or a concrete model ID."""
    return MODEL_TIERS.get(model_or_tier, model_or_tier)


def cost_usd(
    model: str,
    input_tokens: int,
    output_tokens: int,
    cache_read_tokens: int = 0,
    cache_write_tokens: int = 0,
) -> float:
    """Dollar cost of one call. Unknown models cost 0 (and are flagged in logs)."""
    price = PRICING.get(model)
    if price is None:
        return 0.0
    return (
        input_tokens * price.input
        + output_tokens * price.output
        + cache_read_tokens * price.cache_read
        + cache_write_tokens * price.cache_write
    ) / 1_000_000
