"""
Focused tests for the v2 content_plan seam in build_writing_spec.

Verifies:
  1. content_plan=None (default) leaves all v2 fields as None — full backward compat.
  2. Matching block (unit_id, block_index=None) attaches v2 metadata fields.
  3. block_index in unit dict selects the correct plan block.
  4. Non-matching unit_id leaves spec unchanged.
  5. Non-matching block_index leaves spec unchanged (different block).
  6. v2 fields never override fill_mode, slot_class, or any v1 routing decision.
  7. evidence_fill block attaches evidence_refs tuple.
  8. Block with no evidence_refs sets v2_evidence_refs=None.
  9. _build_plan_index handles empty and missing blocks list.
  10. _attach_v2_meta returns original spec when plan_index is empty.
  11. Duplicate anchors in plan are overwritten (last wins) without error.
  12. build_writing_spec still accepts positional + keyword args unchanged.
  13. v2_category reflects the plan block category, not the v1 fill_mode.

No Stage 1–9 pipeline code (IR, LLM, scaffold, brief) is imported or exercised
beyond the narrow seam: build_writing_spec + content_plan parameter.
"""

from __future__ import annotations

from src.pipeline.writing_spec import (
    AUTHOR_MANUAL,
    DIRECT_FILL,
    LLM_GENERATE,
    SKIP,
    WritingSpec,
    _attach_v2_meta,
    _build_plan_index,
    build_writing_spec,
)


# ── minimal stubs for required build_writing_spec args ────────────────────

class _FakeCtx:
    slot_class = "detail_slot"
    field_type = "general_content"
    hard_constraint = ""
    direct_fill_value = ""


class _FakeBrief:
    product_or_service_name = ""
    organization_name = ""
    representative_name = ""
    project_lead = ""
    one_line_summary = ""
    korean_keywords: list[str] = []
    english_keywords: list[str] = []


_UNIT = {"id": "p_1", "$type": "paragraph"}
_CTX = _FakeCtx()
_BRIEF = _FakeBrief()


def _make_spec(unit_id: str = "p_1", fill_mode: str = LLM_GENERATE) -> WritingSpec:
    """Build a minimal WritingSpec for unit testing _attach_v2_meta."""
    return WritingSpec(
        unit_id=unit_id,
        slot_class="detail_slot",
        fill_mode=fill_mode,
        field_type="general_content",
    )


def _anchor(unit_id: str = "p_1", block_index: int | None = None) -> dict:
    a: dict = {"unit_id": unit_id, "kind": "paragraph"}
    if block_index is not None:
        a["block_index"] = block_index
    return a


def _plan(blocks: list[dict]) -> dict:
    return {
        "plan_id": "plan:t1:a1",
        "template_id": "abc",
        "blocks": blocks,
    }


def _llm_block(
    unit_id: str = "p_1",
    block_index: int | None = None,
    requirement_id: str = "req:p_1",
) -> dict:
    block: dict = {
        "block_id": (
            f"{unit_id}:block:{block_index}" if block_index is not None else unit_id
        ),
        "requirement_id": requirement_id,
        "template_anchor": _anchor(unit_id, block_index),
        "category": "llm_generate",
        "llm_directive": {"topic": "Test topic"},
    }
    return block


def _evidence_block(
    unit_id: str = "tc_1_0_0",
    evidence_id: str = "ev:s1:r1",
    requirement_id: str = "req:tc_1_0_0",
) -> dict:
    return {
        "block_id": unit_id,
        "requirement_id": requirement_id,
        "template_anchor": _anchor(unit_id),
        "category": "evidence_fill",
        "evidence_refs": [
            {
                "evidence_id": evidence_id,
                "source_kind": "roster_row",
                "snippet": "Patent KR10-2024-0001",
            }
        ],
    }


# ── 1. Backward compatibility — content_plan=None leaves v2 fields None ──

def test_no_plan_v2_block_id_is_none():
    spec = build_writing_spec(_UNIT, _CTX, None, _BRIEF)
    assert spec.v2_block_id is None


def test_no_plan_v2_requirement_id_is_none():
    spec = build_writing_spec(_UNIT, _CTX, None, _BRIEF)
    assert spec.v2_requirement_id is None


def test_no_plan_v2_category_is_none():
    spec = build_writing_spec(_UNIT, _CTX, None, _BRIEF)
    assert spec.v2_category is None


