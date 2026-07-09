"""Tests for ※-paragraph filtering in the draft-prompt context formatter.

Raw ※ guidance paragraphs must not leak into the LLM's "Surrounding
sections" context block.  They are delivered separately through the
structured guidance_block (Stage J); double-exposure invites the model
to echo ※ verbatim in its output.
"""

from __future__ import annotations

from src.pipeline.prompt_builder import (
    _detect_local_marker,
    _format_context_units,
    build_draft_prompt,
)


def _para(uid: str, text: str, *, slot_class: str = "detail_slot",
          embedding: str | None = None) -> dict:
    return {
        "$type": "paragraph", "id": uid, "text": text,
        "embedding_text": embedding if embedding is not None else text,
        "slot_class": slot_class,
    }


def test_format_context_drops_guidance_paragraphs():
    ctx = [
        _para("p_g1", "※ 대상기술의 이름과 기능을 설명",
              slot_class="non_fill_target"),
        _para("p_body", "기존 본문 내용",
              slot_class="detail_slot"),
        _para("p_g2", "※ 제품의 주요 구성 및 용도 설명",
              slot_class="non_fill_target"),
    ]
    out = _format_context_units(ctx)
    assert "※" not in out
    assert "p_body" in out and "기존 본문 내용" in out
    assert "p_g1" not in out
    assert "p_g2" not in out


def test_format_context_handles_all_guidance_as_none():
    ctx = [
        _para("p_g1", "※ A", slot_class="non_fill_target"),
        _para("p_g2", "※ B", slot_class="non_fill_target"),
    ]
    assert _format_context_units(ctx) == "(none)"


def test_format_context_preserves_nonguidance_neighbors():
    ctx = [
        _para("p_a", "AIDA는 MLOps 기반의 LLM 운영 도구입니다.",
              slot_class="detail_slot"),
        _para("p_b", "주요 고객은 공공기관 및 중소기업입니다.",
              slot_class="detail_slot"),
    ]
    out = _format_context_units(ctx)
    assert "p_a" in out and "p_b" in out
    assert "AIDA" in out and "MLOps" in out


def test_format_context_keeps_plain_nonfill_labels():
    """Non-guidance non_fill_target text (e.g. labels without ※) stays."""
    ctx = [
        _para("p_label", "지원사업명", slot_class="non_fill_target"),
        _para("p_g", "※ 양식 안내", slot_class="non_fill_target"),
    ]
    out = _format_context_units(ctx)
    assert "p_label" in out and "지원사업명" in out
    assert "p_g" not in out


def test_format_context_tolerates_leading_whitespace_before_marker():
    ctx = [
        _para("p_g", "  \t※ 여백 있는 가이드",
              slot_class="non_fill_target",
              embedding="  \t※ 여백 있는 가이드"),
    ]
    assert _format_context_units(ctx) == "(none)"


def test_format_context_uses_text_fallback_when_embedding_missing():
    ctx = [
        {"$type": "paragraph", "id": "p_g", "text": "※ fallback",
         "slot_class": "non_fill_target"},  # no embedding_text
    ]
    assert _format_context_units(ctx) == "(none)"


def test_detect_local_marker_prefers_target_unit_prefix():
    """The target's own preserved.prefix is ground truth for reconstruction;
    it must win over a different dominant marker in context."""
    target = {"$type": "paragraph", "id": "p_target",
              "preserved": {"prefix": "-"}, "slot_class": "detail_slot"}
    context = [
        # Context is full of "○" markers, but target's own prefix is "-".
        {"$type": "paragraph", "id": "p_c1",
         "preserved": {"prefix": "○"}, "slot_class": "detail_slot"},
        {"$type": "paragraph", "id": "p_c2",
         "preserved": {"prefix": "○"}, "slot_class": "detail_slot"},
    ]
    assert _detect_local_marker(target, context) == "- "


def test_detect_local_marker_falls_back_to_context_when_target_has_no_prefix():
    """Table cells don't carry preserved.prefix; context scan still works."""
    target = {"$type": "table_cell", "id": "tc_1_1",
              "preserved": {}, "slot_class": "detail_slot"}
    context = [
        {"$type": "paragraph", "id": "p_c",
         "preserved": {"prefix": "○"}, "slot_class": "detail_slot"},
    ]
    assert _detect_local_marker(target, context) == "○ "


def test_detect_local_marker_returns_empty_without_prefix_anywhere():
    target = {"$type": "table_cell", "id": "tc", "preserved": {}}
    assert _detect_local_marker(target, []) == ""


def test_build_draft_prompt_uses_target_own_marker_in_block():
    """The draft user message must instruct using the target's marker,
    not whatever marker happened to dominate the surrounding section."""
    target = {"$type": "paragraph", "id": "p_t", "text": "",
              "preserved": {"prefix": "-"}, "slot_class": "detail_slot"}
    context = [
        {"$type": "paragraph", "id": "p_c", "embedding_text": "본문",
         "preserved": {"prefix": "○"}, "slot_class": "detail_slot"},
    ]
    messages = build_draft_prompt(
        target, context, doc_summary="", background_text="x",
        field_type="general_content",
    )
    user_text = messages[1]["content"]
    # The marker block must reference "-" (the target's own), not "○".
    assert "'- '-prefixed list" in user_text
    assert "'○ '-prefixed list" not in user_text


def test_build_draft_prompt_surrounding_section_excludes_guidance():
    """End-to-end guard: the user message produced by build_draft_prompt
    must not carry raw ※ lines in its 'Surrounding sections' block."""
    target = {
        "$type": "paragraph", "id": "p_target", "text": "",
        "slot_class": "detail_slot", "preserved": {},
    }
    context = [
        _para("p_g1", "※ 대상기술의 이름과 기능을 설명",
              slot_class="non_fill_target"),
        _para("p_body", "AIDA는 MLOps 기반 도구입니다.",
              slot_class="detail_slot"),
    ]
    messages = build_draft_prompt(
        target, context, doc_summary="",
        background_text="지앤티솔루션의 AIDA 상용화",
        field_type="general_content",
    )
    user_text = messages[1]["content"]
    # "## Surrounding sections" block lives in the user message.  The
    # guidance ※ line must not appear there.
    assert "※ 대상기술" not in user_text
    assert "AIDA는 MLOps 기반" in user_text
