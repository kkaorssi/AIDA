"""Tests for the edit pipeline (DocumentEditor, prompt_builder, validator).

All LLM and ChromaDB calls are mocked — no real network or embedding calls.
"""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock, patch


from src.pipeline.editor import DocumentEditor
from src.pipeline.models import EditPatch, EditResult
from src.pipeline.prompt_builder import build_analysis_prompt, build_edit_prompt, get_response_schema
from src.pipeline.validator import validate_patch, validate_semantic

# ---------------------------------------------------------------------------
# Shared fixtures
# ---------------------------------------------------------------------------

FIXTURE_PATH = str(Path(__file__).parent / "fixtures" / "사업계획서.hwpx")

# Minimal synthetic IR used in most tests (avoids actual HWPX conversion)
_SAMPLE_IR = {
    "$type": "document",
    "source_file": "test.hwpx",
    "created_at": "2026-04-10T00:00:00Z",
    "summary": "테스트 문서 요약.",
    "external_context": None,
    "style_registry": {"charPrs": {}, "fonts": {}, "styles": {}},
    "units": [
        {
            "$type": "heading",
            "id": "h_0",
            "position": 0,
            "depth": 2,
            "numbering": "1.",
            "title": "과제 개요",
            "embedding_text": "1. 과제 개요",
            "constraints": {"max_chars": 60, "required": True},
            "preserved": {"styleIDRef": "3", "paraPrIDRef": "12", "charPrIDRef": "5"},
        },
        {
            "$type": "paragraph",
            "id": "p_1",
            "position": 1,
            "level": "main",
            "text": "본 과제는 LLM 기반 문서 편집 시스템을 개발한다.",
            "embedding_text": "본 과제는 LLM 기반 문서 편집 시스템을 개발한다.",
            "constraints": {"max_chars": None, "required": True},
            "preserved": {"styleIDRef": "1", "paraPrIDRef": "67", "charPrIDRef": "27", "prefix": " ㅇ "},
        },
        {
            "$type": "table",
            "id": "t_3",
            "position": 2,
            "caption": "성과지표",
            "row_count": 2,
            "col_count": 2,
            "embedding_text": "항목 | 내용 | 목표 | AI 자동화",
            "cells": [
                {
                    "$type": "table_cell",
                    "id": "tc_3_0_0",
                    "table_id": "t_3",
                    "row": 0, "col": 0,
                    "is_header": True,
                    "text": "항목",
                    "embedding_text": "항목",
                    "constraints": {"max_chars": 30, "required": True},
                    "preserved": {"col_span": 1, "row_span": 1, "styleIDRef": "0",
                                  "paraPrIDRef": "67", "charPrIDRef": "27", "border_fill_id": "1"},
                },
            ],
            "preserved": {"child_index": 3, "border_fill_id": "1", "table_width_hwpx": 45360},
        },
    ],
}

# LLM now returns only value + reasoning; unit_id and field are set by code.
_VALID_PATCH_JSON = json.dumps({
    "value": "본 과제는 자연어 기반 HWPX 문서 편집 자동화 시스템을 개발한다.",
    "reasoning": "더 구체적인 기술 용어를 포함하도록 수정.",
})


def _make_editor(llm_response: str = _VALID_PATCH_JSON) -> tuple[DocumentEditor, MagicMock, MagicMock]:
    """Build a DocumentEditor with fully mocked LLM and vector store."""
    mock_llm = MagicMock()
    mock_llm.complete.return_value = llm_response
    mock_llm.stream.return_value = iter(["chunk1", " chunk2"])

    mock_store = MagicMock()
    mock_store.search.return_value = [
        {
            "unit_id": "p_1",
            "unit_type": "paragraph",
            "score": 0.85,
            "unit_dict": _SAMPLE_IR["units"][1],
        }
    ]
    mock_store.get_document_summary.return_value = "테스트 문서 요약."
    mock_store.get_units_by_section.return_value = []

    editor = DocumentEditor(llm_client=mock_llm, vector_store=mock_store)
    return editor, mock_llm, mock_store


# ---------------------------------------------------------------------------
# load_document
# ---------------------------------------------------------------------------

def test_load_document_returns_collection_name():
    """load_document must return a non-empty string collection name."""
    editor, _, mock_store = _make_editor()
    with patch("src.pipeline.editor.HwpxToIR") as MockIR:
        MockIR.return_value.convert.return_value = _SAMPLE_IR
        result = editor.load_document(FIXTURE_PATH)

    assert isinstance(result, str)
    assert len(result) > 0
    mock_store.ingest.assert_called_once()


# ---------------------------------------------------------------------------
# edit()
# ---------------------------------------------------------------------------

def test_edit_returns_edit_result():
    """edit() must return an EditResult with correct structure."""
    editor, _, _ = _make_editor()
    editor._ir_cache["test-col"] = _SAMPLE_IR

    result = editor.edit("test-col", "좀 더 구체적으로 수정해줘")

    assert isinstance(result, EditResult)
    assert result.patch is not None
    assert isinstance(result.patch, EditPatch)
    assert result.valid is True
    assert result.retry_count == 0
    assert result.error is None
    assert result.before == "본 과제는 LLM 기반 문서 편집 시스템을 개발한다."
    assert "자연어" in result.after


def test_edit_step_field_map():
    """EditStep must set unit_id and field from code (FIELD_MAP), not from LLM output."""
    from src.pipeline.steps import EditStep
    from src.pipeline.agent import StepInput

    value_response = json.dumps({"value": "새 내용", "reasoning": "테스트"})
    mock_llm = MagicMock()
    mock_llm.complete.return_value = value_response

    step_input = StepInput(
        user_request="수정 요청",
        target_unit=_SAMPLE_IR["units"][1],  # paragraph p_1
        context_units=[],
        document_summary="요약",
        extra={"reasoning": "분석", "edit_instruction": "수정", "ir": _SAMPLE_IR},
    )
    step_out = EditStep(mock_llm).run(step_input)

    assert step_out.valid is True
    assert step_out.patch is not None
    assert step_out.patch.unit_id == "p_1"
    assert step_out.patch.field == "text"          # FIELD_MAP["paragraph"] = "text"
    assert step_out.patch.value == "새 내용"

    # Heading unit → field must be "title"
    mock_llm.complete.return_value = value_response
    step_input_heading = StepInput(
        user_request="제목 수정",
        target_unit=_SAMPLE_IR["units"][0],  # heading h_0
        context_units=[],
        document_summary="요약",
        extra={"reasoning": "분석", "edit_instruction": "수정", "ir": _SAMPLE_IR},
    )
    step_out_heading = EditStep(mock_llm).run(step_input_heading)

    assert step_out_heading.patch is not None
    assert step_out_heading.patch.unit_id == "h_0"
    assert step_out_heading.patch.field == "title"  # FIELD_MAP["heading"] = "title"


def test_edit_retries_on_invalid():
    """edit() must retry up to MAX_RETRIES and stop when a valid response is produced.
    Uses a missing "value" key to trigger a parse failure on the first two attempts.

    Call sequence with 2-step pipeline:
      call 1 — AnalyseStep (LLM 1)
      call 2 — EditStep attempt 0: missing value → fails
      call 3 — EditStep retry 1:   missing value → fails
      call 4 — EditStep retry 2:   valid response → passes
    """
    analysis_response = json.dumps({
        "reasoning": "분석 완료",
        "section_plan": {
            "goal": "내용 개선",
            "tone": "formal",
            "must_include": [],
            "forbidden": [],
            "length_policy": "keep",
            "edit_instruction": "텍스트 필드를 수정하세요",
        },
        "no_change": False,
    })
    bad_patch = json.dumps({
        "reasoning": "값 없이 이유만 반환",  # missing "value" — triggers ValueError
    })
    good_patch = json.dumps({
        "value": "수정된 내용입니다.",
        "reasoning": "올바른 수정",
    })

    mock_llm = MagicMock()
    # call 1: analysis; calls 2-3: bad patches; call 4: good patch
    mock_llm.complete.side_effect = [analysis_response, bad_patch, bad_patch, good_patch]

    mock_store = MagicMock()
    mock_store.search.return_value = [
        {"unit_id": "p_1", "unit_type": "paragraph", "score": 0.9,
         "unit_dict": _SAMPLE_IR["units"][1]}
    ]
    mock_store.get_document_summary.return_value = ""
    mock_store.get_units_by_section.return_value = []

    editor = DocumentEditor(llm_client=mock_llm, vector_store=mock_store)
    editor._ir_cache["test-col"] = _SAMPLE_IR

    result = editor.edit("test-col", "수정 요청")

    assert result.valid is True
    assert result.retry_count == 2
    assert mock_llm.complete.call_count == 4


# ---------------------------------------------------------------------------
# stream_edit()
# ---------------------------------------------------------------------------

def test_stream_edit_yields_chunks():
    """stream_edit() must yield token-chunk dicts and a final unit_done event."""
    editor, mock_llm, _ = _make_editor()
    # Build a valid patch JSON so validate_semantic passes
    valid_json = json.dumps({
        "value": "수정된 내용입니다.",
        "reasoning": "테스트 이유",
    })
    mock_llm.stream.return_value = iter([valid_json])
    editor._ir_cache["test-col"] = _SAMPLE_IR

    events = list(editor.stream_edit("test-col", "스트리밍 테스트"))

    # Must have at least one token chunk and one unit_done event
    token_events = [e for e in events if "event" not in e]
    done_events  = [e for e in events if e.get("event") == "unit_done"]
    assert len(token_events) >= 1
    assert len(done_events)  == 1

    payload = json.loads(done_events[0]["data"])
    assert payload["valid"] is True
    assert payload["patch"] is not None
    assert payload["patch"]["value"] == "수정된 내용입니다."
    assert payload["before"] == "본 과제는 LLM 기반 문서 편집 시스템을 개발한다."
    mock_llm.stream.assert_called_once()


# ---------------------------------------------------------------------------
# prompt_builder
# ---------------------------------------------------------------------------

def test_prompt_contains_constraints():
    """System message must include constraint metadata from the target unit."""
    target = _SAMPLE_IR["units"][0]  # heading with max_chars=60
    messages = build_edit_prompt(
        request="제목을 간결하게 수정해줘",
        target_unit=target,
        context_units=[_SAMPLE_IR["units"][1]],
        doc_summary="테스트 요약",
    )

    assert len(messages) == 2
    system_msg = messages[0]
    user_msg = messages[1]

    assert system_msg["role"] == "system"
    assert user_msg["role"] == "user"

    # System message must reference constraint info
    system_content = system_msg["content"]
    assert "max_chars" in system_content or "60" in system_content

    # User message must include the user request and doc summary
    user_content = user_msg["content"]
    assert "제목을 간결하게" in user_content
    assert "테스트 요약" in user_content

    # Phase 2 hook must be present as a placeholder
    assert "Phase 2" in user_content or "external" in user_content.lower()


def test_prompt_schema_has_required_fields():
    """LLM edit schema must require value and reasoning only.
    unit_id and field are code-determined and must not be in the LLM output schema."""
    schema = get_response_schema()
    required_fields = schema["schema"].get("required", [])
    assert "value" in required_fields, "'value' missing from edit schema required list"
    assert "reasoning" in required_fields, "'reasoning' missing from edit schema required list"
    assert "unit_id" not in required_fields, "unit_id must not be in LLM output schema"
    assert "field" not in required_fields, "field must not be in LLM output schema"


# ---------------------------------------------------------------------------
# validator
# ---------------------------------------------------------------------------

def test_validator_rejects_unknown_unit_id():
    patch = EditPatch(unit_id="p_9999", field="text", value="새 값", reasoning="테스트")
    valid, err = validate_patch(patch, _SAMPLE_IR)
    assert valid is False
    assert err is not None
    assert "9999" in err or "not found" in err.lower()


def test_validator_rejects_non_writable_field():
    patch = EditPatch(unit_id="p_1", field="embedding_text", value="해킹 시도", reasoning="테스트")
    valid, err = validate_patch(patch, _SAMPLE_IR)
    assert valid is False
    assert err is not None
    assert "embedding_text" in err or "not llm-writable" in err.lower() or "writable" in err.lower()


def test_validator_rejects_max_chars_violation():
    # Heading h_0 has max_chars=60
    long_value = "가" * 61
    patch = EditPatch(unit_id="h_0", field="title", value=long_value, reasoning="테스트")
    valid, err = validate_patch(patch, _SAMPLE_IR)
    assert valid is False
    assert err is not None
    assert "max_chars" in err or "60" in err


