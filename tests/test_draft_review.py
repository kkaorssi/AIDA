"""Tests for post-generation draft review / validation (Stage F)."""

from __future__ import annotations

import json
from unittest.mock import MagicMock

from src.pipeline.draft_review import (
    BULLET_ENTRY_MAX_CHARS,
    HEADING_MAX_CHARS,
    check_bullet_entry_shape,
    check_cross_section_repetition,
    check_heading_contract,
    check_instruction_contamination,
    check_sibling_repetition,
    check_slot_shape,
    review_draft_output,
)


# ===================================================================
# Instruction contamination detection
# ===================================================================

def test_contamination_작성하시오():
    ok, err = check_instruction_contamination("사업 개요를 작성하시오")
    assert not ok
    assert "instruction" in err.lower() or "작성" in err


def test_contamination_기재하시오():
    ok, err = check_instruction_contamination("해당 내용을 기재하시오")
    assert not ok


def test_contamination_N개_이내_작성():
    ok, err = check_instruction_contamination("5개 이내 작성")
    assert not ok


def test_contamination_쉼표로_구분():
    ok, err = check_instruction_contamination("핵심용어를 쉼표로 구분하여 입력")
    assert not ok


def test_contamination_해당사항_체크():
    ok, err = check_instruction_contamination("해당 사항에 체크하시오")
    assert not ok


def test_clean_content_passes():
    ok, _ = check_instruction_contamination("AI 기반 문서 편집 시스템을 개발하여 행정 효율을 높입니다")
    assert ok


def test_clean_short_value_passes():
    ok, _ = check_instruction_contamination("(주)AIDA솔루션")
    assert ok


# -------- ※-guidance / template meta-text echoes --------

def test_contamination_rejects_bare_guidance_marker():
    """※ is form-only and must never survive in generated content."""
    ok, err = check_instruction_contamination(
        "※ 대상기술의 이름과 기능을 설명"
    )
    assert not ok
    assert "※" in err


def test_contamination_rejects_작성_요령():
    ok, _ = check_instruction_contamination("작성 요령: 구체적으로 기술")
    assert not ok
    ok2, _ = check_instruction_contamination("작성요령 참고")
    assert not ok2


def test_contamination_rejects_유의사항():
    ok, _ = check_instruction_contamination(
        "본 사업 유의사항은 다음과 같습니다"
    )
    assert not ok


def test_contamination_rejects_예시_as_form_marker():
    """'예시:' / '예시 :' is a form-template marker and must be rejected."""
    ok, _ = check_instruction_contamination("예시: 매출 10억 목표")
    assert not ok
    ok2, _ = check_instruction_contamination("내용 요약  예시：다음과 같음")
    assert not ok2


def test_contamination_passes_예시적_compound():
    """'예시적인 사례' is a legitimate Korean phrase and must NOT be flagged
    just because it starts with '예시'."""
    ok, _ = check_instruction_contamination(
        "AIDA는 예시적인 사례로 공공문서를 자동화합니다"
    )
    assert ok


def test_contamination_rejects_bare_가이드():
    ok, _ = check_instruction_contamination("사용 가이드 제공")
    assert not ok


def test_contamination_passes_가이드라인_compound():
    """'가이드라인'/'가이드북' are legitimate words and must NOT be rejected."""
    ok, _ = check_instruction_contamination(
        "정부 가이드라인을 준수하여 서비스를 제공합니다"
    )
    assert ok
    ok2, _ = check_instruction_contamination("산업용 가이드북 배포")
    assert ok2


def test_contamination_passes_normal_business_text():
    """A natural business-plan sentence without form meta-text must pass."""
    ok, _ = check_instruction_contamination(
        "AI 기반 MLOps 운영 역량을 바탕으로 상용화 일정 단축이 가능합니다"
    )
    assert ok


# ===================================================================
# Bullet-entry contract (for prefixed detail slots)
# ===================================================================

def test_bullet_entry_passes_concise_korean_sentence():
    """A single short Korean business sentence must pass."""
    ok, _ = check_bullet_entry_shape(
        "AI 기반 MLOps 운영 역량으로 공공 문서 자동화 효율을 높입니다"
    )
    assert ok


