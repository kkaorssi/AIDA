"""Stage 5 Prompt-construction baseline — regression guard.

This file is the **single authoritative contract** for Stage 5
(``build_draft_prompt`` invoked from ``DocumentEditor.stream_draft``)
on the MVP fixture ``uploads/사업계획서_양식.hwpx``.

Every block-composition, gating, and field-type behavior documented in
``docs/STAGE5_PROMPT_BASELINE.md`` is pinned here so a future agent can
regression-check by running::

    pytest tests/test_stage5_prompt_baseline.py -v

Before moving to Stage 6+ (LLM call, normalize, review, reconstruction)
these tests must be green.  If a test here fails, the regression lives
at Stage 5 (the prompt builder + the storyboard / guidance / brief
blocks it consumes) **or its upstream baselines**.  Do not infer LLM /
review problems from a broken Stage-5 prompt.

Test names carry the invariant number (S5-I1 … S5-I10) matching the
doc.  No LLM is called — prompts are built deterministically using the
same path as ``stream_draft`` (with empty Stage-L2 RAG context, which
is documented as the inspection-mode limitation in the baseline doc).
"""

from __future__ import annotations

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
from src.pipeline.prompt_builder import (
    build_draft_prompt,
    format_already_covered_block,
    format_guidance_block,
)
from src.pipeline.section_planner import (
    build_section_storyboard,
    format_section_role_block,
)
from src.pipeline.template_scaffold import extract_template_scaffold
from src.pipeline.writing_spec import (
    AUTHOR_MANUAL,
    DIRECT_FILL,
    LLM_GENERATE,
    SKIP,
    TEMPLATE_FILL,
    build_writing_spec,
)
from src.pipeline.editor import _collect_draft_units

_REPO_ROOT = Path(__file__).resolve().parent.parent
_REAL_FIXTURE = _REPO_ROOT / "uploads" / "사업계획서_양식.hwpx"

# Mirrors the MVP background text used by Stage 4 baseline.  Pinned so the
# extracted brief and downstream prompt are deterministic across runs.
_DEFAULT_BG = (
    "당사는 지앤티솔루션으로, AI 기반 문서 작성 도구인 AIDA"
    "(AI powered Document Assistant)의 상용화를 제안하고자 합니다. "
    "핵심 기술은 LLM, MLOps, RAG, IR입니다."
)

# Sentinel substrings that mark each block of the user message.  Centralised
# so a future template-prompt edit changes them in one place.
_BRIEF_HEADER = "## Project Brief (extracted facts)"
_TARGET_HEADER = "## Target section to fill"
_GUIDANCE_HEADER = "## Form guidance (※ notes from the template)"
_LOCAL_MARKER_FRAGMENT = "is ONE entry in a"
_HEADING_FIELD_CONSTRAINT = "## Field-type constraint: section heading"

# Year-scope sentinels that must NEVER appear in any prompt at this layer
# — see S5-I10 (year-boundary inertness).  These cover both the
# template's year boundary literal and the storyboard's year-scope tags.
_YEAR_LITERAL_FRAGMENTS: tuple[str, ...] = (
    "1차연도",
    "2차연도",
    "<1차",
    "<2차",
    "year_1_scope",
    "year_2_scope",
    "foundation, initial development",
    "expansion, scaling, market growth",
)


# ---------------------------------------------------------------------------
# Module-scope fixture — build all Stage-5 prompts once for the MVP fixture.
# ---------------------------------------------------------------------------

def _editor_parent_heading_id(unit: dict, units: list[dict]) -> str | None:
    """Mirror ``DocumentEditor._get_parent_heading_id`` — table cells
    resolve through their parent table because cells lack ``position``.
    """
    if unit.get("$type") == "table_cell":
        tid = unit.get("table_id")
        parent_table = next((u for u in units if u.get("id") == tid), None)
        if parent_table is None:
            return None
        return get_parent_heading_id(parent_table, units)
    return get_parent_heading_id(unit, units)