def test_validator_accepts_valid_patch():
    patch = EditPatch(unit_id="p_1", field="text", value="유효한 새 내용.", reasoning="수정 이유")
    valid, err = validate_patch(patch, _SAMPLE_IR)
    assert valid is True
    assert err is None


def test_validator_accepts_table_cell_patch():
    """Validator must find table cells nested inside table units."""
    patch = EditPatch(unit_id="tc_3_0_0", field="text", value="새 항목", reasoning="수정")
    valid, err = validate_patch(patch, _SAMPLE_IR)
    assert valid is True
    assert err is None


def test_validator_uses_unit_writable_fields():
    """When writable_fields is present on a unit, validator must use it instead of global list."""
    import copy
    ir = copy.deepcopy(_SAMPLE_IR)
    ir["units"][1]["writable_fields"] = ["text"]  # p_1 is paragraph

    # "text" is in writable_fields → valid
    patch_ok = EditPatch(unit_id="p_1", field="text", value="수정", reasoning="r")
    valid, err = validate_patch(patch_ok, ir)
    assert valid is True
    assert err is None

    # "title" is not in p_1's writable_fields → invalid (even though "title" is
    # in the global _WRITABLE_FIELDS — the per-unit list must take precedence)
    patch_bad = EditPatch(unit_id="p_1", field="title", value="나쁜 값", reasoning="r")
    valid, err = validate_patch(patch_bad, ir)
    assert valid is False
    assert err is not None
    assert "title" in err


def test_validator_fallback_without_writable_fields():
    """When writable_fields is absent, validator falls back to global _WRITABLE_FIELDS."""
    # _SAMPLE_IR units intentionally have no writable_fields — exercises fallback path.
    patch = EditPatch(unit_id="p_1", field="text", value="ok", reasoning="r")
    valid, err = validate_patch(patch, _SAMPLE_IR)
    assert valid is True
    assert err is None

    patch_bad = EditPatch(unit_id="p_1", field="embedding_text", value="x", reasoning="r")
    valid, err = validate_patch(patch_bad, _SAMPLE_IR)
    assert valid is False
    assert "embedding_text" in err


# ---------------------------------------------------------------------------
# _retrieve() — section-range context isolation
# ---------------------------------------------------------------------------

def test_retrieve_context_is_section_range_only():
    """_retrieve() must return only section-range units as context.

    Similarity results are used for target selection only.  A unit returned by
    similarity search that belongs to a DIFFERENT section must NOT appear in
    context_units.  A unit returned by get_units_by_section MUST appear.
    """
    # A unit from a different section — returned by similarity but should be
    # excluded from context.
    cross_section_unit = {
        "$type": "paragraph", "id": "p_99", "position": 99, "level": "main",
        "text": "다른 섹션 내용", "embedding_text": "다른 섹션 내용",
        "constraints": {}, "preserved": {}, "writable_fields": ["text"],
    }
    # A unit in the same section — returned by get_units_by_section only.
    same_section_unit = {
        "$type": "paragraph", "id": "p_2", "position": 2, "level": "main",
        "text": "같은 섹션 단락", "embedding_text": "같은 섹션 단락",
        "constraints": {}, "preserved": {}, "writable_fields": ["text"],
    }

    mock_llm = MagicMock()
    mock_store = MagicMock()
    # Similarity hits include p_1 (target) AND p_99 (cross-section)
    mock_store.search.return_value = [
        {"unit_id": "p_1",  "unit_type": "paragraph", "score": 0.9,
         "unit_dict": _SAMPLE_IR["units"][1]},
        {"unit_id": "p_99", "unit_type": "paragraph", "score": 0.7,
         "unit_dict": cross_section_unit},
    ]
    mock_store.get_document_summary.return_value = ""
    # Section-range returns only the same-section unit
    mock_store.get_units_by_section.return_value = [same_section_unit]

    editor = DocumentEditor(llm_client=mock_llm, vector_store=mock_store)
    editor._ir_cache["test-col"] = _SAMPLE_IR

    context_units, _, target_unit = editor._retrieve("test-col", "수정 요청", _SAMPLE_IR)

    context_ids = {u.get("id") for u in context_units}

    # Cross-section similarity hit must NOT be in context
    assert "p_99" not in context_ids, (
        "Cross-section similarity hit must not appear in context_units"
    )
    # Same-section unit from section-range MUST be in context
    assert "p_2" in context_ids, (
        "Section-range unit must appear in context_units"
    )
    # Parent heading must be in context (section title)
    assert "h_0" in context_ids, (
        "Parent heading must be prepended to context_units"
    )
    # Target unit is correctly selected from similarity
    assert target_unit is not None
    assert target_unit.get("id") == "p_1"


# ---------------------------------------------------------------------------
# multi_edit()
# ---------------------------------------------------------------------------

def test_multi_edit_returns_multi_edit_result():
    """multi_edit() must return a MultiEditResult with patches for each edited unit."""
    from src.pipeline.agent import MultiEditResult

    analysis_resp = json.dumps({
        "reasoning": "수정이 필요합니다",
        "section_plan": {
            "goal": "내용을 더 구체적으로 기술한다",
            "tone": "formal",
            "must_include": [],
            "forbidden": [],
            "length_policy": "expand",
            "edit_instruction": "텍스트를 더 구체적으로 수정하세요",
        },
        "no_change": False,
    })

    mock_llm = MagicMock()
    mock_llm.complete.side_effect = [analysis_resp, _VALID_PATCH_JSON]

    mock_store = MagicMock()
    mock_store.search.return_value = [
        {"unit_id": "p_1", "unit_type": "paragraph", "score": 0.85,
         "unit_dict": _SAMPLE_IR["units"][1]}
    ]
    mock_store.get_document_summary.return_value = "테스트 문서 요약."
    mock_store.get_units_by_section.return_value = []

    editor = DocumentEditor(llm_client=mock_llm, vector_store=mock_store)
    editor._ir_cache["test-col"] = _SAMPLE_IR

    result = editor.multi_edit("test-col", "좀 더 구체적으로 수정해줘")

    assert isinstance(result, MultiEditResult)
    assert len(result.patches) == 1
    assert result.patches[0].valid is True
    assert result.patches[0].patch is not None
    assert result.summary == "테스트 문서 요약."


def test_multi_edit_skips_no_change_units():
    """multi_edit() must skip units where AnalyseStep returns no_change=True."""
    from src.pipeline.agent import MultiEditResult

    no_change_resp = json.dumps({
        "reasoning": "변경이 필요하지 않습니다",
        "section_plan": {
            "goal": "",
            "tone": "",
            "must_include": [],
            "forbidden": [],
            "length_policy": "keep",
            "edit_instruction": "",
        },
        "no_change": True,
    })

    mock_llm = MagicMock()
    mock_llm.complete.return_value = no_change_resp

    mock_store = MagicMock()
    mock_store.search.return_value = [
        {"unit_id": "p_1", "unit_type": "paragraph", "score": 0.85,
         "unit_dict": _SAMPLE_IR["units"][1]}
    ]
    mock_store.get_document_summary.return_value = ""
    mock_store.get_units_by_section.return_value = []

    editor = DocumentEditor(llm_client=mock_llm, vector_store=mock_store)
    editor._ir_cache["test-col"] = _SAMPLE_IR

    result = editor.multi_edit("test-col", "수정 요청")

    assert isinstance(result, MultiEditResult)
    assert len(result.patches) == 0  # all units skipped due to no_change=True
    # EditStep must NOT have been called
    assert mock_llm.complete.call_count == 1  # only the one AnalyseStep call


# ---------------------------------------------------------------------------
# SectionPlan / AnalyseStep
# ---------------------------------------------------------------------------

def test_analyse_step_returns_section_plan():
    """AnalyseStep must parse section_plan from LLM output and store it in extra."""
    from src.pipeline.steps import AnalyseStep
    from src.pipeline.agent import SectionPlan, StepInput

    analysis_response = json.dumps({
        "reasoning": "목표 내용이 불명확합니다",
        "section_plan": {
            "goal": "과제 목표를 명확히 기술한다",
            "tone": "formal",
            "must_include": ["주요 기술", "기대 효과"],
            "forbidden": ["중복 내용"],
            "length_policy": "expand",
            "edit_instruction": "기술 스택과 기대 효과를 구체적으로 추가하세요",
        },
        "no_change": False,
    })
    mock_llm = MagicMock()
    mock_llm.complete.return_value = analysis_response

    step_input = StepInput(
        user_request="더 구체적으로 수정해줘",
        target_unit=_SAMPLE_IR["units"][1],
        context_units=[],
        document_summary="요약",
    )
    out = AnalyseStep(mock_llm).run(step_input)

    assert "section_plan" in out.extra
    sp = out.extra["section_plan"]
    assert isinstance(sp, SectionPlan)
    assert sp.goal == "과제 목표를 명확히 기술한다"
    assert sp.tone == "formal"
    assert "주요 기술" in sp.must_include
    assert "기대 효과" in sp.must_include
    assert sp.forbidden == ["중복 내용"]
    assert sp.length_policy == "expand"
    assert sp.edit_instruction == "기술 스택과 기대 효과를 구체적으로 추가하세요"
    # Backwards-compat: edit_instruction also available at top level of extra
    assert out.extra["edit_instruction"] == sp.edit_instruction
    assert out.extra["no_change"] is False


def test_analyse_step_section_id_fallback():
    """AnalyseStep must use 'document' as section_id when target_unit has no parent_heading_id."""
    from src.pipeline.steps import AnalyseStep
    from src.pipeline.agent import StepInput

    mock_llm = MagicMock()
    mock_llm.complete.return_value = json.dumps({
        "reasoning": "분석",
        "section_plan": {
            "goal": "", "tone": "", "must_include": [], "forbidden": [],
            "length_policy": "keep", "edit_instruction": "",
        },
        "no_change": False,
    })
    step_input = StepInput(
        user_request="수정",
        target_unit=_SAMPLE_IR["units"][1],  # no parent_heading_id field
        context_units=[],
        document_summary="",
    )
    out = AnalyseStep(mock_llm).run(step_input)
    assert out.extra["section_plan"].section_id == "document"


def test_edit_step_passes_section_plan_to_prompt():
    """EditStep must include ## Section plan in the prompt when section_plan is in inp.extra."""
    from src.pipeline.steps import EditStep
    from src.pipeline.agent import SectionPlan, StepInput

    sp = SectionPlan(
        section_id="h_0",
        goal="목표 설명",
        tone="formal",
        must_include=["기술 스택"],
        forbidden=["중복"],
        length_policy="expand",
        edit_instruction="구체적으로 작성",
    )
    mock_llm = MagicMock()
    mock_llm.complete.return_value = json.dumps({"value": "새 내용", "reasoning": "이유"})

    step_input = StepInput(
        user_request="수정 요청",
        target_unit=_SAMPLE_IR["units"][1],
        context_units=[],
        document_summary="요약",
        extra={"section_plan": sp, "ir": _SAMPLE_IR},
    )
    EditStep(mock_llm).run(step_input)

    call_args = mock_llm.complete.call_args
    messages = call_args[0][0]
    user_content = messages[1]["content"]
    assert "## Section plan" in user_content
    assert "목표 설명" in user_content
    assert "기술 스택" in user_content
    assert "expand" in user_content
    # When section_plan is present, Pre-edit analysis block must be absent
    assert "Pre-edit analysis" not in user_content


# ---------------------------------------------------------------------------
# build_edit_prompt — section_plan rendering
# ---------------------------------------------------------------------------

def test_build_edit_prompt_with_section_plan():
    """build_edit_prompt must render ## Section plan block when section_plan is provided."""
    from src.pipeline.agent import SectionPlan

    sp = SectionPlan(
        section_id="h_0",
        goal="목표를 명확히 기술한다",
        tone="공식 문체",
        must_include=["핵심 기술", "기대 효과"],
        forbidden=["중복 내용"],
        length_policy="expand",
        edit_instruction="핵심 내용을 추가하세요",
    )
    messages = build_edit_prompt(
        request="수정 요청",
        target_unit=_SAMPLE_IR["units"][1],
        context_units=[],
        doc_summary="요약",
        section_plan=sp,
    )
    user_content = messages[1]["content"]
    assert "## Section plan" in user_content
    assert "목표를 명확히 기술한다" in user_content
    assert "핵심 기술" in user_content
    assert "중복 내용" in user_content
    assert "expand" in user_content
    assert "핵심 내용을 추가하세요" in user_content
    # section_plan replaces analysis block — Pre-edit analysis must be absent
    assert "Pre-edit analysis" not in user_content


