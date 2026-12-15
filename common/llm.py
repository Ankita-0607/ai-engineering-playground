"""A thin, observable wrapper around the Anthropic Python SDK.

Why wrap the SDK at all?  Not to hide it - every project still uses real SDK
types - but to make three things automatic on *every* call:

1. Model routing by tier ("smart" / "balanced" / "fast").
2. Cost + latency + token accounting (the numbers every README reports).
3. Safe defaults: server-side refusal fallbacks, refusal detection,
   SDK-managed retries for 429/5xx.

Usage:
    from common import LLM
    llm = LLM()
    result = llm.complete("Say hi", model="fast")
    print(result.text, result.cost_usd)
    print(llm.tracker.summary())
"""

from __future__ import annotations

import json
import os
import threading
import time
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, TypeVar

from pydantic import BaseModel

from common.config import FALLBACK_BETA, FALLBACK_CAPABLE, RUNS_DIR, cost_usd, resolve_model

T = TypeVar("T", bound=BaseModel)

# Checked in order; the first non-empty one wins. The fallback exists because
# some hosts (e.g. Claude Code cloud sessions) keep ANTHROPIC_API_KEY out of
# the shell, so the project key is stored under a different name.
API_KEY_ENV_VARS = ("ANTHROPIC_API_KEY", "PLAYGROUND_ANTHROPIC_API_KEY")


def resolve_api_key() -> str | None:
    """Return the first API key found in API_KEY_ENV_VARS, or None."""
    for name in API_KEY_ENV_VARS:
        if key := os.environ.get(name):
            return key
    return None


class RefusalError(RuntimeError):
    """Raised when the model (and any fallback) declined the request."""

    def __init__(self, category: str | None, explanation: str | None):
        super().__init__(f"Model refused (category={category}): {explanation}")
        self.category = category
        self.explanation = explanation


@dataclass
class CallRecord:
    """One API call, as logged to .runs/*.jsonl."""

    tag: str
    model: str
    input_tokens: int
    output_tokens: int
    cache_read_tokens: int
    cache_write_tokens: int
    latency_s: float
    cost_usd: float
    stop_reason: str | None
    timestamp: str = field(default_factory=lambda: datetime.now(UTC).isoformat())


@dataclass
class LLMResult:
    text: str
    response: Any  # the SDK Message / ParsedMessage, for anything not surfaced here
    record: CallRecord

    @property
    def cost_usd(self) -> float:
        return self.record.cost_usd

    @property
    def latency_s(self) -> float:
        return self.record.latency_s