def test_no_plan_v2_evidence_refs_is_none():
    spec = build_writing_spec(_UNIT, _CTX, None, _BRIEF)
    assert spec.v2_evidence_refs is None


def test_no_plan_fill_mode_unchanged():
    spec = build_writing_spec(_UNIT, _CTX, None, _BRIEF)
    assert spec.fill_mode in (LLM_GENERATE, AUTHOR_MANUAL, SKIP, DIRECT_FILL)


# ── 2. Matching block (block_index=None) attaches v2 metadata ─────────────

def test_matching_block_attaches_block_id():
    plan = _plan([_llm_block("p_1", None, "req:p_1")])
    spec = build_writing_spec(_UNIT, _CTX, None, _BRIEF, content_plan=plan)
    assert spec.v2_block_id == "p_1"


def test_matching_block_attaches_requirement_id():
    plan = _plan([_llm_block("p_1", None, "req:p_1")])
    spec = build_writing_spec(_UNIT, _CTX, None, _BRIEF, content_plan=plan)
    assert spec.v2_requirement_id == "req:p_1"


def test_matching_block_attaches_category():
    plan = _plan([_llm_block("p_1")])
    spec = build_writing_spec(_UNIT, _CTX, None, _BRIEF, content_plan=plan)
    assert spec.v2_category == "llm_generate"


def test_matching_block_no_evidence_refs_is_none():
    plan = _plan([_llm_block("p_1")])
    spec = build_writing_spec(_UNIT, _CTX, None, _BRIEF, content_plan=plan)
    assert spec.v2_evidence_refs is None


# ── 3. block_index in unit selects correct plan block ─────────────────────

def test_block_index_0_matches_correct_block():
    plan = _plan([
        _llm_block("tc_2_7_1", 0, "req:tc_2_7_1:b0"),
        _llm_block("tc_2_7_1", 1, "req:tc_2_7_1:b1"),
    ])
    unit = {"id": "tc_2_7_1", "$type": "table_cell", "block_index": 0}
    spec = build_writing_spec(unit, _CTX, None, _BRIEF, content_plan=plan)
    assert spec.v2_block_id == "tc_2_7_1:block:0"
    assert spec.v2_requirement_id == "req:tc_2_7_1:b0"


def test_block_index_1_matches_correct_block():
    plan = _plan([
        _llm_block("tc_2_7_1", 0, "req:tc_2_7_1:b0"),
        _llm_block("tc_2_7_1", 1, "req:tc_2_7_1:b1"),
    ])
    unit = {"id": "tc_2_7_1", "$type": "table_cell", "block_index": 1}
    spec = build_writing_spec(unit, _CTX, None, _BRIEF, content_plan=plan)
    assert spec.v2_block_id == "tc_2_7_1:block:1"
    assert spec.v2_requirement_id == "req:tc_2_7_1:b1"


# ── 4. Non-matching unit_id leaves spec unchanged ─────────────────────────

def test_no_match_on_unit_id_leaves_v2_fields_none():
    plan = _plan([_llm_block("p_999")])
    spec = build_writing_spec(_UNIT, _CTX, None, _BRIEF, content_plan=plan)
    assert spec.v2_block_id is None
    assert spec.v2_requirement_id is None
    assert spec.v2_category is None


# ── 5. Non-matching block_index leaves spec unchanged ────────────────────

def test_block_index_mismatch_leaves_v2_fields_none():
    # Plan has block_index=2 but unit has block_index=5 — no match
    plan = _plan([_llm_block("tc_2_7_1", 2, "req:tc_2_7_1:b2")])
    unit = {"id": "tc_2_7_1", "$type": "table_cell", "block_index": 5}
    spec = build_writing_spec(unit, _CTX, None, _BRIEF, content_plan=plan)
    assert spec.v2_block_id is None


def test_unit_no_block_index_does_not_match_block_index_block():
    # unit has no block_index (None) — only matches anchor with block_index=None
    plan = _plan([_llm_block("p_1", 0, "req:p_1:b0")])
    spec = build_writing_spec(_UNIT, _CTX, None, _BRIEF, content_plan=plan)
    assert spec.v2_block_id is None


# ── 6. v2 fields never override v1 fill_mode or slot_class ───────────────

