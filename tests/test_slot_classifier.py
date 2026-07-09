"""Tests for the unified slot classifier (Stage A).

Covers all slot classes, strong-label priority, checklist/instruction
detection, and integration with _is_draftable() and InvariantExtractor.
"""

from __future__ import annotations

from src.pipeline.slot_classifier import (
    CHECKLIST_OR_META,
    DETAIL_SLOT,
    DRAFTABLE_CLASSES,
    HEADING_FIELD,
    INSTRUCTION_OR_EXAMPLE,
    KEYWORD_SLOT,
    NON_FILL_TARGET,
    SHORT_VALUE_FIELD,
    classify_ir_units,
    classify_unit,
)


# ═══════════════════════════════════════════════════════════════════════════
# Heading classification
# ═══════════════════════════════════════════════════════════════════════════

def test_heading_blank_title_is_heading_field():
    unit = {"$type": "heading", "title": "", "numbering": "1."}
    assert classify_unit(unit) == HEADING_FIELD


def test_heading_numbering_only_is_heading_field():
    unit = {"$type": "heading", "title": "(가)", "numbering": "(가)"}
    assert classify_unit(unit) == HEADING_FIELD


def test_heading_with_content_is_non_fill():
    unit = {"$type": "heading", "title": "사업 개요", "numbering": "1."}
    assert classify_unit(unit) == NON_FILL_TARGET


# ═══════════════════════════════════════════════════════════════════════════
# Short value field classification — table cell with label lookup
# ═══════════════════════════════════════════════════════════════════════════

_LABEL_TABLE = {
    "$type": "table",
    "id": "t_1",
    "cells": [
        {"$type": "table_cell", "id": "tc_1_0_0", "table_id": "t_1",
         "row": 0, "col": 0, "text": "신청사업명"},
        {"$type": "table_cell", "id": "tc_1_0_1", "table_id": "t_1",
         "row": 0, "col": 1, "text": ""},
        {"$type": "table_cell", "id": "tc_1_1_0", "table_id": "t_1",
         "row": 1, "col": 0, "text": "사업책임자"},
        {"$type": "table_cell", "id": "tc_1_1_1", "table_id": "t_1",
         "row": 1, "col": 1, "text": ""},
        {"$type": "table_cell", "id": "tc_1_2_0", "table_id": "t_1",
         "row": 2, "col": 0, "text": "주관기관"},
        {"$type": "table_cell", "id": "tc_1_2_1", "table_id": "t_1",
         "row": 2, "col": 1, "text": ""},
    ],
}


def test_blank_cell_with_사업명_label_is_short_value():
    cell = _LABEL_TABLE["cells"][1]  # blank, label="신청사업명"
    result = classify_unit(cell, parent_table=_LABEL_TABLE)
    assert result == SHORT_VALUE_FIELD
    assert cell.get("slot_label_subtype") == "short_label"


def test_blank_cell_with_person_label_is_short_value():
    cell = _LABEL_TABLE["cells"][3]  # blank, label="사업책임자"
    result = classify_unit(cell, parent_table=_LABEL_TABLE)
    assert result == SHORT_VALUE_FIELD
    assert cell.get("slot_label_subtype") == "person"


def test_blank_cell_with_org_label_is_short_value():
    cell = _LABEL_TABLE["cells"][5]  # blank, label="주관기관"
    result = classify_unit(cell, parent_table=_LABEL_TABLE)
    assert result == SHORT_VALUE_FIELD
    assert cell.get("slot_label_subtype") == "organization"


def test_blank_cell_without_label_is_detail_slot():
    table = {
        "$type": "table",
        "id": "t_2",
        "cells": [
            {"$type": "table_cell", "id": "tc_2_0_0", "table_id": "t_2",
             "row": 0, "col": 0, "text": ""},
        ],
    }
    cell = table["cells"][0]
    assert classify_unit(cell, parent_table=table) == DETAIL_SLOT


