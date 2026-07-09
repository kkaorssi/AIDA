"""Tests for content normalization and structural rendering (Stage E)."""

from __future__ import annotations

import xml.etree.ElementTree as ET

from src.pipeline.content_normalizer import (
    normalize_draft_value,
    split_for_cell_lines,
)

HP = "{http://www.hancom.co.kr/hwpml/2011/paragraph}"


# ═══════════════���═══════════════════���═══════════════════════════════════════
# normalize_draft_value — marker stripping
# ══════════��════════════════════════��═══════════════════════════════════════

def test_strip_leading_dash_with_prefix():
    unit = {"$type": "paragraph", "preserved": {"prefix": "- "}}
    assert normalize_draft_value("- 내용입니다", unit) == "내용입니다"


def test_strip_leading_circle_with_prefix():
    unit = {"$type": "paragraph", "preserved": {"prefix": "○ "}}
    assert normalize_draft_value("○ 내용입니다", unit) == "내용입니다"


def test_preserve_normal_content():
    unit = {"$type": "paragraph", "preserved": {"prefix": ""}}
    assert normalize_draft_value("정상 내용입니다", unit) == "정상 내용입니다"


# ═══════════���═════════════════════════════════════════════════════��═════════
# normalize_draft_value — heading numbering stripping
# ═════════��═══════════════════════════════════════════════���═════════════════

def test_strip_heading_numbering():
    unit = {"$type": "heading", "numbering": "1.", "preserved": {}}
    assert normalize_draft_value("1. 사업 개요", unit) == "사업 개요"


def test_heading_without_numbering_unchanged():
    unit = {"$type": "heading", "numbering": "", "preserved": {}}
    assert normalize_draft_value("사업 개요", unit) == "사업 개요"


# ═══════════════════════════════════════════════════════════════════════════
# normalize_draft_value — heading marker leakage (regression: heading units
# always strip leading bullet markers, even when preserved.prefix is empty)
# ═══════════════════════════════════════════════════════════════════════════

def test_strip_leading_dash_for_heading_no_prefix():
    """Heading without preserved.prefix must still strip a leaked '- '."""
    unit = {"$type": "heading", "numbering": "", "preserved": {}}
    assert normalize_draft_value("- 사업 개요", unit) == "사업 개요"


def test_strip_leading_circle_for_heading_no_prefix():
    """Heading without preserved.prefix must still strip a leaked '○ '."""
    unit = {"$type": "heading", "numbering": "", "preserved": {}}
    assert normalize_draft_value("○ 사업 개요", unit) == "사업 개요"


def test_strip_leading_filled_circle_for_heading_no_prefix():
    """'●' is also in the marker alphabet and must strip from headings."""
    unit = {"$type": "heading", "numbering": "", "preserved": {}}
    assert normalize_draft_value("● 핵심 기능", unit) == "핵심 기능"


def test_heading_dash_then_numbering_strips_both():
    """Heading raw '- (가) 사업 개요' (numbering=(가)) → '사업 개요'.

    Step 1 strips the leaked dash; step 2 strips the matching numbering.
    """
    unit = {"$type": "heading", "numbering": "(가)", "preserved": {}}
    assert normalize_draft_value("- (가) 사업 개요", unit) == "사업 개요"


def test_heading_circle_then_numbering_strips_both():
    """Same as above for the '○' marker."""
    unit = {"$type": "heading", "numbering": "(가)", "preserved": {}}
    assert normalize_draft_value("○ (가) 사업 개요", unit) == "사업 개요"


def test_heading_numbering_match_still_works_after_change():
    """Existing exact-numbering-match path is unaffected by the new
    heading-marker gate."""
    unit = {"$type": "heading", "numbering": "(가)", "preserved": {}}
    assert normalize_draft_value("(가) 사업 개요", unit) == "사업 개요"


