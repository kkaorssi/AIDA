"""OpenAI API backend — uses the openai Python SDK.

Environment variables:
  OPENAI_API_KEY  OpenAI API key (required)
  OPENAI_MODEL    Model name (default: gpt-4o)
"""

from __future__ import annotations

import os
from typing import Iterator

import openai

from src.llm.base import LLMClient

_DEFAULT_MODEL = "gpt-4o"


class OpenAIClient(LLMClient):
    """LLM client backed by the OpenAI API."""

    def __init__(
        self,
        api_key: str | None = None,
        model: str | None = None,
    ) -> None:
        _key = api_key or os.environ.get("OPENAI_API_KEY", "")
        self._model = model or os.environ.get("OPENAI_MODEL", _DEFAULT_MODEL)
        self._client = openai.OpenAI(api_key=_key)

    @property
    def backend_name(self) -> str:
        return "openai"

    def complete(
        self,
        messages: list[dict],
        response_schema: dict | None = None,
    ) -> str:
        kwargs: dict = {
            "model": self._model,
            "messages": messages,
        }
        if response_schema is not None:
            # OpenAI structured outputs: pass full JSON schema
            kwargs["response_format"] = {
                "type": "json_schema",
                "json_schema": response_schema,
            }

        response = self._client.chat.completions.create(**kwargs)
        return response.choices[0].message.content or ""

    def stream(self, messages: list[dict]) -> Iterator[str]:
        stream = self._client.chat.completions.create(
            model=self._model,
            messages=messages,
            stream=True,
        )
        for chunk in stream:
            delta = chunk.choices[0].delta.content
            if delta:
                yield delta