def test_fill_mode_unchanged_after_v2_attachment():
    plan = _plan([_llm_block("p_1")])
    spec_with = build_writing_spec(_UNIT, _CTX, None, _BRIEF, content_plan=plan)
    spec_without = build_writing_spec(_UNIT, _CTX, None, _BRIEF)
    assert spec_with.fill_mode == spec_without.fill_mode


def test_slot_class_unchanged_after_v2_attachment():
    plan = _plan([_llm_block("p_1")])
    spec_with = build_writing_spec(_UNIT, _CTX, None, _BRIEF, content_plan=plan)
    spec_without = build_writing_spec(_UNIT, _CTX, None, _BRIEF)
    assert spec_with.slot_class == spec_without.slot_class


def test_v2_category_independent_of_fill_mode():
    # The plan says "direct_fill" category; Stage 4 routes to llm_generate.
    # v2_category reflects the plan, fill_mode reflects v1 routing — they are separate.
    block = {
        "block_id": "p_1",
        "requirement_id": "req:p_1",
        "template_anchor": _anchor("p_1"),
        "category": "direct_fill",
        "direct_fill": {"source": "roster.company", "key": "name"},
    }
    plan = _plan([block])
    spec = build_writing_spec(_UNIT, _CTX, None, _BRIEF, content_plan=plan)
    assert spec.v2_category == "direct_fill"
    # fill_mode is determined by v1 routing (detail_slot → llm_generate/author_manual)
    assert spec.v2_category != spec.fill_mode or spec.fill_mode in (
        LLM_GENERATE, AUTHOR_MANUAL, DIRECT_FILL, SKIP
    )


# ── 7. evidence_fill block attaches evidence_refs tuple ──────────────────

def test_evidence_fill_attaches_refs_tuple():
    plan = _plan([_evidence_block("tc_1_0_0", "ev:s1:r1")])
    unit = {"id": "tc_1_0_0", "$type": "table_cell"}
    spec = build_writing_spec(unit, _CTX, None, _BRIEF, content_plan=plan)
    assert spec.v2_evidence_refs is not None
    assert isinstance(spec.v2_evidence_refs, tuple)
    assert len(spec.v2_evidence_refs) == 1
    assert spec.v2_evidence_refs[0]["evidence_id"] == "ev:s1:r1"
    assert spec.v2_evidence_refs[0]["source_kind"] == "roster_row"


def test_evidence_fill_attaches_multiple_refs():
    block = {
        "block_id": "tc_1_0_0",
        "requirement_id": "req:tc_1_0_0",
        "template_anchor": _anchor("tc_1_0_0"),
        "category": "evidence_fill",
        "evidence_refs": [
            {"evidence_id": "ev:1", "source_kind": "roster_row"},
            {"evidence_id": "ev:2", "source_kind": "roster_row"},
        ],
    }
    plan = _plan([block])
    unit = {"id": "tc_1_0_0", "$type": "table_cell"}
    spec = build_writing_spec(unit, _CTX, None, _BRIEF, content_plan=plan)
    assert len(spec.v2_evidence_refs) == 2  # type: ignore[arg-type]
    ids = [r["evidence_id"] for r in spec.v2_evidence_refs]  # type: ignore[union-attr]
    assert ids == ["ev:1", "ev:2"]


# ── 8. Block with no evidence_refs sets v2_evidence_refs=None ────────────

def test_author_manual_block_no_evidence_refs():
    block = {
        "block_id": "p_1",
        "requirement_id": "req:p_1",
        "template_anchor": _anchor("p_1"),
        "category": "author_manual",
        "author_stub": {"reason": "missing_evidence"},
    }
    plan = _plan([block])
    spec = build_writing_spec(_UNIT, _CTX, None, _BRIEF, content_plan=plan)
    assert spec.v2_evidence_refs is None


# ── 9. _build_plan_index handles edge cases ──────────────────────────────

def test_build_plan_index_empty_blocks():
    idx = _build_plan_index(_plan([]))
    assert idx == {}


def test_build_plan_index_skips_blocks_without_unit_id():
    block = {
        "block_id": "x",
        "template_anchor": {},  # no unit_id
        "category": "llm_generate",
    }
    idx = _build_plan_index(_plan([block]))
    assert idx == {}


def test_build_plan_index_without_blocks_key():
    idx = _build_plan_index({"plan_id": "p1"})
    assert idx == {}


def test_build_plan_index_keys_block_by_unit_id_and_none():
    idx = _build_plan_index(_plan([_llm_block("p_1", None, "req:p_1")]))
    assert ("p_1", None) in idx


