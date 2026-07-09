"""Stage 1 IR baseline — regression guard.

This file is the **single authoritative contract** for Stage 1 (HWPX → IR)
on the MVP fixture ``uploads/사업계획서_양식.hwpx``.  Every invariant that
was explicitly debugged during the Stage-1 hardening cycle is pinned here
in one place so a future agent can check regressions by running:

    pytest tests/test_stage1_ir_baseline.py -v

Scope:
- No LLM is invoked.
- No writing_spec / prompt / review / reconstruction code is exercised.
- Checks are run against the real fixture **and** against synthetic XML
  emulating the old failure shapes, so the baseline still holds even if
  the fixture file is missing on a fresh checkout.

If a new HWPX template is added, run Stage 1 inspection first
(``scripts/debug_pipeline_stage.py stage1``), verify these invariants,
and only then proceed to Stage 2–9 debugging.  If any of these tests
fails, the regression belongs in Stage 1, not in prompt or LLM tuning.

Each test name carries the invariant number (I1 … I7) matching
``docs/STAGE1_IR_BASELINE.md``.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from src.ir.converter import (
    HwpxToIR,
    _cell_blocks,
    _hp_t_text,
    _paragraph_text,
    _strip_trailing_marker_noise,
)
from src.ir.utils import get_parent_heading_id
from src.pipeline.inspection import render_ir_to_markdown
from src.pipeline.invariants import InvariantExtractor

_REPO_ROOT = Path(__file__).resolve().parent.parent
_REAL_TEMPLATE = _REPO_ROOT / "uploads" / "사업계획서_양식.hwpx"
_HP_NS = "{http://www.hancom.co.kr/hwpml/2011/paragraph}"


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture(scope="module")
def real_ir() -> dict:
    """Converted IR of the real fixture; skips when the file is absent."""
    if not _REAL_TEMPLATE.exists():
        pytest.skip(f"real template not present: {_REAL_TEMPLATE}")
    return HwpxToIR().convert(str(_REAL_TEMPLATE))


@pytest.fixture(scope="module")
def real_ir_classified(real_ir: dict) -> dict:
    """Real IR after classification (adds `slot_class` in place)."""
    # InvariantExtractor.extract mutates IR via classify_ir_units.
    InvariantExtractor.extract(real_ir, "baseline")
    return real_ir


@pytest.fixture(scope="module")
def real_cells(real_ir: dict) -> dict[str, dict]:
    """Flat map of cell_id → cell dict for the real fixture."""
    out: dict[str, dict] = {}
    for u in real_ir.get("units", []):
        if u.get("$type") != "table":
            continue
        for c in u.get("cells", []) or []:
            out[c.get("id", "")] = c
    return out


@pytest.fixture(scope="module")
def before_md(real_ir: dict) -> str:
    """The Stage-1 human inspection Markdown."""
    return render_ir_to_markdown(real_ir)


def _make_cell_xml(*lines: str) -> ET.Element:
    """Build a minimal <hp:tc><hp:subList><hp:p><hp:run><hp:t> tree
    with one paragraph per line (matches the shape the converter sees)."""
    tc = ET.Element(f"{_HP_NS}tc")
    sublist = ET.SubElement(tc, f"{_HP_NS}subList")
    for ln in lines:
        p = ET.SubElement(sublist, f"{_HP_NS}p")
        run = ET.SubElement(p, f"{_HP_NS}run")
        t = ET.SubElement(run, f"{_HP_NS}t")
        t.text = ln
    return tc


# ═══════════════════════════════════════════════════════════════════════════
# I1 — tc_2_7_1 text preservation
# ═══════════════════════════════════════════════════════════════════════════

def test_I1_tc_2_7_1_flat_text_contains_full_suffix(real_cells):
    """Flat `text` must carry the text that soft-line-breaks used to drop."""
    cell = real_cells.get("tc_2_7_1")
    assert cell is not None, "tc_2_7_1 missing from fixture IR"
    assert "핵심 성과지표) 작성(500자 내외)" in cell.get("text", "")


def test_I1_tc_2_7_1_block0_contains_full_suffix(real_cells):
    cell = real_cells["tc_2_7_1"]
    blocks = cell.get("blocks") or []
    assert blocks, "tc_2_7_1 must expose blocks"
    assert "핵심 성과지표) 작성(500자 내외)" in blocks[0]["text"]


def test_I1_tc_2_7_1_has_exactly_six_meaningful_blocks(real_cells):
    cell = real_cells["tc_2_7_1"]
    blocks = cell.get("blocks") or []
    assert len(blocks) == 6, f"expected 6 blocks, got {len(blocks)}"


def test_I1_tc_2_7_1_block_prefix_sequence_is_exactly_ooo_ddd(real_cells):
    """Two year-level ○ blocks interleaved with 4 sub-bullet - blocks."""
    cell = real_cells["tc_2_7_1"]
    blocks = cell.get("blocks") or []
    prefixes = [b["prefix"] for b in blocks]
    assert prefixes == ["○", "-", "-", "○", "-", "-"], (
        f"block prefix sequence regressed: {prefixes}"
    )


# ═══════════════════════════════════════════════════════════════════════════
# I2 — tc_2_8_1 text preservation + tc_2_5_1 suffix
# ═══════════════════════════════════════════════════════════════════════════

def test_I2_tc_2_8_1_text_contains_full_suffix(real_cells):
    cell = real_cells.get("tc_2_8_1")
    assert cell is not None
    assert "요약작성(500자 내외)" in cell.get("text", "")


def test_I2_tc_2_5_1_text_contains_suffix(real_cells):
    """tc_2_5_1 also had a soft-linebreak truncation symptom — the flat
    text must now carry the full trailing parenthetical."""
    cell = real_cells.get("tc_2_5_1")
    assert cell is not None
    assert "작성(500자 내외)" in cell.get("text", "")


def test_I2_synthetic_linebreak_tail_is_captured_in_extractor():
    """Synthetic XML that emulates the old truncation shape (visible text
    stored as the ``.tail`` of an ``<hp:lineBreak/>`` inside one
    ``<hp:t>``) must now produce the full text — not the truncated prefix
    only."""
    HP = _HP_NS
    p = ET.Element(f"{HP}p")
    run = ET.SubElement(p, f"{HP}run")
    t = ET.SubElement(run, f"{HP}t")
    t.text = "앞 부분 "
    br = ET.SubElement(t, f"{HP}lineBreak")
    br.tail = "뒤에 붙어야 하는 내용"
    # New extractor must capture both halves; the old one produced "앞 부분 ".
    full = _paragraph_text(p)
    assert "앞 부분" in full and "뒤에 붙어야 하는 내용" in full
    # And for direct <hp:t> extraction:
    assert "뒤에 붙어야 하는 내용" in _hp_t_text(t)


# ═══════════════════════════════════════════════════════════════════════════
# I3 — trailing marker-only block cleanup
# ═══════════════════════════════════════════════════════════════════════════

_MARKER_ONLY = re.compile(r"^[-○●·\s]+$")


@pytest.mark.parametrize("cell_id", ["tc_2_5_1", "tc_2_6_1", "tc_2_8_1"])
def test_I3_no_trailing_marker_only_blocks_on_single_meaningful_cells(
    real_cells, cell_id,
):
    """For cells whose meaningful content is a single paragraph, no
    trailing marker-only block should survive.  Either ``blocks`` is
    omitted (single-paragraph cells don't store blocks) or, if present,
    its last entry is not marker-only."""
    cell = real_cells.get(cell_id)
    assert cell is not None, f"{cell_id} missing from fixture IR"
    blocks = cell.get("blocks") or []
    if blocks:
        assert not _MARKER_ONLY.match(blocks[-1]["text"]), (
            f"{cell_id} still carries a trailing marker-only block: "
            f"{blocks[-1]!r}"
        )


def test_I3_tc_2_7_1_has_no_trailing_marker_only_block(real_cells):
    """Multi-block cell tc_2_7_1 must also have no marker-only blocks —
    its six real sub-bullets stay."""
    blocks = real_cells["tc_2_7_1"].get("blocks") or []
    for b in blocks:
        assert not _MARKER_ONLY.match(b["text"]), (
            f"tc_2_7_1 block regressed to marker-only shape: {b!r}"
        )


def test_I3_synthetic_trailing_marker_blocks_trimmed():
    """Synthetic XML demonstrating the old failure shape: content line
    followed by three ``"-" / "○" / "-"`` marker-only paragraphs.  The
    extractor must produce only the meaningful block."""
    tc = _make_cell_xml("○ 상용화 대상 제품 설명", "-", "○", "-")
    blocks = _cell_blocks(tc)
    assert len(blocks) == 1
    assert blocks[0]["text"].startswith("○ 상용화")


def test_I3_synthetic_all_marker_only_preserved():
    """Safety guard: a cell whose entire content is marker-only must NOT
    be emptied — we cannot guess the author's intent."""
    tc = _make_cell_xml("-", "○", "·")
    blocks = _cell_blocks(tc)
    assert len(blocks) == 3


# ═══════════════════════════════════════════════════════════════════════════
# I4 — `text` and `blocks` agree semantically
# ═══════════════════════════════════════════════════════════════════════════

def test_I4_flat_text_reflects_all_meaningful_block_content(real_cells):
    """Every surviving block's text must be a substring of the cell's
    flat ``text`` (after trailing-marker-noise cleanup).  This pins the
    invariant that the two views describe the same logical content."""
    cell = real_cells["tc_2_7_1"]
    flat = cell.get("text", "")
    for b in cell.get("blocks") or []:
        # Strip a possible leading marker on the block text so we compare
        # the meaningful portion (the flat text may have minor whitespace
        # joins between blocks).
        body = b["text"].lstrip()
        core = body[2:].strip() if body[:1] in "-○●·" else body
        # Use a shorter probe — the first 20 non-whitespace chars of core.
        probe = re.sub(r"\s+", " ", core)[:20]
        assert probe and probe in re.sub(r"\s+", " ", flat), (
            f"block {b['order']}'s leading content not found in flat text: "
            f"probe={probe!r}"
        )


def test_I4_no_trailing_marker_noise_in_flat_text(real_cells):
    """The flat ``text`` must not end with a marker-only run.  This
    mirrors the block-side cleanup at the flat-text layer so the two
    views stay consistent."""
    for cid in ("tc_2_5_1", "tc_2_6_1", "tc_2_7_1", "tc_2_8_1"):
        text = real_cells[cid].get("text", "")
        # Reuse the exported helper — asking "is the trailing tail
        # marker-only?" is equivalent to asking "would the cleanup have
        # anything left to strip?".
        cleaned = _strip_trailing_marker_noise(text)
        assert cleaned == text, (
            f"{cid} flat text still carries strippable trailing marker "
            f"noise: original={text!r} cleaned={cleaned!r}"
        )


# ═══════════════════════════════════════════════════════════════════════════
# I5 — body hierarchy preserved (1. → 가. → (1) → (가) → bullet)
# ═══════════════════════════════════════════════════════════════════════════

def test_I5_body_chain_h17_h20_p21(real_ir):
    by_id = {u.get("id"): u for u in real_ir.get("units", [])}
    h_17 = by_id.get("h_17")
    h_20 = by_id.get("h_20")
    p_21 = by_id.get("p_21")
    assert h_17 and h_17["$type"] == "heading" and h_17["depth"] == 3
    assert h_20 and h_20["$type"] == "heading" and h_20["depth"] == 4
    assert p_21 and p_21["$type"] == "paragraph"
    assert get_parent_heading_id(h_20, real_ir["units"]) == "h_17"
    assert get_parent_heading_id(p_21, real_ir["units"]) == "h_20"


def test_I5_stub_heading_title_equals_numbering(real_ir):
    """Blank depth-4 stub headings like ``(가)`` carry title == numbering;
    the inspection layer turns that into ``_(제목 미입력)_`` so the form
    structure stays visible."""
    by_id = {u.get("id"): u for u in real_ir.get("units", [])}
    h_20 = by_id.get("h_20")
    assert h_20 is not None
    assert h_20["numbering"] == "(가)"
    assert h_20["title"] == "(가)"


def test_I5_body_paragraph_preserved_prefix_is_dash(real_ir):
    by_id = {u.get("id"): u for u in real_ir.get("units", [])}
    p_21 = by_id.get("p_21")
    assert p_21 is not None
    assert (p_21.get("preserved") or {}).get("prefix") == "- "


# ═══════════════════════════════════════════════════════════════════════════
# I6 — instruction_table_candidate additive hint
# ═══════════════════════════════════════════════════════════════════════════

def test_I6_t52_is_instruction_table_candidate(real_ir):
    """``시장현황 작성요령`` header triggers the additive hint."""
    t52 = next((u for u in real_ir["units"]
                if u.get("$type") == "table" and u.get("id") == "t_52"), None)
    assert t52 is not None
    assert (t52.get("meta") or {}).get("instruction_table_candidate") is True


@pytest.mark.parametrize("table_id", ["t_2", "t_75", "t_85"])
def test_I6_non_instruction_tables_not_flagged(real_ir, table_id):
    """Summary (t_2), SWOT (t_75), and AI-checklist (t_85) must NOT
    carry the hint — the detector is narrow by design."""
    t = next((u for u in real_ir["units"]
              if u.get("$type") == "table" and u.get("id") == table_id), None)
    assert t is not None
    meta = t.get("meta") or {}
    assert not meta.get("instruction_table_candidate"), (
        f"{table_id} must not be flagged as instruction_table_candidate"
    )


def test_I6_hint_is_metadata_only_no_slot_class_effect(real_ir_classified):
    """The hint must not expand the slot_class taxonomy — every cell
    still lands in one of the seven canonical classes."""
    t52 = next((u for u in real_ir_classified["units"]
                if u.get("id") == "t_52"), None)
    assert t52 is not None
    for cell in t52.get("cells", []):
        assert cell.get("slot_class") in {
            "non_fill_target", "short_value_field", "detail_slot",
            "heading_field", "keyword_slot", "instruction_or_example",
            "checklist_or_meta",
        }


def test_I6_instruction_table_blank_cell_classifies_as_instruction(
    real_ir_classified,
):
    """Stage-2 consumer of the hint: a blank cell inside t_52 (the
    fixture's instruction-candidate table) must classify as
    instruction_or_example, not detail_slot.  Blank cells in tables
    WITHOUT the hint are unaffected (pinned below)."""
    by_id = {c["id"]: c
             for u in real_ir_classified["units"]
             if u.get("$type") == "table"
             for c in u.get("cells", []) or []}
    cell = by_id.get("tc_52_0_1")
    assert cell is not None, "tc_52_0_1 missing from classified fixture IR"
    assert cell["slot_class"] == "instruction_or_example", (
        f"tc_52_0_1 regressed: expected instruction_or_example, "
        f"got {cell['slot_class']}"
    )


def test_I6_instruction_gate_does_not_bleed_into_unflagged_tables(
    real_ir_classified,
):
    """Negative guards: the new Stage-2 gate must ONLY affect tables
    whose parent has meta.instruction_table_candidate.  Other blank
    cells keep their prior classification."""
    by_id = {}
    for u in real_ir_classified["units"]:
        if u.get("$type") == "table":
            for c in u.get("cells", []) or []:
                by_id[c["id"]] = c
        else:
            by_id[u["id"]] = u

    # t_85 (AI-checklist) — blank check cells stay detail_slot; the
    # check-only protection is Stage-3 scaffold, not Stage-2 taxonomy.
    for cid in ("tc_85_1_3", "tc_85_1_7", "tc_85_1_9"):
        assert by_id[cid]["slot_class"] == "detail_slot"
    # t_75 (SWOT) — blank body cells stay detail_slot.
    for cid in ("tc_75_1_0", "tc_75_1_1", "tc_75_3_0", "tc_75_3_1"):
        assert by_id[cid]["slot_class"] == "detail_slot"
    # Body paragraphs and stub headings are unaffected.
    assert by_id["p_21"]["slot_class"] == "detail_slot"
    assert by_id["p_23"]["slot_class"] == "detail_slot"
    assert by_id["h_20"]["slot_class"] == "heading_field"
    assert by_id["h_22"]["slot_class"] == "heading_field"
    # Summary-table identity cells still route via label lookup.
    assert by_id["tc_2_1_1"]["slot_class"] == "short_value_field"
    assert by_id["tc_2_2_1"]["slot_class"] == "short_value_field"
    # Summary-table narrative ○ cells still classify as instruction_or_example
    # (unchanged — they never went through the detail_slot branch).
    for cid in ("tc_2_5_1", "tc_2_7_1", "tc_2_8_1"):
        assert by_id[cid]["slot_class"] == "instruction_or_example"


# ═══════════════════════════════════════════════════════════════════════════
# I7 — inspection Markdown usefulness (Stage-1 human-readable contract)
# ═══════════════════════════════════════════════════════════════════════════

def test_I7_before_md_contains_full_extracted_suffixes(before_md):
    """The text recovered from the soft-linebreak fix must appear in
    the human-readable BEFORE.md so a reviewer can spot it without
    opening ``ir_full.json``."""
    assert "핵심 성과지표" in before_md
    assert "요약작성(500자" in before_md
    # The instruction-table caption must also render verbatim.
    assert "시장현황 작성요령" in before_md


def test_I7_before_md_does_not_show_marker_only_artifacts(before_md):
    """The Markdown table cells must not show the old ``<br>-<br>○<br>-``
    visual noise (a direct symptom of pre-cleanup blocks leaking into
    the table render)."""
    # Scan for any "<br>" immediately followed by a marker and then "<br>"
    # or end of cell.  This is a tighter check than a simple substring.
    artifact_re = re.compile(
        r"<br>\s*[-○●·]\s*(?=<br>|\|)"
    )
    matches = artifact_re.findall(before_md)
    assert not matches, (
        f"BEFORE.md regressed with marker-only <br> artifacts: "
        f"first 3 = {matches[:3]}"
    )


def test_I7_before_md_renders_tc_2_7_1_with_sub_bullet_lines(before_md):
    """The multi-block cell must render each meaningful bullet on its
    own visual line inside the Markdown table cell."""
    assert "<br>- 주요내용1" in before_md
    assert "<br>- 주요내용2" in before_md
    assert "(1차년도 주요목표)" in before_md
    assert "(2차년도 주요목표)" in before_md


def test_I7_before_md_renders_title_placeholder_for_stub_headings(before_md):
    """Depth-4 ``(가)`` stubs must render with the ``_(제목 미입력)_``
    marker, not the confusing doubled ``(가) (가)``."""
    assert "(가) (가)" not in before_md
    assert "(가) _(제목 미입력)_" in before_md


# ═══════════════════════════════════════════════════════════════════════════
# Stage-1 baseline self-check (explicit summary for failing CI output)
# ═══════════════════════════════════════════════════════════════════════════

def test_stage1_baseline_summary(real_ir, real_cells, before_md):
    """Succinct aggregate check — if this fails, read the individual I*
    tests above to find which invariant regressed."""
    # Structural counts
    assert len(real_ir.get("units", [])) > 100  # 172 units on fixture
    assert "tc_2_7_1" in real_cells and "tc_2_8_1" in real_cells
    # Content snapshots
    assert "성과지표) 작성(500자 내외)" in (
        real_cells["tc_2_7_1"].get("text", "")
    )
    assert "요약작성(500자 내외)" in (
        real_cells["tc_2_8_1"].get("text", "")
    )
    # Inspection
    assert "<br>- 주요내용1" in before_md
    # Additive hint
    t52_meta = next(
        (u.get("meta") or {} for u in real_ir["units"]
         if u.get("id") == "t_52"),
        {},
    )
    assert t52_meta.get("instruction_table_candidate") is True


# ═══════════════════════════════════════════════════════════════════════════
# I8 — Narrow paragraph-to-heading promotion (Stage 1 boundary)
# ═══════════════════════════════════════════════════════════════════════════
# Two template-specific paragraph shapes are promoted to headings inside
# the IR converter so downstream stages see them as structural anchors:
#
#   - "사업계획서 요약문"           → depth=1 heading (numbering="")
#   - "<1차연도>" / "<2차연도> ..." → depth=3 heading (numbering="")
#
# Promotion is intentionally narrow: exact-match for the prologue title,
# regex-match only for "<{digit}차연도>" angle-bracketed year boundaries.
# Other angle-bracket strings (e.g. "<예시>") and other bare titles must
# remain plain paragraphs.
# ---------------------------------------------------------------------------

def test_I8_synthetic_prologue_title_becomes_depth1_heading():
    from src.ir.converter import _PARA_HEADING_PATTERNS, HwpxToIR  # noqa: F401
    # Verify pattern hits via a direct paragraph-construction probe.
    converter = HwpxToIR()
    # Use the internal _paragraph helper through a tiny synthesised flow:
    unit, _ = converter._paragraph(
        idx=0, pos=0, raw="사업계획서 요약문",
        style_id="0", para_pr="0", char_pr="0",
        prev_level="main",
    )
    assert unit is not None
    out = unit.to_dict()
    assert out["$type"] == "heading"
    assert out["depth"] == 1
    assert out["numbering"] == ""
    assert out["title"] == "사업계획서 요약문"


def test_I8_synthetic_year_boundary_becomes_depth3_heading():
    from src.ir.converter import HwpxToIR
    converter = HwpxToIR()
    for raw in ("<1차연도>", "<2차연도> (해당시 작성)"):
        unit, _ = converter._paragraph(
            idx=0, pos=0, raw=raw,
            style_id="0", para_pr="0", char_pr="0",
            prev_level="main",
        )
        out = unit.to_dict()
        assert out["$type"] == "heading"
        assert out["depth"] == 3
        assert out["numbering"] == ""
        assert out["title"] == raw


def test_I8_synthetic_unrelated_titles_stay_paragraphs():
    """Narrow patterns: only the configured shapes promote."""
    from src.ir.converter import HwpxToIR
    converter = HwpxToIR()
    for raw in (
        "사업계획서 요약 하지만",  # near-miss text
        "<예시>",                 # angle-bracket but not year
        "<a>",                    # short non-Korean angle-bracket
        "<1차>",                  # missing 연도
        "그 외 일반 본문",
    ):
        unit, _ = converter._paragraph(
            idx=0, pos=0, raw=raw,
            style_id="0", para_pr="0", char_pr="0",
            prev_level="main",
        )
        out = unit.to_dict()
        assert out["$type"] == "paragraph", (
            f"raw={raw!r} unexpectedly promoted to heading: {out!r}"
        )


def test_I8_real_prologue_title_is_depth1_heading(real_ir):
    """Real-fixture: ``사업계획서 요약문`` is the document's first unit
    and must appear as a depth-1 heading."""
    units = real_ir.get("units", [])
    by_id = {u.get("id"): u for u in units}
    h0 = by_id.get("h_0")
    assert h0 is not None and h0["$type"] == "heading"
    assert h0["depth"] == 1
    assert h0["title"] == "사업계획서 요약문"
    assert h0["numbering"] == ""


def test_I8_real_t_2_associates_with_prologue_heading(real_ir):
    """t_2 immediately follows the prologue heading and must resolve its
    parent heading to it via get_parent_heading_id."""
    units = real_ir.get("units", [])
    t2 = next(u for u in units if u.get("id") == "t_2")
    assert get_parent_heading_id(t2, units) == "h_0"


def test_I8_real_year_boundaries_are_depth3_headings(real_ir):
    units = real_ir.get("units", [])
    by_id = {u.get("id"): u for u in units}
    h106 = by_id.get("h_106")
    h121 = by_id.get("h_121")
    assert h106 and h106["$type"] == "heading"
    assert h106["depth"] == 3 and h106["title"] == "<1차연도>"
    assert h121 and h121["$type"] == "heading"
    assert h121["depth"] == 3 and h121["title"] == "<2차연도> (해당시 작성)"


def test_I8_real_year_boundary_does_not_re_parent_existing_subsections(
    real_ir,
):
    """``(1)`` headings inside ``다. 추진 계획`` must continue to parent
    UP to ``h_102`` (depth 2), not to the new year-boundary heading
    (depth 3 — same level, sibling not ancestor)."""
    units = real_ir.get("units", [])
    # Pick the ``(1)`` heading whose position immediately follows the
    # year-1 boundary heading (h_106 at position 92).
    candidates = [
        u for u in units
        if u.get("$type") == "heading" and u.get("numbering") == "(1)"
        and u.get("depth") == 3 and u.get("position", 0) > 92
    ]
    assert candidates, "expected at least one (1) heading after <1차연도>"
    first = candidates[0]
    assert get_parent_heading_id(first, units) == "h_102"
