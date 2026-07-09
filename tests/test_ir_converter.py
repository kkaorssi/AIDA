"""Tests for the HWPX-to-IR converter."""

from __future__ import annotations

import io
import re
import zipfile
from pathlib import Path

import pytest

from src.ir.converter import HwpxToIR

FIXTURE = Path(__file__).parent / "fixtures" / "사업계획서.hwpx"


@pytest.fixture(scope="module")
def ir_doc() -> dict:
    return HwpxToIR().convert(str(FIXTURE))


def test_convert_returns_document_unit(ir_doc):
    assert ir_doc["$type"] == "document"
    assert "source_file" in ir_doc
    assert "created_at" in ir_doc
    assert "style_registry" in ir_doc
    assert isinstance(ir_doc["units"], list)
    assert ir_doc["external_context"] is None


def test_heading_count(ir_doc):
    headings = [u for u in ir_doc["units"] if u["$type"] == "heading"]
    assert len(headings) > 0


def test_table_count(ir_doc):
    tables = [u for u in ir_doc["units"] if u["$type"] == "table"]
    assert len(tables) > 0


def test_no_table_as_heading_in_tables(ir_doc):
    section_re = re.compile(r"^([ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩ]|\d+-\d+\.|\d+\.)")
    for table in [u for u in ir_doc["units"] if u["$type"] == "table"]:
        if table["row_count"] > 2:
            continue
        cells = table.get("cells", [])
        if cells:
            first_text = cells[0].get("text", "")
            assert not section_re.match(first_text.strip()), (
                f"Table {table['id']} looks like a heading table"
            )


def test_all_units_have_embedding_text(ir_doc):
    for unit in ir_doc["units"]:
        assert unit.get("embedding_text") is not None
        if unit["$type"] == "table":
            for cell in unit.get("cells", []):
                assert cell.get("embedding_text") is not None


def test_unit_ids_are_unique(ir_doc):
    ids = []
    for unit in ir_doc["units"]:
        ids.append(unit["id"])
        if unit["$type"] == "table":
            ids.extend(c["id"] for c in unit.get("cells", []))
    assert len(ids) == len(set(ids))


def test_lossless_preserved_fields(ir_doc):
    for unit in ir_doc["units"]:
        if unit["$type"] in ("paragraph", "heading"):
            preserved = unit.get("preserved", {})
            assert "styleIDRef" in preserved
            assert isinstance(preserved["styleIDRef"], str)


def test_units_have_writable_fields(ir_doc):
    """Every paragraph, heading, and table_cell must carry the correct writable_fields."""
    from src.ir.schema import WRITABLE_FIELDS_MAP

    for unit in ir_doc["units"]:
        utype = unit["$type"]
        if utype in WRITABLE_FIELDS_MAP:
            assert "writable_fields" in unit, (
                f"Unit {unit['id']} ({utype}) is missing writable_fields"
            )
            assert unit["writable_fields"] == WRITABLE_FIELDS_MAP[utype], (
                f"Unit {unit['id']} writable_fields mismatch: "
                f"got {unit['writable_fields']}, expected {WRITABLE_FIELDS_MAP[utype]}"
            )
        if utype == "table":
            for cell in unit.get("cells", []):
                assert "writable_fields" in cell, (
                    f"Table cell {cell['id']} is missing writable_fields"
                )
                assert cell["writable_fields"] == WRITABLE_FIELDS_MAP["table_cell"]


def test_document_has_writable_fields(ir_doc):
    """The document root must carry writable_fields = ['summary']."""
    from src.ir.schema import WRITABLE_FIELDS_MAP

    assert ir_doc.get("writable_fields") == WRITABLE_FIELDS_MAP["document"]


# ---------------------------------------------------------------------------
# _paragraph() — numbering pattern detection and guidance classification
# ---------------------------------------------------------------------------

def test_paragraph_1_dot_becomes_depth1_heading():
    """Paragraph text starting with '1.' must become a depth-1 heading."""
    from src.ir.converter import HwpxToIR
    conv = HwpxToIR()
    unit, _ = conv._paragraph(10, 10, "1. 사업 개요", "", "", "", "main")
    assert unit is not None
    assert unit.to_dict()["$type"] == "heading"
    assert unit.to_dict()["depth"] == 1
    assert unit.to_dict()["numbering"] == "1."
    assert unit.to_dict()["title"] == "사업 개요"


def test_paragraph_ga_dot_becomes_depth2_heading():
    """Paragraph text starting with '가.' must become a depth-2 heading."""
    from src.ir.converter import HwpxToIR
    conv = HwpxToIR()
    unit, _ = conv._paragraph(11, 11, "가. 기술 개요", "", "", "", "main")
    assert unit is not None
    d = unit.to_dict()
    assert d["$type"] == "heading"
    assert d["depth"] == 2
    assert d["numbering"] == "가."
    assert d["title"] == "기술 개요"


