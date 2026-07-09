"""Tests for Template Scaffold extraction (Stage G)."""

from __future__ import annotations

from pathlib import Path

from src.pipeline.template_scaffold import (
    TemplateScaffold,
    extract_template_scaffold,
)

FIXTURE = Path(__file__).parent / "fixtures" / "사업계획서.hwpx"
REAL_TEMPLATE = Path("uploads/사업계획서_양식.hwpx")


def _make_classified_ir(units):
    """Build a minimal classified IR dict."""
    return {"source_file": "test.hwpx", "units": units}


def _heading(idx, depth, numbering, title="", slot_class="non_fill_target"):
    return {
        "$type": "heading", "id": f"h_{idx}", "position": idx,
        "depth": depth, "numbering": numbering, "title": title,
        "slot_class": slot_class,
    }


def _paragraph(idx, text="", slot_class="detail_slot"):
    return {
        "$type": "paragraph", "id": f"p_{idx}", "position": idx,
        "text": text, "slot_class": slot_class,
    }


def _table(idx, cells, position=None):
    return {
        "$type": "table", "id": f"t_{idx}",
        "position": position if position is not None else idx,
        "cells": cells, "slot_class": "non_fill_target",
    }


def _cell(table_idx, row, col, text="", slot_class="non_fill_target"):
    return {
        "$type": "table_cell", "id": f"tc_{table_idx}_{row}_{col}",
        "table_id": f"t_{table_idx}",
        "row": row, "col": col, "text": text,
        "slot_class": slot_class,
    }


# ═══════════════════════════════════════════════════════════════════════════
# Zone map
# ═══════════════════════════════════════════════════════════════════════════

def test_zones_from_depth1_headings():
    ir = _make_classified_ir([
        _heading(0, 1, "1.", "Product Overview"),
        _heading(10, 1, "2.", "Strategy"),
    ])
    scaffold = extract_template_scaffold(ir)
    assert len(scaffold.zones) == 2
    assert scaffold.zones[0].title == "Product Overview"
    assert scaffold.zones[1].title == "Strategy"


def test_zone_ids_are_stable():
    ir = _make_classified_ir([
        _heading(0, 1, "1.", "Product"),
        _heading(10, 1, "2.", "Strategy"),
    ])
    scaffold = extract_template_scaffold(ir)
    assert scaffold.zones[0].zone_id == "zone_1"
    assert scaffold.zones[1].zone_id == "zone_2"


def test_zone_subsection_count():
    ir = _make_classified_ir([
        _heading(0, 1, "1.", "Overview"),
        _heading(1, 2, "가.", "Sub A"),
        _heading(2, 2, "나.", "Sub B"),
        _heading(10, 1, "2.", "Plan"),
        _heading(11, 2, "가.", "Sub C"),
    ])
    scaffold = extract_template_scaffold(ir)
    assert scaffold.zones[0].subsection_count == 2
    assert scaffold.zones[1].subsection_count == 1


# ═══════════════════════════════════════════════════════════════════════════
# Guidance index
# ═══════════════════════════════════════════════════════════════════════════

def test_guidance_notes_extracted():
    ir = _make_classified_ir([
        _heading(0, 1, "1.", "Overview"),
        _heading(1, 2, "가.", "Details"),
        _paragraph(2, "※ Write product description here", "non_fill_target"),
        _paragraph(3, "※ Include technical details", "non_fill_target"),
        _paragraph(4, "Normal content", "detail_slot"),
    ])
    scaffold = extract_template_scaffold(ir)
    assert len(scaffold.guidance) == 2
    assert all(g.text.startswith("※") for g in scaffold.guidance)
    assert all(g.target_heading_id == "h_1" for g in scaffold.guidance)


def test_guidance_zone_assignment():
    ir = _make_classified_ir([
        _heading(0, 1, "1.", "Zone A"),
        _paragraph(1, "※ Guidance for zone A", "non_fill_target"),
        _heading(10, 1, "2.", "Zone B"),
        _paragraph(11, "※ Guidance for zone B", "non_fill_target"),
    ])
    scaffold = extract_template_scaffold(ir)
    assert scaffold.guidance[0].zone_id == "zone_1"
    assert scaffold.guidance[1].zone_id == "zone_2"


