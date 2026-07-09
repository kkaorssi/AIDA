"""Tests for Slot Assignment Plan (Stage C).

Covers all fill modes (direct_fill, llm_generate, skip) across slot classes,
and verifies that stream_draft() skips LLM calls for direct_fill/skip slots.
"""

from __future__ import annotations

import json
from unittest.mock import MagicMock

from src.pipeline.context_assembly import (
    assemble_slot_context,
    build_context_assets,
)
from src.pipeline.project_brief import ProjectBrief
from src.pipeline.slot_planner import (
    DIRECT_FILL,
    LLM_GENERATE,
    SKIP,
    SlotPlan,
    plan_slot,
)


# ═══════════════════════════════════════════════════════════════════════════
# Helpers
# ═══════════════════════════════════════════════════════════════════════════

def _make_ctx(unit, brief=None, **kw):
    """Build a SlotContext for testing."""
    b = brief or ProjectBrief()
    assets = build_context_assets(b, "", "배경", {"units": []})
    return assemble_slot_context(unit, assets, **kw)


# ═══════════════════════════════════════════════════════════════════════════
# Short value fields — direct_fill when brief has value
# ═══════════════════════════════════════════════════════════════════════════

def test_short_value_org_direct_fill():
    brief = ProjectBrief(organization_name="(주)AIDA솔루션")
    unit = {"$type": "table_cell", "text": "",
            "slot_class": "short_value_field", "slot_label_subtype": "organization"}
    ctx = _make_ctx(unit, brief)
    plan = plan_slot(unit, ctx)
    assert plan.fill_mode == DIRECT_FILL
    assert plan.direct_value == "(주)AIDA솔루션"
    assert plan.brief_bucket == "organization_name"


def test_short_value_person_direct_fill():
    brief = ProjectBrief(representative_name="홍길동")
    unit = {"$type": "table_cell", "text": "",
            "slot_class": "short_value_field", "slot_label_subtype": "person"}
    ctx = _make_ctx(unit, brief)
    plan = plan_slot(unit, ctx)
    assert plan.fill_mode == DIRECT_FILL
    assert plan.direct_value == "홍길동"
    assert plan.brief_bucket == "representative_name"


def test_short_value_product_direct_fill():
    brief = ProjectBrief(product_or_service_name="스마트문서편집기")
    unit = {"$type": "table_cell", "text": "",
            "slot_class": "short_value_field", "slot_label_subtype": "short_label"}
    ctx = _make_ctx(unit, brief)
    plan = plan_slot(unit, ctx)
    assert plan.fill_mode == DIRECT_FILL
    assert plan.direct_value == "스마트문서편집기"


# ═══════════════════════════════════════════════════════════════════════════
# Short value fields — skip when brief has no value
# ═══════════════════════════════════════════════════════════════════════════

def test_short_value_org_skip_when_missing():
    brief = ProjectBrief()
    unit = {"$type": "table_cell", "text": "",
            "slot_class": "short_value_field", "slot_label_subtype": "organization"}
    ctx = _make_ctx(unit, brief)
    plan = plan_slot(unit, ctx)
    assert plan.fill_mode == SKIP
    assert "No confident" in plan.skip_reason


def test_short_value_person_skip_when_missing():
    brief = ProjectBrief()
    unit = {"$type": "table_cell", "text": "",
            "slot_class": "short_value_field", "slot_label_subtype": "person"}
    ctx = _make_ctx(unit, brief)
    plan = plan_slot(unit, ctx)
    assert plan.fill_mode == SKIP


def test_short_value_no_subtype_skip():
    """Short value field without a subtype should skip (can't look up brief)."""
    brief = ProjectBrief(organization_name="(주)X")
    unit = {"$type": "table_cell", "text": "",
            "slot_class": "short_value_field"}
    ctx = _make_ctx(unit, brief)
    plan = plan_slot(unit, ctx)
    assert plan.fill_mode == SKIP


# ═══════════════════════════════════════════════════════════════════════════
# Keyword slots — direct_fill when keywords exist
# ═══════════════════════════════════════════════════════════════════════════

def test_keyword_direct_fill():
    brief = ProjectBrief(korean_keywords=["NLP", "딥러닝", "문서자동화"])
    unit = {"$type": "table_cell", "text": "○ 핵심용어",
            "slot_class": "keyword_slot"}
    ctx = _make_ctx(unit, brief)
    plan = plan_slot(unit, ctx)
    assert plan.fill_mode == DIRECT_FILL
    assert "NLP" in plan.direct_value
    assert "딥러닝" in plan.direct_value
    assert plan.brief_bucket == "korean_keywords"


