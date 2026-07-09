"""vLLM backend — uses OpenAI-compatible endpoint via the openai Python SDK.

Environment variables:
  VLLM_BASE_URL    Base URL of the vLLM server (default: http://localhost:8000/v1)
  VLLM_MODEL_NAME  Model name as registered in the vLLM server (required)
  VLLM_API_KEY     API key if the server requires one (default: "EMPTY")
"""

from __future__ import annotations

import os
from typing import Iterator

import openai

from src.llm.base import LLMClient

_DEFAULT_BASE_URL = "http://localhost:8000/v1"
_DEFAULT_API_KEY = "EMPTY"


class VLLMClient(LLMClient):
    """LLM client backed by a vLLM OpenAI-compatible server."""

    def __init__(
        self,
        base_url: str | None = None,
        model: str | None = None,
        api_key: str | None = None,
    ) -> None:
        self._base_url = base_url or os.environ.get("VLLM_BASE_URL", _DEFAULT_BASE_URL)
        self._model = model or os.environ.get("VLLM_MODEL_NAME", "")
        _key = api_key or os.environ.get("VLLM_API_KEY", _DEFAULT_API_KEY)
        self._client = openai.OpenAI(base_url=self._base_url, api_key=_key)

    @property
    def backend_name(self) -> str:
        return "vllm"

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
            # vLLM supports json_object mode; full json_schema enforcement depends on version
            kwargs["response_format"] = {"type": "json_object"}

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
