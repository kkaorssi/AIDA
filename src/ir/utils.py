"""Shared IR utilities used across the pipeline and API layers."""

from __future__ import annotations


def get_parent_heading_id(target_unit: dict, all_units: list[dict]) -> str | None:
    """Return the id of the nearest preceding heading for *target_unit*.

    Walks *all_units* in ascending position order and returns the id of the
    last heading whose position is strictly less than the target's position.
    For paragraphs (no ``depth`` field) any preceding heading qualifies.
    For headings, the parent must have a strictly shallower depth.

    Args:
        target_unit: The unit dict whose parent heading is sought.
        all_units:   All top-level unit dicts, in any order.

    Returns:
        The heading id string, or None if no qualifying parent exists.
    """
    target_pos = target_unit.get("position")
    if target_pos is None:
        return None

    target_depth = target_unit.get("depth")  # None for paragraphs / non-headings

    parent_id: str | None = None
    for u in sorted(all_units, key=lambda x: x.get("position", -1)):
        u_pos = u.get("position", -1)
        if u_pos >= target_pos:
            break
        if u.get("$type") != "heading":
            continue
        u_depth = u.get("depth", 1)
        # For non-headings (target_depth is None): any preceding heading qualifies.
        # For headings: parent must be strictly shallower (smaller depth number).
        if target_depth is None or u_depth < target_depth:
            parent_id = u["id"]

    return parent_id
