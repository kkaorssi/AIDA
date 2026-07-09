"""
Tests for v2 traceability fields on PatchSource and the editor trace helper.

Verifies:
  1. PatchSource can be instantiated exactly as before (default compatibility).
  2. New PatchSource fields default to None.
  3. PatchSource accepts explicit v2_requirement_id, v2_block_id, v2_category.
  4. patch_from_edit_patch passes v2 kwargs through to PatchSource.
  5. Patch.to_json_dict() serializes v2 fields automatically via asdict().
  6. _build_draft_trace: WritingSpec with v2 metadata → Patch.source carries v2 fields.
  7. _build_draft_trace: WritingSpec without v2 metadata → Patch.source v2 fields are None.
  8. _build_draft_trace: Patch target and value are unchanged by v2 fields.
  9. HwpxEngineAdapter / reconstructor path: existing engine tests unaffected.
     (Covered by running test_doc_engine.py separately; this file verifies only the contract.)
  10. patch_from_edit_patch without v2 kwargs → PatchSource.v2_* all None (backward compat).

Critical constraints verified:
  - PatchSource new fields all default to None — existing callers need no change.
  - Engine adapter does not read PatchSource; these fields are trace-only.
  - stage 6 (LLM transport) is not involved or modified.
  - live content_plan plumbing into stream_draft is NOT implemented in this task.

No LLM calls. No GPU. Pure-Python, deterministic.
"""

from __future__ import annotations

from src.pipeline.editor import _attach_v2_source_to_patch_dict, _build_draft_trace
from src.pipeline.models import EditPatch
from src.pipeline.patch_contract import (
    KIND_PARAGRAPH,
    KIND_TABLE_CELL,
    OP_SET_TEXT,
    Patch,
    PatchSource,
    PatchTarget,
    PatchValue,
    patch_from_edit_patch,
)
from src.pipeline.writing_spec import LLM_GENERATE, WritingSpec


# ── helpers ───────────────────────────────────────────────────────────────

def _ep(unit_id: str = "p_1", value: str = "내용") -> EditPatch:
    return EditPatch(unit_id=unit_id, field="text", value=value, reasoning="test")


def _para_unit(unit_id: str = "p_1") -> dict:
    return {"$type": "paragraph", "id": unit_id}


def _make_spec(
    unit_id: str = "p_1",
    fill_mode: str = LLM_GENERATE,
    v2_requirement_id: str | None = None,
    v2_block_id: str | None = None,
    v2_category: str | None = None,
) -> WritingSpec:
    return WritingSpec(
        unit_id=unit_id,
        slot_class="detail_slot",
        fill_mode=fill_mode,
        field_type="general_content",
        v2_requirement_id=v2_requirement_id,
        v2_block_id=v2_block_id,
        v2_category=v2_category,
    )


# ── 1–2. PatchSource default compatibility ────────────────────────────────

def test_patch_source_instantiates_without_v2_fields():
    """Existing callers can construct PatchSource with only v1 fields."""
    src = PatchSource(fill_mode="llm_generate", reasoning="r")
    assert src.fill_mode == "llm_generate"
    assert src.reasoning == "r"


def test_patch_source_v2_fields_default_to_none():
    src = PatchSource()
    assert src.v2_requirement_id is None
    assert src.v2_block_id is None
    assert src.v2_category is None


def test_patch_source_all_defaults():
    src = PatchSource()
    assert src.fill_mode == ""
    assert src.brief_bucket == ""
    assert src.template_source == ""
    assert src.reasoning == ""
    assert src.v2_requirement_id is None
    assert src.v2_block_id is None
    assert src.v2_category is None


# ── 3. PatchSource accepts explicit v2 fields ─────────────────────────────

def test_patch_source_accepts_v2_requirement_id():
    src = PatchSource(v2_requirement_id="req:p_1")
    assert src.v2_requirement_id == "req:p_1"


def test_patch_source_accepts_v2_block_id():
    src = PatchSource(v2_block_id="p_1:block:0")
    assert src.v2_block_id == "p_1:block:0"


def test_patch_source_accepts_v2_category():
    src = PatchSource(v2_category="llm_generate")
    assert src.v2_category == "llm_generate"