def test_bullet_entry_rejects_output_exceeding_max_length():
    """An oversize output (> BULLET_ENTRY_MAX_CHARS) is rejected."""
    # Build a string past the cap using a real Korean sentence fragment.
    piece = "AIDA는 MLOps 기반 문서 자동화 도구로 상용화 일정을 단축합니다. "
    val = piece * 5  # deterministic > 200 chars
    assert len(val) > BULLET_ENTRY_MAX_CHARS
    ok, err = check_bullet_entry_shape(val)
    assert not ok
    assert "too long" in err.lower()


def test_bullet_entry_rejects_multiple_marker_lines():
    """Output that contains more than one marker-led line belongs in a
    multi-entry slot, not a single bullet entry."""
    val = (
        "AI 기반 문서 편집 도구를 개발합니다\n"
        "- 추가 기능 설명\n"
        "- 또 다른 항목"
    )
    ok, err = check_bullet_entry_shape(val)
    assert not ok
    assert "marker" in err.lower()


def test_bullet_entry_rejects_three_or_more_paragraphs():
    """Even without markers, single-entry slots must not span 3+ paragraphs."""
    val = (
        "첫 번째 문단입니다.\n"
        "두 번째 문단입니다.\n"
        "세 번째 문단입니다."
    )
    ok, err = check_bullet_entry_shape(val)
    assert not ok
    assert "paragraphs" in err.lower() or "single-entry" in err.lower()


def test_bullet_entry_allows_single_two_line_entry():
    """Two lines (occasional wrap) is fine — only 3+ is rejected."""
    val = "AI 기반 문서 자동화 도구입니다.\n핵심 기술은 LLM과 RAG입니다."
    ok, _ = check_bullet_entry_shape(val)
    assert ok


def test_bullet_entry_empty_value_passes():
    """Empty input is neutral; the length/marker/paragraph rules do not
    fire on an empty string."""
    ok, _ = check_bullet_entry_shape("")
    assert ok


def test_review_applies_bullet_contract_only_to_prefixed_detail_slot():
    """A detail-slot unit WITHOUT preserved.prefix (e.g. a summary-table
    narrative cell) must not be subjected to the 200-char bullet cap."""
    unit = {
        "$type": "table_cell", "slot_class": "detail_slot",
        "preserved": {},  # no prefix → not a bullet entry
    }
    long_value = "AI 기반 문서 자동화. " * 30  # >> 200 chars
    ok, _ = review_draft_output(long_value, unit)
    assert ok, "non-prefixed detail slots must not trigger the bullet cap"


def test_review_applies_bullet_contract_to_prefixed_detail_slot():
    """A detail-slot unit WITH preserved.prefix = '-' must enforce the cap."""
    unit = {
        "$type": "paragraph", "slot_class": "detail_slot",
        "preserved": {"prefix": "-"},
    }
    long_value = "AI 기반 문서 자동화 도구입니다. " * 20  # > 200 chars
    ok, err = review_draft_output(long_value, unit)
    assert not ok
    assert err  # non-empty error message


# ===================================================================
# Heading contract enforcement
# ===================================================================

def test_heading_too_long():
    long_heading = "사업의 개요 및 추진 배경과 목표 설명에 관하여 상세히 기술"
    ok, err = check_heading_contract(long_heading)
    assert not ok
    assert "too long" in err.lower()


def test_heading_sentence_like():
    ok, err = check_heading_contract("사업을 추진합니다")
    assert not ok
    assert "sentence" in err.lower()


def test_heading_sentence_ending_한다():
    ok, err = check_heading_contract("사업을 추진한다")
    assert not ok


def test_heading_good_title():
    ok, _ = check_heading_contract("사업 개요")
    assert ok


def test_heading_max_length_boundary():
    exactly_max = "가" * HEADING_MAX_CHARS
    ok, _ = check_heading_contract(exactly_max)
    assert ok

    over_max = "가" * (HEADING_MAX_CHARS + 1)
    ok, _ = check_heading_contract(over_max)
    assert not ok


# ===================================================================
# Slot shape validation
# ===================================================================

