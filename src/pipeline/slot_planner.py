"""Slot Assignment Plan — per-slot fill decisions (Stage C).

For each draftable slot, determines:
- ``fill_mode``: ``"direct_fill"`` / ``"llm_generate"`` / ``"skip"``
- ``direct_value``: the value to write when fill_mode is ``"direct_fill"``
- ``brief_bucket``: which ProjectBrief field supplied the value
- ``skip_reason``: why the slot was skipped (when fill_mode is ``"skip"``)

Run per-slot inside ``stream_draft()`` after ``assemble_slot_context()``,
before deciding whether to invoke the LLM.
"""

from __future__ import annotations

from dataclasses import dataclass

from src.pipeline.context_assembly import SlotContext
from src.pipeline.slot_classifier import (
    CHECKLIST_OR_META,
    DETAIL_SLOT,
    HEADING_FIELD,
    INSTRUCTION_OR_EXAMPLE,
    KEYWORD_SLOT,
    NON_FILL_TARGET,
    SHORT_VALUE_FIELD,
)

# ---------------------------------------------------------------------------
# Fill mode constants
# ---------------------------------------------------------------------------

DIRECT_FILL = "direct_fill"
LLM_GENERATE = "llm_generate"
SKIP = "skip"


# ---------------------------------------------------------------------------
# SlotPlan dataclass
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class SlotPlan:
    """Per-slot assignment decision."""

    fill_mode: str
    direct_value: str = ""
    brief_bucket: str = ""
    field_type: str = ""
    hard_contract: str = ""
    skip_reason: str = ""


# ---------------------------------------------------------------------------
# Planning logic
# ---------------------------------------------------------------------------

_SUBTYPE_TO_BUCKET: dict[str, str] = {
    "person": "representative_name",
    "organization": "organization_name",
    "short_label": "product_or_service_name",
}


def plan_slot(unit: dict, ctx: SlotContext) -> SlotPlan:
    """Decide how to fill a single draftable slot.

    Args:
        unit: The IR unit dict (carries ``slot_class``, ``slot_label_subtype``).
        ctx:  The assembled ``SlotContext`` for this slot.

    Returns:
        A ``SlotPlan`` describing the fill decision.
    """
    sc = ctx.slot_class

    # ── Non-draftable classes → skip ──
    if sc in (NON_FILL_TARGET, CHECKLIST_OR_META):
        return SlotPlan(
            fill_mode=SKIP,
            field_type=ctx.field_type,
            skip_reason=f"Slot class '{sc}' is not a fill target",
        )

    # ── Instruction/example → skip ──
    if sc == INSTRUCTION_OR_EXAMPLE:
        return SlotPlan(
            fill_mode=SKIP,
            field_type=ctx.field_type,
            skip_reason="Instruction/example slot — preserved, not filled",
        )

    # ── Short value fields → direct_fill or skip ──
    if sc == SHORT_VALUE_FIELD:
        subtype = unit.get("slot_label_subtype", "")
        bucket = _SUBTYPE_TO_BUCKET.get(subtype, "")
        direct = ctx.direct_fill_value

        if direct:
            return SlotPlan(
                fill_mode=DIRECT_FILL,
                direct_value=direct,
                brief_bucket=bucket,
                field_type=ctx.field_type,
                hard_contract=ctx.hard_constraint,
            )
        return SlotPlan(
            fill_mode=SKIP,
            field_type=ctx.field_type,
            hard_contract=ctx.hard_constraint,
            skip_reason=f"No confident brief value for short_value_field (subtype='{subtype}')",
        )

    # ── Keyword slots → direct_fill or skip ──
    if sc == KEYWORD_SLOT:
        direct = ctx.direct_fill_value
        if direct:
            return SlotPlan(
                fill_mode=DIRECT_FILL,
                direct_value=direct,
                brief_bucket="korean_keywords",
                field_type=ctx.field_type,
                hard_contract=ctx.hard_constraint,
            )
        return SlotPlan(
            fill_mode=SKIP,
            field_type=ctx.field_type,
            hard_contract=ctx.hard_constraint,
            skip_reason="No keywords available in project brief",
        )

    # ── Heading fields → llm_generate (conservative in Stage C) ──
    if sc == HEADING_FIELD:
        return SlotPlan(
            fill_mode=LLM_GENERATE,
            field_type=ctx.field_type,
            hard_contract=ctx.hard_constraint,
        )

    # ── Detail slots → llm_generate ──
    if sc == DETAIL_SLOT:
        return SlotPlan(
            fill_mode=LLM_GENERATE,
            field_type=ctx.field_type,
            hard_contract=ctx.hard_constraint,
        )

    # ── Fallback → llm_generate ──
    return SlotPlan(
        fill_mode=LLM_GENERATE,
        field_type=ctx.field_type,
    )