def test_heading_without_marker_or_numbering_unchanged():
    """Heading whose value carries neither marker nor numbering passes
    through cleanly — gate fires the strip but no markers exist to remove."""
    unit = {"$type": "heading", "numbering": "(가)", "preserved": {}}
    assert normalize_draft_value("사업 개요", unit) == "사업 개요"


# ─── Non-heading behavior preservation (regression boundary) ───────────────

def test_paragraph_no_prefix_no_marker_strip_unchanged():
    """Paragraph without preserved.prefix must NOT strip leading markers —
    only the heading-marker gate added in this change widens stripping,
    paragraphs still rely on prefix presence."""
    unit = {"$type": "paragraph", "preserved": {"prefix": ""}}
    assert normalize_draft_value("- 본 사업의 목적은", unit) == "- 본 사업의 목적은"
    assert normalize_draft_value("○ 핵심 내용", unit) == "○ 핵심 내용"


def test_table_cell_no_prefix_preserves_circle_marker_unchanged():
    """Summary-table narrative cells (e.g. tc_2_5_1) carry empty
    preserved.prefix and rely on '○' staying intact for the cell's
    visual structure.  This must NOT regress."""
    unit = {"$type": "table_cell", "preserved": {}}
    assert normalize_draft_value("○ 핵심 기술 LLM/MLOps/RAG", unit) == "○ 핵심 기술 LLM/MLOps/RAG"


def test_table_cell_no_prefix_multiline_preserved_unchanged():
    """Non-prefix table cells preserve multi-line structure; the heading
    gate must not affect this branch."""
    unit = {"$type": "table_cell", "preserved": {}}
    out = normalize_draft_value("- 항목1\n- 항목2", unit)
    assert "항목1" in out and "항목2" in out and "\n" in out


def test_paragraph_with_prefix_still_strips_marker_unchanged():
    """Prefixed body bullet path (the original gate) is unaffected."""
    unit = {"$type": "paragraph", "preserved": {"prefix": "- "}}
    assert normalize_draft_value("- 첫 번째 항목", unit) == "첫 번째 항목"


def test_paragraph_with_prefix_collapses_multiline_unchanged():
    """Prefixed paragraph multi-line collapse is unaffected."""
    unit = {"$type": "paragraph", "preserved": {"prefix": "- "}}
    assert normalize_draft_value("- 첫째\n- 둘째\n- 셋째", unit) == "첫째"


# ═══════════════════════════════════════════════════════════════════════════
# normalize_draft_value — duplicate marker prevention
# ═══════════════════════════════════════════════════════════════════════════

def test_fix_double_dash():
    unit = {"$type": "paragraph", "preserved": {"prefix": ""}}
    assert normalize_draft_value("- - 내용", unit) == "- 내용"


def test_fix_double_circle():
    unit = {"$type": "paragraph", "preserved": {"prefix": ""}}
    assert normalize_draft_value("○ ○ 내용", unit) == "○ 내용"


def test_no_fix_when_no_duplicate():
    unit = {"$type": "paragraph", "preserved": {"prefix": ""}}
    assert normalize_draft_value("- 내용", unit) == "- 내용"


def test_fix_triple_duplicate_markers():
    """Three-in-a-row leading markers must all collapse to one.

    Regression: the previous single-pass implementation left '- - 내용'
    after normalizing '- - - 내용', because the first substitution did
    not re-scan the result.
    """
    unit = {"$type": "paragraph", "preserved": {"prefix": ""}}
    assert normalize_draft_value("- - - 내용", unit) == "- 내용"
    assert normalize_draft_value("○ ○ ○ 내용", unit) == "○ 내용"
    assert normalize_draft_value("- - - - 항목", unit) == "- 항목"


# ═════════════════════════════════════���═══════════════════════════���═════════
# normalize_draft_value — multiline for marker-prefix units (collapse)
# ═══════════════════════════════���═══════════════════════════���═══════════════

def test_marker_prefix_collapses_multiline():
    """Marker-prefix units should collapse to first line only."""
    unit = {"$type": "paragraph", "preserved": {"prefix": "- "}}
    value = "- 첫 번째\n- 두 번째\n- 세 번째"
    result = normalize_draft_value(value, unit)
    assert result == "첫 번째"


