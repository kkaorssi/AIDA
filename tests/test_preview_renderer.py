"""Tests for the HTML preview / diff renderer."""

from __future__ import annotations

from src.pipeline.preview_renderer import (
    render_document_html,
    render_text_diff_html,
    render_unit_html,
)


# ═══════════════════════════════════════════════════════════════════════════
# render_text_diff_html
# ═══════════════════════════════════════════════════════════════════════════

def test_diff_empty_inputs_return_empty():
    assert render_text_diff_html("", "") == ""


def test_diff_insertion_when_before_empty():
    html = render_text_diff_html("", "새 내용")
    assert "<ins" in html
    assert "새 내용" in html


def test_diff_deletion_when_after_empty():
    html = render_text_diff_html("옛 내용", "")
    assert "<del" in html
    assert "옛 내용" in html


def test_diff_word_level_change():
    html = render_text_diff_html("AI 기반 문서 편집", "AI 기반 문서 자동화")
    assert "<del" in html and "편집" in html
    assert "<ins" in html and "자동화" in html
    # The shared prefix should be preserved
    assert "AI" in html


def test_diff_no_change_is_plain_text():
    html = render_text_diff_html("동일한 내용", "동일한 내용")
    assert "<del" not in html
    assert "<ins" not in html
    assert "동일한 내용" in html


def test_diff_escapes_html_in_input():
    html = render_text_diff_html("<script>", "<alert>")
    assert "<script>" not in html
    assert "&lt;script&gt;" in html
    assert "&lt;alert&gt;" in html


# ═══════════════════════════════════════════════════════════════════════════
# render_unit_html — headings
# ═══════════════════════════════════════════════════════════════════════════

def test_heading_renders_at_proper_depth():
    unit = {"$type": "heading", "id": "h_0", "depth": 2,
            "numbering": "1.", "title": "사업 개요"}
    html = render_unit_html(unit)
    assert "<h2" in html
    assert "사업 개요" in html
    assert "aida-preview-depth-2" in html


def test_heading_preserves_numbering():
    unit = {"$type": "heading", "id": "h_0", "depth": 1,
            "numbering": "1.", "title": "사업 개요"}
    html = render_unit_html(unit)
    assert "1." in html and "사업 개요" in html


def test_heading_with_patch_shows_diff():
    unit = {"$type": "heading", "id": "h_0", "depth": 1,
            "numbering": "1.", "title": "옛 제목"}
    html = render_unit_html(unit, patch_value="새 제목", fill_mode="llm_generate")
    assert "aida-preview-changed" in html
    assert "aida-fill-llm_generate" in html
    assert "<del" in html and "<ins" in html


def test_heading_empty_title_shows_placeholder():
    unit = {"$type": "heading", "id": "h_0", "depth": 1, "title": ""}
    html = render_unit_html(unit)
    assert "빈 제목" in html


# ═══════════════════════════════════════════════════════════════════════════
# render_unit_html — paragraphs
# ═══════════════════════════════════════════════════════════════════════════

def test_paragraph_renders_plain_text():
    unit = {"$type": "paragraph", "id": "p_0", "text": "본문 내용입니다."}
    html = render_unit_html(unit)
    assert "<p" in html
    assert "본문 내용입니다." in html


def test_paragraph_preserves_marker_prefix():
    unit = {"$type": "paragraph", "id": "p_0", "text": "첫번째 항목",
            "preserved": {"prefix": "- "}}
    html = render_unit_html(unit)
    assert "- 첫번째 항목" in html


def test_paragraph_with_patch_shows_diff():
    unit = {"$type": "paragraph", "id": "p_0", "text": "이전 내용"}
    html = render_unit_html(unit, patch_value="새 내용", fill_mode="llm_generate")
    assert "<del" in html and "<ins" in html
    assert "aida-preview-changed" in html


def test_paragraph_fill_mode_class_added():
    unit = {"$type": "paragraph", "id": "p_0", "text": ""}
    html = render_unit_html(unit, patch_value="AIDA", fill_mode="direct_fill")
    assert "aida-fill-direct_fill" in html


def test_paragraph_author_manual_fill_mode_class():
    """Phase 6-A: a user-authored (author_manual) patch must render with the
    author_manual CSS tag so provenance is visible in the preview."""
    unit = {"$type": "paragraph", "id": "p_0", "text": ""}
    html = render_unit_html(
        unit, patch_value="직접 작성한 내용.", fill_mode="author_manual"
    )
    assert "aida-fill-author_manual" in html
    assert "직접 작성한 내용." in html


def test_paragraph_empty_without_patch():
    unit = {"$type": "paragraph", "id": "p_0", "text": ""}
    html = render_unit_html(unit)
    assert "빈 단락" in html


# ═══════════════════════════════════════════════════════════════════════════
# render_unit_html — tables
# ═══════════════════════════════════════════════════════════════════════════

def _simple_table(cells_data):
    """Build a table IR unit from a list of (row, col, text, extra) tuples."""
    cells = []
    max_r = 0
    max_c = 0
    for entry in cells_data:
        r, c, text = entry[0], entry[1], entry[2]
        extra = entry[3] if len(entry) > 3 else {}
        cells.append({"$type": "table_cell", "id": f"tc_1_{r}_{c}",
                      "table_id": "t_1", "row": r, "col": c,
                      "text": text, **extra})
        max_r = max(max_r, r)
        max_c = max(max_c, c)
    return {
        "$type": "table", "id": "t_1", "row_count": max_r + 1,
        "col_count": max_c + 1, "cells": cells,
    }


