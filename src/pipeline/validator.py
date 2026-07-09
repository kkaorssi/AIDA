"""Patch validation against IR unit constraints.

Rules enforced:
  1. Target unit must exist in the IR (by unit_id).
  2. Field must be LLM-writable: "text", "title", or "summary".
  3. If constraints.max_chars is set, value must not exceed it.

Table cell IDs (tc_*) are located by scanning table unit cells.

validate_semantic() provides lightweight code-only checks for streaming
paths where validate_patch() is not called during generation.
"""

from __future__ import annotations

from typing import Optional

from src.pipeline.agent import SectionPlan
from src.pipeline.models import EditPatch

# Fields the LLM is permitted to write (per IR_SPEC §9)
_WRITABLE_FIELDS = {"text", "title", "summary"}


def _find_unit(ir: dict, unit_id: str) -> Optional[dict]:
    """Locate a unit dict in the IR by its id.

    Checks top-level units and, for table cells, recurses into cells lists.
    """
    for unit in ir.get("units", []):
        if unit["id"] == unit_id:
            return unit
        if unit["$type"] == "table":
            for cell in unit.get("cells", []):
                if cell["id"] == unit_id:
                    return cell
    return None


def validate_patch(patch: EditPatch, ir: dict) -> tuple[bool, Optional[str]]:
    """Validate a patch against the IR structure and unit constraints.

    Args:
        patch: The LLM-produced edit proposal.
        ir:    The full IR document dict.

    Returns:
        (True, None) if the patch is valid.
        (False, error_message) if validation fails.
    """
    unit = _find_unit(ir, patch.unit_id)
    if unit is None:
        return False, f"Unit '{patch.unit_id}' not found in IR"

    unit_writable = unit.get("writable_fields")
    allowed = set(unit_writable) if unit_writable is not None else _WRITABLE_FIELDS
    if patch.field not in allowed:
        return False, (
            f"Field '{patch.field}' is not writable for unit '{patch.unit_id}'. "
            f"Allowed fields: {sorted(allowed)}"
        )

    constraints = unit.get("constraints") or {}
    max_chars = constraints.get("max_chars")
    if max_chars is not None and len(patch.value) > max_chars:
        return False, (
            f"Value length {len(patch.value)} exceeds max_chars={max_chars} "
            f"for unit '{patch.unit_id}'"
        )

    return True, None


def validate_semantic(
    patch_value: str,
    target_unit: dict,
    section_plan: SectionPlan | None,
    *,
    field_type: str = "",
) -> tuple[bool, str]:
    """Lightweight semantic validation of a generated patch value.

    Checks performed (in order):
      1. Empty/whitespace — generated value must not be blank.
      2. max_chars — value must not exceed the unit's character limit.
      3. Field-type length — value must not exceed the type-specific limit
         (e.g. short_label ≤ 40 chars).
      4. Forbidden expressions — case-insensitive substring match against
         section_plan.forbidden (if a section_plan is provided).
      5. No-op edit — value must differ from the original content.

    This function is intended for streaming paths where validate_patch() is
    not called during generation.  The max_chars check duplicates validate_patch()
    for completeness; validate_patch() catches it first in the sync path.

    Args:
        patch_value:  The generated value string to validate.
        target_unit:  The IR unit dict that will receive the value.
        section_plan: Optional SectionPlan from AnalyseStep.
        field_type:   Detected field type (e.g. "short_label", "person_identity").
                      When provided, an additional type-specific length limit is
                      enforced via ``FIELD_TYPE_MAX_CHARS``.

    Returns:
        (True, "") on success.
        (False, error_message) on failure.
    """
    if not patch_value.strip():
        return False, "Generated value is empty or whitespace-only"

    constraints = target_unit.get("constraints") or {}
    max_chars = constraints.get("max_chars")
    if max_chars is not None and len(patch_value) > max_chars:
        return False, f"Value length {len(patch_value)} exceeds max_chars={max_chars}"

    if field_type:
        from src.pipeline.prompt_builder import FIELD_TYPE_MAX_CHARS
        type_max = FIELD_TYPE_MAX_CHARS.get(field_type)
        if type_max is not None and len(patch_value) > type_max:
            return False, (
                f"Value length {len(patch_value)} exceeds "
                f"{field_type} limit of {type_max} chars"
            )

    if section_plan is not None and section_plan.forbidden:
        lower_value = patch_value.lower()
        for expr in section_plan.forbidden:
            if expr.lower() in lower_value:
                return False, f"Value contains forbidden expression: '{expr}'"

    utype = target_unit.get("$type", "")
    if utype == "heading":
        original = target_unit.get("title", "")
    elif utype == "document":
        original = target_unit.get("summary", "")
    else:
        original = target_unit.get("text", "")

    if patch_value == original:
        return False, "Generated value is identical to the original — no change made"

    return True, ""