def test_keyword_skip_when_absent():
    brief = ProjectBrief()
    unit = {"$type": "table_cell", "text": "○ 핵심용어",
            "slot_class": "keyword_slot"}
    ctx = _make_ctx(unit, brief)
    plan = plan_slot(unit, ctx)
    assert plan.fill_mode == SKIP
    assert "keyword" in plan.skip_reason.lower() or "No" in plan.skip_reason


# ═══════════════════════════════════════════════════════════════════════════
# Heading fields — llm_generate (conservative in Stage C)
# ═══════════════════════════════════════════════════════════════════════════

def test_heading_uses_llm_generate():
    unit = {"$type": "heading", "title": "", "slot_class": "heading_field"}
    ctx = _make_ctx(unit)
    plan = plan_slot(unit, ctx)
    assert plan.fill_mode == LLM_GENERATE
    assert plan.field_type == "heading_title"


# ═══════════════════════════════════════════════════════════════════════════
# Detail slots — llm_generate
# ═══════════════════════════════════════════════════════════════════════════

def test_detail_slot_uses_llm_generate():
    unit = {"$type": "paragraph", "text": "", "slot_class": "detail_slot"}
    ctx = _make_ctx(unit)
    plan = plan_slot(unit, ctx)
    assert plan.fill_mode == LLM_GENERATE


# ═══════════════════════════════════════════════════════════════════════════
# Instruction / checklist / meta / non-fill — skip
# ═══════════════════════════════════════════════════════════════════════════

def test_instruction_skip():
    unit = {"$type": "paragraph",
            "text": "○ 작성하시오",
            "slot_class": "instruction_or_example"}
    ctx = _make_ctx(unit)
    plan = plan_slot(unit, ctx)
    assert plan.fill_mode == SKIP
    assert "instruction" in plan.skip_reason.lower() or "Instruction" in plan.skip_reason


def test_checklist_skip():
    unit = {"$type": "table_cell",
            "text": "○ 해당 사항에 체크",
            "slot_class": "checklist_or_meta"}
    ctx = _make_ctx(unit)
    plan = plan_slot(unit, ctx)
    assert plan.fill_mode == SKIP


def test_non_fill_skip():
    unit = {"$type": "paragraph",
            "text": "기존 내용이 있습니다.",
            "slot_class": "non_fill_target"}
    ctx = _make_ctx(unit)
    plan = plan_slot(unit, ctx)
    assert plan.fill_mode == SKIP


# ═══════════════════════════════════════════════════════════════════════════
# Strong label must NOT fall through to prose generation
# ═══════════════════════════════════════════════════════════════════════════

def test_strong_label_never_llm_generates_prose():
    """Even when brief is empty, short_value should SKIP not LLM_GENERATE."""
    brief = ProjectBrief()
    unit = {"$type": "table_cell", "text": "",
            "slot_class": "short_value_field", "slot_label_subtype": "organization"}
    ctx = _make_ctx(unit, brief)
    plan = plan_slot(unit, ctx)
    assert plan.fill_mode != LLM_GENERATE, (
        "Short value fields must never fall through to prose generation"
    )


# ═══════════════════════════════════════════════════════════════════════════
# stream_draft() integration — LLM not called for direct_fill / skip
# ═══════════════════════════════════════════════════════════════════════════

def _make_editor_with_ir(ir_units, background="(주)테스트회사 대표이사 김철수"):
    """Create a DocumentEditor with mocked LLM and vector store."""
    from src.pipeline.editor import DocumentEditor

    mock_llm = MagicMock()
    mock_llm.stream.return_value = iter([
        '{"value": "생성된 내용", "reasoning": "test"}'
    ])

    mock_store = MagicMock()
    mock_store.get_document_summary.return_value = ""
    mock_store.get_units_by_section.return_value = []

    mock_router = MagicMock()
    mock_router.for_task.return_value = mock_llm

    editor = DocumentEditor(router=mock_router, vector_store=mock_store)

    ir = {
        "$type": "document",
        "summary": "",
        "units": ir_units,
        "style_registry": {},
    }
    editor._ir_cache["test"] = ir
    from src.pipeline.invariants import InvariantExtractor
    editor._invariants_cache["test"] = InvariantExtractor.extract(ir, "test")

    return editor, mock_llm