def test_table_renders_cells_in_grid():
    unit = _simple_table([
        (0, 0, "항목", {"is_header": True}),
        (0, 1, "내용", {"is_header": True}),
        (1, 0, "신청사업명"),
        (1, 1, "AIDA"),
    ])
    html = render_unit_html(unit)
    assert "<table" in html
    assert "<th" in html  # row 0 → th
    assert "<td" in html  # row 1 → td
    assert "항목" in html and "내용" in html
    assert "신청사업명" in html and "AIDA" in html


def test_table_cell_patch_overlay():
    unit = _simple_table([
        (0, 0, "신청사업명"),
        (0, 1, ""),
    ])
    patches_by_id = {"tc_1_0_1": {"unit_id": "tc_1_0_1", "value": "AIDA",
                                   "fill_mode": "direct_fill"}}
    html = render_unit_html(unit, patches_by_unit_id=patches_by_id)
    assert "AIDA" in html
    assert "aida-fill-direct_fill" in html


def test_table_cell_change_shows_diff():
    unit = _simple_table([
        (0, 0, "신청사업명"),
        (0, 1, "이전 값"),
    ])
    patches_by_id = {"tc_1_0_1": {"unit_id": "tc_1_0_1", "value": "AIDA",
                                   "fill_mode": "direct_fill"}}
    html = render_unit_html(unit, patches_by_unit_id=patches_by_id)
    assert "<del" in html and "<ins" in html
    assert "AIDA" in html


def test_table_empty_cell_shows_placeholder():
    unit = _simple_table([
        (0, 0, "라벨"),
        (0, 1, ""),
    ])
    html = render_unit_html(unit)
    assert "빈 칸" in html


def test_table_fills_sparse_grid_with_empty_cells():
    # Only (0,0) and (1,1) provided — (0,1) and (1,0) should still appear.
    unit = _simple_table([(0, 0, "A"), (1, 1, "D")])
    unit["row_count"] = 2
    unit["col_count"] = 2
    html = render_unit_html(unit)
    # Count <td> and <th> occurrences: should be 4 grid cells total.
    assert html.count("<td") + html.count("<th") == 4


# ═══════════════════════════════════════════════════════════════════════════
# render_document_html — composition
# ═══════════════════════════════════════════════════════════════════════════

def _mini_ir():
    return {
        "$type": "document", "summary": "",
        "units": [
            {"$type": "heading", "id": "h_0", "position": 0, "depth": 1,
             "numbering": "1.", "title": "개요"},
            {"$type": "paragraph", "id": "p_1", "position": 1,
             "text": "원본 본문.", "preserved": {}},
            {"$type": "heading", "id": "h_2", "position": 2, "depth": 1,
             "numbering": "2.", "title": "상세"},
            {"$type": "paragraph", "id": "p_3", "position": 3,
             "text": "상세 본문.", "preserved": {}},
        ],
    }


def test_document_renders_all_units_in_order():
    html = render_document_html(_mini_ir())
    assert html.startswith('<div class="aida-preview">')
    # Headings and paragraphs appear in document order
    assert html.index("개요") < html.index("원본 본문")
    assert html.index("원본 본문") < html.index("상세")


def test_document_with_patches_shows_changes():
    ir = _mini_ir()
    patches = [
        {"unit_id": "p_1", "value": "새 본문.", "fill_mode": "llm_generate"},
    ]
    html = render_document_html(ir, patches=patches)
    # Word-level diff: "원본" is removed, "새" is inserted, "본문." is shared.
    assert "<del" in html and "원본" in html
    assert "<ins" in html and "새" in html
    assert "aida-fill-llm_generate" in html


def test_document_section_filter_restricts_to_heading():
    ir = _mini_ir()
    html = render_document_html(ir, section_id="h_0")
    # First section should include h_0 + p_1 but not h_2/p_3
    assert "개요" in html
    assert "원본 본문" in html
    assert "상세" not in html
    assert "상세 본문" not in html


def test_document_section_filter_unknown_id_returns_empty_shell():
    ir = _mini_ir()
    html = render_document_html(ir, section_id="does_not_exist")
    # Only the wrapper should remain
    assert '<div class="aida-preview">' in html
    assert "개요" not in html


def test_document_skips_non_structural_unit_types():
    """Images and other non-drafting unit types are ignored by the renderer."""
    ir = {
        "$type": "document", "summary": "",
        "units": [
            {"$type": "image", "id": "img_0", "position": 0},
            {"$type": "heading", "id": "h_0", "position": 1, "depth": 1,
             "title": "제목"},
        ],
    }
    html = render_document_html(ir)
    assert "img_0" not in html
    assert "제목" in html


def test_document_html_is_escaped():
    """Text in the IR must be HTML-escaped (no injection)."""
    ir = {
        "$type": "document", "summary": "",
        "units": [
            {"$type": "paragraph", "id": "p_0", "position": 0,
             "text": "<script>alert(1)</script>", "preserved": {}},
        ],
    }
    html = render_document_html(ir)
    assert "<script>" not in html
    assert "&lt;script&gt;" in html


# ═══════════════════════════════════════════════════════════════════════════
# Real-document sanity (if fixture available)
# ═══════════════════════════════════════════════════════════════════════════

def test_real_document_renders_without_error():
    """On the real fixture, render_document_html must produce HTML."""
    from pathlib import Path
    import pytest
    if not Path("uploads/사업계획서_양식.hwpx").exists():
        pytest.skip("Real template not available")
    from src.ir.converter import HwpxToIR
    from src.pipeline.invariants import InvariantExtractor
    ir = HwpxToIR().convert("uploads/사업계획서_양식.hwpx")
    InvariantExtractor.extract(ir, "preview-test")

    html = render_document_html(ir)
    assert html.startswith('<div class="aida-preview">')
    # Contains at least some tables and headings
    assert "<table" in html
    assert "<h1" in html or "<h2" in html or "<h3" in html
    # Quick size sanity
    assert len(html) > 500