def test_blank_cell_without_parent_table_is_detail_slot():
    cell = {"$type": "table_cell", "id": "tc_x", "table_id": "t_x",
            "row": 0, "col": 0, "text": ""}
    assert classify_unit(cell, parent_table=None) == DETAIL_SLOT


# ═══════════════════════════════════════════════════════════════════════════
# Strong label priority — label overrides general-prose heuristic
# ═══════════════════════════════════════════════════════════════════════════

def test_strong_label_overrides_general_prose():
    """Even though the cell is blank (could be prose), the '대표이사' label
    must force it to SHORT_VALUE_FIELD."""
    table = {
        "$type": "table",
        "id": "t_3",
        "cells": [
            {"$type": "table_cell", "id": "tc_3_0_0", "table_id": "t_3",
             "row": 0, "col": 0, "text": "대표이사"},
            {"$type": "table_cell", "id": "tc_3_0_1", "table_id": "t_3",
             "row": 0, "col": 1, "text": ""},
        ],
    }
    cell = table["cells"][1]
    result = classify_unit(cell, parent_table=table)
    assert result == SHORT_VALUE_FIELD
    assert cell.get("slot_label_subtype") == "person"


# ═══════════════════════════════════════════════════════════════════════════
# Detail slot classification — blank paragraphs and marker slots
# ═══════════════════════════════════════════════════════════════════════════

def test_blank_paragraph_is_detail_slot():
    unit = {"$type": "paragraph", "text": ""}
    assert classify_unit(unit) == DETAIL_SLOT


def test_bare_dash_marker_is_detail_slot():
    unit = {"$type": "paragraph", "text": "-"}
    assert classify_unit(unit) == DETAIL_SLOT


def test_bare_circle_marker_is_detail_slot():
    unit = {"$type": "paragraph", "text": "○"}
    assert classify_unit(unit) == DETAIL_SLOT


# ═══════════════════════════════════════════════════════════════════════════
# Keyword slot classification
# ═══════════════════════════════════════════════════════════════════════════

def test_keyword_cell_국문():
    cell = {"$type": "table_cell",
            "text": "○ 동 사업과 관련한 핵심용어(국문) 5개 이내 작성하고 쉼표로 구분"}
    assert classify_unit(cell) == KEYWORD_SLOT


def test_keyword_cell_영문():
    cell = {"$type": "table_cell",
            "text": "○ 동 사업과 관련한 핵심용어(영문) 5개 이내 작성하고 쉼표로 구분"}
    assert classify_unit(cell) == KEYWORD_SLOT


def test_keyword_paragraph():
    p = {"$type": "paragraph",
         "text": "○ 핵심용어 5개 이내"}
    assert classify_unit(p) == KEYWORD_SLOT


# ═══════════════════════════════════════════════════════════════════════════
# Instruction / example classification
# ═══════════════════════════════════════════════════════════════════════════

def test_instruction_cell_with_format_pattern():
    cell = {"$type": "table_cell",
            "text": "○ 3개 이내 작성하고 쉼표로 구분"}
    assert classify_unit(cell) == INSTRUCTION_OR_EXAMPLE


def test_instruction_paragraph_with_verb():
    p = {"$type": "paragraph",
         "text": "○ 상용화 대상을 작성하시오"}
    assert classify_unit(p) == INSTRUCTION_OR_EXAMPLE


def test_instruction_cell_long_body():
    cell = {"$type": "table_cell",
            "text": "○ 사업의 필요성과 목표를 구체적으로 기술하시오"}
    assert classify_unit(cell) == INSTRUCTION_OR_EXAMPLE


# ═══════════════════════════════════════════════════════════════════════════
# Checklist / meta classification
# ═══════════════════════════════════════════════════════════════════════════

def test_checklist_cell():
    cell = {"$type": "table_cell",
            "text": "○ 해당 사항에 체크하시오"}
    assert classify_unit(cell) == CHECKLIST_OR_META