# ══════════════���════════════════════��═══════════════════════════════════════
# normalize_draft_value — multiline for non-prefix units (preserve)
# ════���══════════════════��═══════════════════════════════════════════════════

def test_non_prefix_preserves_multiline():
    """Non-prefix units should preserve multi-line structure."""
    unit = {"$type": "table_cell", "preserved": {}}
    value = "- 주요내용1\n- 주요내용2"
    result = normalize_draft_value(value, unit)
    assert "주요내용1" in result
    assert "주요내용2" in result
    assert "\n" in result


def test_non_prefix_preserves_year_boundaries():
    """Year-section lines must remain separate."""
    unit = {"$type": "table_cell", "preserved": {}}
    value = "1차년도: 기초 개발\n2차년도: 확장 계획"
    result = normalize_draft_value(value, unit)
    assert "1차년도" in result
    assert "2차년도" in result
    assert "\n" in result


def test_non_prefix_fixes_duplicate_markers_per_line():
    """Each line in multiline non-prefix content gets duplicate marker fix."""
    unit = {"$type": "table_cell", "preserved": {}}
    value = "- - 내용1\n- 내용2"
    result = normalize_draft_value(value, unit)
    lines = result.split("\n")
    assert lines[0] == "- 내용1"
    assert lines[1] == "- 내용2"


# ═════════════════════��══════════��═══════════════════════════���══════════════
# split_for_cell_lines
# ═════════════���═══════════════════��═════════════════════════════════════════

def test_split_single_line():
    assert split_for_cell_lines("단일 라인") == ["단일 라인"]


def test_split_multiline():
    lines = split_for_cell_lines("- 주요내용1\n- 주요내용2\n- 주요내용3")
    assert len(lines) == 3
    assert lines[0] == "- 주요내용1"
    assert lines[1] == "- 주요내용2"
    assert lines[2] == "- 주요내용3"


def test_split_skips_blank_lines():
    lines = split_for_cell_lines("내용1\n\n내용2")
    assert len(lines) == 2


# ════════════════════════════════════��════════════════════════════��═════════
# set_cell_text_multiline — HWPX multi-paragraph cell writing
# ══════��═══════════════════════════���══════════════════════���═════════════════

def _make_cell_xml(text: str = "original") -> ET.Element:
    """Create a minimal <hp:tc> element with one paragraph containing text."""
    tc = ET.Element(f"{HP}tc")
    sub = ET.SubElement(tc, f"{HP}subList")
    p = ET.SubElement(sub, f"{HP}p")
    p.set("styleIDRef", "0")
    p.set("paraPrIDRef", "0")
    run = ET.SubElement(p, f"{HP}run")
    run.set("charPrIDRef", "0")
    t = ET.SubElement(run, f"{HP}t")
    t.text = text
    return tc


def test_set_cell_text_multiline_creates_separate_paragraphs():
    from src.hwpx_engine.hwpx_engine import HwpxDocument
    cell = _make_cell_xml()
    lines = ["- 주요내용1", "- 주요내용2", "- ��요내용3"]
    result = HwpxDocument.set_cell_text_multiline(cell, lines)
    assert result is True

    sub = cell.find(f"{HP}subList")
    paras = sub.findall(f"{HP}p")
    assert len(paras) == 3

    texts = []
    for p in paras:
        for t in p.iter(f"{HP}t"):
            if t.text:
                texts.append(t.text)
    assert texts == lines


def test_set_cell_text_multiline_single_line_falls_back():
    from src.hwpx_engine.hwpx_engine import HwpxDocument
    cell = _make_cell_xml()
    result = HwpxDocument.set_cell_text_multiline(cell, ["단일 라인"])
    assert result is True

    sub = cell.find(f"{HP}subList")
    paras = sub.findall(f"{HP}p")
    assert len(paras) == 1


