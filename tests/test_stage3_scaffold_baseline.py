"""Stage 3 scaffold baseline — regression guard.

This file is the **single authoritative contract** for Stage 3 (template
scaffold extraction) on the MVP fixture
``uploads/사업계획서_양식.hwpx``.  Every invariant fixed during the
Stage-3 hardening cycle is pinned here so a future agent can regression-
check by running::

    pytest tests/test_stage3_scaffold_baseline.py -v

Before moving to Stage 4 (writing_spec) debugging, these tests must be
green.  If a test here fails, the regression lives in Stage 3 (or
upstream Stage 1).  Do not infer Stage 4 / prompt / LLM problems from a
broken scaffold.

See ``docs/STAGE3_SCAFFOLD_BASELINE.md`` for the narrative.  Test names
carry the invariant number (S3-I1 … S3-I8) matching the doc.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from src.ir.converter import HwpxToIR
from src.pipeline.invariants import InvariantExtractor
from src.pipeline.template_scaffold import (
    TemplateScaffold,
    extract_template_scaffold,
)

_REPO_ROOT = Path(__file__).resolve().parent.parent
_REAL_TEMPLATE = _REPO_ROOT / "uploads" / "사업계획서_양식.hwpx"


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture(scope="module")
def real_scaffold() -> TemplateScaffold:
    """Build the scaffold for the real fixture once per module."""
    if not _REAL_TEMPLATE.exists():
        pytest.skip(f"real template not present: {_REAL_TEMPLATE}")
    ir = HwpxToIR().convert(str(_REAL_TEMPLATE))
    InvariantExtractor.extract(ir, "stage3_baseline")
    return extract_template_scaffold(ir)


# ═══════════════════════════════════════════════════════════════════════════
# S3-I1 — Zone count and identity
# ═══════════════════════════════════════════════════════════════════════════

def test_S3_I1_zones_count(real_scaffold):
    """Three zones: prologue + two numbered depth-1 sections."""
    assert len(real_scaffold.zones) == 3


def test_S3_I1_zone_ids_in_document_order(real_scaffold):
    ids = [z.zone_id for z in real_scaffold.zones]
    assert ids == [
        "zone_사업계획서 요약문",
        "zone_1",
        "zone_2",
    ]


def test_S3_I1_zone_titles_in_document_order(real_scaffold):
    titles = [z.title for z in real_scaffold.zones]
    assert titles == [
        "사업계획서 요약문",
        "상용화 대상 제품·서비스 개요",
        "추진 전략 및 계획",
    ]


# ═══════════════════════════════════════════════════════════════════════════
# S3-I2 — t_2 is associated with the prologue zone
# ═══════════════════════════════════════════════════════════════════════════

def test_S3_I2_t_2_is_summary_table(real_scaffold):
    spec = real_scaffold.get_table("t_2")
    assert spec is not None
    assert spec.table_type == "summary_table"


def test_S3_I2_t_2_lives_in_prologue_zone(real_scaffold):
    spec = real_scaffold.get_table("t_2")
    assert spec is not None
    assert spec.zone_id == "zone_사업계획서 요약문"


# ═══════════════════════════════════════════════════════════════════════════
# S3-I3 — t_52 preserves instruction_table_candidate meta
# ═══════════════════════════════════════════════════════════════════════════

def test_S3_I3_t_52_remains_small_table(real_scaffold):
    """Do NOT introduce ``table_type == 'instruction_table'``: the
    additive meta hint is the contract, not a new type label."""
    spec = real_scaffold.get_table("t_52")
    assert spec is not None
    assert spec.table_type == "small_table"


def test_S3_I3_t_52_meta_carries_instruction_hint(real_scaffold):
    spec = real_scaffold.get_table("t_52")
    assert spec is not None
    assert spec.meta is not None
    assert spec.meta.get("instruction_table_candidate") is True


def test_S3_I3_no_table_type_is_instruction_table(real_scaffold):
    """Catch any future agent who tries to introduce a new table_type
    instead of using the additive meta channel."""
    for t in real_scaffold.tables:
        assert t.table_type != "instruction_table", (
            f"{t.table_id} regressed to table_type=instruction_table — "
            "use TableSpec.meta.instruction_table_candidate instead."
        )


# ═══════════════════════════════════════════════════════════════════════════
# S3-I4 — t_75 SWOT table
# ═══════════════════════════════════════════════════════════════════════════

def test_S3_I4_t_75_is_swot_table(real_scaffold):
    spec = real_scaffold.get_table("t_75")
    assert spec is not None
    assert spec.table_type == "swot_table"


def test_S3_I4_t_75_no_check_only_cells(real_scaffold):
    """SWOT body cells are author_manual at Stage 4 — they must NOT
    be flagged as check-only at Stage 3."""
    spec = real_scaffold.get_table("t_75")
    assert spec is not None
    assert all(not f.is_check_only for f in spec.fields)


# ═══════════════════════════════════════════════════════════════════════════
# S3-I5 — t_85 data_table with 12 check-only cells
# ═══════════════════════════════════════════════════════════════════════════

def test_S3_I5_t_85_is_data_table(real_scaffold):
    spec = real_scaffold.get_table("t_85")
    assert spec is not None
    assert spec.table_type == "data_table"


def test_S3_I5_t_85_has_exactly_12_check_only_cells(real_scaffold):
    """The (label | ☐) pair pattern across rows 1–4 yields 12 check-only
    cells.  This is the structural hint Stage 4 reads to SKIP them."""
    spec = real_scaffold.get_table("t_85")
    assert spec is not None
    n = sum(1 for f in spec.fields if f.is_check_only)
    assert n == 12, f"expected 12 check-only cells, got {n}"


# ═══════════════════════════════════════════════════════════════════════════
# S3-I6 — Guidance index has zero orphans
# ═══════════════════════════════════════════════════════════════════════════

def test_S3_I6_guidance_index_has_no_orphans(real_scaffold):
    orphans = [g for g in real_scaffold.guidance
               if not (g.target_heading_id or "").strip()]
    assert orphans == [], (
        f"{len(orphans)} ※ note(s) without a target heading: "
        f"{[g.unit_id for g in orphans]}"
    )


def test_S3_I6_guidance_count_matches_real_fixture_baseline(real_scaffold):
    """26 ※ notes on the MVP fixture."""
    assert len(real_scaffold.guidance) == 26


# ═══════════════════════════════════════════════════════════════════════════
# S3-I7 — Year-boundary headings are anchors, not parents
# ═══════════════════════════════════════════════════════════════════════════
# Stage 1 promotes ``<1차연도>`` and ``<2차연도> (해당시 작성)`` to
# depth-3 headings.  Stage 3 must expose them as SectionSpec entries
# parented at ``다. 추진 계획`` (h_102), and the following ``(1)/(2)``
# headings (also depth 3) must continue to parent at h_102 — same
# level, sibling not ancestor.  Year scoping is a downstream
# position-range concern, not an ancestor edge.
# ---------------------------------------------------------------------------

def test_S3_I7_year1_boundary_section_exists(real_scaffold):
    sec = real_scaffold.get_section("h_106")
    assert sec is not None
    assert sec.depth == 3
    assert sec.title == "<1차연도>"
    assert sec.numbering == ""
    assert sec.parent_heading_id == "h_102"


def test_S3_I7_year2_boundary_section_exists(real_scaffold):
    sec = real_scaffold.get_section("h_121")
    assert sec is not None
    assert sec.depth == 3
    assert sec.title == "<2차연도> (해당시 작성)"
    assert sec.numbering == ""
    assert sec.parent_heading_id == "h_102"


@pytest.mark.parametrize("section_id", ["h_107", "h_114", "h_122", "h_129"])
def test_S3_I7_paren_sections_under_propose_plan_keep_h102_as_parent(
    real_scaffold, section_id,
):
    """``(1)/(2)`` headings inside ``다. 추진 계획`` must continue to
    parent at ``h_102``, not at the year-boundary heading.  Year labels
    are boundary anchors, not ancestors."""
    sec = real_scaffold.get_section(section_id)
    assert sec is not None
    assert sec.depth == 3
    assert sec.parent_heading_id == "h_102", (
        f"{section_id} regressed to parent={sec.parent_heading_id!r}; "
        "year labels must remain siblings, not ancestors."
    )


# ═══════════════════════════════════════════════════════════════════════════
# S3-I8 — Section count reflects the current baseline
# ═══════════════════════════════════════════════════════════════════════════

def test_S3_I8_total_section_count(real_scaffold):
    """80 sections on the MVP fixture (77 pre-fix + 1 prologue + 2 year
    boundaries).  Pinned exactly so a future template change can't
    silently shift the structure."""
    assert len(real_scaffold.sections) == 80


def test_S3_I8_table_count_unchanged(real_scaffold):
    """5 tables on the MVP fixture, distributed exactly as documented."""
    assert len(real_scaffold.tables) == 5
    types = sorted(t.table_type for t in real_scaffold.tables)
    assert types == [
        "data_table", "small_table", "small_table",
        "summary_table", "swot_table",
    ]


# ═══════════════════════════════════════════════════════════════════════════
# Stage-3 baseline self-check (fast aggregate signal)
# ═══════════════════════════════════════════════════════════════════════════

def test_S3_baseline_summary(real_scaffold):
    """Succinct aggregate check — if this fails, look at the individual
    S3-I* tests above to find which invariant regressed."""
    # Counts
    assert len(real_scaffold.zones) == 3
    assert len(real_scaffold.sections) == 80
    assert len(real_scaffold.guidance) == 26
    assert len(real_scaffold.tables) == 5
    # Tables
    tables_by_id = {t.table_id: t for t in real_scaffold.tables}
    assert tables_by_id["t_2"].table_type == "summary_table"
    assert tables_by_id["t_2"].zone_id == "zone_사업계획서 요약문"
    assert tables_by_id["t_52"].table_type == "small_table"
    assert (tables_by_id["t_52"].meta or {}).get(
        "instruction_table_candidate"
    ) is True
    assert tables_by_id["t_75"].table_type == "swot_table"
    assert tables_by_id["t_85"].table_type == "data_table"
    assert sum(
        1 for f in tables_by_id["t_85"].fields if f.is_check_only
    ) == 12
    # Year boundaries: anchors, not parents
    h106 = real_scaffold.get_section("h_106")
    assert h106 and h106.parent_heading_id == "h_102"
    h107 = real_scaffold.get_section("h_107")
    assert h107 and h107.parent_heading_id == "h_102"
