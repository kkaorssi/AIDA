"""Stage 2 classification baseline — regression guard.

This file is the **single authoritative contract** for Stage 2 (slot
classification) on the MVP fixture ``uploads/사업계획서_양식.hwpx``.
Every invariant discussed in the Stage-2 hardening cycle is pinned
here so a future agent can regression-check by running::

    pytest tests/test_stage2_classification_baseline.py -v

Before moving to Stage 3 (scaffold) debugging, these tests must be
green.  If a test here fails, the regression lives in Stage 2 — do not
infer prompt, writing-spec, or LLM problems from a bad slot_class.

See ``docs/STAGE2_CLASSIFICATION_BASELINE.md`` for the narrative.
The numbered test names (I1 … I7) match the invariant numbers in the
doc.
"""

from __future__ import annotations

from collections import Counter
from pathlib import Path

import pytest

from src.ir.converter import HwpxToIR
from src.pipeline.invariants import InvariantExtractor
from src.pipeline.slot_classifier import (
    DETAIL_SLOT,
    HEADING_FIELD,
    INSTRUCTION_OR_EXAMPLE,
    NON_FILL_TARGET,
    SHORT_VALUE_FIELD,
    classify_ir_units,
    classify_unit,
)

_REPO_ROOT = Path(__file__).resolve().parent.parent
_REAL_TEMPLATE = _REPO_ROOT / "uploads" / "사업계획서_양식.hwpx"


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture(scope="module")
def classified_ir() -> dict:
    """Converted + classified IR of the real fixture.

    Skipped when the fixture file is missing so the file still imports
    cleanly on a fresh checkout.
    """
    if not _REAL_TEMPLATE.exists():
        pytest.skip(f"real template not present: {_REAL_TEMPLATE}")
    ir = HwpxToIR().convert(str(_REAL_TEMPLATE))
    InvariantExtractor.extract(ir, "stage2_baseline")
    return ir


@pytest.fixture(scope="module")
def classified_units(classified_ir: dict) -> dict[str, dict]:
    """Flat id → unit map for fast per-id assertions.  Table cells are
    unnested from their parent table so ``tc_*`` ids resolve directly."""
    out: dict[str, dict] = {}
    for u in classified_ir.get("units", []):
        utype = u.get("$type", "")
        out[u.get("id", "")] = u
        if utype == "table":
            for c in u.get("cells", []) or []:
                out[c.get("id", "")] = c
    return out


@pytest.fixture(scope="module")
def slot_histogram(classified_ir: dict) -> Counter[str]:
    counts: Counter[str] = Counter()
    for u in classified_ir.get("units", []):
        if u.get("$type") == "table":
            for c in u.get("cells", []) or []:
                counts[c.get("slot_class", "")] += 1
        else:
            counts[u.get("slot_class", "")] += 1
    return counts


# ═══════════════════════════════════════════════════════════════════════════
# I1 — Stage 2 histogram baseline (exact counts on the MVP fixture)
# ═══════════════════════════════════════════════════════════════════════════

def test_I1_histogram_total(slot_histogram):
    """Each IR addressable unit produces exactly one classification."""
    assert sum(slot_histogram.values()) == 233


def test_I1_histogram_non_fill_target(slot_histogram):
    assert slot_histogram["non_fill_target"] == 111


def test_I1_histogram_detail_slot(slot_histogram):
    assert slot_histogram["detail_slot"] == 61


def test_I1_histogram_heading_field(slot_histogram):
    assert slot_histogram["heading_field"] == 50


def test_I1_histogram_instruction_or_example(slot_histogram):
    """Reflects the Stage-2 instruction-table gate.  Was 6 before the
    fix; must now be 7 because ``tc_52_0_1`` flipped from detail_slot."""
    assert slot_histogram["instruction_or_example"] == 7


def test_I1_histogram_short_value_field(slot_histogram):
    """Identity cells: 신청사업명 / 주관기관 / 대표이사 / 사업책임자."""
    assert slot_histogram["short_value_field"] == 4


# ═══════════════════════════════════════════════════════════════════════════
# I2 — Instruction-table blank cell protection (t_52)
# ═══════════════════════════════════════════════════════════════════════════