def test_patch_source_accepts_all_v2_fields():
    src = PatchSource(
        fill_mode="llm_generate",
        reasoning="r",
        v2_requirement_id="req:tc_2_7_1:b0",
        v2_block_id="tc_2_7_1:block:0",
        v2_category="evidence_fill",
    )
    assert src.v2_requirement_id == "req:tc_2_7_1:b0"
    assert src.v2_block_id == "tc_2_7_1:block:0"
    assert src.v2_category == "evidence_fill"
    # v1 fields unaffected
    assert src.fill_mode == "llm_generate"
    assert src.reasoning == "r"


# ── 4. patch_from_edit_patch passes v2 kwargs to PatchSource ─────────────

def test_patch_from_edit_patch_v2_kwargs_flow_to_source():
    p = patch_from_edit_patch(
        _ep("p_1"),
        _para_unit("p_1"),
        fill_mode="llm_generate",
        v2_requirement_id="req:p_1",
        v2_block_id="p_1",
        v2_category="llm_generate",
    )
    assert p.source.v2_requirement_id == "req:p_1"
    assert p.source.v2_block_id == "p_1"
    assert p.source.v2_category == "llm_generate"


def test_patch_from_edit_patch_no_v2_kwargs_source_none():
    """Existing call sites without v2 kwargs produce None v2 source fields."""
    p = patch_from_edit_patch(_ep("p_1"), _para_unit("p_1"), fill_mode="llm_generate")
    assert p.source.v2_requirement_id is None
    assert p.source.v2_block_id is None
    assert p.source.v2_category is None


def test_patch_from_edit_patch_v2_does_not_change_target():
    p = patch_from_edit_patch(
        _ep("p_1"),
        _para_unit("p_1"),
        v2_requirement_id="req:p_1",
        v2_block_id="p_1",
        v2_category="llm_generate",
    )
    assert p.target.unit_id == "p_1"
    assert p.target.kind == KIND_PARAGRAPH
    assert p.op == OP_SET_TEXT


def test_patch_from_edit_patch_v2_does_not_change_value():
    p = patch_from_edit_patch(
        _ep("p_1", "새 내용"),
        _para_unit("p_1"),
        v2_requirement_id="req:p_1",
    )
    assert p.value.text == "새 내용"


# ── 5. Patch.to_json_dict() auto-serializes v2 fields via asdict() ────────

def test_to_json_dict_includes_v2_source_fields():
    p = Patch(
        patch_id="p_1",
        op=OP_SET_TEXT,
        target=PatchTarget(unit_id="p_1", kind=KIND_PARAGRAPH),
        value=PatchValue(text="content"),
        source=PatchSource(
            fill_mode="llm_generate",
            v2_requirement_id="req:p_1",
            v2_block_id="p_1",
            v2_category="llm_generate",
        ),
    )
    d = p.to_json_dict()
    assert d["source"]["v2_requirement_id"] == "req:p_1"
    assert d["source"]["v2_block_id"] == "p_1"
    assert d["source"]["v2_category"] == "llm_generate"


def test_to_json_dict_v2_source_none_when_no_plan():
    p = Patch(
        patch_id="p_1",
        op=OP_SET_TEXT,
        target=PatchTarget(unit_id="p_1", kind=KIND_PARAGRAPH),
        value=PatchValue(text="content"),
        source=PatchSource(fill_mode="llm_generate"),
    )
    d = p.to_json_dict()
    assert d["source"]["v2_requirement_id"] is None
    assert d["source"]["v2_block_id"] is None
    assert d["source"]["v2_category"] is None


def test_to_json_dict_v1_fields_unchanged():
    """Existing v1 source fields still present and correct in serialized output."""
    p = Patch(
        patch_id="p_1",
        op=OP_SET_TEXT,
        target=PatchTarget(unit_id="p_1", kind=KIND_PARAGRAPH),
        value=PatchValue(text="content"),
        source=PatchSource(
            fill_mode="direct_fill",
            brief_bucket="product_name",
            reasoning="direct",
            v2_requirement_id="req:p_1",
        ),
    )
    d = p.to_json_dict()
    assert d["source"]["fill_mode"] == "direct_fill"
    assert d["source"]["brief_bucket"] == "product_name"
    assert d["source"]["reasoning"] == "direct"


# ── 6. _build_draft_trace: v2 metadata present → Patch.source carries it ─

def test_build_draft_trace_with_v2_metadata_requirement_id():
    spec = _make_spec(v2_requirement_id="req:p_1:b0", v2_block_id="p_1:block:0",
                      v2_category="llm_generate")
    p = _build_draft_trace(_ep("p_1"), _para_unit("p_1"), spec)
    assert p.source.v2_requirement_id == "req:p_1:b0"


