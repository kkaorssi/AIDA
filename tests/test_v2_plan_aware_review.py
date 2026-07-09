"""
Focused tests for the v2 plan-aware review extension.

Verifies:
  1. No v2 metadata → validate_v2_review returns [] (zero warnings).
  2. evidence_fill without refs → "missing_evidence_refs" warning.
  3. evidence_fill WITH refs → no warning.
  4. llm_generate with evidence_refs → "unexpected_evidence_refs_for_llm_generate".
  5. llm_generate without refs → no warning.
  6. author_manual with non-empty output → "manual_required_but_generated".
  7. author_manual with empty output → no warning.
  8. direct_fill with long output → "direct_fill_output_appears_long".
  9. direct_fill with short output → no warning.
  10. Malformed v2_block_id → "malformed_v2_block_id".
  11. Valid block_id formats → no malformed warning.
  12. Multiple warnings accumulate (all returned, not just first).
  13. Partial metadata (only v2_category) → no crash.
  14. Existing review_draft_output unchanged — identical (bool, str) contract.
  15. validate_v2_review never raises on any input combination.
  16. unknown v2_category → no warning (future-safe).

Critical constraints verified:
  - review_draft_output returns (bool, str) — not affected by this module.
  - validate_v2_review is non-blocking: always returns list[str].
  - No existing test behavior changes (Stage 8 baseline invariants untouched).

No LLM calls. No GPU. Pure-Python, deterministic, side-effect-free.
"""

from __future__ import annotations

import pytest

from src.pipeline.draft_review import (
    review_draft_output,
    validate_v2_review,
)


# ── helpers ───────────────────────────────────────────────────────────────

def _para_unit() -> dict:
    return {
        "$type": "paragraph",
        "id": "p_1",
        "text": "원문 내용",
        "slot_class": "detail_slot",
        "preserved": {"prefix": ""},
        "constraints": {},
    }


def _refs(*ids: str) -> tuple:
    return tuple({"evidence_id": eid, "source_kind": "roster_row"} for eid in ids)


# ── 1. No v2 metadata → empty warnings ──────────────────────────────────

def test_no_v2_metadata_returns_empty_list():
    result = validate_v2_review("어떤 텍스트")
    assert result == []


def test_all_none_explicit_returns_empty_list():
    result = validate_v2_review(
        "어떤 텍스트",
        v2_category=None,
        v2_evidence_refs=None,
        v2_block_id=None,
        v2_requirement_id=None,
    )
    assert result == []


def test_empty_string_output_no_metadata_returns_empty():
    result = validate_v2_review("")
    assert result == []


# ── 2. evidence_fill without refs → warning ──────────────────────────────

def test_evidence_fill_no_refs_warns():
    result = validate_v2_review(
        "생성된 텍스트",
        v2_category="evidence_fill",
        v2_evidence_refs=None,
    )
    assert "missing_evidence_refs" in result


def test_evidence_fill_empty_tuple_warns():
    result = validate_v2_review(
        "생성된 텍스트",
        v2_category="evidence_fill",
        v2_evidence_refs=(),
    )
    assert "missing_evidence_refs" in result


# ── 3. evidence_fill WITH refs → no warning ──────────────────────────────

def test_evidence_fill_with_refs_no_warning():
    result = validate_v2_review(
        "생성된 텍스트",
        v2_category="evidence_fill",
        v2_evidence_refs=_refs("ev:s1:r1"),
    )
    assert "missing_evidence_refs" not in result


def test_evidence_fill_with_multiple_refs_no_warning():
    result = validate_v2_review(
        "생성된 텍스트",
        v2_category="evidence_fill",
        v2_evidence_refs=_refs("ev:1", "ev:2", "ev:3"),
    )
    assert result == []


# ── 4. llm_generate with evidence_refs → warning ─────────────────────────

def test_llm_generate_with_refs_warns():
    result = validate_v2_review(
        "AI 기반 솔루션",
        v2_category="llm_generate",
        v2_evidence_refs=_refs("ev:s1:r1"),
    )
    assert "unexpected_evidence_refs_for_llm_generate" in result


# ── 5. llm_generate without refs → no warning ────────────────────────────

def test_llm_generate_no_refs_no_warning():
    result = validate_v2_review(
        "AI 기반 솔루션",
        v2_category="llm_generate",
        v2_evidence_refs=None,
    )
    assert result == []


def test_llm_generate_empty_refs_no_warning():
    result = validate_v2_review(
        "AI 기반 솔루션",
        v2_category="llm_generate",
        v2_evidence_refs=(),
    )
    # empty tuple is falsy → same as None
    assert "unexpected_evidence_refs_for_llm_generate" not in result


# ── 6. author_manual with non-empty output → warning ─────────────────────

def test_author_manual_with_text_warns():
    result = validate_v2_review(
        "저자가 작성한 내용",
        v2_category="author_manual",
    )
    assert "manual_required_but_generated" in result


def test_author_manual_with_whitespace_only_no_warning():
    """Whitespace-only text → strip() is falsy → no warning."""
    result = validate_v2_review(
        "   \n  ",
        v2_category="author_manual",
    )
    assert "manual_required_but_generated" not in result


# ── 7. author_manual with empty output → no warning ──────────────────────

def test_author_manual_empty_output_no_warning():
    result = validate_v2_review(
        "",
        v2_category="author_manual",
    )
    assert result == []


# ── 8. direct_fill with long output → warning ────────────────────────────

def test_direct_fill_long_output_warns():
    long_text = "가" * 61  # 61 chars, over the 60-char threshold
    result = validate_v2_review(long_text, v2_category="direct_fill")
    assert "direct_fill_output_appears_long" in result


