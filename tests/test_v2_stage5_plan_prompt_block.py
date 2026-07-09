"""
Focused tests for the v2 plan_block extension to build_draft_prompt.

Verifies:
  1. plan_block absent (default) → user message byte-identical to v1 output.
  2. plan_block="" explicit → byte-identical (same as absent).
  3. Non-empty plan_block appears in user message before Target section.
  4. System message is unchanged whether or not plan_block is provided.
  5. format_v2_plan_block with all-None inputs returns empty string.
  6. format_v2_plan_block with only block_id → block appears.
  7. format_v2_plan_block includes block_id, requirement_id, category.
  8. format_v2_plan_block does NOT include raw evidence snippet text.
  9. format_v2_plan_block with evidence_refs shows count, not content.
  10. plan_block placement is strictly before "## Target section to fill".
  11. plan_block with only category → block appears.
  12. Existing call sites without plan_block kwarg remain valid.

No LLM calls. No GPU. No Stage 1-9 mutation.
Only prompt_builder.build_draft_prompt + format_v2_plan_block are exercised.
"""

from __future__ import annotations

from src.pipeline.prompt_builder import build_draft_prompt, format_v2_plan_block

# ── minimal fixtures for build_draft_prompt ────────────────────────────────

_UNIT = {
    "id": "p_1",
    "$type": "paragraph",
    "text": "현재 내용",
    "constraints": {},
}

_BG = "당사는 AI 기반 문서 편집 솔루션을 개발합니다."
_BRIEF_BLOCK = "## Project Brief (extracted facts)\n- 회사명: AIDA솔루션"

_TARGET_HEADER = "## Target section to fill"
_PLAN_HEADER = "## V2 plan guidance"


def _build(plan_block: str = "") -> list[dict]:
    """Helper: call build_draft_prompt with minimal real args."""
    return build_draft_prompt(
        _UNIT,
        [],
        "",
        _BG,
        brief_block=_BRIEF_BLOCK,
        plan_block=plan_block,
    )


def _build_v1() -> list[dict]:
    """Call without plan_block kwarg — mirrors all existing call sites."""
    return build_draft_prompt(
        _UNIT,
        [],
        "",
        _BG,
        brief_block=_BRIEF_BLOCK,
    )


# ── 1. plan_block absent → byte-identical to v1 output ───────────────────

def test_no_plan_block_user_message_byte_identical():
    v1 = _build_v1()
    v2 = _build(plan_block="")
    assert v1[1]["content"] == v2[1]["content"]


def test_no_plan_block_system_message_byte_identical():
    v1 = _build_v1()
    v2 = _build(plan_block="")
    assert v1[0]["content"] == v2[0]["content"]


# ── 2. explicit empty string → byte-identical ─────────────────────────────

def test_explicit_empty_plan_block_is_identical_to_absent():
    without = _build_v1()
    with_empty = _build(plan_block="")
    assert without[1]["content"] == with_empty[1]["content"]


# ── 3. non-empty plan_block appears in user message ───────────────────────

def test_plan_block_appears_in_user_message():
    pb = "## V2 plan guidance\nBlock ID: p_1\nCategory: llm_generate"
    msgs = _build(plan_block=pb)
    assert _PLAN_HEADER in msgs[1]["content"]


def test_plan_block_content_in_user_message():
    pb = "## V2 plan guidance\nBlock ID: p_1\nRequirement: req:p_1"
    msgs = _build(plan_block=pb)
    assert "Block ID: p_1" in msgs[1]["content"]
    assert "Requirement: req:p_1" in msgs[1]["content"]


# ── 4. system message unchanged regardless of plan_block ─────────────────

def test_system_message_unchanged_with_plan_block():
    pb = "## V2 plan guidance\nBlock ID: p_1"
    msgs_v1 = _build_v1()
    msgs_v2 = _build(plan_block=pb)
    assert msgs_v1[0]["content"] == msgs_v2[0]["content"]


def test_system_message_is_first_message():
    msgs = _build(plan_block="## V2 plan guidance\nCategory: llm_generate")
    assert msgs[0]["role"] == "system"
    assert msgs[1]["role"] == "user"


# ── 5. format_v2_plan_block all-None → empty string ──────────────────────

def test_format_v2_plan_block_all_none_returns_empty():
    result = format_v2_plan_block()
    assert result == ""