@pytest.fixture(scope="module")
def baseline_bundle() -> dict:
    """Build one (specs_by_id, prompts_by_id, fill_modes_by_id) bundle.

    Mirrors ``DocumentEditor.stream_draft``'s prompt path exactly:
      - Stage-1 IR + Stage-2 classification + Stage-3 scaffold
      - Stage-4 ``build_writing_spec`` per unit
      - For ``LLM_GENERATE`` specs only, ``build_draft_prompt`` with
        the same brief / role / guidance / already-covered blocks.
    Vector-store RAG context is empty here (documented limitation).
    """
    if not _REAL_FIXTURE.exists():
        pytest.skip(f"real template not present: {_REAL_FIXTURE}")
    ir = HwpxToIR().convert(str(_REAL_FIXTURE))
    InvariantExtractor.extract(ir, "stage5_baseline")

    scaffold = extract_template_scaffold(ir)
    brief = extract_project_brief(_DEFAULT_BG)
    assets = build_context_assets(brief, "", _DEFAULT_BG, ir)

    units = ir.get("units", []) or []
    editable = _collect_draft_units(units)
    storyboard = build_section_storyboard(editable, ir)

    fill_modes_by_id: dict[str, str] = {}
    prompts_by_id: dict[str, dict] = {}

    def _process(unit: dict) -> None:
        hid = _editor_parent_heading_id(unit, units) or ""
        ctx = assemble_slot_context(unit, assets, parent_heading_title="")
        spec = build_writing_spec(unit, ctx, scaffold, brief, heading_id=hid)
        uid = unit.get("id", "")
        fill_modes_by_id[uid] = spec.fill_mode

        if spec.fill_mode != LLM_GENERATE:
            return

        # Resolve parent heading title (mirror editor.stream_draft).
        parent_heading_title = ""
        ph = next((u for u in units if u.get("id") == hid), None)
        if ph is None and hid:
            for top in units:
                if top.get("$type") != "table":
                    continue
                for c in top.get("cells", []) or []:
                    if c.get("id") == hid:
                        ph = c
                        break
                if ph is not None:
                    break
        if ph and ph.get("$type") == "heading":
            parent_heading_title = ph.get("title") or ""

        # Inject parent table into context_units for table cells so the
        # prompt builder can see sibling labels.  Vector-store context
        # is intentionally empty (inspection mode).
        context_units: list[dict] = []
        if unit.get("$type") == "table_cell":
            tid = unit.get("table_id", "")
            parent_table = next(
                (u for u in units if u.get("id") == tid), None,
            )
            if parent_table is not None:
                context_units = [parent_table]

        unit_role = storyboard.get(uid)
        role_block = format_section_role_block(unit_role)
        g_block = format_guidance_block(spec.guidance_notes)
        covered_block = format_already_covered_block([])

        msgs = build_draft_prompt(
            unit, context_units, "", _DEFAULT_BG,
            parent_heading_title=parent_heading_title,
            field_type=spec.field_type,
            section_role_block=role_block,
            brief_block=assets.brief_prompt_block,
            guidance_block=g_block,
            already_covered_block=covered_block,
        )

        prompts_by_id[uid] = {
            "unit_id": uid,
            "unit_type": unit.get("$type", ""),
            "fill_mode": spec.fill_mode,
            "field_type": spec.field_type,
            "guidance_count": len(spec.guidance_notes),
            "preserved_prefix": (
                (unit.get("preserved") or {}).get("prefix") or ""
            ),
            "table_id": (
                unit.get("table_id", "") if unit.get("$type") == "table_cell"
                else ""
            ),
            "system_message": msgs[0]["content"],
            "user_message": msgs[1]["content"],
        }

    for u in units:
        utype = u.get("$type", "")
        if utype == "table":
            for c in u.get("cells", []) or []:
                _process(c)
        elif utype in ("paragraph", "heading"):
            _process(u)

    return {
        "fill_modes_by_id": fill_modes_by_id,
        "prompts_by_id": prompts_by_id,
    }


@pytest.fixture(scope="module")
def prompts_by_id(baseline_bundle) -> dict[str, dict]:
    return baseline_bundle["prompts_by_id"]


@pytest.fixture(scope="module")
def fill_modes_by_id(baseline_bundle) -> dict[str, str]:
    return baseline_bundle["fill_modes_by_id"]


# ═══════════════════════════════════════════════════════════════════════════
# S5-I1 — Total prompt count
# ═══════════════════════════════════════════════════════════════════════════

def test_S5_I1_total_prompts(prompts_by_id):
    """Total prompts produced equals the Stage-4 ``LLM_GENERATE`` count
    (S4-I2: 99).  One prompt per LLM-routed writing spec."""
    assert len(prompts_by_id) == 99


# ═══════════════════════════════════════════════════════════════════════════
# S5-I2 — Only llm_generate specs produce prompts
# ═══════════════════════════════════════════════════════════════════════════

