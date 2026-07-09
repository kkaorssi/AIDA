"""Factory for LLM client and model router instantiation.

Reads LLM_BACKEND environment variable to select the backend:
  "vllm"      → VLLMClient      (on-premise vLLM server)
  "openai"    → OpenAIClient    (OpenAI API)
  "anthropic" → AnthropicClient (Anthropic API)

Model routing (optional):
  Set PLAN_LLM_BACKEND to use a different backend for AnalyseStep (Step 1).
  Set PLAN_LLM_MODEL to override the model name for that backend.
  When PLAN_LLM_BACKEND is not set, both steps share the default client.
"""

from __future__ import annotations

import os

from src.llm.base import LLMClient


def build_client(
    backend_override: str | None = None,
    model_override: str | None = None,
) -> LLMClient:
    """Return an LLMClient instance for the given or configured backend.

    Args:
        backend_override: Backend name to use instead of LLM_BACKEND env var.
                          One of "vllm", "openai", "anthropic".
        model_override:   Model name to pass to the client constructor.
                          When None, the client reads its own env var.

    Returns:
        Configured LLMClient subclass instance.

    Raises:
        ValueError: If the resolved backend name is not recognised.
    """
    backend = (
        backend_override or os.environ.get("LLM_BACKEND", "vllm")
    ).strip().lower()

    model = model_override or None  # None → client falls back to its own env var

    if backend == "vllm":
        from src.llm.vllm_client import VLLMClient
        return VLLMClient(model=model)

    if backend == "openai":
        from src.llm.openai_client import OpenAIClient
        return OpenAIClient(model=model)

    if backend == "anthropic":
        from src.llm.anthropic_client import AnthropicClient
        return AnthropicClient(model=model)

    raise ValueError(
        f"Unknown LLM_BACKEND: {backend!r}. "
        "Expected one of: 'vllm', 'openai', 'anthropic'."
    )


def build_router():
    """Build a ModelRouter from environment configuration.

    Reads:
      LLM_BACKEND        — backend for generate (Step 2) tasks.
      PLAN_LLM_BACKEND   — backend for plan (Step 1) tasks (optional).
      PLAN_LLM_MODEL     — model override for the plan backend (optional).

    When PLAN_LLM_BACKEND is not set, both tasks use the same default client.

    Returns:
        ModelRouter instance.
    """
    from src.llm.router import ModelRouter

    default_client = build_client()

    plan_backend = os.getenv("PLAN_LLM_BACKEND", "").strip()
    if plan_backend:
        plan_client: LLMClient | None = build_client(
            backend_override=plan_backend,
            model_override=os.getenv("PLAN_LLM_MODEL", "").strip() or None,
        )
    else:
        plan_client = None

    return ModelRouter(default_client, plan_client)


# Backwards-compatible alias — callers that still import get_llm_client() continue to work.
def get_llm_client() -> LLMClient:
    """Return an LLMClient for the configured LLM_BACKEND.  Alias for build_client()."""
    return build_client()