def test_build_draft_trace_with_v2_metadata_block_id():
    spec = _make_spec(v2_requirement_id="req:p_1:b0", v2_block_id="p_1:block:0",
                      v2_category="llm_generate")
    p = _build_draft_trace(_ep("p_1"), _para_unit("p_1"), spec)
    assert p.source.v2_block_id == "p_1:block:0"


def test_build_draft_trace_with_v2_metadata_category():
    spec = _make_spec(v2_requirement_id="req:p_1", v2_block_id="p_1",
                      v2_category="evidence_fill")
    p = _build_draft_trace(_ep("p_1"), _para_unit("p_1"), spec)
    assert p.source.v2_category == "evidence_fill"


def test_build_draft_trace_fill_mode_from_spec():
    spec = _make_spec(fill_mode=LLM_GENERATE, v2_block_id="p_1")
    p = _build_draft_trace(_ep("p_1"), _para_unit("p_1"), spec)
    assert p.source.fill_mode == LLM_GENERATE


# ── 7. _build_draft_trace: no v2 metadata → Patch.source v2 fields None ─

def test_build_draft_trace_no_v2_metadata_requirement_id_is_none():
    spec = _make_spec()  # all v2_* fields = None
    p = _build_draft_trace(_ep("p_1"), _para_unit("p_1"), spec)
    assert p.source.v2_requirement_id is None


def test_build_draft_trace_no_v2_metadata_block_id_is_none():
    spec = _make_spec()
    p = _build_draft_trace(_ep("p_1"), _para_unit("p_1"), spec)
    assert p.source.v2_block_id is None


def test_build_draft_trace_no_v2_metadata_category_is_none():
    spec = _make_spec()
    p = _build_draft_trace(_ep("p_1"), _para_unit("p_1"), spec)
    assert p.source.v2_category is None


# ── 8. _build_draft_trace: Patch target and value unchanged ──────────────

def test_build_draft_trace_target_unchanged_with_v2():
    spec = _make_spec(v2_requirement_id="req:p_1", v2_block_id="p_1")
    p = _build_draft_trace(_ep("p_1", "생성된 내용"), _para_unit("p_1"), spec)
    assert p.target.unit_id == "p_1"
    assert p.target.kind == KIND_PARAGRAPH


def test_build_draft_trace_value_unchanged_with_v2():
    spec = _make_spec(v2_requirement_id="req:p_1", v2_block_id="p_1")
    p = _build_draft_trace(_ep("p_1", "생성된 내용"), _para_unit("p_1"), spec)
    assert p.value.text == "생성된 내용"


def test_build_draft_trace_table_cell_unit_type_resolved():
    unit = {
        "$type": "table_cell", "id": "tc_2_7_1",
        "table_id": "t_2", "row": 7, "col": 1,
    }
    spec = _make_spec("tc_2_7_1", v2_block_id="tc_2_7_1", v2_category="llm_generate")
    ep = EditPatch(unit_id="tc_2_7_1", field="text", value="셀 내용", reasoning="")
    p = _build_draft_trace(ep, unit, spec)
    assert p.target.unit_id == "tc_2_7_1"
    assert p.target.kind == KIND_TABLE_CELL
    assert p.source.v2_block_id == "tc_2_7_1"
    assert p.source.v2_category == "llm_generate"


# ── 10. Backward compat: existing call sites work without v2 kwargs ───────

def test_existing_patch_creation_no_v2_kwargs_unchanged():
    """patch_from_edit_patch called without v2 kwargs still works identically."""
    unit = {"$type": "paragraph", "id": "p_3"}
    ep = EditPatch(unit_id="p_3", field="text", value="새 내용", reasoning="test")
    p = patch_from_edit_patch(ep, unit, fill_mode="llm_generate")
    assert p.op == OP_SET_TEXT
    assert p.target.unit_id == "p_3"
    assert p.source.fill_mode == "llm_generate"
    # v2 fields all None
    assert p.source.v2_requirement_id is None
    assert p.source.v2_block_id is None
    assert p.source.v2_category is None


# ── 11. _attach_v2_source_to_patch_dict — patch_dict carries v2 trace ─────

def _base_patch_dict(unit_id: str = "p_1") -> dict:
    """Minimal patch_dict as produced by stream_draft()."""
    return {
        "unit_id": unit_id,
        "field": "text",
        "value": "생성된 내용",
        "reasoning": "LLM 생성",
    }