def test_build_edit_prompt_without_section_plan_fallback():
    """build_edit_prompt must fall back to reasoning/edit_instruction when section_plan is None."""
    messages = build_edit_prompt(
        request="수정 요청",
        target_unit=_SAMPLE_IR["units"][1],
        context_units=[],
        doc_summary="요약",
        reasoning="분석 이유",
        edit_instruction="구체적 지시",
    )
    user_content = messages[1]["content"]
    assert "Pre-edit analysis" in user_content
    assert "분석 이유" in user_content
    assert "구체적 지시" in user_content
    assert "## Section plan" not in user_content


# ---------------------------------------------------------------------------
# DocumentInvariants / InvariantExtractor
# ---------------------------------------------------------------------------

def test_invariant_extractor_builds_section_index():
    """InvariantExtractor must walk heading units in position order."""
    from src.pipeline.invariants import InvariantExtractor

    inv = InvariantExtractor.extract(_SAMPLE_IR, "test-col")

    assert inv.document_id == "test-col"
    assert inv.summary == "테스트 문서 요약."
    assert len(inv.section_index) == 1  # _SAMPLE_IR has one heading: h_0
    si = inv.section_index[0]
    assert si.section_id == "h_0"
    assert si.heading_title == "과제 개요"
    assert si.depth == 2
    assert si.role == ""           # empty placeholder
    assert inv.style_rules == []
    assert inv.global_forbidden == []


def test_invariant_extractor_empty_ir():
    """InvariantExtractor must handle an IR with no headings gracefully."""
    from src.pipeline.invariants import InvariantExtractor

    empty_ir = {
        "$type": "document",
        "summary": "",
        "units": [_SAMPLE_IR["units"][1]],  # only a paragraph
    }
    inv = InvariantExtractor.extract(empty_ir, "col")
    assert inv.section_index == []
    assert inv.summary == ""


def test_load_document_caches_invariants():
    """load_document() must populate _invariants_cache after IR conversion."""
    editor, _, mock_store = _make_editor()
    with patch("src.pipeline.editor.HwpxToIR") as MockIR:
        MockIR.return_value.convert.return_value = _SAMPLE_IR
        collection_name = editor.load_document(FIXTURE_PATH)

    inv = editor.get_invariants(collection_name)
    assert inv is not None
    assert inv.document_id == collection_name
    assert len(inv.section_index) == 1
    assert inv.section_index[0].section_id == "h_0"


def test_get_invariants_returns_none_for_unknown_collection():
    """get_invariants() must return None when collection was not loaded."""
    editor, _, _ = _make_editor()
    assert editor.get_invariants("nonexistent") is None


# ---------------------------------------------------------------------------
# build_analysis_prompt — invariants rendering
# ---------------------------------------------------------------------------

def test_build_analysis_prompt_with_invariants():
    """build_analysis_prompt must render ## Document context block when invariants provided."""
    from src.pipeline.agent import DocumentInvariants, SectionInvariant

    inv = DocumentInvariants(
        document_id="test-col",
        summary="테스트 문서 요약.",
        section_index=[
            SectionInvariant(section_id="h_0", heading_title="과제 개요", role="", depth=1),
            SectionInvariant(section_id="h_1", heading_title="기술 개발 계획", role="", depth=2),
        ],
        style_rules=[],
        global_forbidden=[],
    )
    messages = build_analysis_prompt(
        target_unit=_SAMPLE_IR["units"][1],
        context_units=[],
        doc_summary="테스트 요약",
        user_request="수정 요청",
        invariants=inv,
    )
    user_content = messages[1]["content"]
    assert "## Document context" in user_content
    assert "테스트 문서 요약." in user_content
    assert "과제 개요" in user_content
    assert "기술 개발 계획" in user_content
    # Depth-2 heading should be indented more than depth-1
    idx_top = user_content.index("과제 개요")
    idx_sub = user_content.index("기술 개발 계획")
    line_top = user_content[user_content.rfind("\n", 0, idx_top) + 1:idx_top]
    line_sub = user_content[user_content.rfind("\n", 0, idx_sub) + 1:idx_sub]
    assert len(line_sub) > len(line_top), "Sub-heading must be indented more than top-level"


def test_build_analysis_prompt_without_invariants_fallback():
    """build_analysis_prompt must omit ## Document context when invariants is None."""
    messages = build_analysis_prompt(
        target_unit=_SAMPLE_IR["units"][1],
        context_units=[],
        doc_summary="테스트 요약",
        user_request="수정 요청",
    )
    user_content = messages[1]["content"]
    assert "## Document context" not in user_content
    # Existing ## Document summary block must still be present
    assert "## Document summary" in user_content
    assert "테스트 요약" in user_content


def test_analyse_step_passes_invariants_to_prompt():
    """AnalyseStep must include ## Document context in the prompt when invariants in extra."""
    from src.pipeline.steps import AnalyseStep
    from src.pipeline.agent import DocumentInvariants, SectionInvariant, StepInput

    inv = DocumentInvariants(
        document_id="test-col",
        summary="문서 요약",
        section_index=[
            SectionInvariant(section_id="h_0", heading_title="사업 개요", role="", depth=1),
        ],
        style_rules=[],
        global_forbidden=[],
    )
    mock_llm = MagicMock()
    mock_llm.complete.return_value = json.dumps({
        "reasoning": "분석",
        "section_plan": {
            "goal": "", "tone": "", "must_include": [], "forbidden": [],
            "length_policy": "keep", "edit_instruction": "",
        },
        "no_change": False,
    })

    step_input = StepInput(
        user_request="수정 요청",
        target_unit=_SAMPLE_IR["units"][1],
        context_units=[],
        document_summary="문서 요약",
        extra={"invariants": inv},
    )
    AnalyseStep(mock_llm).run(step_input)

    call_args = mock_llm.complete.call_args
    messages = call_args[0][0]
    user_content = messages[1]["content"]
    assert "## Document context" in user_content
    assert "사업 개요" in user_content


# ---------------------------------------------------------------------------
# validate_semantic
# ---------------------------------------------------------------------------

def test_validate_semantic_empty_value():
    """validate_semantic must reject empty or whitespace-only values."""
    unit = _SAMPLE_IR["units"][1]  # paragraph p_1
    valid, err = validate_semantic("", unit, None)
    assert valid is False
    assert "empty" in err.lower() or "whitespace" in err.lower()

    valid, err = validate_semantic("   ", unit, None)
    assert valid is False


def test_validate_semantic_exceeds_max_chars():
    """validate_semantic must reject values exceeding unit max_chars."""
    unit = _SAMPLE_IR["units"][0]  # heading h_0 with max_chars=60
    long_value = "가" * 61
    valid, err = validate_semantic(long_value, unit, None)
    assert valid is False
    assert "max_chars" in err or "60" in err


def test_validate_semantic_forbidden_expression():
    """validate_semantic must reject values containing a forbidden expression."""
    from src.pipeline.agent import SectionPlan

    sp = SectionPlan(
        section_id="h_0",
        goal="테스트",
        tone="formal",
        must_include=[],
        forbidden=["중복 내용"],
        length_policy="keep",
        edit_instruction="",
    )
    unit = _SAMPLE_IR["units"][1]
    valid, err = validate_semantic("이 문서에는 중복 내용이 포함되어 있습니다.", unit, sp)
    assert valid is False
    assert "중복 내용" in err


def test_validate_semantic_no_op_edit():
    """validate_semantic must reject values identical to the original."""
    unit = _SAMPLE_IR["units"][1]  # paragraph with text "본 과제는 LLM 기반 문서 편집 시스템을 개발한다."
    original = unit["text"]
    valid, err = validate_semantic(original, unit, None)
    assert valid is False
    assert "identical" in err.lower() or "no change" in err.lower()


def test_validate_semantic_valid_value():
    """validate_semantic must accept a non-empty, within-limits, changed value."""
    unit = _SAMPLE_IR["units"][1]  # paragraph p_1
    valid, err = validate_semantic("새로운 내용으로 수정된 문장입니다.", unit, None)
    assert valid is True
    assert err == ""


# ---------------------------------------------------------------------------
# stream_edit — valid/error payload
# ---------------------------------------------------------------------------

def test_stream_edit_yields_valid_false_on_semantic_failure():
    """stream_edit must emit valid=False in unit_done when value is a no-op."""
    editor, mock_llm, _ = _make_editor()
    # Return the exact original value → no-op → semantic validation fails
    original_text = _SAMPLE_IR["units"][1]["text"]
    noop_json = json.dumps({"value": original_text, "reasoning": "변경 없음"})
    mock_llm.stream.return_value = iter([noop_json])
    editor._ir_cache["test-col"] = _SAMPLE_IR

    events = list(editor.stream_edit("test-col", "스트리밍 테스트"))
    done_events = [e for e in events if e.get("event") == "unit_done"]
    assert len(done_events) == 1

    payload = json.loads(done_events[0]["data"])
    assert payload["valid"] is False
    assert payload["patch"] is None
    assert payload["error"] is not None


def test_stream_edit_yields_valid_true_on_success():
    """stream_edit must emit valid=True with full patch in unit_done on success."""
    editor, mock_llm, _ = _make_editor()
    valid_json = json.dumps({
        "value": "완전히 새로운 내용입니다.",
        "reasoning": "더 명확하게 수정",
    })
    mock_llm.stream.return_value = iter(["완전히 새로운", " 내용입니다.", '{"value":"완전히 새로운 내용입니다.","reasoning":"더 명확하게 수정"}'])
    # stream yields chunks that together form the JSON
    mock_llm.stream.return_value = iter([valid_json])
    editor._ir_cache["test-col"] = _SAMPLE_IR

    events = list(editor.stream_edit("test-col", "수정"))
    done_events = [e for e in events if e.get("event") == "unit_done"]
    assert len(done_events) == 1

    payload = json.loads(done_events[0]["data"])
    assert payload["valid"] is True
    assert payload["patch"]["field"] == "text"
    assert payload["patch"]["value"] == "완전히 새로운 내용입니다."
    assert payload["after"] == "완전히 새로운 내용입니다."
    assert payload["error"] is None


# ---------------------------------------------------------------------------
# Blank-form draft: stream_draft() must include table cells
# ---------------------------------------------------------------------------

# Minimal IR that resembles a blank form: a heading followed by a table whose
# cells are the actual fillable fields.  No paragraph units at all.
_BLANK_FORM_IR = {
    "$type": "document",
    "source_file": "blank_form.hwpx",
    "created_at": "2026-04-15T00:00:00Z",
    "summary": "",
    "external_context": None,
    "style_registry": {"charPrs": {}, "fonts": {}, "styles": {}},
    "units": [
        {
            "$type": "heading",
            "id": "h_0",
            "position": 0,
            "depth": 1,
            "numbering": "1.",
            "title": "사업 개요",
            "embedding_text": "1. 사업 개요",
            "constraints": {"max_chars": 60, "required": True},
            "preserved": {"styleIDRef": "2", "paraPrIDRef": "0", "charPrIDRef": "0"},
            "writable_fields": ["title"],
        },
        {
            "$type": "table",
            "id": "t_1",
            "position": 1,
            "caption": None,
            "row_count": 2,
            "col_count": 2,
            "embedding_text": "항목 | 내용",
            "cells": [
                {
                    "$type": "table_cell",
                    "id": "tc_1_0_0",
                    "table_id": "t_1",
                    "row": 0, "col": 0,
                    "is_header": True,
                    "text": "항목",
                    "embedding_text": "항목",
                    "constraints": {"max_chars": None, "required": True},
                    "preserved": {"col_span": 1, "row_span": 1, "styleIDRef": "0",
                                  "paraPrIDRef": "0", "charPrIDRef": "0", "border_fill_id": "1"},
                    "writable_fields": ["text"],
                },
                {
                    "$type": "table_cell",
                    "id": "tc_1_0_1",
                    "table_id": "t_1",
                    "row": 0, "col": 1,
                    "is_header": True,
                    "text": "내용",
                    "embedding_text": "내용",
                    "constraints": {"max_chars": None, "required": True},
                    "preserved": {"col_span": 1, "row_span": 1, "styleIDRef": "0",
                                  "paraPrIDRef": "0", "charPrIDRef": "0", "border_fill_id": "1"},
                    "writable_fields": ["text"],
                },
                {
                    "$type": "table_cell",
                    "id": "tc_1_1_0",
                    "table_id": "t_1",
                    "row": 1, "col": 0,
                    "is_header": False,
                    "text": "사업 목표",
                    "embedding_text": "사업 목표",
                    "constraints": {"max_chars": None, "required": True},
                    "preserved": {"col_span": 1, "row_span": 1, "styleIDRef": "0",
                                  "paraPrIDRef": "0", "charPrIDRef": "0", "border_fill_id": "1"},
                    "writable_fields": ["text"],
                },
                {
                    "$type": "table_cell",
                    "id": "tc_1_1_1",
                    "table_id": "t_1",
                    "row": 1, "col": 1,
                    "is_header": False,
                    "text": "",          # blank fillable field
                    "embedding_text": "",
                    "constraints": {"max_chars": None, "required": True},
                    "preserved": {"col_span": 1, "row_span": 1, "styleIDRef": "0",
                                  "paraPrIDRef": "0", "charPrIDRef": "0", "border_fill_id": "1"},
                    "writable_fields": ["text"],
                },
            ],
            "preserved": {"child_index": 1, "border_fill_id": "1", "table_width_hwpx": 45360},
        },
    ],
}


