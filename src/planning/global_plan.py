"""
v2 GlobalPlan schema validator (LLM-free, deterministic).

Validates a raw ContentPlan dict against the contract defined in
docs/V2_GLOBAL_PLAN_SCHEMA.md.  Returns a list of error strings;
an empty list means the plan is well-formed.

No Stage 1-9 code is imported or modified.
"""

from __future__ import annotations

from typing import Any

_VALID_CATEGORIES = frozenset(
    {"direct_fill", "evidence_fill", "llm_generate", "author_manual"}
)
_VALID_KINDS = frozenset({"paragraph", "heading", "table_cell"})


def validate_content_plan(plan: dict[str, Any]) -> list[str]:
    """Return a list of validation error strings.  Empty list means valid."""
    errors: list[str] = []

    # ── top-level required fields ──────────────────────────────────────────
    for field in ("plan_id", "template_id", "blocks"):
        if field not in plan:
            errors.append(f"missing required field: '{field}'")

    if errors:
        # cannot proceed meaningfully without blocks
        return errors

    if not isinstance(plan["blocks"], list):
        errors.append("'blocks' must be a list")
        return errors

    # ── collect block_ids for uniqueness and depends_on resolution ─────────
    seen_block_ids: dict[str, int] = {}  # block_id → first index
    for i, block in enumerate(plan["blocks"]):
        if not isinstance(block, dict):
            errors.append(f"block[{i}]: must be an object")
            continue
        bid = block.get("block_id")
        if bid is None:
            errors.append(f"block[{i}]: missing 'block_id'")
        elif not isinstance(bid, str):
            errors.append(f"block[{i}]: 'block_id' must be a string")
        else:
            if bid in seen_block_ids:
                errors.append(
                    f"block[{i}]: duplicate block_id '{bid}' (first seen at block[{seen_block_ids[bid]}])"
                )
            else:
                seen_block_ids[bid] = i

    all_block_ids = set(seen_block_ids.keys())

    # ── per-block validation ───────────────────────────────────────────────
    for i, block in enumerate(plan["blocks"]):
        if not isinstance(block, dict):
            continue  # already reported above

        label = f"block[{i}]" + (
            f"('{block['block_id']}')" if isinstance(block.get("block_id"), str) else ""
        )

        # required block fields
        for field in ("block_id", "template_anchor", "requirement_id", "category"):
            if field not in block:
                errors.append(f"{label}: missing required field '{field}'")

        # category
        category = block.get("category")
        if category is not None and category not in _VALID_CATEGORIES:
            errors.append(
                f"{label}: 'category' must be one of {sorted(_VALID_CATEGORIES)}, got '{category}'"
            )

        # template_anchor
        anchor = block.get("template_anchor")
        if anchor is None:
            pass  # already flagged as missing
        elif not isinstance(anchor, dict):
            errors.append(f"{label}: 'template_anchor' must be an object")
        else:
            _validate_anchor(anchor, label, errors)

        # category-specific rules
        if category in _VALID_CATEGORIES:
            _validate_category_fields(block, category, label, errors)

        # depends_on
        depends_on = block.get("depends_on")
        if depends_on is not None:
            if not isinstance(depends_on, list):
                errors.append(f"{label}: 'depends_on' must be a list")
            else:
                for ref in depends_on:
                    if not isinstance(ref, str):
                        errors.append(f"{label}: 'depends_on' entries must be strings")
                    elif ref not in all_block_ids:
                        errors.append(
                            f"{label}: 'depends_on' references unknown block_id '{ref}'"
                        )

    return errors


def _validate_anchor(anchor: dict, label: str, errors: list[str]) -> None:
    # required anchor fields
    for field in ("unit_id", "kind"):
        if field not in anchor:
            errors.append(f"{label}: template_anchor missing required field '{field}'")

    unit_id = anchor.get("unit_id")
    if unit_id is not None:
        if not isinstance(unit_id, str):
            errors.append(f"{label}: template_anchor.unit_id must be a string")
        else:
            # block-level addressing must not be encoded in unit_id
            if "#" in unit_id:
                errors.append(
                    f"{label}: template_anchor.unit_id must not contain '#' "
                    f"(got '{unit_id}'); use block_index field instead"
                )
            if ":" in unit_id:
                errors.append(
                    f"{label}: template_anchor.unit_id must not contain ':' "
                    f"(got '{unit_id}'); use block_index field instead"
                )

    kind = anchor.get("kind")
    if kind is not None and kind not in _VALID_KINDS:
        errors.append(
            f"{label}: template_anchor.kind must be one of {sorted(_VALID_KINDS)}, got '{kind}'"
        )

    # block_index must be an integer when present
    block_index = anchor.get("block_index")
    if block_index is not None:
        if not isinstance(block_index, int) or isinstance(block_index, bool):
            errors.append(
                f"{label}: template_anchor.block_index must be an integer, got {type(block_index).__name__}"
            )

    # table_cell-specific fields are optional but must be correct types when present
    if kind == "table_cell":
        for field in ("row", "col"):
            val = anchor.get(field)
            if val is not None and (not isinstance(val, int) or isinstance(val, bool)):
                errors.append(
                    f"{label}: template_anchor.{field} must be an integer when present"
                )


def _validate_category_fields(
    block: dict, category: str, label: str, errors: list[str]
) -> None:
    if category == "direct_fill":
        df = block.get("direct_fill")
        if not isinstance(df, dict):
            errors.append(f"{label}: category 'direct_fill' requires a 'direct_fill' object")
        else:
            for field in ("source", "key"):
                if not df.get(field):
                    errors.append(
                        f"{label}: direct_fill.{field} must be a non-empty string"
                    )

    elif category == "evidence_fill":
        refs = block.get("evidence_refs")
        if not isinstance(refs, list) or len(refs) == 0:
            errors.append(
                f"{label}: category 'evidence_fill' requires non-empty 'evidence_refs' list"
            )
        # evidence_fill must not carry llm_directive as primary source
        if "llm_directive" in block:
            errors.append(
                f"{label}: category 'evidence_fill' must not contain 'llm_directive'"
            )

    elif category == "llm_generate":
        if "llm_directive" not in block or not isinstance(block.get("llm_directive"), dict):
            errors.append(
                f"{label}: category 'llm_generate' requires an 'llm_directive' object"
            )
        # llm_generate must not own evidence_refs
        refs = block.get("evidence_refs")
        if isinstance(refs, list) and len(refs) > 0:
            errors.append(
                f"{label}: category 'llm_generate' must not contain 'evidence_refs'"
            )

    elif category == "author_manual":
        stub = block.get("author_stub")
        if not isinstance(stub, dict) or not stub.get("reason"):
            errors.append(
                f"{label}: category 'author_manual' requires 'author_stub.reason'"
            )