def test_checklist_cell_with_checkmark():
    cell = {"$type": "table_cell",
            "text": "○ 해당하는 곳에 ✓ 표시하시오"}
    assert classify_unit(cell) == CHECKLIST_OR_META


def test_checklist_paragraph():
    p = {"$type": "paragraph",
         "text": "○ 해당 사항에 선택 표시하세요"}
    assert classify_unit(p) == CHECKLIST_OR_META


# ═══════════════════════════════════════════════════════════════════════════
# Non-fill target classification
# ═══════════════════════════════════════════════════════════════════════════

def test_authored_paragraph_is_non_fill():
    p = {"$type": "paragraph", "text": "본 과제는 AI 문서 편집 시스템을 개발한다."}
    assert classify_unit(p) == NON_FILL_TARGET


def test_guidance_note_is_non_fill():
    p = {"$type": "paragraph", "text": "※ 작성 요령: 각 항목을 사실에 근거하여 기재하시오."}
    assert classify_unit(p) == NON_FILL_TARGET


def test_non_blank_cell_is_non_fill():
    cell = {"$type": "table_cell", "text": "기존 내용"}
    assert classify_unit(cell) == NON_FILL_TARGET


def test_image_is_non_fill():
    img = {"$type": "image", "id": "img_0"}
    assert classify_unit(img) == NON_FILL_TARGET


def test_table_container_is_non_fill():
    tbl = {"$type": "table", "id": "t_0", "cells": []}
    assert classify_unit(tbl) == NON_FILL_TARGET


def test_circle_short_label_non_fill():
    """Short ○-prefixed body without instruction verbs → preserved field label."""
    p = {"$type": "paragraph", "text": "○ 사업 개요"}
    assert classify_unit(p) == NON_FILL_TARGET


def test_heading_with_authored_title_is_non_fill():
    h = {"$type": "heading", "title": "기술 현황", "numbering": "가."}
    assert classify_unit(h) == NON_FILL_TARGET


# ═══════════════════════════════════════════════════════════════════════════
# Draftability integration — _is_draftable uses slot_class
# ═══════════════════════════════════════════════════════════════════════════

def test_draftable_classes_correct():
    """Verify that exactly the expected classes are draftable."""
    assert DRAFTABLE_CLASSES == {
        SHORT_VALUE_FIELD,
        HEADING_FIELD,
        DETAIL_SLOT,
        KEYWORD_SLOT,
        INSTRUCTION_OR_EXAMPLE,
    }


def test_is_draftable_reads_precomputed_slot_class():
    from src.pipeline.editor import _is_draftable
    unit = {"$type": "paragraph", "text": "", "slot_class": DETAIL_SLOT}
    assert _is_draftable(unit) is True


def test_is_draftable_non_fill_precomputed():
    from src.pipeline.editor import _is_draftable
    unit = {"$type": "paragraph", "text": "content", "slot_class": NON_FILL_TARGET}
    assert _is_draftable(unit) is False


def test_is_draftable_checklist_precomputed():
    from src.pipeline.editor import _is_draftable
    unit = {"$type": "table_cell", "text": "○ 해당 사항에 체크",
            "slot_class": CHECKLIST_OR_META}
    assert _is_draftable(unit) is False


def test_is_draftable_falls_back_without_slot_class():
    """When slot_class is missing, _is_draftable classifies on the fly."""
    from src.pipeline.editor import _is_draftable
    unit = {"$type": "paragraph", "text": ""}  # no slot_class key
    assert _is_draftable(unit) is True


# ═══════════════════════════════════════════════════════════════════════════
# classify_ir_units — bulk annotation
# ═══════════════════════════════════════════════════════════════════════════