def test_non_guidance_paragraphs_excluded():
    ir = _make_classified_ir([
        _heading(0, 1, "1.", "Title"),
        _paragraph(1, "Normal content here"),
        _paragraph(2, "※ This is guidance", "non_fill_target"),
    ])
    scaffold = extract_template_scaffold(ir)
    assert len(scaffold.guidance) == 1


# ═══════════════════════════════════════════════════════════════════════════
# Table spec
# ═══════════════════════════════════════════════════════════════════════════

def test_summary_table_detected():
    ir = _make_classified_ir([
        _table(1, [
            _cell(1, 0, 0, "지원사업명"),
            _cell(1, 0, 1, "AI Program", "non_fill_target"),
            _cell(1, 1, 0, "신청사업명"),
            _cell(1, 1, 1, "", "short_value_field"),
        ]),
    ])
    scaffold = extract_template_scaffold(ir)
    assert len(scaffold.tables) == 1
    assert scaffold.tables[0].table_type == "summary_table"


def test_swot_table_detected():
    ir = _make_classified_ir([
        _heading(0, 1, "1.", "Strategy"),
        _table(1, [
            _cell(1, 0, 0, "강점(Strength)"),
            _cell(1, 0, 1, "약점(Weakness)"),
            _cell(1, 1, 0, "", "detail_slot"),
            _cell(1, 1, 1, "", "detail_slot"),
        ], position=5),
    ])
    scaffold = extract_template_scaffold(ir)
    assert scaffold.tables[0].table_type == "swot_table"


def test_checklist_table_blank_cell_is_flagged_check_only():
    """Blank cell in a data_table with '해당 기술에 ✓체크' header — the cell
    must carry is_check_only=True so WritingSpec can SKIP it."""
    # Shape mimics the real t_85 AI-technology table: row 0 declares the
    # checklist intent; row 1 pairs (tech label | blank check slot).
    ir = _make_classified_ir([
        _heading(0, 1, "1.", "AI"),
        _table(85, [
            _cell(85, 0, 0, "구분"),
            _cell(85, 0, 1, "세부분야 (해당 기술에 ✓체크)"),
            _cell(85, 0, 2, ""),
            _cell(85, 1, 0, "핵심"),
            _cell(85, 1, 1, "기본기술"),
            _cell(85, 1, 2, "기계학습(머신러닝)"),
            _cell(85, 1, 3, "", "detail_slot"),   # blank → check-only
            _cell(85, 1, 4, "딥러닝"),
            _cell(85, 1, 5, "✓"),                 # already checked
            _cell(85, 1, 6, "자연어처리(NLP)"),
            _cell(85, 1, 7, "", "detail_slot"),   # blank → check-only
        ], position=5),
    ])
    scaffold = extract_template_scaffold(ir)
    spec = scaffold.get_table("t_85")
    by_id = {f.cell_id: f for f in spec.fields}
    assert by_id["tc_85_1_3"].is_check_only is True
    assert by_id["tc_85_1_7"].is_check_only is True
    # Already-checked cell has text "✓" — not a target of this gate.
    assert by_id["tc_85_1_5"].is_check_only is False
    # Column 0 (category) must never be flagged.
    assert by_id["tc_85_1_0"].is_check_only is False


def test_summary_table_box_char_does_not_trigger_checklist():
    """Summary tables must be excluded from checklist detection even when
    one cell contains a '□' (e.g. the 지원유형 radio column in t_2).  This
    protects identity routing for 신청사업명 / 주관기관 / etc.
    """
    ir = _make_classified_ir([
        _table(2, [
            _cell(2, 0, 0, "지원사업명"),   # triggers summary_table detection
            _cell(2, 0, 1, "AI"),
            _cell(2, 0, 2, "지원유형"),
            _cell(2, 0, 3, "□ 타입1 □ 타입2"),
            _cell(2, 1, 0, "신청사업명"),
            _cell(2, 1, 1, "", "short_value_field"),
        ]),
    ])
    scaffold = extract_template_scaffold(ir)
    spec = scaffold.get_table("t_2")
    assert spec.table_type == "summary_table"
    # The '신청사업명' identity cell must stay non-check-only so WritingSpec
    # can still route it to direct_fill.
    by_id = {f.cell_id: f for f in spec.fields}
    assert by_id["tc_2_1_1"].is_check_only is False


