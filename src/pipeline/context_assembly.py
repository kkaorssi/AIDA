"""Context Assets and per-slot Context Assembly (Stage B.5).

Provides:
- ``ContextAssets``: document-level reusable context computed once per draft run
- ``SlotContext``:   per-slot structured context assembled from assets + local info
- ``build_context_assets()``: factory for ContextAssets
- ``assemble_slot_context()``: per-slot assembly entry point

The assembly seam replaces ad-hoc context concatenation with a structured
pipeline that later stages (Slot Assignment Plan, Section Storyboard) can
extend without changing the per-slot generation code.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from src.pipeline.project_brief import ProjectBrief
from src.pipeline.section_planner import SectionRole
from src.pipeline.slot_classifier import (
    KEYWORD_SLOT,
    LABEL_SUBTYPE_TO_FIELD_TYPE,
    SHORT_VALUE_FIELD,
    SLOT_CLASS_TO_FIELD_TYPE,
)


# ---------------------------------------------------------------------------
# Hard constraint strings by slot class
# ---------------------------------------------------------------------------

_SLOT_HARD_CONSTRAINTS: dict[str, str] = {
    "short_value_field": (
        "This slot expects a SHORT factual value (name, date, number, label). "
        "Maximum ~30 characters. No sentences, no descriptions."
    ),
    "heading_field": (
        "This slot expects a SHORT section title (5–15 characters). "
        "No full sentences. No numbering prefix."
    ),
    "keyword_slot": (
        "This slot expects comma-separated keywords (3–5 terms). "
        "No sentences, no descriptions."
    ),
    "instruction_or_example": (
        "This slot contains a formatting instruction. "
        "Follow the instruction format exactly."
    ),
    "detail_slot": "",
}


# ---------------------------------------------------------------------------
# Data structures
# ---------------------------------------------------------------------------

@dataclass
class ContextAssets:
    """Document-level reusable context, computed once per draft run.

    Created by ``build_context_assets()`` before the per-slot loop.
    """

    brief: ProjectBrief
    brief_prompt_block: str
    doc_summary: str
    background_text: str
    document_heading_outline: str

    def brief_value_for_subtype(self, subtype: str) -> str:
        """Return the brief field value matching a slot_label_subtype.

        Returns ``""`` if the subtype has no matching brief field or the
        field is empty.
        """
        mapping: dict[str, str] = {
            "person": self.brief.representative_name,
            "organization": self.brief.organization_name,
            "short_label": self.brief.product_or_service_name,
        }
        return mapping.get(subtype, "")


@dataclass
class SlotContext:
    """Per-slot structured context assembled from assets + local section info.

    Consumed by prompt building to construct the LLM message.
    """

    # From assets (document-level)
    brief: ProjectBrief
    brief_prompt_block: str
    doc_summary: str
    background_text: str

    # Per-slot classification
    slot_class: str
    field_type: str
    hard_constraint: str

    # Local section context
    parent_heading_title: str
    context_units: list[dict] = field(default_factory=list)
    local_marker: str = ""

    # Direct-fill value: when the brief provides an exact value for this
    # slot (e.g. org name, person name), stored here for code-level fill
    # without requiring an LLM call.  Empty means LLM generation needed.
    direct_fill_value: str = ""

    # Stage D: section storyboard role for sibling differentiation.
    section_role: SectionRole | None = None


# ---------------------------------------------------------------------------
# Factory functions
# ---------------------------------------------------------------------------

def build_context_assets(
    brief: ProjectBrief,
    doc_summary: str,
    background_text: str,
    ir: dict,
) -> ContextAssets:
    """Build document-level context assets once per draft run.

    Args:
        brief:           Pre-extracted ProjectBrief.
        doc_summary:     Document-level summary from vector store.
        background_text: Raw user-provided background text.
        ir:              Full IR dict (used for heading outline).

    Returns:
        ContextAssets ready for per-slot assembly.
    """
    heading_lines: list[str] = []
    for unit in ir.get("units", []):
        if unit.get("$type") == "heading":
            depth = unit.get("depth", 1)
            indent = "  " * (depth - 1)
            numbering = unit.get("numbering", "")
            title = unit.get("title", "")
            label = f"{numbering} {title}".strip() or "(blank)"
            heading_lines.append(f"{indent}{label}")

    return ContextAssets(
        brief=brief,
        brief_prompt_block=brief.to_prompt_block(),
        doc_summary=doc_summary or "",
        background_text=background_text,
        document_heading_outline="\n".join(heading_lines) if heading_lines else "",
    )


def assemble_slot_context(
    unit: dict,
    assets: ContextAssets,
    *,
    context_units: list[dict] | None = None,
    parent_heading_title: str = "",
    local_marker: str = "",
    section_role: SectionRole | None = None,
) -> SlotContext:
    """Assemble per-slot context from assets and local section info.

    Args:
        unit:                 The IR unit dict being drafted.
        assets:               Document-level ContextAssets.
        context_units:        Section-range context units (from vector store).
        parent_heading_title: Title of the nearest parent heading.
        local_marker:         Detected structural marker prefix (e.g. ``"- "``).
        section_role:         Storyboard role from ``build_section_storyboard()``.

    Returns:
        SlotContext ready for prompt building.
    """
    sc = unit.get("slot_class", "detail_slot")
    subtype = unit.get("slot_label_subtype", "")

    # Derive field_type from slot_class + subtype
    if subtype:
        ft = LABEL_SUBTYPE_TO_FIELD_TYPE.get(subtype, "general_content")
    else:
        ft = SLOT_CLASS_TO_FIELD_TYPE.get(sc, "general_content")

    hard = _SLOT_HARD_CONSTRAINTS.get(sc, "")

    # Direct-fill: if the brief has an exact value for a short_value_field
    direct = ""
    if sc == SHORT_VALUE_FIELD and subtype:
        direct = assets.brief_value_for_subtype(subtype)
    elif sc == KEYWORD_SLOT:
        if assets.brief.korean_keywords:
            direct = ", ".join(assets.brief.korean_keywords)

    return SlotContext(
        brief=assets.brief,
        brief_prompt_block=assets.brief_prompt_block,
        doc_summary=assets.doc_summary,
        background_text=assets.background_text,
        slot_class=sc,
        field_type=ft,
        hard_constraint=hard,
        parent_heading_title=parent_heading_title,
        context_units=context_units or [],
        local_marker=local_marker,
        direct_fill_value=direct,
        section_role=section_role,
    )