def test_set_cell_text_multiline_preserves_style():
    from src.hwpx_engine.hwpx_engine import HwpxDocument
    cell = _make_cell_xml()
    lines = ["line1", "line2"]
    HwpxDocument.set_cell_text_multiline(cell, lines)

    sub = cell.find(f"{HP}subList")
    for p in sub.findall(f"{HP}p"):
        assert p.get("styleIDRef") == "0"


def test_set_cell_text_multiline_empty_returns_false():
    from src.hwpx_engine.hwpx_engine import HwpxDocument
    cell = _make_cell_xml()
    assert HwpxDocument.set_cell_text_multiline(cell, []) is False


# ═══════════════════════════════════════���════════════════════���══════════════
# Reconstruction integration — multi-line cell patches
# ═══���═══════════════════���═══════════════════════════════════��═══════════════

def test_reconstructor_uses_multiline_for_newline_value():
    """When patch.value contains newlines, _patch_table_cell should create
    multiple paragraphs instead of one flat text blob."""
    from src.reconstruction.reconstructor import HwpxReconstructor

    # Build a minimal IR
    ir = {
        "$type": "document",
        "units": [{
            "$type": "table", "id": "t_0",
            "cells": [{
                "$type": "table_cell", "id": "tc_0_0_0",
                "table_id": "t_0", "row": 0, "col": 0,
                "text": "", "preserved": {},
            }],
        }],
    }

    # We can't run full apply_patch without a real HWPX file,
    # but we can verify the unit lookup and value splitting logic.
    r = HwpxReconstructor()
    unit = r._find_unit(ir, "tc_0_0_0")
    assert unit is not None
    assert unit["$type"] == "table_cell"

    # Verify that split_for_cell_lines produces the expected structure
    value = "- 주요내용1\n- 주요내용2"
    lines = split_for_cell_lines(value)
    assert len(lines) == 2


# ═════��═════════════════════════════════════════════════════════════════════
# End-to-end: normalize → split → multiline write
# ═════════════════════════════════���══════════════════════════��══════════════

def test_end_to_end_multiline_cell_rendering():
    """Full pipeline: normalize LLM output -> split lines -> write multi-paragraph cell."""
    from src.hwpx_engine.hwpx_engine import HwpxDocument

    line1 = "- content1: AI document editing"
    line2 = "- content2: format preservation"
    line3 = "- content3: realtime streaming"
    raw_llm_value = f"{line1}\n{line2}\n{line3}"
    unit = {"$type": "table_cell", "preserved": {}}

    normalized = normalize_draft_value(raw_llm_value, unit)
    assert "\n" in normalized
    assert "content1" in normalized
    assert "content2" in normalized
    assert "content3" in normalized

    lines = split_for_cell_lines(normalized)
    assert len(lines) == 3

    cell = _make_cell_xml()
    HwpxDocument.set_cell_text_multiline(cell, lines)

    sub = cell.find(f"{HP}subList")
    paras = sub.findall(f"{HP}p")
    assert len(paras) == 3

    rendered = []
    for p in paras:
        for t in p.iter(f"{HP}t"):
            if t.text:
                rendered.append(t.text)
    assert rendered[0] == line1
    assert rendered[1] == line2
    assert rendered[2] == line3


# ═══════════════════════════════════════════════════════════════════════════
# set_cell_text_blocks — structure-preserving cell write (Stage 9 fix)
# ═══════════════════════════════════════════════════════════════════════════

def _make_multiparagraph_cell(blocks: list[tuple[str, str, str, str]]) -> ET.Element:
    """Build an <hp:tc> with N paragraphs, each carrying its own
    paraPrIDRef / styleIDRef / charPrIDRef / text — used to verify
    per-block style preservation in set_cell_text_blocks."""
    tc = ET.Element(f"{HP}tc")
    sub = ET.SubElement(tc, f"{HP}subList")
    for paraPr, styleID, charPr, text in blocks:
        p = ET.SubElement(sub, f"{HP}p")
        p.set("paraPrIDRef", paraPr)
        p.set("styleIDRef", styleID)
        run = ET.SubElement(p, f"{HP}run")
        run.set("charPrIDRef", charPr)
        t = ET.SubElement(run, f"{HP}t")
        t.text = text
    return tc