def test_swot_table_excluded_from_checklist_detection():
    ir = _make_classified_ir([
        _heading(0, 1, "2.", "Strategy"),
        _table(75, [
            _cell(75, 0, 0, "강점(Strength)"),
            _cell(75, 0, 1, "약점(Weakness)"),
            _cell(75, 1, 0, "", "detail_slot"),
            _cell(75, 1, 1, "", "detail_slot"),
        ], position=5),
    ])
    scaffold = extract_template_scaffold(ir)
    spec = scaffold.get_table("t_75")
    assert spec.table_type == "swot_table"
    assert all(not f.is_check_only for f in spec.fields)


def test_narrative_table_without_check_intent_is_not_flagged():
    """Ordinary narrative data_table with no checklist keywords stays clean."""
    ir = _make_classified_ir([
        _heading(0, 1, "1.", "Market"),
        _table(52, [
            _cell(52, 0, 0, "시장현황 작성요령"),
            _cell(52, 0, 1, ""),                     # empty narrative target
            _cell(52, 1, 0, "○ 시장규모 및 경쟁사 현황 작성",
                  "instruction_or_example"),
        ], position=5),
    ])
    scaffold = extract_template_scaffold(ir)
    spec = scaffold.get_table("t_52")
    assert spec.table_type in ("data_table", "small_table")
    assert all(not f.is_check_only for f in spec.fields)


def test_table_field_roles():
    ir = _make_classified_ir([
        _table(1, [
            _cell(1, 0, 0, "Label A"),
            _cell(1, 0, 1, "", "short_value_field"),
            _cell(1, 1, 0, "Label B"),
            _cell(1, 1, 1, "○ Write here", "instruction_or_example"),
        ]),
    ])
    scaffold = extract_template_scaffold(ir)
    fields = scaffold.tables[0].fields
    assert fields[0].role == "label"
    assert fields[1].role == "value_field"
    assert fields[2].role == "label"
    assert fields[3].role == "instruction"


# ═══════════════════════════════════════════════════════════════════════════
# Section spec
# ═══════════════════════════════════════════════════════════════════════════

def test_section_specs_created():
    ir = _make_classified_ir([
        _heading(0, 1, "1.", "Overview"),
        _heading(1, 2, "가.", "Details"),
        _heading(2, 3, "(1)", "Sub-detail"),
    ])
    scaffold = extract_template_scaffold(ir)
    assert len(scaffold.sections) == 3
    assert scaffold.sections[0].depth == 1
    assert scaffold.sections[1].depth == 2
    assert scaffold.sections[2].depth == 3


def test_section_parent_heading_id():
    ir = _make_classified_ir([
        _heading(0, 1, "1.", "Parent"),
        _heading(1, 2, "가.", "Child"),
    ])
    scaffold = extract_template_scaffold(ir)
    child = scaffold.get_section("h_1")
    assert child is not None
    assert child.parent_heading_id == "h_0"


def test_draftable_sections_flagged():
    ir = _make_classified_ir([
        _heading(0, 1, "1.", "Title", "non_fill_target"),
        _heading(1, 4, "(가)", "(가)", "heading_field"),
    ])
    scaffold = extract_template_scaffold(ir)
    assert not scaffold.sections[0].is_draftable
    assert scaffold.sections[1].is_draftable


def test_section_child_counts():
    ir = _make_classified_ir([
        _heading(0, 1, "1.", "Parent"),
        _paragraph(1, "Body under parent"),
        _heading(2, 2, "가.", "Child A"),
        _heading(3, 2, "나.", "Child B"),
    ])
    scaffold = extract_template_scaffold(ir)
    parent = scaffold.get_section("h_0")
    assert parent is not None
    assert parent.child_heading_count == 2
    assert parent.child_paragraph_count == 1


# ═══════════════════════════════════════════════════════════════════════════
# Lookup helpers
# ═══════════════════════════════════════════════════════════════════════════