def test_duplicate_marker_dash():
    ok, err = check_slot_shape("- - 내용", "detail_slot")
    assert not ok
    assert "duplicate" in err.lower()


def test_duplicate_marker_circle():
    ok, err = check_slot_shape("○ ○ 내용", "detail_slot")
    assert not ok


def test_clean_marker_passes():
    ok, _ = check_slot_shape("- 내용", "detail_slot")
    assert ok


def test_no_marker_passes():
    ok, _ = check_slot_shape("일반 텍스트", "detail_slot")
    assert ok


# ===================================================================
# Sibling repetition detection
# ===================================================================

def test_near_duplicate_siblings_rejected():
    existing = ["AI 기반 한국어 문서 자동 편집 시스템을 개발하여 정부 제출 문서�� 작성 효율을 향상시킵니다"]
    candidate = "AI 기반의 한국어 문서 자동 편집 시스템을 개발하여 정부 제출 문서의 작성 효율을 향상시킵니다"
    ok, err = check_sibling_repetition(candidate, existing)
    assert not ok
    assert "similar" in err.lower()


def test_distinct_siblings_pass():
    existing = ["AI 기반 문서 편집 시스템을 개발합니다"]
    candidate = "시장 분석 및 경쟁 우위 확보 전략을 수립합니다"
    ok, _ = check_sibling_repetition(candidate, existing)
    assert ok


def test_empty_accepted_list_passes():
    ok, _ = check_sibling_repetition("아무 내용이나", [])
    assert ok


def test_short_values_skip_repetition_check():
    """Very short values (< 10 chars normalized) should not trigger repetition."""
    ok, _ = check_sibling_repetition("사업 개요", ["사업 개요"])
    assert ok


def test_repetition_threshold_boundary():
    """Values at exactly the threshold should fail."""
    base = "이 프로젝트는 AI 기반의 문서 자동화 시스템을 개발하는 것을 목표로 합니다"
    ok, _ = check_sibling_repetition(base, [base])
    assert not ok


# ===================================================================
# Top-level review_draft_output
# ===================================================================

def test_review_rejects_instruction_contamination():
    unit = {"$type": "paragraph", "text": "", "slot_class": "detail_slot"}
    ok, err = review_draft_output("사업 개요를 작성하시오", unit)
    assert not ok
    assert "instruction" in err.lower() or "작성" in err


def test_review_rejects_long_heading():
    unit = {"$type": "heading", "title": "", "slot_class": "heading_field"}
    ok, err = review_draft_output("사업의 개요 및 추진 배경과 목표에 관한 상세 설명", unit)
    assert not ok


def test_review_passes_good_heading():
    unit = {"$type": "heading", "title": "", "slot_class": "heading_field"}
    ok, _ = review_draft_output("사업 개요", unit)
    assert ok


def test_review_passes_good_detail():
    unit = {"$type": "paragraph", "text": "", "slot_class": "detail_slot"}
    ok, _ = review_draft_output(
        "AI 기반 문서 편집 시스템을 개발하여 행정 효율을 높입니다", unit
    )
    assert ok


def test_review_catches_sibling_repetition():
    unit = {"$type": "paragraph", "text": "", "slot_class": "detail_slot"}
    existing = ["AI 기반 문서 편집 시스템을 개발하여 행정 효율을 높이는 것을 목표로 하고 있습니다"]
    candidate = "AI 기반 문서 편집 시스템을 개발하여 행정 효율을 높이는 것을 목표로 합니다"
    ok, err = review_draft_output(candidate, unit, accepted_sibling_values=existing)
    assert not ok
    assert "similar" in err.lower()


def test_review_skips_heading_contract_for_non_heading():
    """Heading contract should not apply to detail slots."""
    unit = {"$type": "paragraph", "text": "", "slot_class": "detail_slot"}
    long_content = "이 프로젝트는 매우 중요한 사업으로서 다양한 기술을 활용하여 한국어 문서의 자동 편집을 목표로 합니다"
    ok, _ = review_draft_output(long_content, unit)
    assert ok