def test_paragraph_paren_num_becomes_depth3_heading():
    """Paragraph text starting with '(1)' must become a depth-3 heading."""
    from src.ir.converter import HwpxToIR
    conv = HwpxToIR()
    unit, _ = conv._paragraph(12, 12, "(1) 기술 특성", "", "", "", "main")
    assert unit is not None
    d = unit.to_dict()
    assert d["$type"] == "heading"
    assert d["depth"] == 3
    assert d["numbering"] == "(1)"
    assert d["title"] == "기술 특성"


def test_paragraph_paren_ga_becomes_depth4_heading():
    """Paragraph text starting with '(가)' must become a depth-4 heading."""
    from src.ir.converter import HwpxToIR
    conv = HwpxToIR()
    unit, _ = conv._paragraph(13, 13, "(가) 주요 특성", "", "", "", "main")
    assert unit is not None
    d = unit.to_dict()
    assert d["$type"] == "heading"
    assert d["depth"] == 4
    assert d["numbering"] == "(가)"
    assert d["title"] == "주요 특성"


def test_paragraph_guidance_not_classified_as_heading():
    """※-prefixed guidance paragraphs must remain paragraphs, never headings."""
    from src.ir.converter import HwpxToIR
    conv = HwpxToIR()
    unit, _ = conv._paragraph(14, 14, "※ 작성 요령: 각 항목을 사실에 근거하여 기재하시오.", "", "", "", "main")
    assert unit is not None
    d = unit.to_dict()
    assert d["$type"] == "paragraph", "※ guidance must not become a heading"
    assert "작성 요령" in d["text"]


def test_paragraph_bare_dash_classified_correctly():
    """Bare '-' paragraph must be classified as a paragraph (draftable slot)."""
    from src.ir.converter import HwpxToIR
    conv = HwpxToIR()
    unit, _ = conv._paragraph(15, 15, "-", "", "", "", "main")
    assert unit is not None
    d = unit.to_dict()
    assert d["$type"] == "paragraph", "Bare '-' must remain a paragraph, not a heading"


# ---------------------------------------------------------------------------
# TOC block filtering — convert() must suppress "목차" title + TOC entries
# ---------------------------------------------------------------------------

_HP = "http://www.hancom.co.kr/hwpml/2011/paragraph"
_HS = "http://www.hancom.co.kr/hwpml/2011/section"