def test_get_guidance_for_section():
    ir = _make_classified_ir([
        _heading(0, 1, "1.", "Zone"),
        _heading(1, 2, "가.", "Target"),
        _paragraph(2, "※ First note", "non_fill_target"),
        _paragraph(3, "※ Second note", "non_fill_target"),
    ])
    scaffold = extract_template_scaffold(ir)
    notes = scaffold.get_guidance_for_section("h_1")
    assert len(notes) == 2


def test_get_table():
    ir = _make_classified_ir([
        _table(5, [_cell(5, 0, 0, "Label")]),
    ])
    scaffold = extract_template_scaffold(ir)
    assert scaffold.get_table("t_5") is not None
    assert scaffold.get_table("t_99") is None


# ═══════════════════════════════════════════════════════════════════════════
# Real-document validation
# ═══════════════════════════════════════════════════════════════════════════

def test_real_document_scaffold():
    """Extract scaffold from the actual business-plan template."""
    if not REAL_TEMPLATE.exists():
        import pytest
        pytest.skip("Real template not available")

    from src.ir.converter import HwpxToIR
    from src.pipeline.invariants import InvariantExtractor

    ir = HwpxToIR().convert(str(REAL_TEMPLATE))
    InvariantExtractor.extract(ir, "val")
    scaffold = extract_template_scaffold(ir)

    # Three zones once Stage-1 promotes the prologue title
    # ``사업계획서 요약문`` to a depth-1 heading.  The prologue zone sits
    # before ``1.``; the two numbered zones follow.
    assert len(scaffold.zones) == 3
    assert scaffold.zones[0].title == "사업계획서 요약문"
    assert scaffold.zones[1].title == "상용화 대상 제품·서비스 개요"
    assert scaffold.zones[2].title == "추진 전략 및 계획"

    # Section count grows by exactly 3 (prologue + 2 year boundaries).
    assert len(scaffold.sections) >= 73
    assert len(scaffold.guidance) >= 20
    assert len(scaffold.tables) >= 4

    # Summary table detected
    summary = scaffold.get_table("t_2")
    assert summary is not None
    assert summary.table_type == "summary_table"
    value_fields = [f for f in summary.fields if f.role == "value_field"]
    assert len(value_fields) >= 4

    # SWOT table detected
    swot = scaffold.get_table("t_75")
    assert swot is not None
    assert swot.table_type == "swot_table"

    # Guidance mapped to sections
    tech_guidance = scaffold.get_guidance_for_section("h_25")
    assert len(tech_guidance) >= 3


def test_invariant_extractor_scaffold():
    """InvariantExtractor.extract_scaffold() must return a TemplateScaffold."""
    from src.pipeline.invariants import InvariantExtractor

    ir = _make_classified_ir([
        _heading(0, 1, "1.", "Zone"),
        _paragraph(1, "※ Note", "non_fill_target"),
    ])
    scaffold = InvariantExtractor.extract_scaffold(ir)
    assert isinstance(scaffold, TemplateScaffold)
    assert len(scaffold.zones) == 1
    assert len(scaffold.guidance) == 1


# ═══════════════════════════════════════════════════════════════════════════
# IRTable.meta pass-through into TableSpec.meta (Stage 3)
# ═══════════════════════════════════════════════════════════════════════════
# Stage 1 publishes ``IRTable.meta.instruction_table_candidate`` for tables
# whose cell text matches form-meta phrases (작성요령 / 유의사항 / …).
# Stage 2 already consumes the hint at the cell-classification layer.
# Stage 3 must additionally preserve it on ``TableSpec.meta`` so downstream
# stages can read structural metadata from the scaffold rather than having
# to re-walk the IR.  No reinterpretation: pure pass-through.
# ---------------------------------------------------------------------------

def test_table_spec_carries_instruction_table_candidate_meta():
    """Synthetic IR table with the Stage-1 hint round-trips into TableSpec.meta."""
    ir = _make_classified_ir([
        _heading(0, 1, "1.", "Section"),
        {
            "$type": "table", "id": "t_42",
            "position": 5,
            "slot_class": "non_fill_target",
            "meta": {"instruction_table_candidate": True},
            "cells": [
                _cell(42, 0, 0, "작성요령"),
                _cell(42, 0, 1, ""),
                _cell(42, 1, 0, "○ 시장규모 등을 구체적으로 작성"),
                _cell(42, 1, 1, ""),
            ],
        },
    ])
    scaffold = extract_template_scaffold(ir)
    spec = scaffold.get_table("t_42")
    assert spec is not None
    assert spec.meta == {"instruction_table_candidate": True}