def test_I2_t52_header_stays_non_fill(classified_units):
    cell = classified_units.get("tc_52_0_0")
    assert cell is not None
    assert cell["slot_class"] == NON_FILL_TARGET


def test_I2_t52_blank_sibling_becomes_instruction(classified_units):
    """The regression: tc_52_0_1 used to be detail_slot.  After the
    Stage-1 → Stage-2 hint hand-off, it must be instruction_or_example."""
    cell = classified_units.get("tc_52_0_1")
    assert cell is not None
    assert cell["slot_class"] == INSTRUCTION_OR_EXAMPLE


def test_I2_t52_long_instruction_cell_classifies_as_instruction(
    classified_units,
):
    cell = classified_units.get("tc_52_1_0")
    assert cell is not None
    assert cell["slot_class"] == INSTRUCTION_OR_EXAMPLE


def test_I2_no_t52_cell_is_detail_slot(classified_ir):
    """Sanity: every cell in t_52 is either instruction_or_example or
    non_fill_target — no blank cell should reach detail_slot once the
    parent table is flagged as an instruction surface."""
    t52 = next((u for u in classified_ir["units"]
                if u.get("id") == "t_52"), None)
    assert t52 is not None
    for cell in t52.get("cells", []) or []:
        assert cell["slot_class"] != DETAIL_SLOT, (
            f"t_52 cell {cell['id']} regressed to detail_slot: {cell!r}"
        )


# ═══════════════════════════════════════════════════════════════════════════
# I3 — Negative guard: real body blanks remain writable candidates
# ═══════════════════════════════════════════════════════════════════════════

@pytest.mark.parametrize("uid", ["h_20", "h_22"])
def test_I3_stub_headings_remain_heading_field(classified_units, uid):
    """The instruction-table gate must NOT bleed into heading
    classification.  Stub ``(가)/(나)`` headings stay draftable."""
    unit = classified_units.get(uid)
    assert unit is not None
    assert unit["slot_class"] == HEADING_FIELD


@pytest.mark.parametrize("uid", ["p_21", "p_23"])
def test_I3_body_paragraph_blanks_remain_detail_slot(classified_units, uid):
    """Real body content (blank paragraph with ``preserved.prefix='- '``)
    is the canonical ``detail_slot`` case and must not regress."""
    unit = classified_units.get(uid)
    assert unit is not None
    assert unit["slot_class"] == DETAIL_SLOT


# ═══════════════════════════════════════════════════════════════════════════
# I4 — Check-only table blanks remain detail_slot at Stage 2
# ═══════════════════════════════════════════════════════════════════════════
# Check-only protection is a Stage-3 (scaffold) / Stage-4 (writing_spec)
# concern.  ``TableFieldSpec.is_check_only`` is the signal that causes
# WritingSpec to SKIP these cells.  Stage 2 must NOT encode that policy
# as a new slot_class — if it did, Stage 4 would lose the distinction
# between "check target" and "genuinely blank content cell" outside
# known checklist tables.
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("uid", ["tc_85_1_3", "tc_85_1_7", "tc_85_1_9"])
def test_I4_check_only_blanks_remain_detail_slot(classified_units, uid):
    unit = classified_units.get(uid)
    assert unit is not None
    assert unit["slot_class"] == DETAIL_SLOT, (
        f"{uid} must stay detail_slot at Stage 2 — check-only protection "
        f"is applied downstream via TableFieldSpec.is_check_only."
    )


# ═══════════════════════════════════════════════════════════════════════════
# I5 — SWOT blank cells remain detail_slot
# ═══════════════════════════════════════════════════════════════════════════
# SWOT cells are intentionally writable content areas at Stage 2.  The
# beta-scope cut to ``author_manual`` lives in Stage-4 WritingSpec
# (``is_swot_body``).  Stage 2 should not pre-empt that decision.
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "uid", ["tc_75_1_0", "tc_75_1_1", "tc_75_3_0", "tc_75_3_1"]
)
def test_I5_swot_blanks_remain_detail_slot(classified_units, uid):
    unit = classified_units.get(uid)
    assert unit is not None
    assert unit["slot_class"] == DETAIL_SLOT


