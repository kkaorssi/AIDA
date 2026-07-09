"""Tests for ModelRouter and build_router factory.

All LLM client instantiation is mocked — no real network calls.
"""

from __future__ import annotations

import json
import os
from unittest.mock import MagicMock, patch

from src.llm.router import ModelRouter


# ---------------------------------------------------------------------------
# Shared fixtures (re-uses _SAMPLE_IR and analysis JSON from pipeline tests)
# ---------------------------------------------------------------------------

_SAMPLE_IR = {
    "$type": "document",
    "source_file": "test.hwpx",
    "created_at": "2026-04-10T00:00:00Z",
    "summary": "테스트 문서 요약.",
    "external_context": None,
    "style_registry": {"charPrs": {}, "fonts": {}, "styles": {}},
    "units": [
        {
            "$type": "paragraph",
            "id": "p_1",
            "position": 1,
            "level": "main",
            "text": "본 과제는 LLM 기반 문서 편집 시스템을 개발한다.",
            "embedding_text": "본 과제는 LLM 기반 문서 편집 시스템을 개발한다.",
            "constraints": {"max_chars": None, "required": True},
            "preserved": {},
        },
    ],
}

_ANALYSIS_RESPONSE = json.dumps({
    "reasoning": "분석 완료",
    "section_plan": {
        "goal": "내용 개선", "tone": "formal",
        "must_include": [], "forbidden": [],
        "length_policy": "keep", "edit_instruction": "텍스트를 수정하세요",
    },
    "no_change": False,
})

_VALID_PATCH_JSON = json.dumps({
    "value": "본 과제는 자연어 기반 HWPX 문서 편집 자동화 시스템을 개발한다.",
    "reasoning": "더 구체적인 기술 용어를 포함하도록 수정.",
})


# ---------------------------------------------------------------------------
# ModelRouter unit tests
# ---------------------------------------------------------------------------

def test_router_returns_plan_client_for_plan_task():
    """for_task("plan") must return the dedicated plan client when one is set."""
    plan = MagicMock()
    default = MagicMock()
    router = ModelRouter(default, plan)
    assert router.for_task("plan") is plan


def test_router_returns_default_client_for_generate_task():
    """for_task("generate") must always return the default (generate) client."""
    plan = MagicMock()
    default = MagicMock()
    router = ModelRouter(default, plan)
    assert router.for_task("generate") is default


def test_router_falls_back_to_default_when_plan_client_is_none():
    """for_task("plan") must fall back to default_client when plan_client=None."""
    default = MagicMock()
    router = ModelRouter(default, None)
    assert router.for_task("plan") is default
    assert router.for_task("generate") is default


# ---------------------------------------------------------------------------
# build_router factory test
# ---------------------------------------------------------------------------

def test_build_router_returns_same_client_when_plan_backend_not_set():
    """build_router must return a router where plan==generate when PLAN_LLM_BACKEND is unset."""
    import src.llm.factory as factory_mod

    mock_client = MagicMock()

    env_without_plan = {k: v for k, v in os.environ.items() if k != "PLAN_LLM_BACKEND"}
    with patch.dict(os.environ, env_without_plan, clear=True):
        with patch.object(factory_mod, "build_client", return_value=mock_client):
            router = factory_mod.build_router()

    assert router.for_task("plan") is mock_client
    assert router.for_task("generate") is mock_client


# ---------------------------------------------------------------------------
# DocumentEditor routing integration test
# ---------------------------------------------------------------------------

def test_editor_analyse_uses_plan_client_and_edit_uses_generate_client():
    """AnalyseStep must receive the plan client; EditStep must receive the generate client."""
    from src.pipeline.editor import DocumentEditor

    plan_llm = MagicMock()
    gen_llm = MagicMock()

    # plan_llm is called by AnalyseStep (complete with schema)
    plan_llm.complete.return_value = _ANALYSIS_RESPONSE
    # gen_llm is called by EditStep (complete with schema)
    gen_llm.complete.return_value = _VALID_PATCH_JSON

    router = ModelRouter(default_client=gen_llm, plan_client=plan_llm)

    mock_store = MagicMock()
    mock_store.search.return_value = [
        {
            "unit_id": "p_1",
            "unit_type": "paragraph",
            "score": 0.9,
            "unit_dict": _SAMPLE_IR["units"][0],
        }
    ]
    mock_store.get_document_summary.return_value = "테스트 문서 요약."
    mock_store.get_units_by_section.return_value = []

    editor = DocumentEditor(vector_store=mock_store, router=router)
    editor._ir_cache["test-col"] = _SAMPLE_IR

    result = editor.edit("test-col", "좀 더 구체적으로 수정해줘")

    # AnalyseStep called plan_llm.complete exactly once
    plan_llm.complete.assert_called_once()
    # EditStep called gen_llm.complete exactly once
    gen_llm.complete.assert_called_once()
    # Result is valid
    assert result.valid is True
    assert result.patch is not None