# ===================================================================
# Integration: stream_draft must reject bad LLM outputs
# ===================================================================

def _make_draft_editor(ir_units, llm_response):
    from src.pipeline.editor import DocumentEditor
    from src.pipeline.invariants import InvariantExtractor

    mock_llm = MagicMock()
    mock_llm.stream.return_value = iter([llm_response])
    mock_store = MagicMock()
    mock_store.get_document_summary.return_value = ""
    mock_store.get_units_by_section.return_value = []
    mock_router = MagicMock()
    mock_router.for_task.return_value = mock_llm

    editor = DocumentEditor(router=mock_router, vector_store=mock_store)
    ir = {"$type": "document", "summary": "", "units": ir_units, "style_registry": {}}
    editor._ir_cache["test"] = ir
    editor._invariants_cache["test"] = InvariantExtractor.extract(ir, "test")
    return editor


def test_stream_draft_rejects_instruction_contaminated_output():
    """LLM output containing instruction text must be rejected in draft flow.

    Uses a heading unit — headings always go through the LLM path regardless
    of the Phase 4 author_manual beta cut for unguided detail slots.
    """
    ir_units = [
        {"$type": "heading", "id": "h_0", "position": 0,
         "title": "", "numbering": "1.", "depth": 1,
         "embedding_text": "1.", "constraints": {},
         "preserved": {}, "writable_fields": ["title"]},
    ]
    editor = _make_draft_editor(
        ir_units,
        json.dumps({"value": "사업 개요를 작성하시오", "reasoning": "test"}),
    )
    events = list(editor.stream_draft("test", "배경정보"))
    done_events = [e for e in events if e.get("event") == "unit_done"]
    assert len(done_events) == 1
    data = json.loads(done_events[0]["data"])
    assert data["valid"] is False
    assert "instruction" in data.get("error", "").lower() or "작성" in data.get("error", "")


def test_stream_draft_rejects_long_heading():
    """Heading output exceeding contract must be rejected."""
    ir_units = [
        {"$type": "heading", "id": "h_0", "position": 0,
         "title": "", "numbering": "1.", "depth": 1,
         "embedding_text": "1.", "constraints": {"max_chars": 60},
         "preserved": {}, "writable_fields": ["title"]},
    ]
    editor = _make_draft_editor(
        ir_units,
        json.dumps({"value": "사업의 개요 및 추진 배경과 목표에 관한 상세한 설명 자료", "reasoning": "test"}),
    )
    events = list(editor.stream_draft("test", "배경정보"))
    done_events = [e for e in events if e.get("event") == "unit_done"]
    assert len(done_events) == 1
    data = json.loads(done_events[0]["data"])
    assert data["valid"] is False


def test_stream_draft_accepts_good_output():
    """Valid concise output must still be accepted (heading path, still via LLM)."""
    ir_units = [
        {"$type": "heading", "id": "h_0", "position": 0,
         "title": "", "numbering": "1.", "depth": 1,
         "embedding_text": "1.", "constraints": {},
         "preserved": {}, "writable_fields": ["title"]},
    ]
    editor = _make_draft_editor(
        ir_units,
        json.dumps({"value": "사업 개요", "reasoning": "test"}),
    )
    events = list(editor.stream_draft("test", "배경정보"))
    done_events = [e for e in events if e.get("event") == "unit_done"]
    assert len(done_events) == 1
    data = json.loads(done_events[0]["data"])
    assert data["valid"] is True


# ═══════════════════════════════════════════════════════════════════════════
# Stage K: Cross-section repetition detection
# ═══════════════════════════════════════════════════════════════════════════

def test_cross_section_detects_near_duplicate():
    """Outputs very similar to another section in the same zone are rejected."""
    base = "본 사업은 AI 기반 문서 자동화 시스템을 개발하여 정부 제출 문서의 작성 효율을 향상시키는 것을 목표로 합니다."
    variant = "본 사업은 AI 기반 문서 자동화 시스템을 개발하여 정부 제출 문서의 작성 효율을 향상시키는 것입니다."
    ok, err = check_cross_section_repetition(variant, [base])
    assert not ok
    assert "zone" in err.lower() or "section" in err.lower()