def test_format_v2_plan_block_all_none_explicit_returns_empty():
    result = format_v2_plan_block(
        v2_block_id=None,
        v2_requirement_id=None,
        v2_category=None,
        v2_evidence_refs=None,
    )
    assert result == ""


def test_format_v2_plan_block_empty_strings_returns_empty():
    result = format_v2_plan_block(
        v2_block_id="",
        v2_requirement_id="",
        v2_category="",
        v2_evidence_refs=None,
    )
    assert result == ""


# ── 6. format with only block_id → block appears ─────────────────────────

def test_format_v2_plan_block_only_block_id():
    result = format_v2_plan_block(v2_block_id="tc_2_7_1:block:0")
    assert _PLAN_HEADER in result
    assert "tc_2_7_1:block:0" in result


def test_format_v2_plan_block_only_category():
    result = format_v2_plan_block(v2_category="llm_generate")
    assert _PLAN_HEADER in result
    assert "llm_generate" in result


def test_format_v2_plan_block_only_requirement_id():
    result = format_v2_plan_block(v2_requirement_id="req:tc_2_7_1:b0")
    assert _PLAN_HEADER in result
    assert "req:tc_2_7_1:b0" in result


# ── 7. formatter includes block_id, requirement_id, category ─────────────

def test_format_v2_plan_block_includes_all_three():
    result = format_v2_plan_block(
        v2_block_id="tc_2_7_1:block:0",
        v2_requirement_id="req:tc_2_7_1:b0",
        v2_category="evidence_fill",
    )
    assert "tc_2_7_1:block:0" in result
    assert "req:tc_2_7_1:b0" in result
    assert "evidence_fill" in result
    assert _PLAN_HEADER in result


def test_format_v2_plan_block_header_is_first_line():
    result = format_v2_plan_block(v2_block_id="p_1", v2_category="llm_generate")
    first_line = result.split("\n")[0]
    assert first_line == _PLAN_HEADER


# ── 8. formatter does not include raw evidence text ───────────────────────

def test_format_v2_plan_block_no_raw_snippet_text():
    refs = (
        {
            "evidence_id": "ev:s1:r1",
            "source_kind": "roster_row",
            "snippet": "특허 KR10-2024-0001234: AI 진단 알고리즘",
        },
    )
    result = format_v2_plan_block(
        v2_block_id="tc_1_0_0",
        v2_category="evidence_fill",
        v2_evidence_refs=refs,
    )
    # The snippet text must NOT appear verbatim in the block
    assert "특허 KR10-2024-0001234" not in result
    assert "AI 진단 알고리즘" not in result


def test_format_v2_plan_block_no_evidence_id_in_output():
    refs = ({"evidence_id": "ev:s1:r1", "source_kind": "roster_row"},)
    result = format_v2_plan_block(v2_category="evidence_fill", v2_evidence_refs=refs)
    # evidence_id string should not be surfaced — only the count
    assert "ev:s1:r1" not in result


# ── 9. evidence_refs → shows count, not content ──────────────────────────

def test_format_v2_plan_block_shows_evidence_count():
    refs = (
        {"evidence_id": "ev:1", "source_kind": "roster_row", "snippet": "A"},
        {"evidence_id": "ev:2", "source_kind": "roster_row", "snippet": "B"},
        {"evidence_id": "ev:3", "source_kind": "roster_row", "snippet": "C"},
    )
    result = format_v2_plan_block(v2_category="evidence_fill", v2_evidence_refs=refs)
    assert "3" in result
    assert "item" in result


def test_format_v2_plan_block_single_evidence_ref():
    refs = ({"evidence_id": "ev:1", "source_kind": "roster_row"},)
    result = format_v2_plan_block(v2_category="evidence_fill", v2_evidence_refs=refs)
    assert "1" in result


def test_format_v2_plan_block_no_refs_no_count_line():
    result = format_v2_plan_block(
        v2_block_id="p_1",
        v2_category="llm_generate",
        v2_evidence_refs=None,
    )
    assert "Evidence" not in result
    assert "item" not in result


# ── 10. plan_block placement strictly before Target section ──────────────

def test_plan_block_appears_before_target_section():
    pb = "## V2 plan guidance\nBlock ID: p_1"
    msgs = _build(plan_block=pb)
    user = msgs[1]["content"]
    plan_pos = user.index(_PLAN_HEADER)
    target_pos = user.index(_TARGET_HEADER)
    assert plan_pos < target_pos, (
        f"plan_block at {plan_pos} should precede target header at {target_pos}"
    )