def test_build_plan_index_keys_block_by_unit_id_and_block_index():
    idx = _build_plan_index(_plan([_llm_block("tc_2_7_1", 3, "req:tc_2_7_1:b3")]))
    assert ("tc_2_7_1", 3) in idx
    assert ("tc_2_7_1", None) not in idx


# ── 10. _attach_v2_meta with empty plan_index returns original spec ───────

def test_attach_v2_meta_empty_index_returns_same():
    spec = _make_spec("p_1")
    result = _attach_v2_meta(spec, {"id": "p_1"}, {})
    assert result is spec


def test_attach_v2_meta_no_match_returns_same():
    idx = _build_plan_index(_plan([_llm_block("p_99")]))
    spec = _make_spec("p_1")
    result = _attach_v2_meta(spec, {"id": "p_1"}, idx)
    assert result is spec


# ── 11. Duplicate anchors in plan are overwritten (last wins) ─────────────

def test_duplicate_unit_id_last_wins():
    b1 = _llm_block("p_1", None, "req:first")
    b2 = _llm_block("p_1", None, "req:second")
    idx = _build_plan_index(_plan([b1, b2]))
    assert idx[("p_1", None)]["requirement_id"] == "req:second"


# ── 12. Call-site backward compatibility ─────────────────────────────────

def test_positional_args_still_work():
    spec = build_writing_spec(_UNIT, _CTX, None, _BRIEF)
    assert spec.unit_id == "p_1"


def test_heading_id_keyword_still_works():
    spec = build_writing_spec(_UNIT, _CTX, None, _BRIEF, heading_id="h_1")
    assert spec.unit_id == "p_1"


def test_content_plan_none_explicit_works():
    spec = build_writing_spec(_UNIT, _CTX, None, _BRIEF, content_plan=None)
    assert spec.v2_block_id is None


# ── 13. v2_category reflects the plan block category ─────────────────────

def test_v2_category_is_llm_generate():
    plan = _plan([_llm_block("p_1", None, "req:p_1")])
    spec = build_writing_spec(_UNIT, _CTX, None, _BRIEF, content_plan=plan)
    assert spec.v2_category == "llm_generate"


def test_v2_category_is_evidence_fill():
    plan = _plan([_evidence_block("tc_1_0_0")])
    unit = {"id": "tc_1_0_0", "$type": "table_cell"}
    spec = build_writing_spec(unit, _CTX, None, _BRIEF, content_plan=plan)
    assert spec.v2_category == "evidence_fill"


def test_v2_category_is_author_manual():
    block = {
        "block_id": "p_1",
        "requirement_id": "req:p_1",
        "template_anchor": _anchor("p_1"),
        "category": "author_manual",
        "author_stub": {"reason": "sensitive_data"},
    }
    plan = _plan([block])
    spec = build_writing_spec(_UNIT, _CTX, None, _BRIEF, content_plan=plan)
    assert spec.v2_category == "author_manual"


# ── 14. v2_llm_directive threading ───────────────────────────────────────

def test_llm_directive_attaches_v2_llm_directive():
    plan = _plan([_llm_block("p_1", None, "req:p_1")])
    spec = build_writing_spec(_UNIT, _CTX, None, _BRIEF, content_plan=plan)
    assert spec.v2_llm_directive == {"topic": "Test topic"}


def test_block_without_llm_directive_leaves_v2_llm_directive_none():
    block = {
        "block_id": "p_1",
        "requirement_id": "req:p_1",
        "template_anchor": _anchor("p_1"),
        "category": "evidence_fill",
        "evidence_refs": [{"evidence_id": "ev:1", "source_kind": "roster_row"}],
    }
    plan = _plan([block])
    spec = build_writing_spec(_UNIT, _CTX, None, _BRIEF, content_plan=plan)
    assert spec.v2_llm_directive is None


def test_v2_llm_directive_does_not_alter_fill_mode():
    plan = _plan([_llm_block("p_1")])
    spec_with = build_writing_spec(_UNIT, _CTX, None, _BRIEF, content_plan=plan)
    spec_without = build_writing_spec(_UNIT, _CTX, None, _BRIEF)
    assert spec_with.fill_mode == spec_without.fill_mode


def test_no_plan_v2_llm_directive_is_none():
    spec = build_writing_spec(_UNIT, _CTX, None, _BRIEF)
    assert spec.v2_llm_directive is None