def _make_draft_editor(llm_patch_json: str) -> tuple["DocumentEditor", MagicMock]:
    """Editor with mocked LLM (stream) and a no-op vector store."""
    mock_llm = MagicMock()
    mock_llm.stream.return_value = iter([llm_patch_json])

    mock_store = MagicMock()
    mock_store.get_document_summary.return_value = ""
    mock_store.get_units_by_section.return_value = []

    editor = DocumentEditor(llm_client=mock_llm, vector_store=mock_store)
    return editor, mock_llm


def test_stream_draft_includes_table_cells():
    """stream_draft() must draft blank table cells and skip cells with existing content.

    Only blank (empty-text) units are draftable — the pipeline fills form fields,
    not units that already carry authored text.
    """
    patch_json = json.dumps({"value": "AI 기반 문서 자동화 플랫폼 개발", "reasoning": "초안 생성"})
    editor, _ = _make_draft_editor(patch_json)
    editor._ir_cache["blank-form"] = _BLANK_FORM_IR

    events = list(editor.stream_draft("blank-form", "AI 스타트업 배경 텍스트"))

    started_ids = {
        json.loads(e["data"])["unit_id"]
        for e in events if e.get("event") == "unit_start"
    }
    # Only the blank fillable cell (text="") must be drafted.
    assert "tc_1_1_1" in started_ids, "Blank fillable cell must be scheduled for drafting"
    # Cells with existing content must NOT be drafted.
    assert "tc_1_0_0" not in started_ids, "Header cell with content must not be drafted"
    assert "tc_1_1_0" not in started_ids, "Row-label cell with content must not be drafted"
    # Heading with non-empty title must NOT be drafted.
    assert "h_0" not in started_ids, "Heading with existing title must not be drafted"

    # all_done event must be emitted even if only one unit is drafted.
    all_done = [e for e in events if e.get("event") == "all_done"]
    assert len(all_done) == 1


def test_stream_draft_document_order_blank_cells_only():
    """Only blank units reach the draft stream; document order is preserved."""
    patch_json = json.dumps({"value": "생성된 내용", "reasoning": "초안"})
    editor, _ = _make_draft_editor(patch_json)
    editor._ir_cache["blank-form"] = _BLANK_FORM_IR

    events = list(editor.stream_draft("blank-form", "배경 텍스트"))

    started = [
        json.loads(e["data"])["unit_id"]
        for e in events if e.get("event") == "unit_start"
    ]
    # Only tc_1_1_1 is blank in _BLANK_FORM_IR — it must appear exactly once.
    assert started == ["tc_1_1_1"], (
        "Only the blank fillable cell must be drafted; "
        f"got {started}"
    )


def test_stream_draft_skips_all_units_when_document_is_fully_authored():
    """stream_draft() must emit all_done with zero patches when every unit has content."""
    patch_json = json.dumps({
        "value": "본 과제는 자연어 기반 HWPX 자동화 시스템을 개발한다.",
        "reasoning": "구체적으로 수정",
    })
    editor, _ = _make_draft_editor(patch_json)
    # _SAMPLE_IR has heading(title), paragraph(text), and table_cell(text) — all non-empty.
    editor._ir_cache["normal-doc"] = _SAMPLE_IR

    events = list(editor.stream_draft("normal-doc", "배경 텍스트"))

    started_ids = {
        json.loads(e["data"])["unit_id"]
        for e in events if e.get("event") == "unit_start"
    }
    # No unit should be drafted when all content is already authored.
    assert started_ids == set(), (
        f"Fully-authored document must produce no draft events; got {started_ids}"
    )
    all_done = [e for e in events if e.get("event") == "all_done"]
    assert len(all_done) == 1


# ---------------------------------------------------------------------------
# Blank-form UI tree: get_document_units() must expose table cells
# ---------------------------------------------------------------------------

def test_get_document_units_includes_table_cells():
    """get_document_units() must return table_cell TreeUnit entries for blank forms."""
    from fastapi.testclient import TestClient
    from main import app
    from src.api.dependencies import get_editor

    mock_editor = MagicMock()
    mock_editor.get_ir.return_value = _BLANK_FORM_IR

    with TestClient(app) as client:
        app.dependency_overrides[get_editor] = lambda: mock_editor
        try:
            resp = client.get("/documents/blank-form/units")
        finally:
            app.dependency_overrides.clear()

    assert resp.status_code == 200
    data = resp.json()
    unit_ids = {u["unit_id"] for u in data["units"]}
    unit_types = {u["unit_type"] for u in data["units"]}

    assert "table_cell" in unit_types, "table_cell units must appear in the tree response"
    assert "tc_1_1_1" in unit_ids, "Blank fillable cell must be in the tree"
    assert "h_0" in unit_ids, "Heading must still be in the tree"


def test_get_document_units_blank_cell_display_text():
    """Blank table cells must render a descriptive placeholder, not an empty string."""
    from fastapi.testclient import TestClient
    from main import app
    from src.api.dependencies import get_editor

    mock_editor = MagicMock()
    mock_editor.get_ir.return_value = _BLANK_FORM_IR

    with TestClient(app) as client:
        app.dependency_overrides[get_editor] = lambda: mock_editor
        try:
            resp = client.get("/documents/blank-form/units")
        finally:
            app.dependency_overrides.clear()

    assert resp.status_code == 200
    blank_unit = next(
        (u for u in resp.json()["units"] if u["unit_id"] == "tc_1_1_1"), None
    )
    assert blank_unit is not None
    assert blank_unit["text"] != "", "Blank cell must have a non-empty display text"


def test_get_document_units_excludes_guidance_paragraphs():
    """※-prefixed guidance paragraphs must not appear in the document tree."""
    from fastapi.testclient import TestClient
    from main import app
    from src.api.dependencies import get_editor

    ir_with_guidance = {
        "$type": "document",
        "source_file": "test.hwpx",
        "created_at": "2026-04-17T00:00:00Z",
        "summary": "",
        "external_context": None,
        "style_registry": {},
        "units": [
            {"$type": "heading", "id": "h_0", "position": 0, "depth": 1,
             "numbering": "1.", "title": "사업 개요",
             "slot_class": "non_fill_target"},
            {"$type": "paragraph", "id": "p_1", "position": 1,
             "level": "main", "text": "",
             "slot_class": "detail_slot"},
            {"$type": "paragraph", "id": "p_2", "position": 2,
             "level": "main",
             "text": "※ 사업 목표 달성을 위한 세부추진 계획을 작성하시오",
             "slot_class": "non_fill_target"},
            {"$type": "paragraph", "id": "p_3", "position": 3,
             "level": "main",
             "text": "※ 제품·서비스 개발 또는 개선에 대해 기술하시오",
             "slot_class": "non_fill_target"},
        ],
    }

    mock_editor = MagicMock()
    mock_editor.get_ir.return_value = ir_with_guidance

    with TestClient(app) as client:
        app.dependency_overrides[get_editor] = lambda: mock_editor
        try:
            resp = client.get("/documents/test/units")
        finally:
            app.dependency_overrides.clear()

    assert resp.status_code == 200
    unit_ids = {u["unit_id"] for u in resp.json()["units"]}

    assert "h_0" in unit_ids, "Heading must be in the tree"
    assert "p_1" in unit_ids, "Draftable paragraph must be in the tree"
    assert "p_2" not in unit_ids, "※ guidance must NOT be in the tree"
    assert "p_3" not in unit_ids, "※ guidance must NOT be in the tree"


# ---------------------------------------------------------------------------
# Blank-form edit targeting: _retrieve() must be able to select table cells
# ---------------------------------------------------------------------------

def test_retrieve_selects_table_cell_from_similarity():
    """_retrieve() must select a table_cell as target when similarity search returns one."""
    mock_llm = MagicMock()
    mock_store = MagicMock()

    blank_cell = _BLANK_FORM_IR["units"][1]["cells"][3]  # tc_1_1_1 — blank fillable cell
    mock_store.search.return_value = [
        {
            "unit_id": blank_cell["id"],
            "unit_type": "table_cell",
            "score": 0.80,
            "unit_dict": blank_cell,
        }
    ]
    mock_store.get_document_summary.return_value = ""
    mock_store.get_units_by_section.return_value = []

    editor = DocumentEditor(llm_client=mock_llm, vector_store=mock_store)
    editor._ir_cache["blank-form"] = _BLANK_FORM_IR

    _, _, target = editor._retrieve("blank-form", "사업 목표 내용을 작성해줘", _BLANK_FORM_IR)

    assert target is not None, "_retrieve() must return a target unit"
    assert target.get("id") == blank_cell["id"], (
        "target_unit must be the blank table cell returned by similarity search"
    )
    assert target.get("$type") == "table_cell"


def test_retrieve_fallback_selects_table_cell_when_search_empty():
    """_retrieve() fallback must reach into tables when retrieval returns nothing
    and the IR has no paragraph or heading editable at top level."""
    mock_llm = MagicMock()
    mock_store = MagicMock()
    mock_store.search.return_value = []            # retrieval returns nothing
    mock_store.get_document_summary.return_value = ""
    mock_store.get_units_by_section.return_value = []

    # IR that has only a table, no top-level paragraphs
    table_only_ir = {
        "$type": "document",
        "source_file": "blank.hwpx",
        "created_at": "2026-04-15T00:00:00Z",
        "summary": "",
        "external_context": None,
        "style_registry": {},
        "units": [
            {
                "$type": "table",
                "id": "t_0",
                "position": 0,
                "caption": None,
                "row_count": 1, "col_count": 1,
                "embedding_text": "",
                "cells": [
                    {
                        "$type": "table_cell",
                        "id": "tc_0_0_0",
                        "table_id": "t_0",
                        "row": 0, "col": 0,
                        "is_header": False,
                        "text": "",
                        "embedding_text": "",
                        "constraints": {"max_chars": None, "required": True},
                        "preserved": {"col_span": 1, "row_span": 1,
                                      "styleIDRef": "", "paraPrIDRef": "",
                                      "charPrIDRef": "", "border_fill_id": ""},
                        "writable_fields": ["text"],
                    }
                ],
                "preserved": {"child_index": 0, "border_fill_id": "", "table_width_hwpx": 0},
            }
        ],
    }

    editor = DocumentEditor(llm_client=mock_llm, vector_store=mock_store)
    editor._ir_cache["table-only"] = table_only_ir

    _, _, target = editor._retrieve("table-only", "내용을 입력해줘", table_only_ir)

    assert target is not None, "_retrieve() fallback must return a table cell for table-only IR"
    assert target.get("$type") == "table_cell"
    assert target.get("id") == "tc_0_0_0"