def test_table_spec_meta_is_independent_copy_not_shared_dict():
    """Pass-through must copy the dict so callers mutating the scaffold
    cannot accidentally mutate the source IR (and vice versa)."""
    src_meta = {"instruction_table_candidate": True}
    ir = _make_classified_ir([
        _heading(0, 1, "1.", "Section"),
        {
            "$type": "table", "id": "t_iso",
            "position": 5,
            "slot_class": "non_fill_target",
            "meta": src_meta,
            "cells": [
                _cell(99, 0, 0, "작성요령"),
                _cell(99, 0, 1, ""),
            ],
        },
    ])
    scaffold = extract_template_scaffold(ir)
    spec = scaffold.get_table("t_iso")
    assert spec.meta == {"instruction_table_candidate": True}
    # Mutating the scaffold dict must not bleed into the IR meta.
    spec.meta["another_key"] = "scratch"
    assert "another_key" not in src_meta


def test_table_spec_meta_is_none_when_ir_has_no_meta():
    """Tables without a meta hint must not gain a stale empty dict —
    keep meta=None so the JSON shape change is confined to flagged
    tables only."""
    ir = _make_classified_ir([
        _heading(0, 1, "1.", "Plain"),
        _table(7, [
            _cell(7, 0, 0, "Label"),
            _cell(7, 0, 1, "", "detail_slot"),
        ], position=5),
    ])
    scaffold = extract_template_scaffold(ir)
    spec = scaffold.get_table("t_7")
    assert spec is not None
    assert spec.meta is None


def test_table_spec_meta_is_none_when_ir_meta_is_empty_dict():
    """Defensive: an empty meta dict on the IR side stays normalized to
    None on the scaffold side (no spurious empty-dict noise)."""
    ir = _make_classified_ir([
        _heading(0, 1, "1.", "Plain"),
        {
            "$type": "table", "id": "t_empty",
            "position": 5,
            "slot_class": "non_fill_target",
            "meta": {},
            "cells": [_cell(99, 0, 0, "Label")],
        },
    ])
    scaffold = extract_template_scaffold(ir)
    spec = scaffold.get_table("t_empty")
    assert spec is not None
    assert spec.meta is None


# -- Real-fixture round-trip --------------------------------------------------

def test_real_t52_scaffold_meta_carries_hint():
    """On the MVP fixture, t_52 is the instruction-only table.  Its
    Stage-1 meta must reach the scaffold so Stage 4+ consumers can
    read it from `scaffold.get_table('t_52').meta`."""
    if not REAL_TEMPLATE.exists():
        import pytest
        pytest.skip("Real template fixture not available.")
    from src.ir.converter import HwpxToIR
    from src.pipeline.invariants import InvariantExtractor

    ir = HwpxToIR().convert(str(REAL_TEMPLATE))
    InvariantExtractor.extract(ir, "stage3_meta_check")
    scaffold = extract_template_scaffold(ir)
    spec = scaffold.get_table("t_52")
    assert spec is not None
    assert (spec.meta or {}).get("instruction_table_candidate") is True


def test_real_other_tables_have_no_instruction_meta():
    """Negative guard on the real fixture: t_2 (summary), t_75 (SWOT),
    t_85 (checklist) must NOT carry the instruction hint."""
    if not REAL_TEMPLATE.exists():
        import pytest
        pytest.skip("Real template fixture not available.")
    from src.ir.converter import HwpxToIR
    from src.pipeline.invariants import InvariantExtractor

    ir = HwpxToIR().convert(str(REAL_TEMPLATE))
    InvariantExtractor.extract(ir, "stage3_meta_check")
    scaffold = extract_template_scaffold(ir)
    for tid in ("t_2", "t_75", "t_85"):
        spec = scaffold.get_table(tid)
        assert spec is not None
        assert not (spec.meta or {}).get("instruction_table_candidate"), (
            f"{tid} regressed: scaffold meta = {spec.meta!r}"
        )