def test_direct_fill_exactly_at_threshold_no_warning():
    boundary_text = "가" * 60  # exactly 60 → NOT over threshold
    result = validate_v2_review(boundary_text, v2_category="direct_fill")
    assert "direct_fill_output_appears_long" not in result


# ── 9. direct_fill with short output → no warning ────────────────────────

def test_direct_fill_short_output_no_warning():
    result = validate_v2_review("AIDA솔루션", v2_category="direct_fill")
    assert result == []


def test_direct_fill_typical_company_name_no_warning():
    result = validate_v2_review("(주)지앤티솔루션", v2_category="direct_fill")
    assert result == []


# ── 10. Malformed v2_block_id → warning ──────────────────────────────────

def test_malformed_block_id_bad_suffix_warns():
    result = validate_v2_review(
        "텍스트",
        v2_block_id="tc_2_7_1:block:abc",  # 'abc' is not an integer
    )
    assert "malformed_v2_block_id" in result


def test_malformed_block_id_empty_suffix_warns():
    result = validate_v2_review(
        "텍스트",
        v2_block_id="tc_2_7_1:block:",  # empty index
    )
    assert "malformed_v2_block_id" in result


def test_malformed_block_id_double_block_warns():
    result = validate_v2_review(
        "텍스트",
        v2_block_id="tc_2_7_1:block:0:block:1",  # two :block: segments
    )
    assert "malformed_v2_block_id" in result


# ── 11. Valid block_id formats → no malformed warning ────────────────────

def test_plain_unit_id_no_malformed_warning():
    result = validate_v2_review("텍스트", v2_block_id="p_1")
    assert "malformed_v2_block_id" not in result


def test_block_id_with_valid_block_index_no_warning():
    result = validate_v2_review("텍스트", v2_block_id="tc_2_7_1:block:0")
    assert "malformed_v2_block_id" not in result


def test_block_id_with_large_index_no_warning():
    result = validate_v2_review("텍스트", v2_block_id="tc_2_7_1:block:99")
    assert "malformed_v2_block_id" not in result


def test_block_id_none_no_warning():
    result = validate_v2_review("텍스트", v2_block_id=None)
    assert "malformed_v2_block_id" not in result


# ── 12. Multiple warnings accumulate ─────────────────────────────────────

def test_multiple_warnings_accumulate():
    """evidence_fill + missing refs AND malformed block_id → both warnings."""
    result = validate_v2_review(
        "텍스트",
        v2_category="evidence_fill",
        v2_evidence_refs=None,       # triggers missing_evidence_refs
        v2_block_id="tc_2_7_1:block:xyz",  # triggers malformed_v2_block_id
    )
    assert "missing_evidence_refs" in result
    assert "malformed_v2_block_id" in result
    assert len(result) == 2


def test_llm_generate_with_refs_and_malformed_block_id():
    result = validate_v2_review(
        "텍스트",
        v2_category="llm_generate",
        v2_evidence_refs=_refs("ev:1"),
        v2_block_id="p_1:block:bad",
    )
    assert "unexpected_evidence_refs_for_llm_generate" in result
    assert "malformed_v2_block_id" in result


# ── 13. Partial metadata — no crash ──────────────────────────────────────

def test_only_v2_category_no_crash():
    result = validate_v2_review("텍스트", v2_category="llm_generate")
    assert isinstance(result, list)


def test_only_v2_block_id_no_crash():
    result = validate_v2_review("텍스트", v2_block_id="p_1")
    assert isinstance(result, list)


def test_only_v2_requirement_id_no_crash():
    result = validate_v2_review("텍스트", v2_requirement_id="req:p_1")
    assert isinstance(result, list)


# ── 14. Existing review_draft_output contract is unchanged ────────────────

def test_review_draft_output_returns_bool_str_tuple():
    """review_draft_output still returns (bool, str) — unchanged contract."""
    ok, err = review_draft_output("유효한 내용입니다", _para_unit())
    assert isinstance(ok, bool)
    assert isinstance(err, str)


def test_review_draft_output_accepts_valid_input():
    ok, err = review_draft_output("AI 기반 문서 작성 솔루션", _para_unit())
    assert ok is True
    assert err == ""


def test_review_draft_output_rejects_instruction_text():
    ok, err = review_draft_output("아래 항목에 작성하시오", _para_unit())
    assert ok is False
    assert "instruction text" in err


def test_review_draft_output_ignores_v2_metadata():
    """review_draft_output has NO awareness of v2 fields — contract frozen."""
    # Just verify it still accepts 2 positional args + keyword args, no v2 params
    ok, err = review_draft_output(
        "유효한 내용",
        _para_unit(),
        accepted_sibling_values=[],
        accepted_zone_values=[],
    )
    assert isinstance(ok, bool)


# ── 15. No raises on any input combination ───────────────────────────────

@pytest.mark.parametrize("category", [
    "llm_generate", "evidence_fill", "direct_fill", "author_manual",
    "unknown_category", "", None,
])
def test_validate_v2_review_never_raises(category):
    try:
        result = validate_v2_review(
            "테스트 출력",
            v2_category=category,
            v2_evidence_refs=_refs("ev:1"),
            v2_block_id="p_1",
        )
        assert isinstance(result, list)
    except Exception as exc:
        pytest.fail(f"validate_v2_review raised: {exc}")


def test_validate_v2_review_never_raises_on_empty():
    try:
        result = validate_v2_review("")
        assert result == []
    except Exception as exc:
        pytest.fail(f"validate_v2_review raised on empty: {exc}")


# ── 16. Unknown v2_category → no warning (future-safe) ──────────────────

def test_unknown_category_produces_no_warning():
    result = validate_v2_review("텍스트", v2_category="future_category_v3")
    assert result == []


def test_none_category_produces_no_warning():
    result = validate_v2_review("텍스트", v2_category=None)
    assert result == []