def test_attach_v2_source_adds_v2_source_when_v2_metadata_present():
    pd = _base_patch_dict()
    spec = _make_spec(
        v2_requirement_id="req:p_1",
        v2_block_id="p_1",
        v2_category="llm_generate",
    )
    _attach_v2_source_to_patch_dict(pd, _ep("p_1"), _para_unit("p_1"), spec)
    assert "v2_source" in pd


def test_attach_v2_source_requirement_id_correct():
    pd = _base_patch_dict()
    spec = _make_spec(v2_requirement_id="req:p_1", v2_block_id="p_1",
                      v2_category="llm_generate")
    _attach_v2_source_to_patch_dict(pd, _ep("p_1"), _para_unit("p_1"), spec)
    assert pd["v2_source"]["requirement_id"] == "req:p_1"


def test_attach_v2_source_block_id_correct():
    pd = _base_patch_dict()
    spec = _make_spec(v2_requirement_id="req:p_1", v2_block_id="p_1:block:0",
                      v2_category="llm_generate")
    _attach_v2_source_to_patch_dict(pd, _ep("p_1"), _para_unit("p_1"), spec)
    assert pd["v2_source"]["block_id"] == "p_1:block:0"


def test_attach_v2_source_category_correct():
    pd = _base_patch_dict()
    spec = _make_spec(v2_requirement_id="req:p_1", v2_block_id="p_1",
                      v2_category="evidence_fill")
    _attach_v2_source_to_patch_dict(pd, _ep("p_1"), _para_unit("p_1"), spec)
    assert pd["v2_source"]["category"] == "evidence_fill"


def test_attach_v2_source_fill_mode_from_spec():
    pd = _base_patch_dict()
    spec = _make_spec(fill_mode=LLM_GENERATE, v2_block_id="p_1",
                      v2_category="llm_generate")
    _attach_v2_source_to_patch_dict(pd, _ep("p_1"), _para_unit("p_1"), spec)
    assert pd["v2_source"]["fill_mode"] == LLM_GENERATE


def test_attach_v2_source_no_metadata_does_not_add_key():
    """When spec has no v2 metadata, patch_dict must remain unchanged."""
    pd = _base_patch_dict()
    spec = _make_spec()  # all v2_* = None
    _attach_v2_source_to_patch_dict(pd, _ep("p_1"), _para_unit("p_1"), spec)
    assert "v2_source" not in pd


def test_attach_v2_source_no_metadata_existing_keys_unchanged():
    """Existing keys are untouched when no v2 metadata is present."""
    pd = _base_patch_dict()
    spec = _make_spec()
    _attach_v2_source_to_patch_dict(pd, _ep("p_1"), _para_unit("p_1"), spec)
    assert pd["unit_id"] == "p_1"
    assert pd["field"] == "text"
    assert pd["value"] == "생성된 내용"
    assert pd["reasoning"] == "LLM 생성"


def test_attach_v2_source_existing_keys_still_present_with_v2():
    """v2_source is additive — existing keys must not be overwritten."""
    pd = _base_patch_dict()
    spec = _make_spec(v2_requirement_id="req:p_1", v2_block_id="p_1",
                      v2_category="llm_generate")
    _attach_v2_source_to_patch_dict(pd, _ep("p_1"), _para_unit("p_1"), spec)
    assert pd["unit_id"] == "p_1"
    assert pd["field"] == "text"
    assert pd["value"] == "생성된 내용"
    assert pd["reasoning"] == "LLM 생성"


def test_attach_v2_source_only_category_no_block_id():
    """Only v2_category set — helper still fires (guard checks all three)."""
    pd = _base_patch_dict()
    spec = _make_spec(v2_category="author_manual")
    _attach_v2_source_to_patch_dict(pd, _ep("p_1"), _para_unit("p_1"), spec)
    assert "v2_source" in pd
    assert pd["v2_source"]["category"] == "author_manual"
    assert pd["v2_source"]["requirement_id"] is None
    assert pd["v2_source"]["block_id"] is None


def test_attach_v2_source_only_requirement_id():
    """Only v2_requirement_id set — helper still fires."""
    pd = _base_patch_dict()
    spec = _make_spec(v2_requirement_id="req:p_5")
    _attach_v2_source_to_patch_dict(pd, _ep("p_5"), _para_unit("p_5"), spec)
    assert "v2_source" in pd
    assert pd["v2_source"]["requirement_id"] == "req:p_5"