def test_S5_I2_only_llm_generate_produces_prompts(prompts_by_id, fill_modes_by_id):
    """Every prompt's underlying spec is ``LLM_GENERATE``.  No spec from
    the other four fill modes (skip / direct_fill / template_fill /
    author_manual) produces a prompt."""
    # Forward direction: every prompt corresponds to an LLM_GENERATE spec.
    for uid in prompts_by_id:
        assert fill_modes_by_id[uid] == LLM_GENERATE, (
            f"prompt {uid} has fill_mode {fill_modes_by_id[uid]!r} "
            f"but was emitted to the Stage-5 prompt path"
        )
    # Reverse direction: every LLM_GENERATE spec produced exactly one prompt.
    llm_uids = {uid for uid, fm in fill_modes_by_id.items() if fm == LLM_GENERATE}
    assert set(prompts_by_id.keys()) == llm_uids


@pytest.mark.parametrize("excluded_mode", [SKIP, DIRECT_FILL, TEMPLATE_FILL, AUTHOR_MANUAL])
def test_S5_I2_non_llm_modes_produce_no_prompt(
    prompts_by_id, fill_modes_by_id, excluded_mode,
):
    """No spec routed to ``skip`` / ``direct_fill`` / ``template_fill`` /
    ``author_manual`` may appear in the prompt set."""
    excluded = {uid for uid, fm in fill_modes_by_id.items() if fm == excluded_mode}
    assert excluded, f"sanity: at least one {excluded_mode} spec should exist"
    for uid in excluded:
        assert uid not in prompts_by_id


# ═══════════════════════════════════════════════════════════════════════════
# S5-I3 — Instruction table t_52 produces zero prompts
# ═══════════════════════════════════════════════════════════════════════════

def test_S5_I3_t_52_zero_prompts(prompts_by_id):
    """The Stage-1 → Stage-2 instruction-table metadata gate flips every
    blank cell in ``t_52`` to ``instruction_or_example`` (Stage 2) and
    SKIP at Stage 4.  Stage 5 must therefore emit zero prompts for any
    cell whose ``table_id == 't_52'``."""
    t_52_prompts = [
        r for r in prompts_by_id.values() if r["table_id"] == "t_52"
    ]
    assert t_52_prompts == []


# ═══════════════════════════════════════════════════════════════════════════
# S5-I4 — SWOT table t_75 produces zero prompts
# ═══════════════════════════════════════════════════════════════════════════

def test_S5_I4_t_75_zero_prompts(prompts_by_id):
    """SWOT body cells are routed to ``author_manual`` at Stage 4
    (S4-I5).  Stage 5 must not build any prompt for ``t_75`` cells."""
    t_75_prompts = [
        r for r in prompts_by_id.values() if r["table_id"] == "t_75"
    ]
    assert t_75_prompts == []


# ═══════════════════════════════════════════════════════════════════════════
# S5-I5 — Check-only data table t_85 produces zero prompts
# ═══════════════════════════════════════════════════════════════════════════

def test_S5_I5_t_85_zero_prompts(prompts_by_id):
    """All 40 cells of ``t_85`` SKIP at Stage 4 (S4-I6 — 12 check-only
    cells via the structural gate, 28 label / pre-marked cells via
    ``non_fill_target``).  Stage 5 must emit zero prompts for ``t_85``."""
    t_85_prompts = [
        r for r in prompts_by_id.values() if r["table_id"] == "t_85"
    ]
    assert t_85_prompts == []


# ═══════════════════════════════════════════════════════════════════════════
# S5-I6 — Every prompt carries the Project Brief and Target section blocks
# ═══════════════════════════════════════════════════════════════════════════

def test_S5_I6_every_prompt_has_brief_block(prompts_by_id):
    """``brief_block`` (the structured ProjectBrief facts) is the
    primary fact source for the LLM and must appear in every prompt's
    user message — even when a guidance block is absent."""
    for uid, r in prompts_by_id.items():
        assert _BRIEF_HEADER in r["user_message"], (
            f"prompt {uid} missing the Project Brief block"
        )


def test_S5_I6_every_prompt_has_target_section_block(prompts_by_id):
    """The ``## Target section to fill`` block carries the unit type /
    id / parent heading / current content.  Must be present in every
    prompt — it is what the LLM is asked to fill."""
    for uid, r in prompts_by_id.items():
        assert _TARGET_HEADER in r["user_message"], (
            f"prompt {uid} missing the Target section block"
        )


# ═══════════════════════════════════════════════════════════════════════════
# S5-I7 — Form guidance block presence tracks guidance_count
# ═══════════════════════════════════════════════════════════════════════════

