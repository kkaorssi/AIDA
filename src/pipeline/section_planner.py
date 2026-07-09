"""Section Storyboard — sibling differentiation for draft generation (Stage D).

Groups draftable heading/detail units by parent heading, then assigns each
unit a distinct ``SectionRole`` so adjacent siblings produce differentiated
content instead of near-duplicates.

Role inference is deterministic (pattern-based), not LLM-driven.

Usage::

    storyboard = build_section_storyboard(editable_units, ir)
    role = storyboard.get(unit["id"])   # SectionRole or None
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from src.ir.utils import get_parent_heading_id

# ---------------------------------------------------------------------------
# SectionRole dataclass
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class SectionRole:
    """Per-unit role assignment from the section storyboard."""

    group_id: str
    parent_heading_title: str
    sibling_index: int
    sibling_count: int
    role: str
    focus_hint: str
    anti_repetition: str


# ---------------------------------------------------------------------------
# Year-section patterns
# ---------------------------------------------------------------------------

_YEAR_RE = re.compile(r"(\d)\s*차\s*년\s*도")

# ---------------------------------------------------------------------------
# Korean sibling numbering patterns (가, 나, 다, …)
# ---------------------------------------------------------------------------

_KR_ORDINALS = "가나다라마바사아자차카타파하"

# Topic keywords for role inference from heading/title text
_TOPIC_KEYWORDS: dict[str, str] = {
    "개요": "overview",
    "필요성": "necessity",
    "목적": "objectives",
    "목표": "objectives",
    "현황": "current_status",
    "기술": "technology",
    "시장": "market",
    "경쟁": "competitive_analysis",
    "추진": "execution_plan",
    "일정": "timeline",
    "체계": "organization",
    "인력": "personnel",
    "예산": "budget",
    "기대효과": "expected_impact",
    "활용": "utilization",
    "상용화": "commercialization",
    "사업화": "commercialization",
}


# ---------------------------------------------------------------------------
# Role inference helpers
# ---------------------------------------------------------------------------

def _infer_topic_from_title(title: str) -> str:
    """Infer a topic tag from heading title text using keyword matching."""
    for keyword, topic in _TOPIC_KEYWORDS.items():
        if keyword in title:
            return topic
    return ""


def _infer_year_scope(title: str, numbering: str) -> int:
    """Return the year number (1, 2, 3…) if this is a year-section, else 0."""
    for text in (title, numbering):
        m = _YEAR_RE.search(text)
        if m:
            return int(m.group(1))
    return 0


_YEAR_FOCUS: dict[int, str] = {
    1: "foundation, initial development, prototype validation, early-stage launch",
    2: "expansion, scaling, market growth, follow-on development, advanced features",
    3: "maturity, stabilization, full commercialization, sustainability",
}

_ORDINAL_ROLE_SUFFIXES = [
    "primary aspect / main definition",
    "secondary aspect / complementary angle",
    "tertiary aspect / additional detail",
    "supplementary detail",
]


def _build_sibling_role(
    unit: dict,
    sibling_index: int,
    sibling_count: int,
    parent_title: str,
) -> tuple[str, str, str]:
    """Infer (role, focus_hint, anti_repetition) for one unit in a sibling group.

    Returns:
        (role, focus_hint, anti_repetition) strings.
    """
    utype = unit.get("$type", "")
    title = unit.get("title", "") if utype == "heading" else ""
    numbering = unit.get("numbering", "") if utype == "heading" else ""

    # ── Year-section differentiation ──
    year = _infer_year_scope(title, numbering)
    if year:
        role = f"year_{year}_scope"
        focus = _YEAR_FOCUS.get(year, f"year {year} specific plans and milestones")
        anti = (
            f"Do NOT repeat content from other year sections. "
            f"Focus specifically on year-{year} plans, milestones, and deliverables."
        )
        return role, focus, anti

    # ── Topic-based role from title keywords ──
    topic = _infer_topic_from_title(title) or _infer_topic_from_title(parent_title)

    # ── Ordinal sibling differentiation (가/나/다 or (1)/(2)/(3)) ──
    if sibling_count > 1:
        ordinal_suffix = _ORDINAL_ROLE_SUFFIXES[
            min(sibling_index, len(_ORDINAL_ROLE_SUFFIXES) - 1)
        ]
        if topic:
            role = f"{topic}_{sibling_index + 1}"
            focus = f"{topic}: {ordinal_suffix}"
        else:
            role = f"sibling_{sibling_index + 1}_of_{sibling_count}"
            focus = ordinal_suffix

        siblings_note = (
            f"This is sibling {sibling_index + 1} of {sibling_count} "
            f"under '{parent_title}'. "
            f"Focus on: {focus}. "
            f"Do NOT repeat content that adjacent siblings should cover."
        )
        return role, focus, siblings_note

    # ── Single child or standalone ──
    if topic:
        return topic, f"Cover {topic} comprehensively.", ""

    return "general", "", ""


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def build_section_storyboard(
    editable_units: list[dict],
    ir: dict,
) -> dict[str, SectionRole]:
    """Build a storyboard mapping unit_id → SectionRole.

    Groups editable heading and detail units by parent heading,
    then assigns each a differentiated role.

    Args:
        editable_units: Draftable units from ``_collect_draft_units()``.
        ir:             Full IR dict (used for parent heading lookup).

    Returns:
        Dict mapping ``unit_id`` → ``SectionRole``.  Units that don't
        benefit from storyboard guidance (e.g. table cells without a
        heading parent) are omitted.
    """
    top_level = ir.get("units", [])

    # Group units by parent heading
    groups: dict[str, list[dict]] = {}
    unit_parent: dict[str, str] = {}

    for unit in editable_units:
        uid = unit.get("id", "")
        utype = unit.get("$type", "")

        # For table cells, find the parent table's heading
        if utype == "table_cell":
            table_id = unit.get("table_id", "")
            parent_table = next(
                (u for u in top_level if u.get("id") == table_id), None
            )
            if parent_table is not None:
                pid = get_parent_heading_id(parent_table, top_level)
            else:
                pid = None
        else:
            pid = get_parent_heading_id(unit, top_level)

        if pid is None:
            pid = "__root__"
        unit_parent[uid] = pid
        groups.setdefault(pid, []).append(unit)

    # Build heading title lookup
    heading_titles: dict[str, str] = {}
    for u in top_level:
        if u.get("$type") == "heading":
            heading_titles[u["id"]] = (u.get("title") or "").strip()

    # Assign roles per group
    result: dict[str, SectionRole] = {}
    for parent_id, siblings in groups.items():
        parent_title = heading_titles.get(parent_id, "")
        count = len(siblings)

        for idx, unit in enumerate(siblings):
            uid = unit.get("id", "")
            role, focus, anti = _build_sibling_role(
                unit, idx, count, parent_title,
            )
            result[uid] = SectionRole(
                group_id=parent_id,
                parent_heading_title=parent_title,
                sibling_index=idx,
                sibling_count=count,
                role=role,
                focus_hint=focus,
                anti_repetition=anti,
            )

    # ── Post-pass: propagate heading roles to sole-child detail slots ──
    # When a detail slot is the only child under a (가)/(나)/(다) heading,
    # it inherits the heading's sibling role so that p_21 under (가) and
    # p_23 under (나) get differentiated instead of both being "general".
    for uid, role in list(result.items()):
        if role.role == "general" and role.sibling_count == 1:
            # This is a lone child — check if its parent heading has a
            # stronger role from its own sibling group.
            parent_role = result.get(role.group_id)
            if parent_role and parent_role.sibling_count > 1:
                result[uid] = SectionRole(
                    group_id=parent_role.group_id,
                    parent_heading_title=parent_role.parent_heading_title,
                    sibling_index=parent_role.sibling_index,
                    sibling_count=parent_role.sibling_count,
                    role=parent_role.role + "_detail",
                    focus_hint=parent_role.focus_hint,
                    anti_repetition=parent_role.anti_repetition,
                )

    return result


def format_section_role_block(role: SectionRole | None) -> str:
    """Format a SectionRole into a prompt-ready text block.

    Returns ``""`` when the role is None or has no useful guidance.
    """
    if role is None:
        return ""
    parts: list[str] = []
    if role.focus_hint:
        parts.append(f"Section role: {role.focus_hint}")
    if role.anti_repetition:
        parts.append(role.anti_repetition)
    if not parts:
        return ""
    return "## Section guidance\n" + "\n".join(parts) + "\n"