# ═══════════════════════════════════════════════════════════════════════════
# I6 — Summary table identity and narrative fields
# ═══════════════════════════════════════════════════════════════════════════

@pytest.mark.parametrize("uid", ["tc_2_1_1", "tc_2_2_1"])
def test_I6_summary_identity_cells_are_short_value(classified_units, uid):
    """신청사업명 / 주관기관 identity blanks."""
    unit = classified_units.get(uid)
    assert unit is not None
    assert unit["slot_class"] == SHORT_VALUE_FIELD


@pytest.mark.parametrize("uid", ["tc_2_3_1", "tc_2_3_3"])
def test_I6_summary_person_identity_cells_are_short_value(
    classified_units, uid,
):
    """대표이사 / 사업책임자 identity blanks.  Subtype must resolve to
    ``person`` so Stage-4 WritingSpec can route them via the
    ``_BRIEF_FIELD_TO_FAMILY`` person_identity family."""
    unit = classified_units.get(uid)
    assert unit is not None
    assert unit["slot_class"] == SHORT_VALUE_FIELD
    assert unit.get("slot_label_subtype") == "person"


@pytest.mark.parametrize("uid", ["tc_2_5_1", "tc_2_7_1", "tc_2_8_1"])
def test_I6_summary_narrative_cells_are_instruction(classified_units, uid):
    """``○``-prefixed narrative cells in the summary table classify as
    instruction_or_example at Stage 2.  Stage-4 WritingSpec upgrades
    these to LLM_GENERATE via the summary-narrative branch — do NOT
    change their slot_class to work around that routing."""
    unit = classified_units.get(uid)
    assert unit is not None
    assert unit["slot_class"] == INSTRUCTION_OR_EXAMPLE


# ═══════════════════════════════════════════════════════════════════════════
# I7 — Additive Stage-1 hint does not broadly bleed
# ═══════════════════════════════════════════════════════════════════════════

@pytest.mark.parametrize("tid", ["t_2", "t_75", "t_85"])
def test_I7_other_tables_do_not_carry_instruction_hint(classified_ir, tid):
    t = next((u for u in classified_ir["units"]
              if u.get("$type") == "table" and u.get("id") == tid), None)
    assert t is not None
    meta = t.get("meta") or {}
    assert not meta.get("instruction_table_candidate")


def test_I7_gate_only_flipped_t52_cells(classified_ir, classified_units):
    """Exhaustive negative guard: every cell in every non-instruction
    table classifies as it would without the gate.  We enumerate the
    blank cells once; if any of them changed to instruction_or_example
    because of a bug in the hint propagation, this fails.
    """
    for u in classified_ir["units"]:
        if u.get("$type") != "table":
            continue
        meta = u.get("meta") or {}
        if meta.get("instruction_table_candidate"):
            continue  # t_52 is the only hint-carrying table on this fixture
        for c in u.get("cells", []) or []:
            sc = c.get("slot_class", "")
            text = (c.get("text") or "").strip()
            if text:
                continue  # non-blank cells unaffected by the gate
            assert sc != INSTRUCTION_OR_EXAMPLE, (
                f"{c['id']} in non-instruction table {u['id']} became "
                f"instruction_or_example — the Stage-1 → Stage-2 gate "
                f"is bleeding into unflagged tables."
            )


# ═══════════════════════════════════════════════════════════════════════════
# Optional synthetic regressions — useful when the real fixture is absent
# ═══════════════════════════════════════════════════════════════════════════

def test_synthetic_instruction_table_blank_cell_flips_to_instruction():
    parent = {
        "$type": "table", "id": "t_synth",
        "meta": {"instruction_table_candidate": True},
        "cells": [
            {"$type": "table_cell", "id": "tc_synth_0_0",
             "row": 0, "col": 0, "text": "시장현황 작성요령"},
            {"$type": "table_cell", "id": "tc_synth_0_1",
             "row": 0, "col": 1, "text": ""},
        ],
    }
    cell = parent["cells"][1]
    assert classify_unit(cell, parent_table=parent) == INSTRUCTION_OR_EXAMPLE