def test_S5_I7_guidance_block_present_when_count_positive(prompts_by_id):
    """Every prompt with at least one ※ note attached must carry the
    ``## Form guidance (※ notes from the template)`` block.  Pinned at
    95 prompts (matches S4-I8)."""
    with_guidance = [
        r for r in prompts_by_id.values() if r["guidance_count"] > 0
    ]
    assert len(with_guidance) == 95
    for r in with_guidance:
        assert _GUIDANCE_HEADER in r["user_message"], (
            f"prompt {r['unit_id']} has guidance_count="
            f"{r['guidance_count']} but no Form guidance block"
        )


def test_S5_I7_no_guidance_block_when_count_zero(prompts_by_id):
    """The four documented guidance-less LLM specs (the summary-table
    narrative cells — S4-I8) must NOT carry a Form guidance block.
    Adding a stray block here would invite the LLM to echo ※ markers
    from unrelated guidance."""
    no_guidance = [
        r for r in prompts_by_id.values() if r["guidance_count"] == 0
    ]
    assert len(no_guidance) == 4
    for r in no_guidance:
        assert _GUIDANCE_HEADER not in r["user_message"], (
            f"prompt {r['unit_id']} has guidance_count=0 but a Form "
            f"guidance block was rendered"
        )


# ═══════════════════════════════════════════════════════════════════════════
# S5-I8 — Local marker block appears for prefixed detail slots only
# ═══════════════════════════════════════════════════════════════════════════

def test_S5_I8_local_marker_block_for_prefixed_detail_slots(prompts_by_id):
    """Detail-slot paragraphs whose IR carries ``preserved.prefix``
    starting with ``-``, ``○``, or ``●`` must carry the
    ``Note: this is ONE entry in a '...'-prefixed list...`` block.
    This is the contract that prevents the LLM from emitting the
    bullet marker itself (reconstruction prepends it)."""
    detail_with_prefix = [
        r for r in prompts_by_id.values()
        if r["unit_type"] == "paragraph"
        and r["field_type"] == "general_content"
        and r["preserved_prefix"]
    ]
    assert detail_with_prefix, (
        "sanity: at least one detail_slot with preserved.prefix should exist"
    )
    for r in detail_with_prefix:
        assert _LOCAL_MARKER_FRAGMENT in r["user_message"], (
            f"prompt {r['unit_id']} has preserved.prefix="
            f"{r['preserved_prefix']!r} but no local-marker block"
        )


def test_S5_I8_no_local_marker_block_for_heading_field(prompts_by_id):
    """Headings are titles, not list entries.  The local-marker block
    must NOT appear in any ``heading_field`` prompt — otherwise the
    model would be told the heading is one bullet of a list."""
    headings = [
        r for r in prompts_by_id.values()
        if r["field_type"] == "heading_title"
    ]
    assert headings, "sanity: at least one heading_field prompt should exist"
    for r in headings:
        assert _LOCAL_MARKER_FRAGMENT not in r["user_message"], (
            f"prompt {r['unit_id']} is a heading but the local-marker "
            f"block was rendered"
        )


# ═══════════════════════════════════════════════════════════════════════════
# S5-I9 — Field-type constraint blocks
# ═══════════════════════════════════════════════════════════════════════════

def test_S5_I9_heading_field_carries_heading_constraint(prompts_by_id):
    """Every ``field_type == 'heading_title'`` prompt must include the
    ``## Field-type constraint: section heading`` block in the system
    message — that block is what forces 5–15 character title output."""
    headings = [
        r for r in prompts_by_id.values()
        if r["field_type"] == "heading_title"
    ]
    assert len(headings) == 50, (
        f"expected 50 heading_title prompts, got {len(headings)}"
    )
    for r in headings:
        assert _HEADING_FIELD_CONSTRAINT in r["system_message"], (
            f"prompt {r['unit_id']} is a heading but missing the "
            f"section-heading constraint block"
        )


def test_S5_I9_general_content_carries_no_title_constraint(prompts_by_id):
    """``general_content`` is the default field type and carries no
    extra ``## Field-type constraint:`` block — the system message
    ends right after the constraint metadata stanza."""
    general = [
        r for r in prompts_by_id.values()
        if r["field_type"] == "general_content"
    ]
    assert general, "sanity: at least one general_content prompt should exist"
    for r in general:
        assert _HEADING_FIELD_CONSTRAINT not in r["system_message"], (
            f"prompt {r['unit_id']} is general_content but the section-"
            f"heading constraint block was rendered"
        )
        # No other field-type constraint block leaks in for general_content.
        assert "## Field-type constraint:" not in r["system_message"], (
            f"prompt {r['unit_id']} is general_content but a Field-type "
            f"constraint block was rendered"
        )


