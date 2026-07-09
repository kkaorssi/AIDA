"""Anthropic API backend — uses the anthropic Python SDK.

Environment variables:
  ANTHROPIC_API_KEY  Anthropic API key (required)
  ANTHROPIC_MODEL    Model name (default: claude-sonnet-4-6)

Structured output note:
  Anthropic does not natively enforce JSON schema.  When response_schema is
  provided, the schema is injected into the system prompt as a JSON instruction
  and the model is instructed to return only valid JSON matching that schema.
"""

from __future__ import annotations

import json
import os
from typing import Iterator

import anthropic

from src.llm.base import LLMClient

_DEFAULT_MODEL = "claude-sonnet-4-6"
_DEFAULT_MAX_TOKENS = 4096

_SCHEMA_SYSTEM_SUFFIX = (
    "\n\nYou must respond with valid JSON only — no markdown, no explanation. "
    "Your response must conform to this JSON schema:\n{schema}"
)


def _inject_schema_into_system(messages: list[dict], schema: dict) -> list[dict]:
    """Return a copy of messages with the JSON schema appended to the system message.

    If no system message exists, one is prepended.
    """
    schema_str = json.dumps(schema, ensure_ascii=False, indent=2)
    suffix = _SCHEMA_SYSTEM_SUFFIX.format(schema=schema_str)

    result = []
    injected = False
    for msg in messages:
        if msg["role"] == "system" and not injected:
            result.append({"role": "system", "content": msg["content"] + suffix})
            injected = True
        else:
            result.append(msg)

    if not injected:
        result.insert(0, {"role": "system", "content": suffix.lstrip()})

    return result


def _split_system(messages: list[dict]) -> tuple[str | None, list[dict]]:
    """Separate the system message from the rest for the Anthropic SDK.

    The Anthropic SDK takes system as a top-level parameter, not inside messages.
    Returns (system_text_or_None, non_system_messages).
    """
    system: str | None = None
    rest: list[dict] = []
    for msg in messages:
        if msg["role"] == "system":
            system = msg["content"]
        else:
            rest.append(msg)
    return system, rest


class AnthropicClient(LLMClient):
    """LLM client backed by the Anthropic API."""

    def __init__(
        self,
        api_key: str | None = None,
        model: str | None = None,
        max_tokens: int = _DEFAULT_MAX_TOKENS,
    ) -> None:
        _key = api_key or os.environ.get("ANTHROPIC_API_KEY", "")
        self._model = model or os.environ.get("ANTHROPIC_MODEL", _DEFAULT_MODEL)
        self._max_tokens = max_tokens
        self._client = anthropic.Anthropic(api_key=_key)

    @property
    def backend_name(self) -> str:
        return "anthropic"

    def complete(
        self,
        messages: list[dict],
        response_schema: dict | None = None,
    ) -> str:
        effective_messages = messages
        if response_schema is not None:
            effective_messages = _inject_schema_into_system(messages, response_schema)

        system, user_messages = _split_system(effective_messages)

        kwargs: dict = {
            "model": self._model,
            "max_tokens": self._max_tokens,
            "messages": user_messages,
        }
        if system is not None:
            kwargs["system"] = system

        response = self._client.messages.create(**kwargs)
        return response.content[0].text if response.content else ""

    def stream(self, messages: list[dict]) -> Iterator[str]:
        system, user_messages = _split_system(messages)

        kwargs: dict = {
            "model": self._model,
            "max_tokens": self._max_tokens,
            "messages": user_messages,
        }
        if system is not None:
            kwargs["system"] = system

        with self._client.messages.stream(**kwargs) as stream:
            yield from stream.text_stream