class UsageTracker:
    """Accumulates CallRecords; can persist them as JSONL for later analysis."""

    def __init__(self, log_file: str | Path | None = None):
        self.records: list[CallRecord] = []
        self.log_file = Path(log_file) if log_file else None
        self._lock = threading.Lock()

    def add(self, record: CallRecord) -> None:
        with self._lock:
            self._add(record)

    def _add(self, record: CallRecord) -> None:
        self.records.append(record)
        if self.log_file:
            self.log_file.parent.mkdir(parents=True, exist_ok=True)
            with self.log_file.open("a") as f:
                f.write(json.dumps(asdict(record)) + "\n")

    def summary(self, tag: str | None = None) -> dict[str, Any]:
        recs = [r for r in self.records if tag is None or r.tag == tag]
        if not recs:
            return {"calls": 0}
        latencies = sorted(r.latency_s for r in recs)
        p95_index = max(0, int(round(0.95 * len(latencies))) - 1)
        return {
            "calls": len(recs),
            "input_tokens": sum(r.input_tokens for r in recs),
            "output_tokens": sum(r.output_tokens for r in recs),
            "cache_read_tokens": sum(r.cache_read_tokens for r in recs),
            "total_cost_usd": round(sum(r.cost_usd for r in recs), 6),
            "avg_cost_usd": round(sum(r.cost_usd for r in recs) / len(recs), 6),
            "p50_latency_s": round(latencies[len(latencies) // 2], 3),
            "p95_latency_s": round(latencies[p95_index], 3),
        }


class LLM:
    """Opinionated Claude client used by every project in this repo."""

    def __init__(
        self,
        client: Any | None = None,
        tracker: UsageTracker | None = None,
        use_fallbacks: bool = True,
        log_name: str | None = None,
    ):
        if client is None:
            import anthropic

            client = anthropic.Anthropic(api_key=resolve_api_key())
        self.client = client
        self.use_fallbacks = use_fallbacks
        log_file = RUNS_DIR / f"{log_name}.jsonl" if log_name else None
        self.tracker = tracker or UsageTracker(log_file)

    # ------------------------------------------------------------------ public

    def complete(
        self,
        prompt: str | list[dict[str, Any]],
        *,
        system: str | list[dict[str, Any]] | None = None,
        model: str = "smart",
        max_tokens: int = 16000,
        effort: str | None = None,
        cache_system: bool = False,
        tag: str = "default",
        **kwargs: Any,
    ) -> LLMResult:
        """Free-text completion. `prompt` may be a string or a full messages list."""
        params = self._build_params(prompt, system, model, max_tokens, effort, cache_system, kwargs)
        response, latency = self._call("create", params)
        return self._finish(response, latency, tag)

    def parse(
        self,
        prompt: str | list[dict[str, Any]],
        output_format: type[T],
        *,
        system: str | list[dict[str, Any]] | None = None,
        model: str = "smart",
        max_tokens: int = 16000,
        effort: str | None = None,
        cache_system: bool = False,
        tag: str = "default",
        **kwargs: Any,
    ) -> tuple[T, LLMResult]:
        """Structured output: returns a validated Pydantic object + the call result."""
        params = self._build_params(prompt, system, model, max_tokens, effort, cache_system, kwargs)
        params["output_format"] = output_format
        response, latency = self._call("parse", params)
        result = self._finish(response, latency, tag)
        return response.parsed_output, result

    def stream(
        self,
        prompt: str | list[dict[str, Any]],
        *,
        system: str | list[dict[str, Any]] | None = None,
        model: str = "smart",
        max_tokens: int = 16000,
        effort: str | None = None,
        cache_system: bool = False,
        tag: str = "default",
        **kwargs: Any,
    ) -> LLMStream:
        """Streaming completion. Iterate the result for text deltas; once it is exhausted,
        `.result` holds the usual LLMResult (tracked like any call) and `.first_token_s`
        the time to the first text delta."""
        params = self._build_params(prompt, system, model, max_tokens, effort, cache_system, kwargs)
        return LLMStream(self, params, tag)

    # ----------------------------------------------------------------- private

    def _build_params(self, prompt, system, model, max_tokens, effort, cache_system, extra):
        model_id = resolve_model(model)
        messages = [{"role": "user", "content": prompt}] if isinstance(prompt, str) else prompt
        params: dict[str, Any] = {"model": model_id, "max_tokens": max_tokens, "messages": messages}
        if system is not None:
            if cache_system and isinstance(system, str):
                system = [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}]
            params["system"] = system
        if effort:
            params.setdefault("output_config", {})["effort"] = effort
        params.update(extra)
        return params

    def _endpoint(self, params: dict[str, Any]):
        if self.use_fallbacks and params["model"] in FALLBACK_CAPABLE:
            # Server-side fallback: if a safety classifier declines, the API
            # re-runs the request on a fallback model inside the same call.
            return self.client.beta.messages, {**params, "betas": [FALLBACK_BETA], "fallbacks": "default"}
        return self.client.messages, params

    def _call(self, method: str, params: dict[str, Any]):
        endpoint, params = self._endpoint(params)
        start = time.perf_counter()
        response = getattr(endpoint, method)(**params)
        return response, time.perf_counter() - start

    def _finish(self, response: Any, latency: float, tag: str) -> LLMResult:
        usage = response.usage
        cache_read = getattr(usage, "cache_read_input_tokens", 0) or 0
        cache_write = getattr(usage, "cache_creation_input_tokens", 0) or 0
        record = CallRecord(
            tag=tag,
            model=response.model,
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
            cache_read_tokens=cache_read,
            cache_write_tokens=cache_write,
            latency_s=round(latency, 4),
            cost_usd=cost_usd(response.model, usage.input_tokens, usage.output_tokens, cache_read, cache_write),
            stop_reason=response.stop_reason,
        )
        self.tracker.add(record)

        if response.stop_reason == "refusal":
            details = getattr(response, "stop_details", None)
            raise RefusalError(getattr(details, "category", None), getattr(details, "explanation", None))

        text = "".join(b.text for b in response.content if getattr(b, "type", None) == "text")
        return LLMResult(text=text, response=response, record=record)


class LLMStream:
    """A streamed call: `for text in stream: ...`, then `stream.result` and `stream.first_token_s`."""

    def __init__(self, llm: LLM, params: dict[str, Any], tag: str):
        self.llm, self.params, self.tag = llm, params, tag
        self.result: LLMResult | None = None
        self.first_token_s: float | None = None

    def __iter__(self):
        endpoint, params = self.llm._endpoint(self.params)
        start = time.perf_counter()
        with endpoint.stream(**params) as s:
            for text in s.text_stream:
                if self.first_token_s is None:
                    self.first_token_s = time.perf_counter() - start
                yield text
            final = s.get_final_message()
        self.result = self.llm._finish(final, time.perf_counter() - start, self.tag)
