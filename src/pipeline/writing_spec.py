"""Writing Spec — per-slot intermediate document plan (Stage H).

Combines Template Scaffold + ProjectBrief + slot classification into an
explicit per-slot writing plan.  Determines:
- fill_mode (direct_fill / template_fill / llm_generate / skip)
- content source (brief field, scaffold label, section guidance)
- output contract (max_chars, format, style)

The Writing Spec is built once per draft run (after scaffold + brief are
available) and replaces the simpler ``plan_slot()`` from Stage C.

``template_fill`` is the new mode: it produces values from scaffold-derived
structure + brief data without requiring LLM generation.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace

from src.pipeline.context_assembly import SlotContext
from src.pipeline.project_brief import ProjectBrief
from src.pipeline.slot_classifier import (
    CHECKLIST_OR_META,
    DETAIL_SLOT,
    INSTRUCTION_OR_EXAMPLE,
    KEYWORD_SLOT,
    NON_FILL_TARGET,
    SHORT_VALUE_FIELD,
)
from src.pipeline.template_scaffold import (
    TableSpec,
    TemplateScaffold,
)

# ---------------------------------------------------------------------------
# Fill mode constants
# ---------------------------------------------------------------------------

DIRECT_FILL = "direct_fill"
TEMPLATE_FILL = "template_fill"
LLM_GENERATE = "llm_generate"
AUTHOR_MANUAL = "author_manual"  # Phase 4: beta scope cut for unguided body narrative
SKIP = "skip"

# All valid fill modes — used by UI and scorecard.
FILL_MODES: frozenset[str] = frozenset({
    DIRECT_FILL, TEMPLATE_FILL, LLM_GENERATE, AUTHOR_MANUAL, SKIP,
})

# ---------------------------------------------------------------------------
# WritingSpec dataclass
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class WritingSpec:
    """Per-slot writing plan combining scaffold + brief + classification."""

    unit_id: str
    slot_class: str
    fill_mode: str
    field_type: str

    # Content source
    direct_value: str = ""
    brief_bucket: str = ""
    template_source: str = ""

    # Scaffold context
    zone_id: str = ""
    table_id: str = ""
    table_type: str = ""
    cell_role: str = ""
    row_label: str = ""

    # Identity routing
    field_family: str = ""

    # Guidance (Stage J) — scaffold ※ notes relevant to this slot
    guidance_notes: tuple[str, ...] = ()

    # Contracts
    hard_contract: str = ""
    skip_reason: str = ""

    # v2 additive fields — None when content_plan is not provided.
    # Attached by _attach_v2_meta; never override fill_mode or slot_class.
    v2_block_id: str | None = None
    v2_requirement_id: str | None = None
    v2_category: str | None = None
    v2_evidence_refs: tuple | None = None  # tuple of evidence-ref dicts
    v2_llm_directive: dict | None = None  # llm_directive dict from ContentPlan block


# ---------------------------------------------------------------------------
# Summary table instruction → brief mapping
# ---------------------------------------------------------------------------

# Map row labels from the summary table to brief fields or generation modes.
# When a brief field matches, use template_fill; otherwise llm_generate.
_SUMMARY_LABEL_TO_BRIEF: dict[str, str] = {
    # Project identity
    "신청사업명": "product_or_service_name",
    "상용화 대상 제품·서비스명": "product_or_service_name",
    "과제명": "product_or_service_name",
    "사업명": "product_or_service_name",
    "제품/서비스명": "product_or_service_name",
    "서비스명": "product_or_service_name",
    "제품명": "product_or_service_name",
    # Organization identity
    "주관기관": "organization_name",
    "기관명": "organization_name",
    "기업명": "organization_name",
    "회사명": "organization_name",
    "소속기관": "organization_name",
    "위탁기관": "organization_name",
    # Person identity
    "대표이사": "representative_name",
    "대표자명": "representative_name",
    "대표자": "representative_name",
    "성명": "representative_name",
    "담당자": "representative_name",
    "사업책임자": "project_lead",
    "책임자": "project_lead",
    "연구책임자": "project_lead",
}

_BRIEF_FIELD_TO_FAMILY: dict[str, str] = {
    "product_or_service_name": "project_identity",
    "organization_name": "organization_identity",
    "representative_name": "person_identity",
    "project_lead": "person_identity",
}

# Labels that indicate a narrative/summary cell (needs LLM, not template_fill)
_SUMMARY_NARRATIVE_LABELS: frozenset[str] = frozenset({
    "상용화 대상 제품·서비스 개요",
    "사업화 최종목표",
    "사업 목표 및 주요내용",
    "활용방안 및 기대효과",
})

# Instruction text patterns that indicate the cell wants a short name/label
_SHORT_NAME_INSTRUCTION_RE = re.compile(
    r"명칭\s*작성|이름.*작성|제품.*서비스\s*명"
)

# Keyword cell detection patterns (text or label content)
_KEYWORD_CELL_RE = re.compile(r"핵심\s*(?:용어|키워드)|keyword", re.IGNORECASE)
_KOREAN_KEYWORD_RE = re.compile(r"국문|한국어|korean", re.IGNORECASE)
_ENGLISH_KEYWORD_RE = re.compile(r"영문|영어|english", re.IGNORECASE)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _find_row_label(table_spec: TableSpec, row: int, col: int) -> str:
    """Find the label cell for a given row in a table spec."""
    candidates = [
        f for f in table_spec.fields
        if f.row == row and f.col < col and f.role == "label"
    ]
    if candidates:
        return candidates[-1].label.strip()
    # Fall back to col 0 of same row
    col0 = next(
        (f for f in table_spec.fields if f.row == row and f.col == 0),
        None,
    )
    return (col0.label.strip() if col0 else "")


def _find_col_label(table_spec: TableSpec, row: int, col: int) -> str:
    """Find the column header label (row 0, same col) in a table spec."""
    if row == 0:
        return ""
    header = next(
        (f for f in table_spec.fields if f.row == 0 and f.col == col),
        None,
    )
    return (header.label.strip() if header else "")


def _resolve_identity_label(
    table_spec: TableSpec, row: int, col: int, row_label: str,
) -> tuple[str, str]:
    """Resolve the best identity label and brief field for a table cell.

    Checks row label first, then column header.  Returns (label, brief_field)
    or ("", "") when no identity label matches.
    """
    if row_label:
        bf = _SUMMARY_LABEL_TO_BRIEF.get(row_label, "")
        if bf:
            return row_label, bf
    col_label = _find_col_label(table_spec, row, col)
    if col_label:
        bf = _SUMMARY_LABEL_TO_BRIEF.get(col_label, "")
        if bf:
            return col_label, bf
    return "", ""


def _brief_value(brief: ProjectBrief, field_name: str) -> str:
    """Look up a ProjectBrief field by name."""
    mapping = {
        "product_or_service_name": brief.product_or_service_name,
        "organization_name": brief.organization_name,
        "representative_name": brief.representative_name,
        "project_lead": brief.project_lead,
        "one_line_summary": brief.one_line_summary,
    }
    return mapping.get(field_name, "")


# ---------------------------------------------------------------------------
# Main spec builder
# ---------------------------------------------------------------------------

_MAX_GUIDANCE_NOTES = 3


# ---------------------------------------------------------------------------
# v2 content_plan helpers
# ---------------------------------------------------------------------------

def _build_plan_index(content_plan: dict) -> dict[tuple[str, int | None], dict]:
    """Index ContentPlan blocks by (unit_id, block_index) for O(1) lookup."""
    index: dict[tuple[str, int | None], dict] = {}
    for block in content_plan.get("blocks", []):
        anchor = block.get("template_anchor") or {}
        uid = anchor.get("unit_id", "")
        if uid:
            bi: int | None = anchor.get("block_index")
            index[(uid, bi)] = block
    return index


def _plan_sub_blocks(content_plan: dict | None, unit_id: str) -> list[int]:
    """Return sorted, deduplicated explicit block_index values for *unit_id*.

    Returns ``[]`` when:
    - *content_plan* is ``None``
    - no blocks match *unit_id*
    - all matching blocks have ``block_index=None`` (whole-cell semantics)

    Non-int and bool ``block_index`` values are ignored defensively, even
    though the router's ``validate_content_plan()`` should already reject
    them before reaching this helper.
    """
    if content_plan is None:
        return []
    seen: set[int] = set()
    for block in content_plan.get("blocks", []):
        anchor = block.get("template_anchor") or {}
        if anchor.get("unit_id", "") != unit_id:
            continue
        bi = anchor.get("block_index")
        if bi is None:
            continue
        # Reject bool (isinstance(True, int) is True in Python).
        if isinstance(bi, bool) or not isinstance(bi, int):
            continue
        seen.add(bi)
    return sorted(seen)


def _attach_v2_meta(
    spec: WritingSpec,
    unit: dict,
    plan_index: dict[tuple[str, int | None], dict],
) -> WritingSpec:
    """Return spec with v2 fields populated from matching ContentPlan block.

    Falls back to the original spec when no matching block is found.
    Never touches fill_mode, slot_class, or any v1 routing field.
    """
    bi: int | None = unit.get("block_index")
    block = plan_index.get((spec.unit_id, bi))
    if block is None:
        return spec
    refs = block.get("evidence_refs")
    directive = block.get("llm_directive") or None
    return replace(
        spec,
        v2_block_id=block.get("block_id") or None,
        v2_requirement_id=block.get("requirement_id") or None,
        v2_category=block.get("category") or None,
        v2_evidence_refs=tuple(refs) if refs else None,
        v2_llm_directive=directive if isinstance(directive, dict) else None,
    )


def _collect_guidance(
    scaffold: TemplateScaffold,
    heading_id: str,
    zone_id: str,
) -> tuple[str, ...]:
    """Collect guidance notes relevant to a narrative slot.

    Selects ※ notes for the slot's own heading first.  If the exact
    heading carries no notes (common for depth-4 ``(가)/(나)`` stubs
    that sit under a depth-3 section whose ※ guidance is attached one
    level up), walks up the heading chain until a section with notes is
    found.  The walk stops at the first ancestor that has guidance.

    Falls back to zone-level guidance only when neither the target
    heading nor any ancestor carries notes AND the zone has 3 or fewer
    notes (avoids flooding).

    Returns the first up to ``_MAX_GUIDANCE_NOTES`` unique notes, in the
    original scaffold order of the closest ancestor that carries them.
    """
    if heading_id:
        collected: list[str] = []
        current: str | None = heading_id
        while current:
            notes = scaffold.get_guidance_for_section(current)
            if notes:
                for n in notes:
                    if n.text not in collected:
                        collected.append(n.text)
                    if len(collected) >= _MAX_GUIDANCE_NOTES:
                        break
                break  # stop at the first ancestor that carries guidance
            section = scaffold.get_section(current)
            current = section.parent_heading_id if section else None
        if collected:
            return tuple(collected[:_MAX_GUIDANCE_NOTES])

    if zone_id:
        zone_notes = [g for g in scaffold.guidance if g.zone_id == zone_id]
        if 0 < len(zone_notes) <= _MAX_GUIDANCE_NOTES:
            return tuple(n.text for n in zone_notes)
    return ()


def build_writing_spec(
    unit: dict,
    ctx: SlotContext,
    scaffold: TemplateScaffold | None,
    brief: ProjectBrief,
    *,
    heading_id: str = "",
    content_plan: dict | None = None,
) -> WritingSpec:
    """Build a WritingSpec for one draftable unit.

    This replaces ``plan_slot()`` from Stage C with a richer decision
    that incorporates scaffold structure.

    Args:
        unit:         IR unit dict with slot_class.
        ctx:          Assembled SlotContext.
        scaffold:     TemplateScaffold (may be None if not available).
        brief:        Extracted ProjectBrief.
        heading_id:   Parent heading ID for guidance lookup (optional).
        content_plan: Optional v2 ContentPlan dict.  When provided the
                      returned spec gains v2_block_id, v2_requirement_id,
                      v2_category, and v2_evidence_refs from the matching
                      block.  All v1 routing (fill_mode, slot_class) is
                      unchanged.

    Returns:
        WritingSpec with fill_mode and content source determined.
    """
    spec = _build_writing_spec_core(unit, ctx, scaffold, brief, heading_id=heading_id)
    if content_plan is None:
        return spec
    plan_index = _build_plan_index(content_plan)
    return _attach_v2_meta(spec, unit, plan_index)


def _build_writing_spec_core(
    unit: dict,
    ctx: SlotContext,
    scaffold: TemplateScaffold | None,
    brief: ProjectBrief,
    *,
    heading_id: str = "",
) -> WritingSpec:
    """Internal: v1 routing logic unchanged from the original build_writing_spec."""
    uid = unit.get("id", "")
    sc = ctx.slot_class
    ft = ctx.field_type
    hc = ctx.hard_constraint

    # Resolve scaffold metadata for this unit
    zone_id = ""
    table_id = ""
    table_type = ""
    cell_role = ""
    row_label = ""
    table_spec: TableSpec | None = None

    is_check_only = False
    if scaffold and unit.get("$type") == "table_cell":
        tid = unit.get("table_id", "")
        table_spec = scaffold.get_table(tid)
        if table_spec:
            table_id = tid
            table_type = table_spec.table_type
            zone_id = table_spec.zone_id
            row = unit.get("row", 0)
            col = unit.get("col", 0)
            field_spec = next(
                (f for f in table_spec.fields if f.cell_id == uid), None
            )
            if field_spec:
                cell_role = field_spec.role
                is_check_only = field_spec.is_check_only
            row_label = _find_row_label(table_spec, row, col)

    if scaffold and not zone_id:
        sec = scaffold.get_section(unit.get("id", ""))
        if sec:
            zone_id = sec.zone_id

    # ── Check-only cell gate (must precede all downstream routing) ──
    # Blank cells in a checklist table (e.g. AI-technology check grid with
    # header "해당 기술에 ✓체크") must never be prose-generated.  The
    # scaffold flags these structurally via ``TableFieldSpec.is_check_only``;
    # we short-circuit here so neither identity routing, ancestor-guidance
    # propagation, nor the LLM_GENERATE branch can override it.
    if is_check_only:
        return WritingSpec(
            unit_id=uid, slot_class=sc, fill_mode=SKIP, field_type=ft,
            zone_id=zone_id, table_id=table_id, table_type=table_type,
            cell_role=cell_role, row_label=row_label,
            skip_reason="Check-only cell in checklist table",
        )

    # ── Summary table keyword cells (override non_fill_target) ──
    # Keyword cells in summary tables contain instruction text like
    # "핵심용어(국문) 5개 이내 작성" but are non_fill_target because they
    # don't start with ○.  The scaffold + brief can fill them directly.
    if table_type == "summary_table" and sc == NON_FILL_TARGET:
        unit_text = (unit.get("text") or "").strip()
        # Only target cells whose own text contains the keyword instruction
        # pattern (not pure sub-labels like "국문" or "영문").
        if _KEYWORD_CELL_RE.search(unit_text) and len(unit_text) > 10:
            if _ENGLISH_KEYWORD_RE.search(unit_text) and brief.english_keywords:
                kw_val = ", ".join(brief.english_keywords[:5])
                return WritingSpec(
                    unit_id=uid, slot_class="keyword_slot",
                    fill_mode=TEMPLATE_FILL, field_type="keyword_field",
                    direct_value=kw_val, brief_bucket="english_keywords",
                    template_source="summary_keyword_en",
                    zone_id=zone_id, table_id=table_id, table_type=table_type,
                    cell_role=cell_role, row_label=row_label,
                    hard_contract="Comma-separated English keywords from brief",
                )
            if brief.korean_keywords:
                kw_val = ", ".join(brief.korean_keywords[:5])
                return WritingSpec(
                    unit_id=uid, slot_class="keyword_slot",
                    fill_mode=TEMPLATE_FILL, field_type="keyword_field",
                    direct_value=kw_val, brief_bucket="korean_keywords",
                    template_source="summary_keyword_kr",
                    zone_id=zone_id, table_id=table_id, table_type=table_type,
                    cell_role=cell_role, row_label=row_label,
                    hard_contract="Comma-separated Korean keywords from brief",
                )
        # English keyword cell: "영문" label + text containing keyword pattern
        if _ENGLISH_KEYWORD_RE.search(unit_text) and len(unit_text) > 10:
            if _KEYWORD_CELL_RE.search(unit_text) and brief.english_keywords:
                kw_val = ", ".join(brief.english_keywords[:5])
                return WritingSpec(
                    unit_id=uid, slot_class="keyword_slot",
                    fill_mode=TEMPLATE_FILL, field_type="keyword_field",
                    direct_value=kw_val, brief_bucket="english_keywords",
                    template_source="summary_keyword_en",
                    zone_id=zone_id, table_id=table_id, table_type=table_type,
                    cell_role=cell_role, row_label=row_label,
                    hard_contract="Comma-separated English keywords from brief",
                )

    # ── Non-draftable → skip ──
    if sc in (NON_FILL_TARGET, CHECKLIST_OR_META):
        return WritingSpec(
            unit_id=uid, slot_class=sc, fill_mode=SKIP, field_type=ft,
            zone_id=zone_id, skip_reason=f"Slot class '{sc}' is not a fill target",
        )

    # ── Summary table instruction cells → template_fill or llm_generate ──
    if sc == INSTRUCTION_OR_EXAMPLE and table_type == "summary_table":
        # Check if this is a short-name instruction that can be template_filled
        brief_field = _SUMMARY_LABEL_TO_BRIEF.get(row_label, "")
        if brief_field:
            family = _BRIEF_FIELD_TO_FAMILY.get(brief_field, "")
            val = _brief_value(brief, brief_field)
            if val:
                return WritingSpec(
                    unit_id=uid, slot_class=sc, fill_mode=TEMPLATE_FILL,
                    field_type="short_label", direct_value=val,
                    brief_bucket=brief_field, template_source="summary_table_label",
                    zone_id=zone_id, table_id=table_id, table_type=table_type,
                    cell_role=cell_role, row_label=row_label,
                    field_family=family,
                    hard_contract="Short value from project brief",
                )
            if family:
                return WritingSpec(
                    unit_id=uid, slot_class=sc, fill_mode=SKIP,
                    field_type="short_label",
                    zone_id=zone_id, table_id=table_id, table_type=table_type,
                    cell_role=cell_role, row_label=row_label,
                    field_family=family,
                    skip_reason=f"Identity label '{row_label}' but no brief value for {brief_field}",
                )

        # Check instruction text for short-name pattern
        unit_text = (unit.get("text") or "").strip()
        if _SHORT_NAME_INSTRUCTION_RE.search(unit_text):
            val = brief.product_or_service_name
            if val:
                return WritingSpec(
                    unit_id=uid, slot_class=sc, fill_mode=TEMPLATE_FILL,
                    field_type="short_label", direct_value=val,
                    brief_bucket="product_or_service_name",
                    template_source="instruction_name_pattern",
                    zone_id=zone_id, table_id=table_id, table_type=table_type,
                    cell_role=cell_role, row_label=row_label,
                    hard_contract="Product/service name from brief",
                )

        # Narrative summary cells → llm_generate (not skip)
        if row_label in _SUMMARY_NARRATIVE_LABELS:
            gn = _collect_guidance(scaffold, heading_id, zone_id) if scaffold else ()
            return WritingSpec(
                unit_id=uid, slot_class=sc, fill_mode=LLM_GENERATE,
                field_type="general_content",
                zone_id=zone_id, table_id=table_id, table_type=table_type,
                cell_role=cell_role, row_label=row_label,
                hard_contract=hc,
                template_source="summary_narrative",
                guidance_notes=gn,
            )

    # ── Non-summary instruction/example → skip ──
    if sc == INSTRUCTION_OR_EXAMPLE:
        return WritingSpec(
            unit_id=uid, slot_class=sc, fill_mode=SKIP, field_type=ft,
            zone_id=zone_id,
            skip_reason="Instruction/example slot — preserved, not filled",
        )

    # ── Table identity label override (any scaffolded table) ──
    # Blank cells (short_value_field / detail_slot) whose scaffold row_label
    # or column header matches a known identity label get routed
    # deterministically.  Works across summary_table, data_table, and
    # small_table contexts — catches cases where classification-time label
    # lookup was weak or missing.
    if (table_spec and sc in (SHORT_VALUE_FIELD, DETAIL_SLOT)):
        id_label, brief_field = _resolve_identity_label(
            table_spec, unit.get("row", 0), unit.get("col", 0), row_label,
        )
        if brief_field:
            family = _BRIEF_FIELD_TO_FAMILY.get(brief_field, "")
            val = _brief_value(brief, brief_field)
            if val:
                return WritingSpec(
                    unit_id=uid, slot_class=sc, fill_mode=DIRECT_FILL,
                    field_type=family or ft, direct_value=val,
                    brief_bucket=brief_field,
                    template_source="identity_label",
                    zone_id=zone_id, table_id=table_id, table_type=table_type,
                    cell_role=cell_role, row_label=row_label,
                    field_family=family,
                    hard_contract=f"Short identity value ({brief_field})",
                )
            return WritingSpec(
                unit_id=uid, slot_class=sc, fill_mode=SKIP,
                field_type=family or ft,
                zone_id=zone_id, table_id=table_id, table_type=table_type,
                cell_role=cell_role, row_label=row_label,
                field_family=family,
                skip_reason=f"Identity label '{id_label}' but no brief value for {brief_field}",
            )

    # ── Short value fields → direct_fill or skip ──
    if sc == SHORT_VALUE_FIELD:
        direct = ctx.direct_fill_value
        subtype = unit.get("slot_label_subtype", "")
        bucket_map = {
            "person": "representative_name",
            "organization": "organization_name",
            "short_label": "product_or_service_name",
        }
        bucket = bucket_map.get(subtype, "")
        if direct:
            return WritingSpec(
                unit_id=uid, slot_class=sc, fill_mode=DIRECT_FILL,
                field_type=ft, direct_value=direct, brief_bucket=bucket,
                zone_id=zone_id, hard_contract=hc,
            )
        return WritingSpec(
            unit_id=uid, slot_class=sc, fill_mode=SKIP, field_type=ft,
            zone_id=zone_id, hard_contract=hc,
            skip_reason=f"No confident brief value for short_value_field (subtype='{subtype}')",
        )

    # ── Keyword slots → direct_fill or skip ──
    if sc == KEYWORD_SLOT:
        direct = ctx.direct_fill_value
        if direct:
            return WritingSpec(
                unit_id=uid, slot_class=sc, fill_mode=DIRECT_FILL,
                field_type=ft, direct_value=direct, brief_bucket="korean_keywords",
                zone_id=zone_id, hard_contract=hc,
            )
        return WritingSpec(
            unit_id=uid, slot_class=sc, fill_mode=SKIP, field_type=ft,
            zone_id=zone_id, hard_contract=hc,
            skip_reason="No keywords available in project brief",
        )

    # ── Heading / detail → llm_generate or author_manual (Phase 4 beta cut) ──
    gn = _collect_guidance(scaffold, heading_id, zone_id) if scaffold else ()

    # Beta scope cut: route high-risk body narrative slots to author_manual.
    # Headings always stay on llm_generate (heading contract enforces shape).
    # Detail slots route to author_manual when:
    #   - they are SWOT body cells (no scaffold guidance for quadrant content), or
    #   - they have no scaffold guidance AND no strong table context
    # Detail slots with scaffold guidance keep llm_generate (form tells the
    # model what the section must cover).
    if sc == DETAIL_SLOT:
        is_swot_body = table_type == "swot_table" and cell_role == "content_field"
        is_unguided_body = not gn and table_type not in ("summary_table",)
        if is_swot_body or is_unguided_body:
            reason = (
                "Beta: SWOT quadrant body — author manually"
                if is_swot_body
                else "Beta: unguided body narrative — author manually"
            )
            return WritingSpec(
                unit_id=uid, slot_class=sc, fill_mode=AUTHOR_MANUAL,
                field_type=ft, zone_id=zone_id,
                table_id=table_id, table_type=table_type,
                cell_role=cell_role, row_label=row_label,
                guidance_notes=gn,
                hard_contract=hc, skip_reason=reason,
            )

    return WritingSpec(
        unit_id=uid, slot_class=sc, fill_mode=LLM_GENERATE,
        field_type=ft, zone_id=zone_id,
        table_id=table_id, table_type=table_type,
        cell_role=cell_role, row_label=row_label,
        hard_contract=hc, guidance_notes=gn,
    )