# ═══════════════════════════════════════════════════════════════════════════
# S5-I10 — Year-boundary inertness at the prompt layer
# ═══════════════════════════════════════════════════════════════════════════

@pytest.mark.parametrize("uid", ["h_106", "h_121"])
def test_S5_I10_year_boundary_anchors_produce_no_prompt(prompts_by_id, uid):
    """Year-boundary anchors (``<1차연도>`` / ``<2차연도> (해당시 작성)``)
    SKIP at Stage 4 (S4-I9) and therefore must produce zero prompts at
    Stage 5."""
    assert uid not in prompts_by_id


@pytest.mark.parametrize(
    "uid", ["h_107", "h_108", "p_109", "h_122", "h_123", "p_124"],
)
def test_S5_I10_year_child_prompt_does_not_carry_year_info(prompts_by_id, uid):
    """Year-1 (``h_107 / h_108 / p_109``) and Year-2
    (``h_122 / h_123 / p_124``) writing targets must produce prompts
    that do NOT distinguish year scope.  Stage-5 has no year-aware
    plumbing — see ``docs/STAGE3_SCAFFOLD_BASELINE.md`` (deferred
    ``year_scope``).  A future agent must not silently inject year
    info via storyboard / guidance / brief without an explicit
    Stage-3+ design decision."""
    r = prompts_by_id[uid]
    full = r["system_message"] + "\n" + r["user_message"]
    for fragment in _YEAR_LITERAL_FRAGMENTS:
        assert fragment not in full, (
            f"prompt {uid} unexpectedly carries year-scope marker "
            f"{fragment!r} — Stage 5 must remain year-agnostic until "
            f"a year_scope consumer is built"
        )


def test_S5_I10_year_1_and_year_2_first_child_prompts_match(prompts_by_id):
    """``h_107`` (year-1 ``(1)``) and ``h_122`` (year-2 ``(1)``) live
    under different year boundary anchors but share the same parent
    chain (``다. 추진 계획 → h_102``).  At Stage 5 their prompts must
    be **structurally indistinguishable** apart from sibling-index and
    unit_id — no year-dependent block, no year-scoped guidance.

    Storyboard sibling-index is intentionally allowed to differ
    (S5-I10 talks about *year information*, not sibling order).  This
    test pins the year-agnostic invariant: the system message — which
    carries the field-type constraint, output format, and rules — is
    byte-identical, and the only user-message divergence comes from
    storyboard ordering and the ``ID:`` line, never from year scope.
    """
    r107 = prompts_by_id["h_107"]
    r122 = prompts_by_id["h_122"]
    assert r107["system_message"] == r122["system_message"], (
        "h_107 and h_122 system messages diverged — year-aware "
        "plumbing was introduced without a Stage-3+ design decision"
    )

    # User-message divergence must NOT mention any year fragment.
    for fragment in _YEAR_LITERAL_FRAGMENTS:
        assert fragment not in r107["user_message"]
        assert fragment not in r122["user_message"]


# ═══════════════════════════════════════════════════════════════════════════
# Stage-5 baseline self-check
# ═══════════════════════════════════════════════════════════════════════════

def test_S5_baseline_summary(prompts_by_id, fill_modes_by_id):
    """Aggregate check — failing this means at least one S5-I* invariant
    regressed.  Use the individual numbered tests to localise."""
    # S5-I1
    assert len(prompts_by_id) == 99
    # S5-I2
    assert all(
        fill_modes_by_id[uid] == LLM_GENERATE for uid in prompts_by_id
    )
    # S5-I3 / S5-I4 / S5-I5
    for tid in ("t_52", "t_75", "t_85"):
        assert not any(r["table_id"] == tid for r in prompts_by_id.values())
    # S5-I6
    for r in prompts_by_id.values():
        assert _BRIEF_HEADER in r["user_message"]
        assert _TARGET_HEADER in r["user_message"]
    # S5-I7 — 95 with-guidance, 4 without (matches S4-I8)
    assert sum(
        1 for r in prompts_by_id.values() if r["guidance_count"] > 0
    ) == 95
    # S5-I9 — 50 heading_title prompts (matches S4-I7)
    assert sum(
        1 for r in prompts_by_id.values()
        if r["field_type"] == "heading_title"
    ) == 50
    # S5-I10
    assert "h_106" not in prompts_by_id
    assert "h_121" not in prompts_by_id