def test_retrieve_paragraph_preference_unchanged():
    """_retrieve() must still prefer paragraphs over headings for normal docs."""
    mock_llm = MagicMock()
    mock_store = MagicMock()
    mock_store.search.return_value = [
        {"unit_id": "p_1", "unit_type": "paragraph", "score": 0.9,
         "unit_dict": _SAMPLE_IR["units"][1]},
        {"unit_id": "h_0", "unit_type": "heading", "score": 0.7,
         "unit_dict": _SAMPLE_IR["units"][0]},
    ]
    mock_store.get_document_summary.return_value = "요약"
    mock_store.get_units_by_section.return_value = []

    editor = DocumentEditor(llm_client=mock_llm, vector_store=mock_store)
    editor._ir_cache["normal"] = _SAMPLE_IR

    _, _, target = editor._retrieve("normal", "과제 내용 수정", _SAMPLE_IR)

    assert target is not None
    assert target.get("$type") == "paragraph", (
        "Paragraph must still be preferred over heading for normal documents"
    )


# ---------------------------------------------------------------------------
# _is_draftable() unit tests
# ---------------------------------------------------------------------------

def test_is_draftable_blank_table_cell():
    """Blank table cells must be draftable."""
    from src.pipeline.editor import _is_draftable
    cell = {"$type": "table_cell", "text": ""}
    assert _is_draftable(cell) is True


def test_is_draftable_non_blank_table_cell():
    """Table cells with existing content must NOT be draftable."""
    from src.pipeline.editor import _is_draftable
    cell = {"$type": "table_cell", "text": "항목"}
    assert _is_draftable(cell) is False


def test_is_draftable_blank_heading():
    """Headings with empty title must be draftable."""
    from src.pipeline.editor import _is_draftable
    h = {"$type": "heading", "title": ""}
    assert _is_draftable(h) is True


def test_is_draftable_non_blank_heading():
    """Headings with existing title must NOT be draftable."""
    from src.pipeline.editor import _is_draftable
    h = {"$type": "heading", "title": "1. 사업 개요"}
    assert _is_draftable(h) is False


def test_is_draftable_blank_paragraph():
    """Paragraphs with empty text must be draftable."""
    from src.pipeline.editor import _is_draftable
    p = {"$type": "paragraph", "text": ""}
    assert _is_draftable(p) is True


def test_is_draftable_structural_marker_paragraph():
    """Bare structural marker paragraphs (text='-') ARE draftable blank slots."""
    from src.pipeline.editor import _is_draftable
    p = {"$type": "paragraph", "text": "-"}
    assert _is_draftable(p) is True


def test_is_draftable_circle_marker_paragraph():
    """Bare '○' paragraph is a draftable blank slot."""
    from src.pipeline.editor import _is_draftable
    p = {"$type": "paragraph", "text": "○"}
    assert _is_draftable(p) is True


def test_is_draftable_guidance_note_not_draftable():
    """※-prefixed guidance paragraphs must NOT be draftable (they are notes, not slots)."""
    from src.pipeline.editor import _is_draftable
    p = {"$type": "paragraph", "text": "※ 이 항목은 필수 입력 사항입니다."}
    assert _is_draftable(p) is False


def test_is_draftable_numbering_only_heading():
    """Headings where title equals the numbering label are blank placeholder headings."""
    from src.pipeline.editor import _is_draftable
    h = {"$type": "heading", "title": "(가)", "numbering": "(가)"}
    assert _is_draftable(h) is True


def test_is_draftable_authored_heading_not_draftable():
    """Headings with real title content beyond the numbering must NOT be draftable."""
    from src.pipeline.editor import _is_draftable
    h = {"$type": "heading", "title": "(가) 시장 현황", "numbering": "(가)"}
    assert _is_draftable(h) is False


def test_is_draftable_circle_prefix_table_cell():
    """Table cells starting with ○ are instruction-placeholder cells and must be draftable."""
    from src.pipeline.editor import _is_draftable
    cell = {"$type": "table_cell", "text": "○ 상용화 대상 제품·서비스 및 시장을 작성하시오"}
    assert _is_draftable(cell) is True


def test_is_draftable_authored_paragraph():
    """Paragraphs with authored content must NOT be draftable."""
    from src.pipeline.editor import _is_draftable
    p = {"$type": "paragraph", "text": "본 과제는 LLM 기반 시스템을 개발한다."}
    assert _is_draftable(p) is False


def test_collect_draft_units_excludes_authored_content():
    """_collect_draft_units must exclude all units that already carry content."""
    from src.pipeline.editor import _collect_draft_units
    # IR with a mix of blank and filled units
    units = [
        {"$type": "heading", "id": "h_0", "position": 0, "title": "1. 제목"},   # filled
        {"$type": "heading", "id": "h_1", "position": 1, "title": ""},           # blank
        {"$type": "paragraph", "id": "p_2", "position": 2, "text": "설명"},      # filled
        {"$type": "paragraph", "id": "p_3", "position": 3, "text": ""},          # blank
        {
            "$type": "table", "id": "t_4", "position": 4,
            "cells": [
                {"$type": "table_cell", "id": "tc_4_0_0", "row": 0, "col": 0,
                 "text": "항목"},   # filled
                {"$type": "table_cell", "id": "tc_4_0_1", "row": 0, "col": 1,
                 "text": ""},       # blank
            ],
        },
    ]
    draftable = _collect_draft_units(units)
    ids = [u["id"] for u in draftable]
    assert "h_1" in ids,      "Blank heading must be draftable"
    assert "p_3" in ids,      "Blank paragraph must be draftable"
    assert "tc_4_0_1" in ids, "Blank table cell must be draftable"
    assert "h_0" not in ids,  "Filled heading must not be draftable"
    assert "p_2" not in ids,  "Filled paragraph must not be draftable"
    assert "tc_4_0_0" not in ids, "Filled table cell must not be draftable"


# ---------------------------------------------------------------------------
# _is_draftable() — ○-prefix instruction / label distinction for paragraphs
# ---------------------------------------------------------------------------

def test_is_draftable_circle_instruction_paragraph():
    """A ○-prefixed paragraph with long instruction body is draftable (replace instruction)."""
    from src.pipeline.editor import _is_draftable
    p = {"$type": "paragraph",
         "text": "○ 상용화 대상 제품·서비스의 특성 및 기술 우위성을 간략하게 작성(500자 내외)"}
    assert _is_draftable(p) is True, "Long ○-prefix instruction must be draftable"


def test_is_draftable_circle_verb_paragraph():
    """A ○-prefixed paragraph containing an instruction verb is draftable."""
    from src.pipeline.editor import _is_draftable
    p = {"$type": "paragraph", "text": "○ 사업 내용을 요약 작성하시오"}
    assert _is_draftable(p) is True, "○-prefix paragraph with instruction verb must be draftable"


def test_is_draftable_circle_label_paragraph():
    """A short ○-prefixed paragraph without instruction verbs is a preserved field label."""
    from src.pipeline.editor import _is_draftable
    p = {"$type": "paragraph", "text": "○ 사업책임자"}
    assert _is_draftable(p) is False, "Short ○-prefix field label must NOT be draftable"


def test_is_draftable_guidance_note_not_draftable_explicit():
    """※-prefixed guidance paragraphs are not structural headings and not edit targets."""
    from src.pipeline.editor import _is_draftable
    # Long ※ paragraph — must not accidentally match ○ or marker path
    p = {"$type": "paragraph",
         "text": "※ 작성 요령: 각 항목을 사실에 근거하여 간결하게 작성하시오."}
    assert _is_draftable(p) is False, "※ guidance must not be a draft target"


# ---------------------------------------------------------------------------
# _retrieve() — strong field-label priority (table_cell beats paragraph)
# ---------------------------------------------------------------------------

def test_retrieve_table_cell_top_result_beats_paragraph():
    """When the top similarity result is a table_cell, it must be used as target
    even if a paragraph is also present in the results.

    This enforces strong field-label priority: a labeled form cell that ranks
    #1 in similarity must not be overridden by a lower-ranked paragraph.
    """
    mock_llm = MagicMock()
    mock_store = MagicMock()

    cell = _BLANK_FORM_IR["units"][1]["cells"][3]  # tc_1_1_1 — blank fillable cell
    paragraph = _SAMPLE_IR["units"][1]             # p_1 — a regular paragraph

    # Table cell ranks #1 (score 0.88), paragraph ranks #2 (score 0.60).
    mock_store.search.return_value = [
        {"unit_id": cell["id"],    "unit_type": "table_cell", "score": 0.88,
         "unit_dict": cell},
        {"unit_id": paragraph["id"], "unit_type": "paragraph", "score": 0.60,
         "unit_dict": paragraph},
    ]
    mock_store.get_document_summary.return_value = ""
    mock_store.get_units_by_section.return_value = []

    editor = DocumentEditor(llm_client=mock_llm, vector_store=mock_store)
    editor._ir_cache["mixed"] = _BLANK_FORM_IR

    _, _, target = editor._retrieve("mixed", "사업책임자 항목을 채워줘", _BLANK_FORM_IR)

    assert target is not None
    assert target.get("$type") == "table_cell", (
        "Top-ranked table_cell must be selected over a lower-ranked paragraph"
    )
    assert target.get("id") == cell["id"]


def test_retrieve_paragraph_still_preferred_over_lower_ranked_heading():
    """Paragraph preference over headings must be unaffected by the table_cell fix."""
    mock_llm = MagicMock()
    mock_store = MagicMock()

    # Heading ranks #1, paragraph ranks #2 — paragraph must still win.
    mock_store.search.return_value = [
        {"unit_id": "h_0", "unit_type": "heading", "score": 0.92,
         "unit_dict": _SAMPLE_IR["units"][0]},
        {"unit_id": "p_1", "unit_type": "paragraph", "score": 0.75,
         "unit_dict": _SAMPLE_IR["units"][1]},
    ]
    mock_store.get_document_summary.return_value = "요약"
    mock_store.get_units_by_section.return_value = []

    editor = DocumentEditor(llm_client=mock_llm, vector_store=mock_store)
    editor._ir_cache["normal"] = _SAMPLE_IR

    _, _, target = editor._retrieve("normal", "기술 내용 수정", _SAMPLE_IR)

    assert target is not None
    assert target.get("$type") == "paragraph", (
        "Paragraph must still be preferred over a top-ranked heading"
    )


# ---------------------------------------------------------------------------
# build_draft_prompt — field-type detection and skip policy
# ---------------------------------------------------------------------------

# Minimal IR for a form with person-name and organization-name cells.
_TYPED_FORM_IR = {
    "$type": "document",
    "source_file": "typed_form.hwpx",
    "created_at": "2026-04-16T00:00:00Z",
    "summary": "",
    "external_context": None,
    "style_registry": {},
    "units": [
        {
            "$type": "heading",
            "id": "h_0", "position": 0, "depth": 1,
            "numbering": "1.", "title": "",
            "embedding_text": "1.",
            "constraints": {"max_chars": 60, "required": True},
            "preserved": {"styleIDRef": "2", "paraPrIDRef": "0", "charPrIDRef": "0"},
            "writable_fields": ["title"],
        },
        {
            "$type": "table",
            "id": "t_1", "position": 1,
            "caption": None, "row_count": 2, "col_count": 2,
            "embedding_text": "항목 | 내용 | 사업책임자",
            "cells": [
                {"$type": "table_cell", "id": "tc_1_0_0", "table_id": "t_1",
                 "row": 0, "col": 0, "is_header": True, "text": "항목",
                 "embedding_text": "항목",
                 "constraints": {"max_chars": None, "required": True},
                 "preserved": {"col_span": 1, "row_span": 1, "styleIDRef": "",
                               "paraPrIDRef": "", "charPrIDRef": "", "border_fill_id": ""},
                 "writable_fields": ["text"]},
                {"$type": "table_cell", "id": "tc_1_0_1", "table_id": "t_1",
                 "row": 0, "col": 1, "is_header": True, "text": "내용",
                 "embedding_text": "내용",
                 "constraints": {"max_chars": None, "required": True},
                 "preserved": {"col_span": 1, "row_span": 1, "styleIDRef": "",
                               "paraPrIDRef": "", "charPrIDRef": "", "border_fill_id": ""},
                 "writable_fields": ["text"]},
                {"$type": "table_cell", "id": "tc_1_1_0", "table_id": "t_1",
                 "row": 1, "col": 0, "is_header": False, "text": "사업책임자",
                 "embedding_text": "사업책임자",
                 "constraints": {"max_chars": None, "required": True},
                 "preserved": {"col_span": 1, "row_span": 1, "styleIDRef": "",
                               "paraPrIDRef": "", "charPrIDRef": "", "border_fill_id": ""},
                 "writable_fields": ["text"]},
                {"$type": "table_cell", "id": "tc_1_1_1", "table_id": "t_1",
                 "row": 1, "col": 1, "is_header": False, "text": "",
                 "embedding_text": "",
                 "constraints": {"max_chars": None, "required": True},
                 "preserved": {"col_span": 1, "row_span": 1, "styleIDRef": "",
                               "paraPrIDRef": "", "charPrIDRef": "", "border_fill_id": ""},
                 "writable_fields": ["text"]},
            ],
            "preserved": {"child_index": 1, "border_fill_id": "", "table_width_hwpx": 0},
        },
    ],
}

