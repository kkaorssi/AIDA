"""Tests for the engine-agnostic Patch contract (Phase 4)."""

from __future__ import annotations

from src.pipeline.models import EditPatch
from src.pipeline.patch_contract import (
    KIND_HEADING,
    KIND_PARAGRAPH,
    KIND_TABLE_CELL,
    OP_SET_CELL_LINES,
    OP_SET_TEXT,
    OP_SET_TITLE,
    OP_SKIP,
    Patch,
    PatchSource,
    PatchTarget,
    PatchValue,
    patch_from_edit_patch,
)


# ═══════════════════════════════════════════════════════════════════════════
# patch_from_edit_patch — conversion bridge
# ═══════════════════════════════════════════════════════════════════════════

def test_convert_paragraph_edit_patch():
    unit = {"$type": "paragraph", "id": "p_3"}
    ep = EditPatch(unit_id="p_3", field="text", value="새 내용", reasoning="test")
    p = patch_from_edit_patch(ep, unit, fill_mode="llm_generate")
    assert p.op == OP_SET_TEXT
    assert p.target.kind == KIND_PARAGRAPH
    assert p.target.unit_id == "p_3"
    assert p.value.text == "새 내용"
    assert p.shape == "paragraph"
    assert p.source.fill_mode == "llm_generate"


def test_convert_heading_edit_patch():
    unit = {"$type": "heading", "id": "h_5"}
    ep = EditPatch(unit_id="h_5", field="title", value="사업 개요", reasoning="")
    p = patch_from_edit_patch(ep, unit)
    assert p.op == OP_SET_TITLE
    assert p.target.kind == KIND_HEADING
    assert p.value.text == "사업 개요"
    assert p.shape == "heading"


def test_convert_single_line_cell():
    unit = {
        "$type": "table_cell", "id": "tc_2_1_1",
        "table_id": "t_2", "row": 1, "col": 1,
    }
    ep = EditPatch(unit_id="tc_2_1_1", field="text", value="AIDA", reasoning="")
    p = patch_from_edit_patch(ep, unit, fill_mode="direct_fill",
                              brief_bucket="product_or_service_name")
    assert p.op == OP_SET_TEXT
    assert p.target.kind == KIND_TABLE_CELL
    assert p.target.table_id == "t_2"
    assert p.target.row == 1
    assert p.target.col == 1
    assert p.value.text == "AIDA"
    assert p.shape == "cell_text"
    assert p.source.brief_bucket == "product_or_service_name"


def test_convert_multiline_cell():
    unit = {
        "$type": "table_cell", "id": "tc_3_0_0",
        "table_id": "t_3", "row": 0, "col": 0,
    }
    ep = EditPatch(
        unit_id="tc_3_0_0", field="text",
        value="첫 번째 줄\n두 번째 줄",
        reasoning="",
    )
    p = patch_from_edit_patch(ep, unit)
    assert p.op == OP_SET_CELL_LINES
    assert p.value.lines == ("첫 번째 줄", "두 번째 줄")
    assert p.shape == "cell_multiline"


def test_convert_unknown_unit_type_skip():
    unit = {"$type": "image", "id": "img_1"}
    ep = EditPatch(unit_id="img_1", field="src", value="new.png", reasoning="")
    p = patch_from_edit_patch(ep, unit)
    assert p.op == OP_SKIP


# ═══════════════════════════════════════════════════════════════════════════
# Patch serialization
# ═══════════════════════════════════════════════════════════════════════════

def test_patch_to_json_dict_roundtrip():
    p = Patch(
        patch_id="pat_1",
        op=OP_SET_TEXT,
        target=PatchTarget(unit_id="p_1", kind=KIND_PARAGRAPH),
        value=PatchValue(text="hello"),
        shape="paragraph",
        source=PatchSource(fill_mode="llm_generate", reasoning="test"),
    )
    d = p.to_json_dict()
    assert d["op"] == OP_SET_TEXT
    assert d["target"]["unit_id"] == "p_1"
    assert d["target"]["kind"] == KIND_PARAGRAPH
    assert d["value"]["text"] == "hello"
    assert d["source"]["fill_mode"] == "llm_generate"


def test_patch_json_dict_lines_serialized():
    p = Patch(
        patch_id="pat_2",
        op=OP_SET_CELL_LINES,
        target=PatchTarget(unit_id="tc_0_0_0", kind=KIND_TABLE_CELL),
        value=PatchValue(lines=("a", "b", "c")),
        shape="cell_multiline",
    )
    d = p.to_json_dict()
    assert d["value"]["lines"] == ["a", "b", "c"]
