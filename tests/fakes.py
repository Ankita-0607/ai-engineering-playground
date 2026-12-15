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
    content: list[Any] | None = None,
):
    return SimpleNamespace(
        model=model,
        content=content if content is not None else [SimpleNamespace(type="text", text=text)],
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


def fake_tool_use(name: str, tool_input: dict, tool_id: str | None = None):
    """One `tool_use` content block, shaped like the SDK's ToolUseBlock."""
    return SimpleNamespace(type="tool_use", id=tool_id or f"toolu_{name}", name=name, input=tool_input)


def fake_tool_message(calls: list[tuple[str, dict]], text: str = "", **kwargs):
    """An assistant turn that requests one or more tools (several = parallel tool calls)."""
    blocks: list[Any] = [SimpleNamespace(type="text", text=text)] if text else []
    blocks += [fake_tool_use(name, args, f"toolu_{i}_{name}") for i, (name, args) in enumerate(calls)]
    return fake_message(stop_reason="tool_use", content=blocks, **kwargs)


class FakeStream:
    """Context manager shaped like the SDK's MessageStream: text_stream, then get_final_message()."""

    def __init__(self, response, chunk: int = 8):
        self.response, self.chunk = response, chunk

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    @property
    def text_stream(self):
        text = "".join(getattr(b, "text", "") for b in self.response.content if getattr(b, "type", "") == "text")
        for i in range(0, len(text), self.chunk):
            yield text[i : i + self.chunk]

    def get_final_message(self):
        return self.response


class _Endpoint:
    def __init__(self, owner: FakeClient, name: str):
        self.owner, self.name = owner, name

    def create(self, **params):
        self.owner.calls.append((self.name, "create", params))
        return self.owner.next_response(params)

    def parse(self, **params):
        self.owner.calls.append((self.name, "parse", params))
        return self.owner.next_response(params)

    def stream(self, **params):
        self.owner.calls.append((self.name, "stream", params))
        return FakeStream(self.owner.next_response(params))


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