# Context units for typed-form tests: include the parent table so _detect_field_type
# can look up the row-header label.
_TYPED_FORM_CONTEXT_UNITS = [_TYPED_FORM_IR["units"][1]]  # the table unit


def test_draft_prompt_person_identity_hint_in_system():
    """build_draft_prompt must include person-identity hint for a cell labeled '사업책임자'."""
    from src.pipeline.prompt_builder import build_draft_prompt

    blank_cell = _TYPED_FORM_IR["units"][1]["cells"][3]  # tc_1_1_1, row-label = 사업책임자
    messages = build_draft_prompt(
        target_unit=blank_cell,
        context_units=_TYPED_FORM_CONTEXT_UNITS,
        doc_summary="",
        background_text="배경 정보입니다.",
    )
    system_content = messages[0]["content"]
    assert "person" in system_content.lower() or "사람" in system_content or "이름" in system_content or "person name" in system_content.lower(), (
        "System prompt must include a person-identity hint for a '사업책임자' cell"
    )
    assert "skip" in system_content.lower(), (
        "System prompt must mention the skip option"
    )


def test_draft_prompt_heading_title_constraint_in_system():
    """build_draft_prompt for a heading unit must mention short/title constraint."""
    from src.pipeline.prompt_builder import build_draft_prompt

    blank_heading = _TYPED_FORM_IR["units"][0]  # h_0, $type=heading, title=""
    messages = build_draft_prompt(
        target_unit=blank_heading,
        context_units=[],
        doc_summary="",
        background_text="배경 정보입니다.",
    )
    system_content = messages[0]["content"]
    assert "heading" in system_content.lower() or "title" in system_content.lower() or "short" in system_content.lower(), (
        "System prompt must mention short/title constraint for heading units"
    )


def test_draft_prompt_skip_always_mentioned_in_system():
    """build_draft_prompt system message must always mention the skip option."""
    from src.pipeline.prompt_builder import build_draft_prompt

    messages = build_draft_prompt(
        target_unit=_BLANK_FORM_IR["units"][1]["cells"][3],  # generic blank cell
        context_units=[],
        doc_summary="",
        background_text="배경 정보.",
    )
    system_content = messages[0]["content"]
    assert "skip" in system_content.lower(), (
        "System prompt must always mention the skip option for draft generation"
    )


def test_draft_prompt_local_marker_hint_in_user_message():
    """build_draft_prompt must add local marker hint when context paragraphs use '- ' prefix."""
    from src.pipeline.prompt_builder import build_draft_prompt

    # Context unit with preserved prefix "- " (simulating a dash-prefixed bullet line)
    dash_context_unit = {
        "$type": "paragraph",
        "id": "p_ctx",
        "position": 5,
        "level": "sub",
        "text": "기존 내용",
        "embedding_text": "기존 내용",
        "constraints": {},
        "preserved": {"styleIDRef": "0", "paraPrIDRef": "0", "charPrIDRef": "0", "prefix": "- "},
        "writable_fields": ["text"],
    }
    target = {
        "$type": "paragraph",
        "id": "p_blank",
        "position": 6,
        "level": "sub",
        "text": "",
        "embedding_text": "",
        "constraints": {"max_chars": None, "required": True},
        "preserved": {"styleIDRef": "0", "paraPrIDRef": "0", "charPrIDRef": "0", "prefix": "- "},
        "writable_fields": ["text"],
    }
    messages = build_draft_prompt(
        target_unit=target,
        context_units=[dash_context_unit],
        doc_summary="",
        background_text="배경 정보.",
    )
    user_content = messages[1]["content"]
    assert "- " in user_content, (
        "User message must include the local marker hint when context uses '- ' prefix"
    )


# ---------------------------------------------------------------------------
# stream_draft — skip signal emits skipped unit_done event
# ---------------------------------------------------------------------------

_HEADING_ONLY_IR = {
    "$type": "document",
    "source_file": "heading_only.hwpx",
    "created_at": "2026-04-15T00:00:00Z",
    "summary": "",
    "external_context": None,
    "style_registry": {"charPrs": {}, "fonts": {}, "styles": {}},
    "units": [
        {
            "$type": "heading",
            "id": "h_0",
            "position": 0,
            "depth": 1,
            "numbering": "1.",
            "title": "",  # blank — this becomes a draft target
            "embedding_text": "1.",
            "constraints": {"max_chars": 60, "required": True},
            "preserved": {"styleIDRef": "2", "paraPrIDRef": "0", "charPrIDRef": "0"},
            "writable_fields": ["title"],
        },
    ],
}


def test_stream_draft_skip_signal_emits_skipped_event():
    """When the LLM returns {skip: true}, stream_draft must emit a unit_done
    with skipped=True.  Uses a heading unit (still reaches LLM after the
    Phase 4 author_manual cut for unguided detail slots)."""
    from src.pipeline.slot_classifier import classify_ir_units
    skip_json = json.dumps({"skip": True, "reasoning": "배경 정보에 사업책임자 이름 없음"})
    editor, _ = _make_draft_editor(skip_json)
    ir = dict(_HEADING_ONLY_IR)
    ir["units"] = [dict(u) for u in _HEADING_ONLY_IR["units"]]
    classify_ir_units(ir)
    editor._ir_cache["heading-only"] = ir

    events = list(editor.stream_draft("heading-only", "배경 텍스트"))

    done_events = [e for e in events if e.get("event") == "unit_done"]
    assert len(done_events) == 1, "Exactly one unit_done event must be emitted"

    payload = json.loads(done_events[0]["data"])
    assert payload["valid"] is False, "Skipped unit must have valid=False"
    assert payload.get("skipped") is True, "Skipped unit must have skipped=True"
    assert payload["patch"] is None, "Skipped unit must have patch=None"
    assert payload["error"] is None, "Skipped unit must have error=None (not an error)"
    assert "배경 정보" in payload.get("reasoning", ""), (
        "Skip reasoning must be preserved in unit_done payload"
    )


def test_stream_draft_skip_does_not_add_to_patches():
    """Skipped units must not appear in the all_done patches list."""
    from src.pipeline.slot_classifier import classify_ir_units
    skip_json = json.dumps({"skip": True, "reasoning": "정보 없음"})
    editor, _ = _make_draft_editor(skip_json)
    ir = dict(_HEADING_ONLY_IR)
    ir["units"] = [dict(u) for u in _HEADING_ONLY_IR["units"]]
    classify_ir_units(ir)
    editor._ir_cache["heading-only"] = ir

    events = list(editor.stream_draft("heading-only", "배경 텍스트"))

    all_done = next(e for e in events if e.get("event") == "all_done")
    payload = json.loads(all_done["data"])
    assert payload["total_edited"] == 0, "Skipped unit must not count as edited"
    assert payload["patches"] == [], "Skipped unit must not appear in patches list"


# ---------------------------------------------------------------------------
# Phase 5-A: author_manual events carry section skeletons
# ---------------------------------------------------------------------------

def test_stream_draft_author_manual_event_includes_skeleton():
    """Manual-author unit_done events must carry a skeleton block with
    section_type, title, bullets, and the LLM must not be called."""
    from src.pipeline.slot_classifier import classify_ir_units

    # A blank body paragraph under a "기대효과" section — skeleton selection
    # should resolve to the "effect" type via heading chain keyword.
    ir = {
        "$type": "document",
        "source_file": "m.hwpx",
        "created_at": "2026-04-15T00:00:00Z",
        "summary": "",
        "external_context": None,
        "style_registry": {"charPrs": {}, "fonts": {}, "styles": {}},
        "units": [
            {
                "$type": "heading", "id": "h_0", "position": 0,
                "depth": 1, "numbering": "1.", "title": "기대효과",
                "embedding_text": "1. 기대효과",
                "constraints": {}, "preserved": {"styleIDRef": "2"},
                "writable_fields": ["title"],
            },
            {
                "$type": "paragraph", "id": "p_1", "position": 1,
                "text": "", "embedding_text": "",
                "constraints": {}, "preserved": {},
                "writable_fields": ["text"],
            },
        ],
    }
    classify_ir_units(ir)
    editor, mock_llm = _make_draft_editor("")
    editor._ir_cache["m"] = ir

    events = list(editor.stream_draft("m", "배경"))

    done_events = [e for e in events if e.get("event") == "unit_done"]
    assert len(done_events) >= 1

    # Find the manual event for p_1
    manual = None
    for ev in done_events:
        payload = json.loads(ev["data"])
        if payload.get("manual"):
            manual = payload
            break
    assert manual is not None, "Expected a manual unit_done event"
    assert manual["fill_mode"] == "author_manual"
    # Phase 6-A: event must carry the writable field name so the frontend
    # can build an EditPatch from user-authored text without guessing.
    assert manual["field"] == "text"
    assert "skeleton" in manual
    sk = manual["skeleton"]
    assert sk["type"] == "effect"
    assert sk.get("title")
    assert len(sk.get("bullets", [])) >= 1
    # LLM must not be invoked for manual slots
    mock_llm.stream.assert_not_called()


def test_stream_draft_author_manual_swot_skeleton_by_position():
    """SWOT body cells get quadrant-specific skeletons based on (row, col)."""
    from src.pipeline.slot_classifier import classify_ir_units
    from src.pipeline.template_scaffold import extract_template_scaffold

    # Minimal 2x2 SWOT-like fixture that the scaffold classifies as swot_table:
    # row 0/2 are label rows, row 1/3 are content.  Keep it compact but honest.
    ir = {
        "$type": "document",
        "source_file": "swot.hwpx",
        "created_at": "2026-04-15T00:00:00Z",
        "summary": "",
        "external_context": None,
        "style_registry": {"charPrs": {}, "fonts": {}, "styles": {}},
        "units": [
            {
                "$type": "table", "id": "t_1", "position": 0,
                "row_count": 4, "col_count": 2,
                "embedding_text": "강점 | 약점",
                "cells": [
                    {"$type": "table_cell", "id": "tc_1_0_0", "table_id": "t_1",
                     "row": 0, "col": 0, "is_header": True,
                     "text": "강점(Strength)", "embedding_text": "강점",
                     "constraints": {}, "preserved": {},
                     "writable_fields": []},
                    {"$type": "table_cell", "id": "tc_1_0_1", "table_id": "t_1",
                     "row": 0, "col": 1, "is_header": True,
                     "text": "약점(Weakness)", "embedding_text": "약점",
                     "constraints": {}, "preserved": {},
                     "writable_fields": []},
                    {"$type": "table_cell", "id": "tc_1_1_0", "table_id": "t_1",
                     "row": 1, "col": 0, "is_header": False,
                     "text": "", "embedding_text": "",
                     "constraints": {}, "preserved": {},
                     "writable_fields": ["text"]},
                    {"$type": "table_cell", "id": "tc_1_1_1", "table_id": "t_1",
                     "row": 1, "col": 1, "is_header": False,
                     "text": "", "embedding_text": "",
                     "constraints": {}, "preserved": {},
                     "writable_fields": ["text"]},
                    {"$type": "table_cell", "id": "tc_1_2_0", "table_id": "t_1",
                     "row": 2, "col": 0, "is_header": True,
                     "text": "위기(Threat)", "embedding_text": "위기",
                     "constraints": {}, "preserved": {},
                     "writable_fields": []},
                    {"$type": "table_cell", "id": "tc_1_2_1", "table_id": "t_1",
                     "row": 2, "col": 1, "is_header": True,
                     "text": "기회(Opportunity)", "embedding_text": "기회",
                     "constraints": {}, "preserved": {},
                     "writable_fields": []},
                    {"$type": "table_cell", "id": "tc_1_3_0", "table_id": "t_1",
                     "row": 3, "col": 0, "is_header": False,
                     "text": "", "embedding_text": "",
                     "constraints": {}, "preserved": {},
                     "writable_fields": ["text"]},
                    {"$type": "table_cell", "id": "tc_1_3_1", "table_id": "t_1",
                     "row": 3, "col": 1, "is_header": False,
                     "text": "", "embedding_text": "",
                     "constraints": {}, "preserved": {},
                     "writable_fields": ["text"]},
                ],
                "preserved": {"child_index": 0},
            },
        ],
    }
    classify_ir_units(ir)
    scaffold = extract_template_scaffold(ir)

    editor, mock_llm = _make_draft_editor("")
    editor._ir_cache["swot"] = ir
    editor._scaffold_cache["swot"] = scaffold

    events = list(editor.stream_draft("swot", "배경"))

    done_events = [e for e in events if e.get("event") == "unit_done"]
    manuals = [json.loads(e["data"]) for e in done_events
               if json.loads(e["data"]).get("manual")]
    # Map cell_id → skeleton type for assertions
    by_id: dict[str, str] = {}
    for m in manuals:
        # unit_id isn't in the event payload by default, but we can derive from
        # the ordering since classify preserves row-major order.  Instead,
        # pull it from the reasoning/parent trail — simplest: just verify that
        # we got four manual events covering strength/weakness/threat/opportunity.
        sk = m.get("skeleton") or {}
        by_id[sk.get("type", "")] = sk.get("title", "")

    assert "swot_strength" in by_id
    assert "swot_weakness" in by_id
    assert "swot_threat" in by_id
    assert "swot_opportunity" in by_id
    mock_llm.stream.assert_not_called()