def test_set_cell_text_blocks_single_paragraph_replaces_in_place():
    """Heading-wrapper case: 1 paragraph + 1 line → text replaced,
    paraPrIDRef / styleIDRef / charPrIDRef preserved."""
    from src.hwpx_engine.hwpx_engine import HwpxDocument
    cell = _make_multiparagraph_cell([("63", "0", "31", "원본")])
    assert HwpxDocument.set_cell_text_blocks(cell, ["새 내용"]) is True

    paras = cell.find(f"{HP}subList").findall(f"{HP}p")
    assert len(paras) == 1
    p = paras[0]
    assert p.get("paraPrIDRef") == "63"
    assert p.get("styleIDRef") == "0"
    run = p.find(f"{HP}run")
    assert run.get("charPrIDRef") == "31"
    assert run.find(f"{HP}t").text == "새 내용"


def test_set_cell_text_blocks_matching_count_preserves_per_paragraph_style():
    """3 paragraphs each with distinct paraPr, 3 lines → each line written
    in-place, each paragraph's individual paraPrIDRef preserved (not
    flattened to paras[0] like set_cell_text_multiline does)."""
    from src.hwpx_engine.hwpx_engine import HwpxDocument
    cell = _make_multiparagraph_cell([
        ("63", "0", "31", "○ 원래 헤더"),
        ("70", "0", "32", "- 원래 항목 1"),
        ("70", "0", "32", "- 원래 항목 2"),
    ])
    lines = ["○ 새 헤더", "- 새 항목 1", "- 새 항목 2"]
    assert HwpxDocument.set_cell_text_blocks(cell, lines) is True

    paras = cell.find(f"{HP}subList").findall(f"{HP}p")
    assert len(paras) == 3
    # Per-paragraph paraPr preserved verbatim — NOT flattened to paras[0].
    assert paras[0].get("paraPrIDRef") == "63"
    assert paras[1].get("paraPrIDRef") == "70"
    assert paras[2].get("paraPrIDRef") == "70"
    # Per-run charPrIDRef preserved.
    assert paras[0].find(f"{HP}run").get("charPrIDRef") == "31"
    assert paras[1].find(f"{HP}run").get("charPrIDRef") == "32"
    assert paras[2].find(f"{HP}run").get("charPrIDRef") == "32"
    # Text replaced in each paragraph.
    rendered = [p.find(f"{HP}run").find(f"{HP}t").text for p in paras]
    assert rendered == lines


def test_set_cell_text_blocks_fewer_lines_empties_trailing_paragraphs():
    """6-paragraph cell + 1 line (the production tc_2_7_1 single-line
    case) → para[0] gets the new content; paras[1:6] are EMPTIED but
    KEPT (their paraPrIDRef / styleIDRef survive so the cell retains
    its original visual layout)."""
    from src.hwpx_engine.hwpx_engine import HwpxDocument
    cell = _make_multiparagraph_cell([
        ("63", "0", "31", "○ (1차년도 주요목표) ..."),
        ("63", "0", "31", "- 주요내용1 : ..."),
        ("63", "0", "31", "- 주요내용2 :"),
        ("63", "0", "31", "○ (2차년도 주요목표) ..."),
        ("63", "0", "31", "- 주요내용1 :"),
        ("63", "0", "31", "- 주요내용2 :"),
    ])
    assert HwpxDocument.set_cell_text_blocks(cell, ["새 단일 내용"]) is True

    paras = cell.find(f"{HP}subList").findall(f"{HP}p")
    # CRITICAL: still 6 paragraphs (NOT collapsed to 1).
    assert len(paras) == 6, "trailing paragraphs must not be deleted"
    # All paragraphs retain paraPrIDRef='63'.
    for p in paras:
        assert p.get("paraPrIDRef") == "63"
        assert p.get("styleIDRef") == "0"
    # First paragraph gets the new text; paras[1:6] are emptied.
    assert paras[0].find(f"{HP}run").find(f"{HP}t").text == "새 단일 내용"
    for p in paras[1:]:
        assert p.find(f"{HP}run").find(f"{HP}t").text == ""


