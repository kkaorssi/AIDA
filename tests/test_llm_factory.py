"""Tests for the LLM abstraction layer.

All tests use unittest.mock — no actual API calls are made.
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from src.llm.base import LLMClient
from src.llm.anthropic_client import AnthropicClient
from src.llm.openai_client import OpenAIClient
from src.llm.vllm_client import VLLMClient


# ---------------------------------------------------------------------------
# Factory tests
# ---------------------------------------------------------------------------

def test_factory_returns_vllm_client(monkeypatch):
    monkeypatch.setenv("LLM_BACKEND", "vllm")
    monkeypatch.setenv("VLLM_MODEL_NAME", "some-model")
    # Patch openai.OpenAI so no real connection is made at instantiation
    with patch("src.llm.vllm_client.openai.OpenAI"):
        from src.llm.factory import get_llm_client
        client = get_llm_client()
    assert isinstance(client, VLLMClient)


def test_factory_returns_openai_client(monkeypatch):
    monkeypatch.setenv("LLM_BACKEND", "openai")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    with patch("src.llm.openai_client.openai.OpenAI"):
        from src.llm.factory import get_llm_client
        client = get_llm_client()
    assert isinstance(client, OpenAIClient)


def test_factory_returns_anthropic_client(monkeypatch):
    monkeypatch.setenv("LLM_BACKEND", "anthropic")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "ant-test")
    with patch("src.llm.anthropic_client.anthropic.Anthropic"):
        from src.llm.factory import get_llm_client
        client = get_llm_client()
    assert isinstance(client, AnthropicClient)


def test_factory_raises_on_unknown_backend(monkeypatch):
    monkeypatch.setenv("LLM_BACKEND", "grok")
    from src.llm.factory import get_llm_client
    with pytest.raises(ValueError, match="Unknown LLM_BACKEND"):
        get_llm_client()


# ---------------------------------------------------------------------------
# backend_name tests
# ---------------------------------------------------------------------------

def test_vllm_client_backend_name(monkeypatch):
    monkeypatch.setenv("VLLM_MODEL_NAME", "some-model")
    with patch("src.llm.vllm_client.openai.OpenAI"):
        client = VLLMClient()
    assert client.backend_name == "vllm"


def test_openai_client_backend_name(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    with patch("src.llm.openai_client.openai.OpenAI"):
        client = OpenAIClient()
    assert client.backend_name == "openai"


def test_anthropic_client_backend_name(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "ant-test")
    with patch("src.llm.anthropic_client.anthropic.Anthropic"):
        client = AnthropicClient()
    assert client.backend_name == "anthropic"


# ---------------------------------------------------------------------------
# Interface compliance
# ---------------------------------------------------------------------------

def test_all_clients_implement_interface(monkeypatch):
    """All three clients must expose complete(), stream(), and backend_name."""
    monkeypatch.setenv("VLLM_MODEL_NAME", "m")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-x")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "ant-x")

    with (
        patch("src.llm.vllm_client.openai.OpenAI"),
        patch("src.llm.openai_client.openai.OpenAI"),
        patch("src.llm.anthropic_client.anthropic.Anthropic"),
    ):
        clients = [VLLMClient(), OpenAIClient(), AnthropicClient()]

    for client in clients:
        assert isinstance(client, LLMClient), f"{type(client)} is not an LLMClient"
        assert callable(getattr(client, "complete", None)), f"{type(client)} missing complete()"
        assert callable(getattr(client, "stream", None)), f"{type(client)} missing stream()"
        assert isinstance(client.backend_name, str), f"{type(client)} backend_name not a str"


# ---------------------------------------------------------------------------
# Behaviour tests (mocked SDK responses)
# ---------------------------------------------------------------------------

def test_vllm_complete_returns_string(monkeypatch):
    monkeypatch.setenv("VLLM_MODEL_NAME", "m")
    mock_openai = MagicMock()
    mock_openai.return_value.chat.completions.create.return_value.choices[
        0
    ].message.content = "hello from vllm"

    with patch("src.llm.vllm_client.openai.OpenAI", mock_openai):
        client = VLLMClient()
        result = client.complete([{"role": "user", "content": "hi"}])

    assert result == "hello from vllm"


def test_openai_complete_with_schema(monkeypatch):
    """complete() with a schema must pass json_schema response_format to the SDK."""
    monkeypatch.setenv("OPENAI_API_KEY", "sk-x")
    mock_openai = MagicMock()
    mock_create = mock_openai.return_value.chat.completions.create
    mock_create.return_value.choices[0].message.content = '{"key": "val"}'

    schema = {"name": "edit", "schema": {"type": "object"}}
    with patch("src.llm.openai_client.openai.OpenAI", mock_openai):
        client = OpenAIClient()
        result = client.complete([{"role": "user", "content": "edit"}], response_schema=schema)

    call_kwargs = mock_create.call_args.kwargs
    assert call_kwargs["response_format"] == {"type": "json_schema", "json_schema": schema}
    assert result == '{"key": "val"}'


def test_anthropic_complete_injects_schema_into_system(monkeypatch):
    """AnthropicClient must inject the schema into the system prompt."""
    monkeypatch.setenv("ANTHROPIC_API_KEY", "ant-x")
    mock_anthropic = MagicMock()
    mock_create = mock_anthropic.return_value.messages.create
    mock_create.return_value.content = [MagicMock(text='{"a": 1}')]

    schema = {"type": "object", "properties": {"a": {"type": "integer"}}}
    messages = [
        {"role": "system", "content": "You are a helpful assistant."},
        {"role": "user", "content": "return json"},
    ]
    with patch("src.llm.anthropic_client.anthropic.Anthropic", mock_anthropic):
        client = AnthropicClient()
        result = client.complete(messages, response_schema=schema)

    call_kwargs = mock_create.call_args.kwargs
    system_arg = call_kwargs.get("system", "")
    assert "json_schema" in system_arg.lower() or "json schema" in system_arg.lower() or "schema" in system_arg
    assert result == '{"a": 1}'


def test_vllm_stream_yields_chunks(monkeypatch):
    """stream() must yield non-empty string chunks from the SDK stream."""
    monkeypatch.setenv("VLLM_MODEL_NAME", "m")

    chunk1 = MagicMock()
    chunk1.choices[0].delta.content = "hello "
    chunk2 = MagicMock()
    chunk2.choices[0].delta.content = "world"
    chunk3 = MagicMock()
    chunk3.choices[0].delta.content = None  # must be skipped

    mock_openai = MagicMock()
    mock_openai.return_value.chat.completions.create.return_value = iter(
        [chunk1, chunk2, chunk3]
    )

    with patch("src.llm.vllm_client.openai.OpenAI", mock_openai):
        client = VLLMClient()
        chunks = list(client.stream([{"role": "user", "content": "hi"}]))

    assert chunks == ["hello ", "world"]


def test_anthropic_stream_yields_chunks(monkeypatch):
    """AnthropicClient.stream() must yield text chunks from text_stream."""
    monkeypatch.setenv("ANTHROPIC_API_KEY", "ant-x")

    mock_stream_ctx = MagicMock()
    mock_stream_ctx.__enter__ = MagicMock(return_value=mock_stream_ctx)
    mock_stream_ctx.__exit__ = MagicMock(return_value=False)
    mock_stream_ctx.text_stream = iter(["chunk1", "chunk2"])

    mock_anthropic = MagicMock()
    mock_anthropic.return_value.messages.stream.return_value = mock_stream_ctx

    with patch("src.llm.anthropic_client.anthropic.Anthropic", mock_anthropic):
        client = AnthropicClient()
        chunks = list(client.stream([{"role": "user", "content": "hi"}]))

    assert chunks == ["chunk1", "chunk2"]