# ---------------------------------------------------------------------------
# _detect_field_type — unit tests
# ---------------------------------------------------------------------------

def test_detect_field_type_heading():
    """Heading units must always return 'heading_title' regardless of content."""
    from src.pipeline.prompt_builder import _detect_field_type
    h = {"$type": "heading", "title": "", "embedding_text": ""}
    assert _detect_field_type(h) == "heading_title"


def test_detect_field_type_person_identity_from_row_label():
    """Table cell with '사업책임자' as row label must return 'person_identity'."""
    from src.pipeline.prompt_builder import _detect_field_type
    blank_cell = _TYPED_FORM_IR["units"][1]["cells"][3]  # tc_1_1_1
    result = _detect_field_type(blank_cell, _TYPED_FORM_CONTEXT_UNITS)
    assert result == "person_identity", (
        f"Expected 'person_identity' for 사업책임자 row label, got '{result}'"
    )


def test_detect_field_type_general_without_context():
    """Table cell without context units must fall back to 'general_content'."""
    from src.pipeline.prompt_builder import _detect_field_type
    blank_cell = _TYPED_FORM_IR["units"][1]["cells"][3]
    result = _detect_field_type(blank_cell, context_units=None)
    assert result == "general_content"


def test_detect_field_type_general_for_paragraph():
    """Non-typed paragraph must return 'general_content'."""
    from src.pipeline.prompt_builder import _detect_field_type
    p = {"$type": "paragraph", "text": "내용입니다", "embedding_text": "내용입니다"}
    assert _detect_field_type(p) == "general_content"


# ---------------------------------------------------------------------------
# _detect_local_marker — unit tests
# ---------------------------------------------------------------------------

def test_detect_local_marker_dash_prefix():
    """Context paragraph with prefix '- ' must return '- ' (no target override)."""
    from src.pipeline.prompt_builder import _detect_local_marker
    units = [
        {"$type": "paragraph", "text": "a",
         "preserved": {"prefix": "- ", "styleIDRef": "0", "paraPrIDRef": "0", "charPrIDRef": "0"}},
    ]
    # target=None falls through to the context scan — original semantics.
    assert _detect_local_marker(None, units) == "- "


def test_detect_local_marker_circle_prefix():
    """Context paragraph with prefix '○ ' must return '○ ' (no target override)."""
    from src.pipeline.prompt_builder import _detect_local_marker
    units = [
        {"$type": "paragraph", "text": "b",
         "preserved": {"prefix": "○ ", "styleIDRef": "0", "paraPrIDRef": "0", "charPrIDRef": "0"}},
    ]
    assert _detect_local_marker(None, units) == "○ "


def test_detect_local_marker_no_marker():
    """Context with no marker prefix must return empty string."""
    from src.pipeline.prompt_builder import _detect_local_marker
    units = [
        {"$type": "paragraph", "text": "plain",
         "preserved": {"prefix": "", "styleIDRef": "0", "paraPrIDRef": "0", "charPrIDRef": "0"}},
        {"$type": "heading", "title": "제목",
         "preserved": {"styleIDRef": "2", "paraPrIDRef": "0", "charPrIDRef": "0"}},
    ]
    assert _detect_local_marker(None, units) == ""


def test_detect_local_marker_empty_context():
    """Empty context list must return empty string."""
    from src.pipeline.prompt_builder import _detect_local_marker
    assert _detect_local_marker(None, []) == ""


# ---------------------------------------------------------------------------
# _detect_field_type — expanded label and instruction template tests
# ---------------------------------------------------------------------------

def test_detect_field_type_short_label_for_신청사업명():
    """Cell labeled '신청사업명' must return 'short_label', not 'general_content'."""
    from src.pipeline.prompt_builder import _detect_field_type
    table_unit = {
        "$type": "table",
        "id": "t_9", "position": 0,
        "cells": [
            {"$type": "table_cell", "id": "tc_9_0_0", "table_id": "t_9",
             "row": 0, "col": 0, "text": "신청사업명"},
            {"$type": "table_cell", "id": "tc_9_0_1", "table_id": "t_9",
             "row": 0, "col": 1, "text": ""},
        ],
    }
    blank_cell = table_unit["cells"][1]
    result = _detect_field_type(blank_cell, [table_unit])
    assert result == "short_label", (
        f"Expected 'short_label' for 신청사업명 label, got '{result}'"
    )


def test_detect_field_type_org_for_주관기관():
    """Cell labeled '주관기관' must return 'organization_name'."""
    from src.pipeline.prompt_builder import _detect_field_type
    table_unit = {
        "$type": "table",
        "id": "t_10", "position": 0,
        "cells": [
            {"$type": "table_cell", "id": "tc_10_0_0", "table_id": "t_10",
             "row": 0, "col": 0, "text": "주관기관"},
            {"$type": "table_cell", "id": "tc_10_0_1", "table_id": "t_10",
             "row": 0, "col": 1, "text": ""},
        ],
    }
    blank_cell = table_unit["cells"][1]
    result = _detect_field_type(blank_cell, [table_unit])
    assert result == "organization_name"


def test_detect_field_type_instruction_template_keywords():
    """Cell with '○ 핵심용어 5개 이내 작성하고 쉼표로 구분' must return 'keyword_field'
    (keyword detection takes priority over generic instruction_template)."""
    from src.pipeline.prompt_builder import _detect_field_type
    cell = {
        "$type": "table_cell",
        "id": "tc_11_1_0",
        "table_id": "t_11",
        "row": 1, "col": 0,
        "text": "○ 동 사업과 관련한 핵심용어(국문) 5개 이내 작성하고 쉼표로 구분",
    }
    assert _detect_field_type(cell) == "keyword_field"


def test_detect_field_type_instruction_template_checklist():
    """Cell with '○ 해당 사항에 체크' must return 'instruction_template'."""
    from src.pipeline.prompt_builder import _detect_field_type
    cell = {
        "$type": "table_cell",
        "id": "tc_12_0_0",
        "table_id": "t_12",
        "row": 0, "col": 0,
        "text": "○ 해당 사항에 체크하시오",
    }
    assert _detect_field_type(cell) == "instruction_template"


def test_detect_field_type_column_header_fallback():
    """When row header is blank, column header (row 0) must be used as label."""
    from src.pipeline.prompt_builder import _detect_field_type
    table_unit = {
        "$type": "table",
        "id": "t_13", "position": 0,
        "cells": [
            {"$type": "table_cell", "id": "tc_13_0_0", "table_id": "t_13",
             "row": 0, "col": 0, "text": ""},
            {"$type": "table_cell", "id": "tc_13_0_1", "table_id": "t_13",
             "row": 0, "col": 1, "text": "대표이사"},
            {"$type": "table_cell", "id": "tc_13_1_0", "table_id": "t_13",
             "row": 1, "col": 0, "text": ""},
            {"$type": "table_cell", "id": "tc_13_1_1", "table_id": "t_13",
             "row": 1, "col": 1, "text": ""},
        ],
    }
    blank_cell = table_unit["cells"][3]  # row 1, col 1 — row header empty
    result = _detect_field_type(blank_cell, [table_unit])
    assert result == "person_identity", (
        f"Expected 'person_identity' via column header '대표이사', got '{result}'"
    )


# ---------------------------------------------------------------------------
# _clean_draft_value — duplicate marker prevention and heading cleaning
# ---------------------------------------------------------------------------

def test_clean_draft_value_strips_leading_dash():
    """Value '- 내용' with prefix '- ' must produce '내용' (no duplicate marker)."""
    from src.pipeline.editor import _clean_draft_value
    unit = {"$type": "paragraph", "preserved": {"prefix": "- "}}
    assert _clean_draft_value("- 내용입니다", unit) == "내용입니다"


def test_clean_draft_value_strips_leading_circle():
    """Value '○ 내용' with prefix '○ ' must produce '내용'."""
    from src.pipeline.editor import _clean_draft_value
    unit = {"$type": "paragraph", "preserved": {"prefix": "○ "}}
    assert _clean_draft_value("○ 내용입니다", unit) == "내용입니다"


def test_clean_draft_value_preserves_normal_content():
    """Value without leading marker and no prefix must pass through unchanged."""
    from src.pipeline.editor import _clean_draft_value
    unit = {"$type": "paragraph", "preserved": {"prefix": ""}}
    assert _clean_draft_value("정상 내용입니다", unit) == "정상 내용입니다"


def test_clean_draft_value_strips_heading_numbering():
    """Heading value starting with '1. ' must strip the numbering prefix."""
    from src.pipeline.editor import _clean_draft_value
    unit = {"$type": "heading", "numbering": "1.", "preserved": {}}
    assert _clean_draft_value("1. 사업 개요", unit) == "사업 개요"


def test_clean_draft_value_collapses_multiline_marker_slot():
    """Multi-line value with marker prefix must collapse to first meaningful line."""
    from src.pipeline.editor import _clean_draft_value
    unit = {"$type": "paragraph", "preserved": {"prefix": "- "}}
    value = "- 첫 번째 내용\n- 두 번째 내용\n- 세 번째 내용"
    result = _clean_draft_value(value, unit)
    assert result == "첫 번째 내용"
    assert "두 번째" not in result
    assert "세 번째" not in result


def test_clean_draft_value_no_collapse_without_prefix():
    """Multi-line value without marker prefix must NOT collapse."""
    from src.pipeline.editor import _clean_draft_value
    unit = {"$type": "paragraph", "preserved": {"prefix": ""}}
    value = "첫 줄\n둘째 줄"
    result = _clean_draft_value(value, unit)
    assert "첫 줄" in result


def test_clean_draft_value_double_marker_dash():
    """Prevent '- -' double marker: LLM '- content' + prefix '- ' → single '- content'."""
    from src.pipeline.editor import _clean_draft_value
    unit = {"$type": "paragraph", "preserved": {"prefix": "- "}}
    result = _clean_draft_value("- 주요내용1", unit)
    assert result == "주요내용1"


# ---------------------------------------------------------------------------
# build_draft_prompt — instruction template field-type block
# ---------------------------------------------------------------------------

def test_draft_prompt_instruction_template_hint():
    """build_draft_prompt for non-keyword instruction cell must include instruction hint."""
    from src.pipeline.prompt_builder import build_draft_prompt
    cell = {
        "$type": "table_cell",
        "id": "tc_14_1_0",
        "table_id": "t_14",
        "row": 1, "col": 0,
        "text": "○ 3개 이내 작성하고 쉼표로 구분",
        "embedding_text": "항목",
        "constraints": {"max_chars": None, "required": True},
        "preserved": {"col_span": 1, "row_span": 1, "styleIDRef": "",
                       "paraPrIDRef": "", "charPrIDRef": "", "border_fill_id": ""},
        "writable_fields": ["text"],
    }
    messages = build_draft_prompt(
        target_unit=cell,
        context_units=[],
        doc_summary="",
        background_text="배경 정보",
    )
    system_content = messages[0]["content"]
    assert "instruction" in system_content.lower(), (
        "System prompt must contain instruction-template hint for format-guided fields"
    )