def test_classify_ir_units_annotates_all():
    ir = {
        "units": [
            {"$type": "heading", "id": "h_0", "title": "", "numbering": "1."},
            {"$type": "paragraph", "id": "p_1", "text": ""},
            {"$type": "table", "id": "t_2", "cells": [
                {"$type": "table_cell", "id": "tc_2_0_0", "table_id": "t_2",
                 "row": 0, "col": 0, "text": "기관명"},
                {"$type": "table_cell", "id": "tc_2_0_1", "table_id": "t_2",
                 "row": 0, "col": 1, "text": ""},
            ]},
            {"$type": "paragraph", "id": "p_3", "text": "본문 내용"},
        ],
    }
    classify_ir_units(ir)

    assert ir["units"][0]["slot_class"] == HEADING_FIELD
    assert ir["units"][1]["slot_class"] == DETAIL_SLOT
    assert ir["units"][2]["slot_class"] == NON_FILL_TARGET  # table container
    assert ir["units"][2]["cells"][0]["slot_class"] == NON_FILL_TARGET  # label cell
    assert ir["units"][2]["cells"][1]["slot_class"] == SHORT_VALUE_FIELD  # blank with org label
    assert ir["units"][2]["cells"][1].get("slot_label_subtype") == "organization"
    assert ir["units"][3]["slot_class"] == NON_FILL_TARGET


# ═══════════════════════════════════════════════════════════════════════════
# InvariantExtractor integration — extract() calls classify_ir_units()
# ═══════════════════════════════════════════════════════════════════════════

def test_invariant_extractor_classifies_units():
    from src.pipeline.invariants import InvariantExtractor
    ir = {
        "$type": "document",
        "summary": "",
        "units": [
            {"$type": "heading", "id": "h_0", "position": 0,
             "title": "", "numbering": "1.", "depth": 1},
            {"$type": "paragraph", "id": "p_1", "position": 1, "text": "-"},
        ],
    }
    InvariantExtractor.extract(ir, "test_col")

    assert ir["units"][0].get("slot_class") == HEADING_FIELD
    assert ir["units"][1].get("slot_class") == DETAIL_SLOT


# ═══════════════════════════════════════════════════════════════════════════
# Prompt builder consumes field_type from slot_class
# ═══════════════════════════════════════════════════════════════════════════

def test_build_draft_prompt_uses_passed_field_type():
    """When field_type is passed, build_draft_prompt must NOT re-detect."""
    from src.pipeline.prompt_builder import build_draft_prompt
    cell = {
        "$type": "table_cell", "id": "tc_99", "table_id": "t_99",
        "row": 0, "col": 0, "text": "",
        "embedding_text": "", "constraints": {},
        "preserved": {},
        "writable_fields": ["text"],
    }
    msgs = build_draft_prompt(
        cell, [], "", "배경정보",
        field_type="person_identity",
    )
    system = msgs[0]["content"]
    assert "person" in system.lower()


def test_build_draft_prompt_falls_back_to_detect():
    """When field_type is empty, build_draft_prompt detects internally."""
    from src.pipeline.prompt_builder import build_draft_prompt
    heading = {
        "$type": "heading", "id": "h_99", "title": "", "numbering": "1.",
        "embedding_text": "", "constraints": {"max_chars": 60},
        "preserved": {},
        "writable_fields": ["title"],
    }
    msgs = build_draft_prompt(heading, [], "", "배경정보")
    system = msgs[0]["content"]
    assert "heading" in system.lower()


# ═══════════════════════════════════════════════════════════════════════════
# Instruction-table gate (Stage 2 → Stage 1 metadata consumer)
# ═══════════════════════════════════════════════════════════════════════════

def _blank_cell(uid: str = "tc_x_0_1", row: int = 0, col: int = 1) -> dict:
    return {
        "$type": "table_cell", "id": uid, "table_id": "t_x",
        "row": row, "col": col, "text": "",
        "preserved": {}, "constraints": {},
    }


