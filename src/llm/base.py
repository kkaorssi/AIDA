"""Abstract base class for LLM clients.

All backend implementations must subclass LLMClient and implement:
  - complete()  — single-turn structured or free-text completion
  - stream()    — token-by-token streaming for SSE
  - backend_name — string identifier for the backend
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Iterator


class LLMClient(ABC):
    """Common interface for all LLM backends (vLLM, OpenAI, Anthropic)."""

    @abstractmethod
    def complete(
        self,
        messages: list[dict],
        response_schema: dict | None = None,
    ) -> str:
        """Send a chat completion request and return the full response as a string.

        Args:
            messages:        OpenAI-format message list:
                             [{"role": "system"|"user"|"assistant", "content": "..."}]
            response_schema: JSON schema dict for structured output enforcement.
                             None means free-text response.

        Returns:
            The model's response text (or JSON string when schema is provided).
        """

    @abstractmethod
    def stream(self, messages: list[dict]) -> Iterator[str]:
        """Stream a chat completion response as an iterator of string chunks.

        Each yielded string is a partial token or delta suitable for SSE delivery.

        Args:
            messages: OpenAI-format message list.

        Yields:
            Successive text chunks from the model response.
        """

    @property
    @abstractmethod
    def backend_name(self) -> str:
        """Short identifier for this backend (e.g. "vllm", "openai", "anthropic")."""