def test_target_section_always_present_with_plan_block():
    pb = "## V2 plan guidance\nCategory: evidence_fill"
    msgs = _build(plan_block=pb)
    assert _TARGET_HEADER in msgs[1]["content"]


def test_target_section_always_present_without_plan_block():
    msgs = _build_v1()
    assert _TARGET_HEADER in msgs[1]["content"]


def test_plan_block_not_in_user_message_when_empty():
    msgs = _build(plan_block="")
    assert _PLAN_HEADER not in msgs[1]["content"]


# ── 11. partial metadata combinations ────────────────────────────────────

def test_block_id_and_category_no_requirement():
    result = format_v2_plan_block(
        v2_block_id="p_5",
        v2_category="author_manual",
    )
    assert "p_5" in result
    assert "author_manual" in result
    assert "Requirement" not in result


def test_category_and_refs_no_block_id():
    refs = ({"evidence_id": "ev:1"},)
    result = format_v2_plan_block(
        v2_category="evidence_fill",
        v2_evidence_refs=refs,
    )
    assert "evidence_fill" in result
    assert "1" in result
    assert "Block ID" not in result


# ── 12. call-site backward compatibility ─────────────────────────────────

def test_call_without_plan_block_kwarg_is_valid():
    """Mirrors all existing call sites in editor.py — no plan_block passed."""
    msgs = build_draft_prompt(_UNIT, [], "", _BG, brief_block=_BRIEF_BLOCK)
    assert len(msgs) == 2
    assert msgs[0]["role"] == "system"
    assert msgs[1]["role"] == "user"


def test_call_with_all_existing_kwargs_plus_plan_block():
    """New kwarg coexists with all existing kwargs."""
    msgs = build_draft_prompt(
        _UNIT, [], "", _BG,
        parent_heading_title="기술 현황",
        field_type="general_content",
        section_role_block="",
        brief_block=_BRIEF_BLOCK,
        guidance_block="",
        already_covered_block="",
        plan_block="## V2 plan guidance\nCategory: llm_generate",
    )
    assert _PLAN_HEADER in msgs[1]["content"]
    assert _TARGET_HEADER in msgs[1]["content"]


# ── 13. v2_llm_directive rendering ───────────────────────────────────────

def test_format_v2_plan_block_renders_topic():
    result = format_v2_plan_block(
        v2_block_id="p_1",
        v2_llm_directive={"topic": "AI 진단 알고리즘"},
    )
    assert "Topic: AI 진단 알고리즘" in result


def test_format_v2_plan_block_renders_must_include():
    result = format_v2_plan_block(
        v2_block_id="p_1",
        v2_llm_directive={"topic": "기술", "must_include": ["item1", "item2"]},
    )
    assert "Must include: item1, item2" in result


def test_format_v2_plan_block_empty_directive_no_new_lines():
    result_none = format_v2_plan_block(v2_block_id="p_1", v2_llm_directive=None)
    result_empty = format_v2_plan_block(v2_block_id="p_1", v2_llm_directive={})
    assert "Topic" not in result_none
    assert "Must include" not in result_none
    assert "Topic" not in result_empty
    assert "Must include" not in result_empty


def test_format_v2_plan_block_non_list_must_include_no_crash():
    """must_include with non-list value must not raise — silently omit."""
    result = format_v2_plan_block(
        v2_block_id="p_1",
        v2_llm_directive={"topic": "기술", "must_include": "not_a_list"},
    )
    assert "Topic: 기술" in result
    assert "Must include" not in result


def test_format_v2_plan_block_llm_directive_only_returns_block():
    """A directive-only call (no block_id/req/category) still returns a block."""
    result = format_v2_plan_block(v2_llm_directive={"topic": "단독 주제"})
    assert _PLAN_HEADER in result
    assert "Topic: 단독 주제" in result


def test_no_plan_block_byte_identical_with_llm_directive_none():
    """Existing byte-identical invariant: all-None including new param → ""."""
    result = format_v2_plan_block(
        v2_block_id=None,
        v2_requirement_id=None,
        v2_category=None,
        v2_evidence_refs=None,
        v2_llm_directive=None,
    )
    assert result == ""