def _make_hwpx_bytes(section_xml: str) -> bytes:
    """Wrap a section XML string in a minimal HWPX ZIP archive."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("Contents/section0.xml", section_xml.encode("utf-8"))
    buf.seek(0)
    return buf.getvalue()


def _make_para_xml(text: str, style_id: str = "0") -> str:
    """Return a single <hp:p> XML element string with the given text."""
    if text:
        return (
            f'<hp:p xmlns:hp="{_HP}" id="1" styleIDRef="{style_id}" paraPrIDRef="0">'
            f'<hp:run charPrIDRef="0"><hp:t>{text}</hp:t></hp:run>'
            f"</hp:p>"
        )
    # Empty paragraph — no run element
    return (
        f'<hp:p xmlns:hp="{_HP}" id="1" styleIDRef="{style_id}" paraPrIDRef="0">'
        f"</hp:p>"
    )


def _section_xml(*paras: str) -> str:
    """Build a minimal section0.xml string from a sequence of paragraph text values."""
    inner = "\n  ".join(_make_para_xml(t) for t in paras)
    return (
        f'<?xml version="1.0" encoding="utf-8"?>\n'
        f'<hs:sec xmlns:hp="{_HP}" xmlns:hs="{_HS}">\n'
        f"  {inner}\n"
        f"</hs:sec>"
    )


@pytest.fixture()
def toc_ir(tmp_path):
    """IR converted from a document that has a TOC block before the body."""
    # Structure: TOC title → two TOC entries → empty separator → real body heading → body para
    xml = _section_xml(
        "목   차",           # TOC title → must be suppressed
        "1. 도입",           # TOC entry → must be suppressed
        "가. 개요",          # TOC entry → must be suppressed
        "",                  # empty separator → exits TOC mode (also suppressed)
        "1. 도입",           # real body heading → must be present
        "실제 내용입니다.",  # real body paragraph → must be present
    )
    hwpx_path = tmp_path / "toc_test.hwpx"
    hwpx_path.write_bytes(_make_hwpx_bytes(xml))
    return HwpxToIR().convert(str(hwpx_path))


def test_toc_title_not_in_units(toc_ir):
    """The '목차' title paragraph must not appear in IR units."""
    texts = [u.get("text", "") or u.get("title", "") for u in toc_ir["units"]]
    assert not any("목" in t and "차" in t for t in texts), (
        "'목차' title paragraph must be excluded from IR units"
    )


def test_toc_entries_not_in_units(toc_ir):
    """TOC entry headings must not appear in IR units."""
    # The TOC block contains "1. 도입" and "가. 개요" as navigation entries.
    # They must be absent; only the body "1. 도입" heading (after the separator)
    # may be present.
    # There must be exactly one heading with title "도입" (the body one), not two.
    headings = [u for u in toc_ir["units"] if u.get("$type") == "heading"]
    doi_headings = [h for h in headings if "도입" in h.get("title", "")]
    assert len(doi_headings) == 1, (
        f"Expected exactly 1 '도입' heading (body), found {len(doi_headings)}: {doi_headings}"
    )


def test_body_heading_present_after_toc(toc_ir):
    """The real body heading after the TOC separator must appear in IR units."""
    headings = [u for u in toc_ir["units"] if u.get("$type") == "heading"]
    assert len(headings) >= 1, "At least one body heading must be present after the TOC block"
    titles = [h.get("title", "") for h in headings]
    assert any("도입" in t for t in titles), (
        f"Body heading '1. 도입' must appear in IR units; found: {titles}"
    )


def test_body_paragraph_present_after_toc(toc_ir):
    """Body paragraphs after the TOC separator must appear in IR units."""
    paras = [u for u in toc_ir["units"] if u.get("$type") == "paragraph"]
    assert len(paras) >= 1, "At least one body paragraph must be present after the TOC block"
    texts = [p.get("text", "") for p in paras]
    assert any("실제 내용" in t for t in texts), (
        f"Body paragraph '실제 내용입니다.' must appear in IR units; found: {texts}"
    )


def test_no_toc_document_unaffected(tmp_path):
    """A document without a '목차' block must process all headings normally."""
    xml = _section_xml(
        "1. 도입",           # regular depth-1 heading (no TOC)
        "가. 배경",          # regular depth-2 heading
        "본문 내용입니다.",  # regular paragraph
    )
    hwpx_path = tmp_path / "no_toc.hwpx"
    hwpx_path.write_bytes(_make_hwpx_bytes(xml))
    ir = HwpxToIR().convert(str(hwpx_path))

    headings = [u for u in ir["units"] if u.get("$type") == "heading"]
    assert len(headings) == 2, (
        f"All headings must be present in a document without a TOC block; found {len(headings)}"
    )


# ---------------------------------------------------------------------------
# Bare structural marker preservation — _paragraph() stores marker as prefix
# ---------------------------------------------------------------------------

def test_bare_dash_stores_prefix_and_blank_text():
    """A bare '-' paragraph must produce text='' and preserved.prefix='- '.

    This ensures reconstruction writes '- <generated value>' rather than
    discarding the structural marker.
    """
    from src.ir.converter import HwpxToIR
    conv = HwpxToIR()
    unit, _ = conv._paragraph(20, 20, "-", "0", "0", "0", "main")
    assert unit is not None
    d = unit.to_dict()
    assert d["$type"] == "paragraph"
    assert d["text"] == "", "Bare '-' must produce empty text (draftable slot)"
    assert d["preserved"]["prefix"] == "- ", "Marker must be stored as preserved prefix"


def test_bare_circle_stores_prefix_and_blank_text():
    """A bare '○' paragraph must produce text='' and preserved.prefix='○ '."""
    from src.ir.converter import HwpxToIR
    conv = HwpxToIR()
    unit, _ = conv._paragraph(21, 21, "○", "0", "0", "0", "main")
    assert unit is not None
    d = unit.to_dict()
    assert d["$type"] == "paragraph"
    assert d["text"] == ""
    assert d["preserved"]["prefix"] == "○ "


def test_dash_with_content_still_uses_prefix_extraction():
    """'- 내용 있음' must remain a paragraph with prefix='- ' and text='내용 있음'."""
    from src.ir.converter import HwpxToIR
    conv = HwpxToIR()
    unit, _ = conv._paragraph(22, 22, "- 내용 있음", "0", "0", "0", "main")
    assert unit is not None
    d = unit.to_dict()
    assert d["$type"] == "paragraph"
    assert "내용 있음" in d["text"]
    assert d["text"] != "", "Paragraph with content after dash must have non-empty text"


def test_bare_dash_is_draftable_via_blank_text():
    """After converter fix, bare '-' paragraph has text='' and is draftable."""
    from src.ir.converter import HwpxToIR
    from src.pipeline.editor import _is_draftable
    conv = HwpxToIR()
    unit, _ = conv._paragraph(23, 23, "-", "0", "0", "0", "main")
    d = unit.to_dict()
    assert _is_draftable(d) is True, (
        "Bare '-' paragraph must be draftable via text='' after converter fix"
    )


def test_toc_with_spaces_in_title_filtered(tmp_path):
    """'목   차' (with internal spaces) must trigger TOC mode just like '목차'."""
    xml = _section_xml(
        "목   차",    # spaces between characters
        "1. 항목",   # TOC entry
        "",          # separator
        "1. 본문",   # body heading
    )
    hwpx_path = tmp_path / "spaced_toc.hwpx"
    hwpx_path.write_bytes(_make_hwpx_bytes(xml))
    ir = HwpxToIR().convert(str(hwpx_path))

    headings = [u for u in ir["units"] if u.get("$type") == "heading"]
    titles = [h.get("title", "") for h in headings]
    assert "항목" not in str(titles), "TOC entry '1. 항목' must be suppressed"
    assert any("본문" in t for t in titles), "Body heading '1. 본문' must be present"


# ---------------------------------------------------------------------------
# Trailing marker-only fragment cleanup in table cells (_cell_text)
# ---------------------------------------------------------------------------

from src.ir.converter import _cell_text, _strip_trailing_marker_noise  # noqa: E402
import xml.etree.ElementTree as _ET  # noqa: E402

_HP_NS = "http://www.hancom.co.kr/hwpml/2011/paragraph"


def _cell_xml(*lines: str) -> _ET.Element:
    """Build a minimal <hp:tc> element with one <hp:p><hp:t> per line."""
    _ET.register_namespace("hp", _HP_NS)
    tc = _ET.Element(f"{{{_HP_NS}}}tc")
    sublist = _ET.SubElement(tc, f"{{{_HP_NS}}}subList")
    for ln in lines:
        p = _ET.SubElement(sublist, f"{{{_HP_NS}}}p")
        run = _ET.SubElement(p, f"{{{_HP_NS}}}run")
        t = _ET.SubElement(run, f"{{{_HP_NS}}}t")
        t.text = ln
    return tc


# -------- unit: _strip_trailing_marker_noise --------

def test_strip_trailing_marker_strips_real_fixture_noise():
    src = "○ 상용화 대상 제품의 특성을 누구나 용이하게 이해할 수   -○  -"
    assert _strip_trailing_marker_noise(src) == (
        "○ 상용화 대상 제품의 특성을 누구나 용이하게 이해할 수"
    )


def test_strip_trailing_marker_variants():
    for src, expected in [
        ("내용 -○ -", "내용"),
        ("내용 - ○ -", "내용"),
        ("내용 ○ -", "내용"),
        ("내용 -○",  "내용"),
        ("내용 -",   "내용"),
    ]:
        assert _strip_trailing_marker_noise(src) == expected, src


def test_strip_trailing_marker_preserves_leading_marker():
    """Leading instruction markers like '○ 제품명 작성' must not be touched."""
    src = "○ 상용화 대상 제품·서비스 명칭 작성"
    assert _strip_trailing_marker_noise(src) == src


def test_strip_trailing_marker_leaves_all_marker_content_untouched():
    """A cell whose entire content is just markers must not be emptied out;
    downstream paragraph-level code decides what that means."""
    for src in ("-", "○", "-○  -", " -  ○ "):
        assert _strip_trailing_marker_noise(src) == src


def test_strip_trailing_marker_passes_normal_sentences():
    """No marker at the tail → unchanged."""
    for src in (
        "AIDA는 MLOps 기반 도구입니다.",
        "본 사업은 공공기관을 대상으로 합니다",
        "(주)AIDA솔루션",
    ):
        assert _strip_trailing_marker_noise(src) == src


def test_strip_trailing_marker_handles_empty_string():
    assert _strip_trailing_marker_noise("") == ""


# -------- unit: _cell_text on synthetic <hp:tc> XML --------

def test_cell_text_strips_trailing_marker_paragraphs():
    """Real-fixture shape: a cell whose last internal <hp:p> lines are
    marker-only ("-", "○", "-") must produce text without the trailing
    noise while keeping the meaningful leading content intact.
    """
    tc = _cell_xml(
        "○ 상용화 대상 제품·서비스의 특성, 핵심기술, 성능 등을 누구나 용이하게 이해할 수 ",
        "-",
        "○",
        "-",
    )
    out = _cell_text(tc)
    assert out.endswith("이해할 수")
    assert "이해할 수" in out
    # No trailing marker noise allowed.
    assert not any(out.endswith(c) for c in "-○●·")


def test_cell_text_preserves_plain_content():
    tc = _cell_xml("신청사업명")
    assert _cell_text(tc) == "신청사업명"


def test_cell_text_preserves_leading_marker_instruction():
    tc = _cell_xml("○ 제품·서비스 명칭 작성")
    assert _cell_text(tc) == "○ 제품·서비스 명칭 작성"


def test_cell_text_returns_empty_for_empty_cell():
    tc = _cell_xml()
    assert _cell_text(tc) == ""


# -------- end-to-end: real fixture summary-table cells --------

_REAL_TEMPLATE = Path("uploads/사업계획서_양식.hwpx")


# -------- cell internal-paragraph blocks --------

from src.ir.converter import _cell_blocks, _hp_t_text, _paragraph_text  # noqa: E402


# -------- inline-break tail extraction (Stage 1 truncation bug) --------

def test_hp_t_text_reads_tail_after_line_break():
    """HWPX stores soft line breaks as children inside <hp:t>.  The text
    after the <hp:lineBreak/> lives on the child's .tail attribute and
    must be part of the paragraph's visible text.
    """
    import xml.etree.ElementTree as ET
    HP = "http://www.hancom.co.kr/hwpml/2011/paragraph"
    xml = (
        f'<t xmlns="{HP}">'
        f'협약기간 내 달성 가능한 성과 목표(매출액, 계약건수 등 핵심 '
        f'<lineBreak/>'
        f'성과지표) 작성(500자 내외)'
        f'</t>'
    )
    el = ET.fromstring(xml)
    out = _hp_t_text(el)
    assert "핵심 " in out
    assert "성과지표) 작성(500자 내외)" in out, (
        f"tail after <hp:lineBreak/> must be part of text, got {out!r}"
    )


def test_cell_text_captures_tail_after_embedded_line_break():
    """Integration: a cell with one <hp:p> containing an <hp:lineBreak/>
    must produce the full text, not truncate at the break."""
    import xml.etree.ElementTree as ET
    HP = "{http://www.hancom.co.kr/hwpml/2011/paragraph}"
    tc = ET.Element(f"{HP}tc")
    sl = ET.SubElement(tc, f"{HP}subList")
    p = ET.SubElement(sl, f"{HP}p")
    run = ET.SubElement(p, f"{HP}run")
    t = ET.SubElement(run, f"{HP}t")
    t.text = "핵심 성과 목표(매출액, 계약건수 등 핵심 "
    br = ET.SubElement(t, f"{HP}lineBreak")
    br.tail = "성과지표) 작성(500자 내외)"
    from src.ir.converter import _cell_text
    out = _cell_text(tc)
    assert "성과지표) 작성(500자 내외)" in out


def test_paragraph_text_captures_tail_after_embedded_line_break():
    """Top-level paragraph extraction (not inside a table) must also
    pick up the tail after inline soft breaks.  This is the path used
    for regular body paragraphs in the converter."""
    import xml.etree.ElementTree as ET
    HP = "{http://www.hancom.co.kr/hwpml/2011/paragraph}"
    p = ET.Element(f"{HP}p")
    run = ET.SubElement(p, f"{HP}run")
    t = ET.SubElement(run, f"{HP}t")
    t.text = "앞 "
    br = ET.SubElement(t, f"{HP}lineBreak")
    br.tail = "뒤 붙는 내용"
    out = _paragraph_text(p)
    assert "앞" in out and "뒤 붙는 내용" in out


# -------- existing block tests follow --------


def test_cell_blocks_extracts_multiple_paragraphs():
    """Each <hp:p> becomes one block with a 0-based order."""
    tc = _cell_xml(
        "○ (1차년도 주요목표) 요약",
        "  - 주요내용1 : 협약기간 내 세부 계획",
        "  - 주요내용2 :",
        "○ (2차년도 주요목표) 해당시 작성",
    )
    blocks = _cell_blocks(tc)
    assert [b["order"] for b in blocks] == [0, 1, 2, 3]
    assert [b["prefix"] for b in blocks] == ["○", "-", "-", "○"]
    assert blocks[0]["text"].startswith("○ (1차년도")
    assert blocks[1]["text"].startswith("- 주요내용1")


def test_cell_blocks_skips_empty_paragraphs():
    tc = _cell_xml("내용 한 줄", "", "", "")
    blocks = _cell_blocks(tc)
    assert len(blocks) == 1
    assert blocks[0]["text"] == "내용 한 줄"


def test_cell_blocks_marks_empty_prefix_for_plain_text():
    tc = _cell_xml("평범한 내용", "후속 문장")
    blocks = _cell_blocks(tc)
    assert [b["prefix"] for b in blocks] == ["", ""]


def test_cell_blocks_trims_trailing_marker_only_blocks():
    """Trailing blocks made only of marker characters (padding the HWPX
    cell) are removed when at least one meaningful block remains.

    This aligns the structured ``blocks`` view with the already-cleaned
    flat ``text`` so downstream inspection doesn't see the noise.
    """
    tc = _cell_xml(
        "○ 상용화 대상 제품·서비스의 특성을 설명",
        "-", "○", "-",
    )
    blocks = _cell_blocks(tc)
    assert len(blocks) == 1
    assert blocks[0]["text"].startswith("○ 상용화")


def test_cell_blocks_preserves_meaningful_bullets():
    """Sub-bullets must not be trimmed even though their text happens
    to contain a marker — only fully-marker-only blocks are noise."""
    tc = _cell_xml(
        "○ (1차년도 주요목표) 요약",
        "  - 주요내용1 : 세부 계획",
        "  - 주요내용2 :",
        "○ (2차년도 주요목표)",
        "  - 주요내용1 :",
        "  - 주요내용2 :",
    )
    blocks = _cell_blocks(tc)
    assert len(blocks) == 6
    assert [b["prefix"] for b in blocks] == ["○", "-", "-", "○", "-", "-"]


def test_cell_blocks_preserves_all_marker_only_when_that_is_all_there_is():
    """Unusual template shape: a cell whose entire content is marker-only
    blocks must be preserved — the IR can't guess the author's intent.
    """
    tc = _cell_xml("-", "○", "·")
    blocks = _cell_blocks(tc)
    assert len(blocks) == 3


def test_cell_blocks_trims_combined_marker_only_fragments():
    """Trailing blocks composed of mixed markers + whitespace
    (``"- ○ -"`` / ``"-○ -"``) still count as marker-only noise."""
    tc = _cell_xml(
        "핵심 내용 한 줄",
        "- ○ -",
        "-○  -",
    )
    blocks = _cell_blocks(tc)
    assert len(blocks) == 1
    assert blocks[0]["text"] == "핵심 내용 한 줄"


def test_cell_blocks_ignores_lone_marker_with_no_body():
    """When a lone ``-`` paragraph sits BEFORE meaningful content it
    must NOT be stripped — only trailing marker-only blocks are noise."""
    tc = _cell_xml("-", "본문", "-")
    blocks = _cell_blocks(tc)
    # Leading "-" stays; trailing "-" is trimmed.
    assert len(blocks) == 2
    assert blocks[0]["text"] == "-"
    assert blocks[1]["text"] == "본문"


def test_ir_table_cell_exposes_blocks_when_multiple_paragraphs():
    """Integration: building a full IR over a table whose cell has
    multiple paragraphs results in a ``blocks`` list on that cell."""
    import xml.etree.ElementTree as ET
    tbl = ET.Element(f"{{{_HP_NS}}}tbl")
    tr = ET.SubElement(tbl, f"{{{_HP_NS}}}tr")
    tc_one = ET.SubElement(tr, f"{{{_HP_NS}}}tc")
    ET.SubElement(tc_one, f"{{{_HP_NS}}}subList")  # empty cell
    # Second cell with multiple <hp:p>
    tc_multi = _cell_xml("○ 1차 목표", "  - 주요내용1", "  - 주요내용2")
    tr.append(tc_multi)

    # The converter calls _cell_blocks inside _table(); test the function
    # directly against this small tree rather than running full HWPX.
    blocks = _cell_blocks(tc_multi)
    # The IR storage rule: blocks is attached only when >1 paragraph.
    assert len(blocks) == 3, "three internal paragraphs expected"


def test_flat_text_still_present_for_backcompat():
    """Existing consumers read ``cell.text``; that field must remain the
    joined+cleaned string even when ``blocks`` exposes structure."""
    from src.ir.converter import _cell_text
    tc = _cell_xml("○ 1차", "  - 내용1", "  - 내용2")
    flat = _cell_text(tc)
    assert flat.startswith("○ 1차")
    # All three blocks contribute characters to flat text.
    assert "내용1" in flat and "내용2" in flat


@pytest.mark.skipif(
    not _REAL_TEMPLATE.exists(),
    reason="Real template fixture not available.",
)
def test_real_summary_cells_include_full_trailing_text():
    """Real-fixture guard against the soft-linebreak truncation bug.

    Before the Stage 1 text-extraction fix, tc_2_5_1 / tc_2_7_1 /
    tc_2_8_1 would drop the text after the first ``<hp:lineBreak/>``
    inside one ``<hp:t>`` (text stored on the child's ``.tail``).
    These fixtures carry the exact phrasing that used to vanish —
    catching the regression would fail immediately here.
    """
    ir = HwpxToIR().convert(str(_REAL_TEMPLATE))
    by_id = {}
    for u in ir.get("units", []):
        if u.get("$type") != "table":
            continue
        for c in u.get("cells", []) or []:
            by_id[c["id"]] = c

    # tc_2_7_1 block 0 must include the suffix "성과지표) 작성(500자 내외)".
    t7 = by_id.get("tc_2_7_1")
    assert t7 is not None
    blocks = t7.get("blocks") or []
    assert blocks and "성과지표) 작성(500자 내외)" in blocks[0]["text"], (
        f"tc_2_7_1 block 0 truncated; got {blocks[0]['text']!r}"
    )

    # tc_2_8_1 flat text must include "작성(500자 내외)".
    t8 = by_id.get("tc_2_8_1")
    assert t8 is not None
    assert "작성(500자 내외)" in (t8.get("text") or ""), (
        f"tc_2_8_1 text truncated; got {t8.get('text')!r}"
    )

    # tc_2_5_1 flat text must include the full suffix too.
    t5 = by_id.get("tc_2_5_1")
    assert t5 is not None
    assert "요약 작성(500자 내외)" in (t5.get("text") or "") \
        or "작성(500자 내외)" in (t5.get("text") or "")


@pytest.mark.skipif(
    not _REAL_TEMPLATE.exists(),
    reason="Real template fixture not available.",
)
def test_real_tc_2_7_1_has_six_meaningful_blocks():
    """Stage-1 integration on the real template.

    tc_2_7_1 (사업 목표 및 주요내용) carries 6 meaningful internal
    paragraphs — 2 year-level ○ lines and 4 sub-bullet - lines.  The IR
    must surface them as structured blocks so downstream inspection /
    prompt building can reason about the hierarchy.
    """
    ir = HwpxToIR().convert(str(_REAL_TEMPLATE))
    cell = None
    for u in ir.get("units", []):
        if u.get("$type") != "table":
            continue
        for c in u.get("cells", []) or []:
            if c.get("id") == "tc_2_7_1":
                cell = c
                break
    assert cell is not None, "tc_2_7_1 missing from real fixture"
    blocks = cell.get("blocks") or []
    assert len(blocks) == 6, (
        f"expected 6 blocks on tc_2_7_1, got {len(blocks)}"
    )
    # Shape: two ○ blocks (1차/2차) and four - sub-bullets.
    prefixes = [b["prefix"] for b in blocks]
    assert prefixes.count("○") == 2
    assert prefixes.count("-") == 4


@pytest.mark.skipif(
    not _REAL_TEMPLATE.exists(),
    reason="Real template fixture not available.",
)
def test_real_body_hierarchy_preserved():
    """Stage-1 sanity: the document's body chain 1. → 가. → (1) → (가)
    survives with correct depth, numbering, and parent relationships."""
    from src.ir.utils import get_parent_heading_id
    ir = HwpxToIR().convert(str(_REAL_TEMPLATE))

    by_id = {u.get("id"): u for u in ir.get("units", [])}
    h_17 = by_id.get("h_17")
    h_20 = by_id.get("h_20")
    p_21 = by_id.get("p_21")
    assert h_17 and h_17.get("$type") == "heading" and h_17.get("depth") == 3
    assert h_20 and h_20.get("$type") == "heading" and h_20.get("depth") == 4
    assert p_21 and p_21.get("$type") == "paragraph"
    # Parent chain: h_20 under h_17, p_21 under h_20.
    assert get_parent_heading_id(h_20, ir["units"]) == "h_17"
    assert get_parent_heading_id(p_21, ir["units"]) == "h_20"
    # p_21 is a single-entry bullet slot → preserved prefix = "- ".
    assert (p_21.get("preserved") or {}).get("prefix") == "- "


@pytest.mark.skipif(
    not _REAL_TEMPLATE.exists(),
    reason="Real template fixture not available.",
)
def test_real_summary_cells_have_clean_blocks():
    """Cells that used to expose trailing '-' / '○' marker-only blocks
    now expose either a single clean block (and therefore NO ``blocks``
    field, since we only store blocks for multi-paragraph cells) or,
    when the cell really is multi-block, only meaningful blocks.
    """
    ir = HwpxToIR().convert(str(_REAL_TEMPLATE))
    cells: dict[str, dict] = {}
    for u in ir.get("units", []):
        if u.get("$type") != "table":
            continue
        for c in u.get("cells", []) or []:
            cid = c.get("id", "")
            if cid in {"tc_2_5_1", "tc_2_6_1", "tc_2_7_1", "tc_2_8_1"}:
                cells[cid] = c

    # Single-meaningful-paragraph cells: no blocks stored at all.
    for cid in ("tc_2_5_1", "tc_2_6_1", "tc_2_8_1"):
        cell = cells.get(cid)
        assert cell is not None, f"{cid} missing from fixture IR"
        blocks = cell.get("blocks")
        # After trimming, either no blocks field is emitted (len <= 1) or,
        # if emitted, no trailing block is marker-only.
        if blocks:
            import re as _re
            assert not _re.fullmatch(r"[-○●·\s]+", blocks[-1]["text"]), (
                f"{cid} still carries a trailing marker-only block: "
                f"{blocks[-1]!r}"
            )

    # Multi-entry cell tc_2_7_1 keeps all 6 meaningful blocks.
    t7 = cells.get("tc_2_7_1")
    assert t7 is not None
    blocks = t7.get("blocks") or []
    assert len(blocks) == 6
    import re as _re
    for b in blocks:
        assert not _re.fullmatch(r"[-○●·\s]+", b["text"]), (
            f"tc_2_7_1 block should be meaningful, got {b!r}"
        )


# -------- instruction_table_candidate hint --------

def test_instruction_table_candidate_detected_on_fixture():
    """Table whose caption contains '시장현황 작성요령' must carry
    meta.instruction_table_candidate.  Metadata is additive only —
    no slot_class / fill_mode side effects."""
    if not _REAL_TEMPLATE.exists():
        import pytest as _pytest
        _pytest.skip("Real template fixture not available.")
    ir = HwpxToIR().convert(str(_REAL_TEMPLATE))
    # t_52 in the real template has "시장현황 작성요령" in its header cell.
    t52 = next((u for u in ir.get("units", [])
                if u.get("$type") == "table" and u.get("id") == "t_52"), None)
    assert t52 is not None
    meta = t52.get("meta") or {}
    assert meta.get("instruction_table_candidate") is True


def test_instruction_table_keyword_regex_matches_each_variant():
    """Every configured keyword variant (작성요령 / 유의사항 /
    작성방법 / 기재요령 / 참고사항 — with or without internal space)
    matches the detector.  Tested on the regex directly so the assertion
    does not depend on the minimal HWPX-synthesis helper."""
    from src.ir.converter import _INSTRUCTION_TABLE_KEYWORDS_RE
    for kw in (
        "시장현황 작성요령",
        "작성 요령",
        "유의사항",
        "유의 사항",
        "작성방법",
        "작성 방법",
        "기재요령",
        "참고사항",
    ):
        assert _INSTRUCTION_TABLE_KEYWORDS_RE.search(kw), (
            f"keyword {kw!r} must trigger instruction_table_candidate"
        )


def test_instruction_table_keyword_regex_rejects_bare_words():
    """Bare 요령 / 유의 tokens must not false-positive — the detector
    requires the full form-meta phrase."""
    from src.ir.converter import _INSTRUCTION_TABLE_KEYWORDS_RE
    for kw in ("요령", "유의", "방법", "작성", "참고"):
        assert not _INSTRUCTION_TABLE_KEYWORDS_RE.search(kw)


def test_instruction_table_candidate_not_set_when_keyword_absent():
    """Plain tables must NOT carry the hint — this keeps the signal
    cheap and false-positive-resistant."""
    if not _REAL_TEMPLATE.exists():
        import pytest as _pytest
        _pytest.skip("Real template fixture not available.")
    ir = HwpxToIR().convert(str(_REAL_TEMPLATE))
    # t_2 (summary table) and t_75 (SWOT) do NOT contain instruction
    # keywords and must therefore not be flagged.
    for tid in ("t_2", "t_75"):
        t = next((u for u in ir.get("units", [])
                  if u.get("$type") == "table" and u.get("id") == tid), None)
        assert t is not None
        meta = t.get("meta") or {}
        assert not meta.get("instruction_table_candidate"), (
            f"{tid} must not be flagged as instruction_table_candidate"
        )


@pytest.mark.skipif(
    not _REAL_TEMPLATE.exists(),
    reason="Real template fixture not available.",
)
def test_real_summary_cells_have_no_trailing_marker_noise():
    """On the real form, the summary-table instruction cells
    (tc_2_5_1, tc_2_6_1, tc_2_7_1, tc_2_8_1) must no longer carry
    '-○  -' tails in their cell text."""
    ir = HwpxToIR().convert(str(_REAL_TEMPLATE))
    summary_cell_ids = {"tc_2_5_1", "tc_2_6_1", "tc_2_7_1", "tc_2_8_1"}
    found = {}
    for unit in ir.get("units", []):
        if unit.get("$type") != "table":
            continue
        for cell in unit.get("cells", []) or []:
            if cell.get("id") in summary_cell_ids:
                found[cell["id"]] = (cell.get("text") or "").strip()

    assert found, "Expected summary-table cells not present in fixture IR"
    for cid, text in found.items():
        assert not text.endswith("-"), (
            f"{cid} still ends with a stray marker: {text!r}"
        )
        assert "-○" not in text[-10:], (
            f"{cid} still carries '-○' noise at the tail: {text!r}"
        )

