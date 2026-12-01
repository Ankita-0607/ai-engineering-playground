"""A fake Anthropic client so the shared code can be tested without an API key."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any


def fake_message(
    text: str = "ok",
    model: str = "claude-haiku-5-5",
    input_tokens: int = 100,
    output_tokens: int = 20,
    stop_reason: str = "end_turn",
    parsed: Any = None,
    stop_details: Any = None,
    cache_read: int = 0,
):
    return SimpleNamespace(
        model=model,
        content=[SimpleNamespace(type="text", text=text)],
        usage=SimpleNamespace(
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cache_read_input_tokens=cache_read,
            cache_creation_input_tokens=0,
        ),
        stop_reason=stop_reason,
        stop_details=stop_details,
        parsed_output=parsed,
    )


class _Endpoint:
    def __init__(self, owner: FakeClient, name: str):
        self.owner, self.name = owner, name

    def create(self, **params):
        self.owner.calls.append((self.name, "create", params))
        return self.owner.next_response(params)

    def parse(self, **params):
        self.owner.calls.append((self.name, "parse", params))
        return self.owner.next_response(params)


class FakeClient:
    """Records every call; returns queued responses (or a default)."""

    def __init__(self, responses: list[Any] | None = None):
        self.responses = list(responses or [])
        self.calls: list[tuple[str, str, dict]] = []
        self.messages = _Endpoint(self, "messages")
        self.beta = SimpleNamespace(messages=_Endpoint(self, "beta.messages"))

    def next_response(self, params):
        if self.responses:
            return self.responses.pop(0)
        return fake_message(model=params["model"])