def test_draft_prompt_marker_prohibition_in_system():
    """Draft system prompt must prohibit structural markers in value field."""
    from src.pipeline.prompt_builder import build_draft_prompt
    unit = {
        "$type": "paragraph", "id": "p_99", "text": "", "embedding_text": "",
        "constraints": {"max_chars": None, "required": True},
        "preserved": {"prefix": "- ", "styleIDRef": "0", "paraPrIDRef": "0", "charPrIDRef": "0"},
        "writable_fields": ["text"],
    }
    messages = build_draft_prompt(
        target_unit=unit,
        context_units=[],
        doc_summary="",
        background_text="배경",
    )
    system_content = messages[0]["content"]
    assert "marker" in system_content.lower() or "마커" in system_content, (
        "System prompt must mention marker prohibition"
    )


# ═══════════════════════════════════════════════════════════════════════════
# Task 1: Target classification, fillability gating, field-type enforcement
# ═══════════════════════════════════════════════════════════════════════════

# ---------------------------------------------------------------------------
# Checklist / check-only cells must NOT be draftable
# ---------------------------------------------------------------------------

def test_is_draftable_checklist_cell_excluded():
    """○-prefixed cell with '해당 사항에 체크' must NOT be draftable."""
    from src.pipeline.editor import _is_draftable
    cell = {"$type": "table_cell", "text": "○ 해당 사항에 체크하시오"}
    assert _is_draftable(cell) is False


def test_is_draftable_checklist_cell_with_check_mark():
    """○-prefixed cell with '✓' selection pattern must NOT be draftable."""
    from src.pipeline.editor import _is_draftable
    cell = {"$type": "table_cell", "text": "○ 해당하는 곳에 ✓ 표시하시오"}
    assert _is_draftable(cell) is False


def test_is_draftable_checklist_paragraph_excluded():
    """○-prefixed paragraph with checklist text must NOT be draftable."""
    from src.pipeline.editor import _is_draftable
    p = {"$type": "paragraph", "text": "○ 해당 사항에 선택 표시하세요"}
    assert _is_draftable(p) is False


def test_is_draftable_instruction_cell_still_draftable():
    """○-prefixed cell with instruction verbs (not checklist) must still be draftable."""
    from src.pipeline.editor import _is_draftable
    cell = {"$type": "table_cell", "text": "○ 상용화 대상을 작성하시오"}
    assert _is_draftable(cell) is True


# ---------------------------------------------------------------------------
# Keyword field detection
# ---------------------------------------------------------------------------

def test_detect_field_type_keyword_국문():
    """Cell with '핵심용어(국문)' instruction must return 'keyword_field'."""
    from src.pipeline.prompt_builder import _detect_field_type
    cell = {
        "$type": "table_cell", "id": "tc_20_0_0", "table_id": "t_20",
        "row": 0, "col": 0,
        "text": "○ 동 사업과 관련한 핵심용어(국문) 5개 이내 작성하고 쉼표로 구분",
    }
    assert _detect_field_type(cell) == "keyword_field"


def test_detect_field_type_keyword_영문():
    """Cell with '핵심용어(영문)' instruction must return 'keyword_field'."""
    from src.pipeline.prompt_builder import _detect_field_type
    cell = {
        "$type": "table_cell", "id": "tc_21_0_0", "table_id": "t_21",
        "row": 0, "col": 0,
        "text": "○ 동 사업과 관련한 핵심용어(영문) 5개 이내 작성하고 쉼표로 구분",
    }
    assert _detect_field_type(cell) == "keyword_field"


def test_detect_field_type_keyword_prompt_has_comma_hint():
    """Prompt for keyword_field must mention comma-separated terms."""
    from src.pipeline.prompt_builder import build_draft_prompt
    cell = {
        "$type": "table_cell", "id": "tc_22_0_0", "table_id": "t_22",
        "row": 0, "col": 0,
        "text": "○ 핵심용어 5개 이내",
        "embedding_text": "핵심용어",
        "constraints": {"max_chars": None, "required": True},
        "preserved": {"col_span": 1, "row_span": 1, "styleIDRef": "",
                       "paraPrIDRef": "", "charPrIDRef": "", "border_fill_id": ""},
        "writable_fields": ["text"],
    }
    msgs = build_draft_prompt(cell, [], "", "AI 배경정보")
    system = msgs[0]["content"]
    assert "comma" in system.lower() or "쉼표" in system, (
        "keyword_field prompt must mention comma separation"
    )


# ---------------------------------------------------------------------------
# validate_semantic — field-type length enforcement
# ---------------------------------------------------------------------------

def test_validate_semantic_rejects_long_person_identity():
    """A 50-char value must be rejected for person_identity field type."""
    from src.pipeline.validator import validate_semantic
    unit = {"$type": "table_cell", "text": "", "constraints": {}}
    long_prose = "홍길동은 서울대학교 컴퓨터공학과를 졸업하고 현재 AI 연구를 수행하고 있습니다"
    valid, err = validate_semantic(long_prose, unit, None, field_type="person_identity")
    assert not valid, "Long prose must be rejected for person_identity"
    assert "person_identity" in err


def test_validate_semantic_accepts_short_person_identity():
    """A short name value must pass for person_identity field type."""
    from src.pipeline.validator import validate_semantic
    unit = {"$type": "table_cell", "text": "", "constraints": {}}
    valid, err = validate_semantic("홍길동", unit, None, field_type="person_identity")
    assert valid, f"Short name should pass: {err}"


def test_validate_semantic_rejects_long_short_label():
    """A 60-char value must be rejected for short_label field type."""
    from src.pipeline.validator import validate_semantic
    unit = {"$type": "table_cell", "text": "", "constraints": {}}
    long_name = "AI 기반 한국어 문서 자동 편집 시스템 개�� 및 상용화를 위한 핵심 원천기술 연구 프로젝트"
    valid, err = validate_semantic(long_name, unit, None, field_type="short_label")
    assert not valid, "Long description must be rejected for short_label"
    assert "short_label" in err


def test_validate_semantic_accepts_short_label():
    """A 20-char label must pass for short_label field type."""
    from src.pipeline.validator import validate_semantic
    unit = {"$type": "table_cell", "text": "", "constraints": {}}
    valid, err = validate_semantic("AI 문서 편집 시스템", unit, None, field_type="short_label")
    assert valid, f"Short label should pass: {err}"


def test_validate_semantic_rejects_long_org_name():
    """A 60-char value must be rejected for organization_name field type."""
    from src.pipeline.validator import validate_semantic
    unit = {"$type": "table_cell", "text": "", "constraints": {}}
    long_desc = "(주)AIDA솔루션은 인공지능 기반의 문서 자동화 솔루션을 개발��는 기업으로 서울에 본사를 두고 있습니다"
    valid, err = validate_semantic(long_desc, unit, None, field_type="organization_name")
    assert not valid, "Long description must be rejected for organization_name"
    assert "organization_name" in err


def test_validate_semantic_accepts_short_org_name():
    """A short org name must pass for organization_name field type."""
    from src.pipeline.validator import validate_semantic
    unit = {"$type": "table_cell", "text": "", "constraints": {}}
    valid, err = validate_semantic("(주)AIDA솔루션", unit, None, field_type="organization_name")
    assert valid, f"Short org name should pass: {err}"


def test_validate_semantic_no_field_type_no_restriction():
    """Without field_type, long values must pass (only max_chars applies)."""
    from src.pipeline.validator import validate_semantic
    unit = {"$type": "table_cell", "text": "", "constraints": {}}
    long_text = "��것은 매우 긴 텍스트입니���. " * 10
    valid, err = validate_semantic(long_text, unit, None, field_type="")
    assert valid, f"Without field_type, long text should pass: {err}"


def test_validate_semantic_general_content_no_restriction():
    """general_content field type has no length restriction."""
    from src.pipeline.validator import validate_semantic
    unit = {"$type": "paragraph", "text": "", "constraints": {}}
    long_text = "이것은 매우 긴 텍스트입니다. " * 10
    valid, err = validate_semantic(long_text, unit, None, field_type="general_content")
    assert valid, f"general_content should allow long text: {err}"


def test_validate_semantic_rejects_long_heading():
    """A 40-char value must be rejected for heading_title field type."""
    from src.pipeline.validator import validate_semantic
    unit = {"$type": "heading", "title": "", "constraints": {"max_chars": 60}}
    long_title = "사업의 개요 및 추진 배경과 목표 설명에 관하여"
    valid, err = validate_semantic(long_title, unit, None, field_type="heading_title")
    assert not valid, "Long heading must be rejected for heading_title"
    assert "heading_title" in err


# ---------------------------------------------------------------------------
# Parent table injection — field type detection must work in production path
# ---------------------------------------------------------------------------

_LABEL_LOOKUP_TABLE = {
    "$type": "table",
    "id": "t_30", "position": 0,
    "cells": [
        {"$type": "table_cell", "id": "tc_30_0_0", "table_id": "t_30",
         "row": 0, "col": 0, "text": "신청사업명",
         "embedding_text": "신청사업명",
         "constraints": {"max_chars": None, "required": True},
         "preserved": {"col_span": 1, "row_span": 1, "styleIDRef": "",
                        "paraPrIDRef": "", "charPrIDRef": "", "border_fill_id": ""},
         "writable_fields": ["text"]},
        {"$type": "table_cell", "id": "tc_30_0_1", "table_id": "t_30",
         "row": 0, "col": 1, "text": "",
         "embedding_text": "",
         "constraints": {"max_chars": None, "required": True},
         "preserved": {"col_span": 1, "row_span": 1, "styleIDRef": "",
                        "paraPrIDRef": "", "charPrIDRef": "", "border_fill_id": ""},
         "writable_fields": ["text"]},
    ],
    "preserved": {"child_index": 0, "border_fill_id": "", "table_width_hwpx": 0},
}


def test_detect_field_type_needs_parent_table_in_context():
    """_detect_field_type for table cell returns general_content WITHOUT parent table,
    but short_label WITH it — proving the parent table injection is necessary."""
    from src.pipeline.prompt_builder import _detect_field_type
    blank_cell = _LABEL_LOOKUP_TABLE["cells"][1]  # tc_30_0_1

    # Without parent table in context → can't find label → general_content
    without = _detect_field_type(blank_cell, context_units=[])
    assert without == "general_content", (
        f"Without parent table, should be general_content, got '{without}'"
    )

    # With parent table in context → finds '신청사업명' label → short_label
    with_table = _detect_field_type(blank_cell, context_units=[_LABEL_LOOKUP_TABLE])
    assert with_table == "short_label", (
        f"With parent table, should be short_label, got '{with_table}'"
    )


def test_short_value_field_cannot_receive_long_prose():
    """End-to-end: 신청사업명 cell + parent table → short_label → long prose rejected."""
    from src.pipeline.prompt_builder import _detect_field_type
    from src.pipeline.validator import validate_semantic

    blank_cell = _LABEL_LOOKUP_TABLE["cells"][1]
    field_type = _detect_field_type(blank_cell, [_LABEL_LOOKUP_TABLE])
    assert field_type == "short_label"

    long_prose = "본 사업은 인공지능 기반의 한국어 문서 자동 편집 시스템을 개발하여 정부 ��출 문서의 작성 효율을 향상시키는 것을 목표로 합니다"
    valid, err = validate_semantic(long_prose, blank_cell, None, field_type=field_type)
    assert not valid, "Long prose must be rejected for 신청사업명 (short_label)"


def test_short_value_field_accepts_concise_name():
    """End-to-end: 신청사업명 cell + parent table → short_label → concise name accepted."""
    from src.pipeline.prompt_builder import _detect_field_type
    from src.pipeline.validator import validate_semantic

    blank_cell = _LABEL_LOOKUP_TABLE["cells"][1]
    field_type = _detect_field_type(blank_cell, [_LABEL_LOOKUP_TABLE])
    assert field_type == "short_label"

    short_name = "AI 문서 편집 시스템"
    valid, err = validate_semantic(short_name, blank_cell, None, field_type=field_type)
    assert valid, f"Concise project name should pass: {err}"