def test_set_cell_text_blocks_more_lines_appends_clones_of_last():
    """3 paragraphs + 5 lines → first 3 lines write in-place, lines 4-5
    appended as deep-copy clones of the LAST original paragraph
    (preserving its paraPrIDRef / styleIDRef)."""
    from src.hwpx_engine.hwpx_engine import HwpxDocument
    cell = _make_multiparagraph_cell([
        ("63", "0", "31", "원래 1"),
        ("70", "0", "32", "원래 2"),
        ("70", "0", "32", "원래 3"),
    ])
    lines = ["새 1", "새 2", "새 3", "새 4", "새 5"]
    assert HwpxDocument.set_cell_text_blocks(cell, lines) is True

    paras = cell.find(f"{HP}subList").findall(f"{HP}p")
    assert len(paras) == 5
    # First 3 keep their original paraPr; appended 2 inherit from paras[2] (last).
    expected_para_pr = ["63", "70", "70", "70", "70"]
    for p, expected in zip(paras, expected_para_pr):
        assert p.get("paraPrIDRef") == expected
    # All five lines written.
    rendered = [p.find(f"{HP}run").find(f"{HP}t").text for p in paras]
    assert rendered == lines


def test_set_cell_text_blocks_returns_false_for_empty_cell():
    """Cell with no paragraph template → cannot write — return False."""
    from src.hwpx_engine.hwpx_engine import HwpxDocument
    tc = ET.Element(f"{HP}tc")
    ET.SubElement(tc, f"{HP}subList")  # empty subList
    assert HwpxDocument.set_cell_text_blocks(tc, ["something"]) is False


def test_set_cell_text_blocks_empty_lines_is_noop():
    """Empty lines list → no-op (returns True, original cell unchanged)."""
    from src.hwpx_engine.hwpx_engine import HwpxDocument
    cell = _make_multiparagraph_cell([("63", "0", "31", "원본")])
    assert HwpxDocument.set_cell_text_blocks(cell, []) is True
    paras = cell.find(f"{HP}subList").findall(f"{HP}p")
    assert paras[0].find(f"{HP}run").find(f"{HP}t").text == "원본"


def test_set_cell_text_blocks_does_not_modify_set_cell_text_legacy():
    """``set_cell_text`` legacy behavior (delete paras[1:]) is unchanged
    by this fix — only the new blocks function preserves structure.
    Pinned to prevent silent regressions for non-pipeline callers."""
    from src.hwpx_engine.hwpx_engine import HwpxDocument
    cell = _make_multiparagraph_cell([
        ("63", "0", "31", "원래 1"),
        ("70", "0", "32", "원래 2"),
        ("70", "0", "32", "원래 3"),
    ])
    HwpxDocument.set_cell_text(cell, "새 단일")
    paras = cell.find(f"{HP}subList").findall(f"{HP}p")
    # Legacy behavior — collapsed to 1 paragraph (unchanged).
    assert len(paras) == 1


