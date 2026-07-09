"""Stage 4 WritingSpec baseline — regression guard.

This file is the **single authoritative contract** for Stage 4
(``build_writing_spec``) on the MVP fixture
``uploads/사업계획서_양식.hwpx``.  Every routing decision documented in
``docs/STAGE4_WRITING_SPEC_BASELINE.md`` is pinned here so a future
agent can regression-check by running::

    pytest tests/test_stage4_writing_spec_baseline.py -v

Before moving to Stage 5+ (section storyboard, prompt, LLM, …) these
tests must be green.  If a test here fails, the regression lives at
Stage 4 (or its upstream baselines).  Do not infer prompt or LLM
problems from a broken Stage-4 routing.

Test names carry the invariant number (S4-I1 … S4-I9) matching the doc.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from pathlib import Path

import pytest

from src.ir.converter import HwpxToIR
from src.ir.utils import get_parent_heading_id
from src.pipeline.context_assembly import (
    assemble_slot_context,
    build_context_assets,
)
from src.pipeline.invariants import InvariantExtractor
from src.pipeline.project_brief import extract_project_brief
from src.pipeline.template_scaffold import extract_template_scaffold
from src.pipeline.writing_spec import (
    AUTHOR_MANUAL,
    DIRECT_FILL,
    LLM_GENERATE,
    SKIP,
    TEMPLATE_FILL,
    WritingSpec,
    build_writing_spec,
)

_REPO_ROOT = Path(__file__).resolve().parent.parent
_REAL_TEMPLATE = _REPO_ROOT / "uploads" / "sample_real_template.hwpx"

# Mirrors the MVP background text used by the documented baseline.  Pinned
# here so the brief extracted by Stage L2 stays deterministic across runs.
_DEFAULT_BG = (
    "당사는 지앤티솔루션으로, AI 기반 문서 작성 도구인 AIDA"
    "(AI powered Document Assistant)의 상용화를 제안하고자 합니다. "
    "핵심 기술은 LLM, MLOps, RAG, IR입니다."
)

# The real fixture lives under uploads/사업계획서_양식.hwpx.
_REAL_FIXTURE = _REPO_ROOT / "uploads" / "사업계획서_양식.hwpx"


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture(scope="module")
def specs_by_id() -> dict[str, WritingSpec]:
    """Build a WritingSpec for every classifiable IR unit on the MVP
    fixture.  Skips when the fixture file is missing."""
    if not _REAL_FIXTURE.exists():
        pytest.skip(f"real template not present: {_REAL_FIXTURE}")
    ir = HwpxToIR().convert(str(_REAL_FIXTURE))
    InvariantExtractor.extract(ir, "stage4_baseline")
    scaffold = extract_template_scaffold(ir)
    brief = extract_project_brief(_DEFAULT_BG)
    assets = build_context_assets(brief, "", _DEFAULT_BG, ir)
    units = ir.get("units", []) or []

    out: dict[str, WritingSpec] = {}
    for u in units:
        utype = u.get("$type", "")
        if utype == "table":
            for c in u.get("cells", []) or []:
                hid = get_parent_heading_id(c, units) or ""
                ctx = assemble_slot_context(c, assets, parent_heading_title="")
                out[c["id"]] = build_writing_spec(
                    c, ctx, scaffold, brief, heading_id=hid,
                )
        elif utype in ("paragraph", "heading"):
            hid = get_parent_heading_id(u, units) or ""
            ctx = assemble_slot_context(u, assets, parent_heading_title="")
            out[u["id"]] = build_writing_spec(
                u, ctx, scaffold, brief, heading_id=hid,
            )
    return out


@pytest.fixture(scope="module")
def fill_histogram(specs_by_id) -> Counter:
    return Counter(s.fill_mode for s in specs_by_id.values())


@pytest.fixture(scope="module")
def per_table_histogram(specs_by_id) -> dict[str, Counter]:
    """Count fill_mode occurrences per table for the table_cell specs."""
    g: dict[str, Counter] = defaultdict(Counter)
    for uid, spec in specs_by_id.items():
        if uid.startswith("tc_"):
            # tc_<table_idx>_<row>_<col> — table_id is "t_<table_idx>".
            tid = "t_" + uid.split("_")[1]
            g[tid][spec.fill_mode] += 1
    return dict(g)


# ═══════════════════════════════════════════════════════════════════════════
# S4-I1 — Total WritingSpec count
# ═══════════════════════════════════════════════════════════════════════════

def test_S4_I1_total_writing_spec_count(specs_by_id):
    """One WritingSpec per IR unit (paragraphs + headings + flattened
    table cells).  Equal to the Stage-2 classified-unit count."""
    assert len(specs_by_id) == 233


# ═══════════════════════════════════════════════════════════════════════════
# S4-I2 — fill_mode distribution
# ═══════════════════════════════════════════════════════════════════════════

def test_S4_I2_fill_mode_skip_count(fill_histogram):
    assert fill_histogram[SKIP] == 125


def test_S4_I2_fill_mode_llm_generate_count(fill_histogram):
    assert fill_histogram[LLM_GENERATE] == 99


def test_S4_I2_fill_mode_author_manual_count(fill_histogram):
    assert fill_histogram[AUTHOR_MANUAL] == 4


def test_S4_I2_fill_mode_template_fill_count(fill_histogram):
    assert fill_histogram[TEMPLATE_FILL] == 3


def test_S4_I2_fill_mode_direct_fill_count(fill_histogram):
    assert fill_histogram[DIRECT_FILL] == 2


def test_S4_I2_fill_mode_distribution_complete(fill_histogram):
    """No fill_mode appears outside the documented five values."""
    assert set(fill_histogram.keys()) == {
        SKIP, LLM_GENERATE, AUTHOR_MANUAL, TEMPLATE_FILL, DIRECT_FILL,
    }


# ═══════════════════════════════════════════════════════════════════════════
# S4-I3 — Summary table t_2 distribution
# ═══════════════════════════════════════════════════════════════════════════

def test_S4_I3_t_2_distribution(per_table_histogram):
    """t_2 (summary table): 2 direct_fill + 3 template_fill + 4
    llm_generate + 20 skip = 29 cells."""
    counts = per_table_histogram.get("t_2", Counter())
    assert counts == Counter({
        SKIP: 20,
        LLM_GENERATE: 4,
        TEMPLATE_FILL: 3,
        DIRECT_FILL: 2,
    })


def test_S4_I3_t_2_identity_cells_route_to_direct_fill(specs_by_id):
    """신청사업명 / 주관기관 identity blanks become direct_fill from
    the project brief."""
    assert specs_by_id["tc_2_1_1"].fill_mode == DIRECT_FILL
    assert specs_by_id["tc_2_2_1"].fill_mode == DIRECT_FILL


def test_S4_I3_t_2_narrative_cells_route_to_llm_generate(specs_by_id):
    """Three ``○``-prefixed narrative cells in the summary table route
    to the LLM regardless of guidance availability."""
    for uid in ("tc_2_5_1", "tc_2_7_1", "tc_2_8_1"):
        assert specs_by_id[uid].fill_mode == LLM_GENERATE, uid


# ═══════════════════════════════════════════════════════════════════════════
# S4-I4 — Instruction table t_52 (all skip, no writing targets)
# ═══════════════════════════════════════════════════════════════════════════

def test_S4_I4_t_52_all_cells_skip(per_table_histogram):
    counts = per_table_histogram.get("t_52", Counter())
    assert counts == Counter({SKIP: 3})


def test_S4_I4_t_52_blank_cell_did_not_become_writing_target(specs_by_id):
    """tc_52_0_1 used to be detail_slot; the Stage-1 → Stage-2 metadata
    gate flips it to instruction_or_example, then Stage 4 SKIPs it.
    No writing target may be created in this instruction-only table."""
    assert specs_by_id["tc_52_0_1"].fill_mode == SKIP
    assert specs_by_id["tc_52_1_0"].fill_mode == SKIP


# ═══════════════════════════════════════════════════════════════════════════
# S4-I5 — SWOT table t_75
# ═══════════════════════════════════════════════════════════════════════════

def test_S4_I5_t_75_distribution(per_table_histogram):
    """4 author_manual content cells + 4 skip label cells = 8 cells."""
    counts = per_table_histogram.get("t_75", Counter())
    assert counts == Counter({SKIP: 4, AUTHOR_MANUAL: 4})


@pytest.mark.parametrize(
    "uid", ["tc_75_1_0", "tc_75_1_1", "tc_75_3_0", "tc_75_3_1"],
)
def test_S4_I5_swot_body_cells_route_to_author_manual(specs_by_id, uid):
    assert specs_by_id[uid].fill_mode == AUTHOR_MANUAL


@pytest.mark.parametrize(
    "uid", ["tc_75_0_0", "tc_75_0_1", "tc_75_2_0", "tc_75_2_1"],
)
def test_S4_I5_swot_label_cells_skip(specs_by_id, uid):
    """Strength / Weakness / Threat / Opportunity quadrant labels."""
    assert specs_by_id[uid].fill_mode == SKIP


# ═══════════════════════════════════════════════════════════════════════════
# S4-I6 — Check-only data table t_85
# ═══════════════════════════════════════════════════════════════════════════

def test_S4_I6_t_85_all_cells_skip(per_table_histogram):
    counts = per_table_histogram.get("t_85", Counter())
    assert counts == Counter({SKIP: 40})


@pytest.mark.parametrize(
    "uid", ["tc_85_1_3", "tc_85_1_7", "tc_85_1_9"],
)
def test_S4_I6_check_only_cells_skip(specs_by_id, uid):
    """Blank check-only cells (label | ☐ pair pattern) SKIP via the
    early scaffold-driven gate inside build_writing_spec."""
    assert specs_by_id[uid].fill_mode == SKIP
    assert "check-only" in (specs_by_id[uid].skip_reason or "").lower()


def test_S4_I6_already_checked_cells_skip(specs_by_id):
    """Cells whose text already contains '✓' (already-marked) SKIP via
    the regular non_fill_target route."""
    assert specs_by_id["tc_85_1_5"].fill_mode == SKIP


# ═══════════════════════════════════════════════════════════════════════════
# S4-I7 — Stub headings (all heading_field → llm_generate)
# ═══════════════════════════════════════════════════════════════════════════

def test_S4_I7_all_stub_headings_route_to_llm_generate(specs_by_id):
    """Every depth-4 (가)/(나)/(다) stub heading and bare-numbered
    (1)/(2) headings under 추진 계획 must end up llm_generate."""
    stubs = [
        s for uid, s in specs_by_id.items()
        if uid.startswith("h_") and s.slot_class == "heading_field"
    ]
    assert len(stubs) == 50, f"expected 50 stub headings, got {len(stubs)}"
    assert all(s.fill_mode == LLM_GENERATE for s in stubs)


def test_S4_I7_stub_headings_have_guidance(specs_by_id):
    """All 50 stub headings inherit guidance via the ancestor walk —
    none should be unguided after the Stage-1 prologue/year fixes."""
    stubs = [
        s for uid, s in specs_by_id.items()
        if uid.startswith("h_") and s.slot_class == "heading_field"
    ]
    guided = [s for s in stubs if len(s.guidance_notes) > 0]
    assert len(guided) == 50, (
        f"{50 - len(guided)} stub heading(s) regressed to guidance=0"
    )


# ═══════════════════════════════════════════════════════════════════════════
# S4-I8 — llm_generate specs carry guidance
# ═══════════════════════════════════════════════════════════════════════════

def test_S4_I8_majority_of_llm_generate_specs_have_guidance(specs_by_id):
    """Of the 99 llm_generate specs, 95 must carry at least one guidance
    note.  The four guidance-less ones are the summary-table narrative
    cells (tc_2_5_1, tc_2_7_1, tc_2_8_1) plus the keyword cells —
    documented exceptions, not bugs."""
    llm = [s for s in specs_by_id.values() if s.fill_mode == LLM_GENERATE]
    assert len(llm) == 99
    guided = sum(1 for s in llm if s.guidance_notes)
    assert guided == 95, f"expected 95 guided LLM specs, got {guided}"


def test_S4_I8_summary_narrative_cells_documented_unguided(specs_by_id):
    """Pin the documented summary-narrative exception: tc_2_5_1 /
    tc_2_7_1 / tc_2_8_1 have no guidance attached at this layer.  Their
    LLM_GENERATE routing is justified by the dedicated summary-narrative
    branch in build_writing_spec, not by the generic guidance gate."""
    for uid in ("tc_2_5_1", "tc_2_7_1", "tc_2_8_1"):
        s = specs_by_id[uid]
        assert s.fill_mode == LLM_GENERATE
        assert len(s.guidance_notes) == 0


# ═══════════════════════════════════════════════════════════════════════════
# S4-I9 — Year-boundary anchors are inert
# ═══════════════════════════════════════════════════════════════════════════

@pytest.mark.parametrize("uid", ["h_106", "h_121"])
def test_S4_I9_year_boundary_headings_skip(specs_by_id, uid):
    """``<1차연도>`` and ``<2차연도> (해당시 작성)`` route to SKIP at
    Stage 4: they are non_fill_target headings (title ≠ numbering, both
    non-empty) and Stage 4 has no special branch for year boundaries."""
    s = specs_by_id[uid]
    assert s.fill_mode == SKIP
    assert s.slot_class == "non_fill_target"


@pytest.mark.parametrize(
    "uid", ["h_107", "h_108", "p_109", "h_122", "h_123", "p_124"],
)
def test_S4_I9_year_boundary_does_not_break_child_routing(
    specs_by_id, uid,
):
    """``(1)/(가)/-`` writing targets that follow the year boundaries
    must continue to route normally (llm_generate with inherited
    guidance).  The year-boundary heading must be transparent."""
    s = specs_by_id[uid]
    assert s.fill_mode == LLM_GENERATE
    assert len(s.guidance_notes) >= 1


# ═══════════════════════════════════════════════════════════════════════════
# Stage-4 baseline self-check
# ═══════════════════════════════════════════════════════════════════════════

def test_S4_baseline_summary(specs_by_id, fill_histogram, per_table_histogram):
    """Aggregate check — failing this means at least one S4-I* invariant
    regressed.  Use the individual numbered tests to localise."""
    assert len(specs_by_id) == 233
    assert dict(fill_histogram) == {
        SKIP: 125,
        LLM_GENERATE: 99,
        AUTHOR_MANUAL: 4,
        TEMPLATE_FILL: 3,
        DIRECT_FILL: 2,
    }
    # Per-table summary
    assert per_table_histogram["t_2"][DIRECT_FILL] == 2
    assert per_table_histogram["t_2"][TEMPLATE_FILL] == 3
    assert per_table_histogram["t_2"][LLM_GENERATE] == 4
    assert per_table_histogram["t_52"][SKIP] == 3
    assert per_table_histogram["t_75"][AUTHOR_MANUAL] == 4
    assert per_table_histogram["t_85"][SKIP] == 40
    # Year-boundary integrity
    assert specs_by_id["h_106"].fill_mode == SKIP
    assert specs_by_id["h_121"].fill_mode == SKIP
    assert specs_by_id["h_107"].fill_mode == LLM_GENERATE
    assert specs_by_id["h_122"].fill_mode == LLM_GENERATE