def test_cross_section_allows_distinct_content():
    """Sufficiently different content in the same zone passes."""
    existing = "AIDA는 자연어처리 기술을 활용한 문서 자동 작성 도구입니다."
    new_content = "국내 AI 문서 시장은 연간 15% 이상 성장하고 있으며, 경쟁사 대비 차별화된 기술력을 보유하고 있습니다."
    ok, err = check_cross_section_repetition(new_content, [existing])
    assert ok


def test_cross_section_empty_zone_passes():
    """Empty zone values means no cross-section check."""
    ok, err = check_cross_section_repetition("새로운 내용입니다.", [])
    assert ok


def test_cross_section_short_text_skipped():
    """Very short text is not checked for cross-section repetition."""
    ok, err = check_cross_section_repetition("짧은 텍스트", ["짧은 텍스트"])
    assert ok


def test_review_with_zone_values():
    """review_draft_output uses accepted_zone_values for cross-section check."""
    unit = {"$type": "paragraph", "slot_class": "detail_slot"}
    base = "AI 기반 문서 자동화 시스템을 개발하여 정부 제출 문서의 작성 효율을 향상시키는 것을 목표로 합니다."
    near_dup = "AI 기반 문서 자동화 시스템을 개발하여 정부 제출 문서의 작성 효율을 향상시키는 것을 목표로 합니다."
    ok, err = review_draft_output(
        near_dup, unit,
        accepted_zone_values=[base],
    )
    assert not ok
    assert "section" in err.lower() or "zone" in err.lower()


def test_review_zone_values_pass_distinct():
    """Distinct content passes zone-level review."""
    unit = {"$type": "paragraph", "slot_class": "detail_slot"}
    ok, err = review_draft_output(
        "시장 분석 결과 연간 성장률은 15%이며 글로벌 시장 규모는 50억 달러입니다.",
        unit,
        accepted_zone_values=["AIDA 제품의 핵심 기능은 자연어처리 기반 문서 초안 생성입니다."],
    )
    assert ok


# ═══════════════════════════════════════════════════════════════════════════
# Stage K: Already-covered prompt block
# ═══════════════════════════════════════════════════════════════════════════

def test_already_covered_block_formatting():
    """format_already_covered_block produces a clean prompt section."""
    from src.pipeline.prompt_builder import format_already_covered_block
    values = [
        "AI 기반 문서 자동화 시스템의 핵심 기술 설명",
        "국내외 시장 현황 및 경쟁 분석 결과 정리",
    ]
    block = format_already_covered_block(values)
    assert "## Already covered" in block
    assert "문서 자동화" in block
    assert "시장 현황" in block
    assert "Do NOT restate" in block


def test_already_covered_block_empty():
    """Empty values produce empty block."""
    from src.pipeline.prompt_builder import format_already_covered_block
    assert format_already_covered_block([]) == ""


def test_already_covered_block_truncates():
    """Long values are truncated in the summary."""
    from src.pipeline.prompt_builder import format_already_covered_block
    long_val = "가" * 200
    block = format_already_covered_block([long_val])
    assert "..." in block
    assert "가" * 81 not in block


def test_already_covered_in_draft_prompt():
    """build_draft_prompt includes already_covered_block when provided."""
    from src.pipeline.prompt_builder import build_draft_prompt, format_already_covered_block
    unit = {"$type": "paragraph", "id": "p_test", "text": ""}
    block = format_already_covered_block(["이전 섹션에서 다룬 기술 내용"])
    messages = build_draft_prompt(
        unit, [], "", "배경텍스트",
        already_covered_block=block,
    )
    user_msg = messages[1]["content"]
    assert "## Already covered" in user_msg
    assert "이전 섹션" in user_msg


def test_no_covered_block_when_empty():
    """build_draft_prompt excludes covered section when block is empty."""
    from src.pipeline.prompt_builder import build_draft_prompt
    unit = {"$type": "paragraph", "id": "p_test", "text": ""}
    messages = build_draft_prompt(unit, [], "", "배경텍스트")
    user_msg = messages[1]["content"]
    assert "## Already covered" not in user_msg