def test_blank_cell_in_instruction_table_classifies_as_instruction():
    """A blank cell whose parent table carries
    meta.instruction_table_candidate must classify as
    INSTRUCTION_OR_EXAMPLE instead of the default DETAIL_SLOT.
    """
    parent = {
        "$type": "table", "id": "t_x",
        "meta": {"instruction_table_candidate": True},
        "cells": [
            {"$type": "table_cell", "id": "tc_x_0_0", "row": 0, "col": 0,
             "text": "시장현황 작성요령"},
            {"$type": "table_cell", "id": "tc_x_0_1", "row": 0, "col": 1,
             "text": ""},
        ],
    }
    cell = parent["cells"][1]
    assert classify_unit(cell, parent_table=parent) == INSTRUCTION_OR_EXAMPLE


def test_blank_cell_in_non_instruction_table_stays_detail_slot():
    """Regression guard: blank cells in a table WITHOUT the hint still
    classify as DETAIL_SLOT.  Otherwise SWOT / body tables would regress.
    """
    parent = {
        "$type": "table", "id": "t_y",
        "cells": [
            {"$type": "table_cell", "id": "tc_y_0_0", "row": 0, "col": 0,
             "text": "항목"},
            {"$type": "table_cell", "id": "tc_y_0_1", "row": 0, "col": 1,
             "text": ""},
        ],
    }
    cell = parent["cells"][1]
    assert classify_unit(cell, parent_table=parent) == DETAIL_SLOT


def test_instruction_table_gate_does_not_override_identity_label():
    """A blank cell whose row label is an identity label (e.g. 주관기관)
    keeps SHORT_VALUE_FIELD even inside an instruction-flagged table.
    Identity routing runs BEFORE the instruction-table gate by design."""
    parent = {
        "$type": "table", "id": "t_z",
        "meta": {"instruction_table_candidate": True},
        "cells": [
            {"$type": "table_cell", "id": "tc_z_0_0", "row": 0, "col": 0,
             "text": "주관기관"},
            {"$type": "table_cell", "id": "tc_z_0_1", "row": 0, "col": 1,
             "text": ""},
        ],
    }
    cell = parent["cells"][1]
    assert classify_unit(cell, parent_table=parent) == SHORT_VALUE_FIELD


def test_instruction_table_gate_does_not_affect_non_table_units():
    """Headings and paragraphs are not affected by parent-table metadata."""
    heading = {"$type": "heading", "title": "", "numbering": "1."}
    assert classify_unit(heading) == HEADING_FIELD

    para = {"$type": "paragraph", "text": "", "preserved": {"prefix": "- "}}
    assert classify_unit(para) == DETAIL_SLOT


def test_classify_ir_units_applies_instruction_table_gate():
    """Integration: bulk classification through classify_ir_units must
    pick up the instruction-table hint on the parent table."""
    ir = {
        "$type": "document", "units": [
            {
                "$type": "table", "id": "t_52",
                "meta": {"instruction_table_candidate": True},
                "cells": [
                    {"$type": "table_cell", "id": "tc_52_0_0", "row": 0,
                     "col": 0, "text": "시장현황 작성요령"},
                    {"$type": "table_cell", "id": "tc_52_0_1", "row": 0,
                     "col": 1, "text": ""},
                    {"$type": "table_cell", "id": "tc_52_1_0", "row": 1,
                     "col": 0,
                     "text": "○ 시장규모 등 구체적으로 기술"},
                ],
            },
        ],
    }
    classify_ir_units(ir)
    by_id = {c["id"]: c
             for c in ir["units"][0]["cells"]}
    assert by_id["tc_52_0_0"]["slot_class"] == NON_FILL_TARGET
    assert by_id["tc_52_0_1"]["slot_class"] == INSTRUCTION_OR_EXAMPLE
    assert by_id["tc_52_1_0"]["slot_class"] == INSTRUCTION_OR_EXAMPLE