def test_synthetic_ordinary_table_blank_cell_stays_detail_slot():
    parent = {
        "$type": "table", "id": "t_synth",
        "cells": [
            {"$type": "table_cell", "id": "tc_synth_0_0",
             "row": 0, "col": 0, "text": "항목"},
            {"$type": "table_cell", "id": "tc_synth_0_1",
             "row": 0, "col": 1, "text": ""},
        ],
    }
    cell = parent["cells"][1]
    assert classify_unit(cell, parent_table=parent) == DETAIL_SLOT


def test_synthetic_identity_label_beats_instruction_gate():
    """When a blank cell inside an instruction-candidate table has an
    identity label as its near-left neighbour, identity routing must
    still win — otherwise an unlucky wording could demote identity
    cells to instruction_or_example and lose direct-fill behaviour."""
    parent = {
        "$type": "table", "id": "t_synth",
        "meta": {"instruction_table_candidate": True},
        "cells": [
            {"$type": "table_cell", "id": "tc_synth_0_0",
             "row": 0, "col": 0, "text": "주관기관"},
            {"$type": "table_cell", "id": "tc_synth_0_1",
             "row": 0, "col": 1, "text": ""},
        ],
    }
    cell = parent["cells"][1]
    assert classify_unit(cell, parent_table=parent) == SHORT_VALUE_FIELD


def test_synthetic_non_table_units_unaffected_by_gate():
    """Headings and paragraphs are not table cells — the gate must not
    reach them even if the surrounding document has instruction tables."""
    heading = {"$type": "heading", "title": "", "numbering": "1."}
    assert classify_unit(heading) == HEADING_FIELD

    para = {"$type": "paragraph", "text": "",
            "preserved": {"prefix": "- "}}
    assert classify_unit(para) == DETAIL_SLOT


def test_synthetic_bulk_classify_applies_gate_to_instruction_tables():
    """Integration via classify_ir_units: the hint on the parent table
    reaches cells at bulk-classification time."""
    ir = {
        "$type": "document", "units": [
            {
                "$type": "table", "id": "t_instr",
                "meta": {"instruction_table_candidate": True},
                "cells": [
                    {"$type": "table_cell", "id": "tc_instr_0_0",
                     "row": 0, "col": 0, "text": "시장현황 작성요령"},
                    {"$type": "table_cell", "id": "tc_instr_0_1",
                     "row": 0, "col": 1, "text": ""},
                ],
            },
            {
                "$type": "table", "id": "t_ordinary",
                "cells": [
                    {"$type": "table_cell", "id": "tc_ordinary_0_0",
                     "row": 0, "col": 0, "text": "항목"},
                    {"$type": "table_cell", "id": "tc_ordinary_0_1",
                     "row": 0, "col": 1, "text": ""},
                ],
            },
        ],
    }
    classify_ir_units(ir)
    instr = ir["units"][0]["cells"]
    ordn = ir["units"][1]["cells"]
    assert instr[0]["slot_class"] == NON_FILL_TARGET
    assert instr[1]["slot_class"] == INSTRUCTION_OR_EXAMPLE
    assert ordn[0]["slot_class"] == NON_FILL_TARGET
    assert ordn[1]["slot_class"] == DETAIL_SLOT


# ═══════════════════════════════════════════════════════════════════════════
# Stage-2 baseline self-check (fast aggregate signal)
# ═══════════════════════════════════════════════════════════════════════════

def test_stage2_baseline_summary(slot_histogram, classified_units):
    """Succinct aggregate check — if this fails, look at the individual
    I* tests above to find which invariant regressed."""
    # Exact histogram
    assert dict(slot_histogram) == {
        "non_fill_target": 111,
        "detail_slot": 61,
        "heading_field": 50,
        "instruction_or_example": 7,
        "short_value_field": 4,
    }
    # Key per-unit classifications
    assert classified_units["tc_52_0_1"]["slot_class"] == INSTRUCTION_OR_EXAMPLE
    assert classified_units["tc_85_1_3"]["slot_class"] == DETAIL_SLOT
    assert classified_units["p_21"]["slot_class"] == DETAIL_SLOT
    assert classified_units["h_20"]["slot_class"] == HEADING_FIELD
    assert classified_units["tc_2_1_1"]["slot_class"] == SHORT_VALUE_FIELD