def test_stream_draft_skips_llm_for_direct_fill():
    """When a short_value_field has a direct fill from brief,
    stream_draft must NOT call the LLM."""
    table = {
        "$type": "table", "id": "t_0", "position": 0,
        "embedding_text": "테스트", "cells": [
            {"$type": "table_cell", "id": "tc_0_0_0", "table_id": "t_0",
             "row": 0, "col": 0, "text": "주관기관",
             "embedding_text": "주관기관",
             "constraints": {}, "preserved": {},
             "writable_fields": ["text"]},
            {"$type": "table_cell", "id": "tc_0_0_1", "table_id": "t_0",
             "row": 0, "col": 1, "text": "",
             "embedding_text": "",
             "constraints": {}, "preserved": {},
             "writable_fields": ["text"]},
        ],
        "preserved": {},
    }
    editor, mock_llm = _make_editor_with_ir([table])

    events = list(editor.stream_draft("test", "(주)테스트회사 대표이사 김철수"))

    # The blank cell tc_0_0_1 should get direct fill with "(주)테스트회사"
    unit_done_events = [
        e for e in events if e.get("event") == "unit_done"
    ]
    assert len(unit_done_events) >= 1

    done_data = json.loads(unit_done_events[0]["data"])
    # Either direct_fill succeeded or was skipped — but LLM must NOT be called
    # for the short_value_field slot.
    # The label cell "주관기관" is non_fill, so only the blank cell tc_0_0_1
    # should appear. If it was direct_filled, mock_llm.stream should not be called.
    if done_data.get("valid") and done_data.get("patch"):
        assert "테스트회사" in done_data["patch"]["value"]
        mock_llm.stream.assert_not_called()
    else:
        # Even if skipped (no brief match), LLM should NOT be called for short_value
        mock_llm.stream.assert_not_called()


def test_stream_draft_skips_llm_for_skip_slots():
    """Instruction/checklist slots must not invoke the LLM."""
    table = {
        "$type": "table", "id": "t_1", "position": 0,
        "embedding_text": "테스트", "cells": [
            {"$type": "table_cell", "id": "tc_1_0_0", "table_id": "t_1",
             "row": 0, "col": 0,
             "text": "○ 해당 사항에 체크하시오",
             "embedding_text": "체크",
             "constraints": {}, "preserved": {},
             "writable_fields": ["text"]},
        ],
        "preserved": {},
    }
    editor, mock_llm = _make_editor_with_ir([table])
    events = list(editor.stream_draft("test", "배경정보"))

    # The checklist cell should be excluded by _is_draftable,
    # so no unit events at all (or if it passes, it's skipped by plan).
    unit_done_events = [e for e in events if e.get("event") == "unit_done"]
    for evt in unit_done_events:
        data = json.loads(evt["data"])
        assert data.get("skipped") is True or data.get("valid") is False

    mock_llm.stream.assert_not_called()


def test_stream_draft_routes_unguided_detail_to_author_manual():
    """Phase 4 beta cut: unguided detail slots bypass the LLM and are
    surfaced as manual-author slots."""
    ir_units = [
        {"$type": "paragraph", "id": "p_0", "position": 0,
         "text": "", "embedding_text": "",
         "constraints": {}, "preserved": {},
         "writable_fields": ["text"]},
    ]
    editor, mock_llm = _make_editor_with_ir(ir_units)
    events = list(editor.stream_draft("test", "배경정보"))

    unit_done_events = [e for e in events if e.get("event") == "unit_done"]
    assert len(unit_done_events) == 1
    data = json.loads(unit_done_events[0]["data"])
    assert data.get("fill_mode") == "author_manual"
    assert data.get("manual") is True
    assert data.get("patch") is None
    mock_llm.stream.assert_not_called()


def test_stream_draft_calls_llm_for_heading():
    """Heading slots should still go through the LLM generation path."""
    ir_units = [
        {"$type": "heading", "id": "h_0", "position": 0,
         "title": "", "numbering": "1.", "depth": 1,
         "embedding_text": "1.",
         "constraints": {"max_chars": 60}, "preserved": {},
         "writable_fields": ["title"]},
    ]
    editor, mock_llm = _make_editor_with_ir(ir_units)
    events = list(editor.stream_draft("test", "배경정보"))

    unit_done_events = [e for e in events if e.get("event") == "unit_done"]
    assert len(unit_done_events) == 1
    mock_llm.stream.assert_called_once()


# ═══════════════════════════════════════════════════════════════════════════
# SlotPlan structure
# ═══════════════════════════════════════════════════════════════════════════

def test_slot_plan_is_frozen():
    """SlotPlan should be immutable (frozen dataclass)."""
    plan = SlotPlan(fill_mode=SKIP, skip_reason="test")
    try:
        plan.fill_mode = "changed"
        assert False, "SlotPlan should be frozen"
    except AttributeError:
        pass