def test_set_cell_text_blocks_drops_secondary_runs_per_paragraph():
    """Each paragraph's secondary runs are dropped during in-place
    replacement (one logical run per output paragraph) — same per-run
    contract as ``set_cell_text``, applied per-paragraph instead of
    per-cell."""
    from src.hwpx_engine.hwpx_engine import HwpxDocument
    tc = ET.Element(f"{HP}tc")
    sub = ET.SubElement(tc, f"{HP}subList")
    # Build a paragraph with two runs.
    p = ET.SubElement(sub, f"{HP}p")
    p.set("paraPrIDRef", "63")
    p.set("styleIDRef", "0")
    r1 = ET.SubElement(p, f"{HP}run")
    r1.set("charPrIDRef", "31")
    t1 = ET.SubElement(r1, f"{HP}t")
    t1.text = "first run"
    r2 = ET.SubElement(p, f"{HP}run")
    r2.set("charPrIDRef", "32")
    t2 = ET.SubElement(r2, f"{HP}t")
    t2.text = "second run"

    HwpxDocument.set_cell_text_blocks(tc, ["새 내용"])

    para = tc.find(f"{HP}subList").find(f"{HP}p")
    runs = para.findall(f"{HP}run")
    assert len(runs) == 1
    assert runs[0].get("charPrIDRef") == "31"
    assert runs[0].find(f"{HP}t").text == "새 내용"


# ─── Adapter integration: _apply_cell now routes through blocks writer ───

def test_apply_cell_preserves_six_paragraph_layout_for_single_line_patch():
    """End-to-end at the adapter level: a 6-paragraph cell receiving an
    OP_SET_TEXT (single-line) patch keeps 6 paragraphs after apply.
    This is the production tc_2_7_1 case."""
    from unittest.mock import MagicMock
    from src.doc_engine.hwpx_adapter import HwpxEngineAdapter
    from src.pipeline.patch_contract import (
        KIND_TABLE_CELL,
        OP_SET_TEXT,
        Patch,
        PatchTarget,
        PatchValue,
        PatchSource,
    )

    # Build a fake document container with a 6-paragraph cell.
    cell = _make_multiparagraph_cell([
        ("63", "0", "31", "○ (1차년도 주요목표) ..."),
        ("63", "0", "31", "- 주요내용1 : ..."),
        ("63", "0", "31", "- 주요내용2 :"),
        ("63", "0", "31", "○ (2차년도 주요목표) ..."),
        ("63", "0", "31", "- 주요내용1 :"),
        ("63", "0", "31", "- 주요내용2 :"),
    ])
    container = ET.Element(f"{HP}root")
    tbl = ET.SubElement(container, f"{HP}tbl")
    # Position the cell as (row=7, col=1) inside the table — engine reads
    # row/col directly from the unit_id and expects a real cell match;
    # we mock get_cell to bypass the rowAddr/colAddr search.
    tbl.append(cell)

    adapter = HwpxEngineAdapter()
    adapter._doc = MagicMock()
    adapter._doc.get_cell.return_value = cell
    # set_cell_text_blocks delegates to the real implementation.
    from src.hwpx_engine.hwpx_engine import HwpxDocument as RealDoc
    adapter._doc.set_cell_text_blocks.side_effect = (
        lambda c, lines: RealDoc.set_cell_text_blocks(c, lines)
    )
    adapter._children = [container]
    adapter._ir = {
        "units": [{
            "$type": "table", "id": "t_0",
            "cells": [{
                "$type": "table_cell",
                "id": "tc_0_0_0",
                "table_id": "t_0",
                "row": 0,
                "col": 0,
                "text": "",
                "preserved": {},
            }],
        }],
    }

    patch = Patch(
        patch_id="tc_0_0_0",
        op=OP_SET_TEXT,
        target=PatchTarget(
            unit_id="tc_0_0_0",
            kind=KIND_TABLE_CELL,
            table_id="t_0",
            row=0,
            col=0,
        ),
        value=PatchValue(text="LLM이 생성한 단일 문장."),
        shape="cell_text",
        source=PatchSource(),
    )
    adapter.apply(patch)

    paras = cell.find(f"{HP}subList").findall(f"{HP}p")
    # Must still be 6 paragraphs (NOT collapsed).
    assert len(paras) == 6
    assert paras[0].find(f"{HP}run").find(f"{HP}t").text == "LLM이 생성한 단일 문장."
    for p in paras[1:]:
        assert p.find(f"{HP}run").find(f"{HP}t").text == ""
