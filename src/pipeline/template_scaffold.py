"""Template Scaffold — reusable form-derived structural spec (Stage G).

Extracts a ``TemplateScaffold`` from an HWPX form's IR.  The scaffold
captures the document's structural contract (zones, guidance, tables,
section hierarchy) independent of any specific project content.

The scaffold is computed once per form template at upload time and can
be cached/reused across projects that share the same form.

Usage::

    ir = HwpxToIR().convert("template.hwpx")
    InvariantExtractor.extract(ir, "col")
    scaffold = extract_template_scaffold(ir)
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from src.ir.utils import get_parent_heading_id

# ``data_table`` / ``small_table`` cells that sit in a checklist area need to
# be flagged at scaffold time so WritingSpec can route them to SKIP instead of
# LLM_GENERATE.  Detection uses two signals that must both be present:
#
#   1. The table has at least one cell whose text carries checklist intent
#      (keywords like 해당/체크/✓/선택, or typographic check boxes 표시/☑/☐/□).
#   2. The blank target cell's near-left neighbour is a non-empty label —
#      the classic "label | ☐" pair pattern.
#
# Summary and SWOT tables are excluded: they have dedicated routing paths and
# must not be affected by the checklist gate even if a stray ``□`` appears in
# one of their header cells (e.g. the radio column in ``t_2``).
_CHECK_INTENT_RE = re.compile(
    r"해당\s*(?:기술|사항).*(?:체크|✓|✔|선택|표시)"
    r"|(?:체크|✓|✔|선택|표시).*해당\s*(?:기술|사항)"
    r"|✓\s*체크|✔\s*체크"
    r"|☑|☐|□"
)
_CHECK_MARK_ONLY_RE = re.compile(r"^[✓✔☑☐□\s]+$")
_CHECKLIST_EXCLUDED_TABLE_TYPES: frozenset[str] = frozenset({
    "summary_table", "swot_table",
})


# ---------------------------------------------------------------------------
# Data structures
# ---------------------------------------------------------------------------

@dataclass
class ZoneSpec:
    """A major document zone identified by a depth-1 heading."""

    zone_id: str
    heading_id: str
    title: str
    position: int
    subsection_count: int = 0


@dataclass
class SectionSpec:
    """Per-heading reusable metadata."""

    heading_id: str
    numbering: str
    title: str
    depth: int
    position: int
    parent_heading_id: str | None
    zone_id: str
    child_heading_count: int = 0
    child_paragraph_count: int = 0
    is_draftable: bool = False


@dataclass
class GuidanceNote:
    """A ``※``-prefixed instruction note mapped to its target section."""

    unit_id: str
    text: str
    target_heading_id: str
    target_heading_title: str
    zone_id: str


@dataclass
class TableFieldSpec:
    """A single cell's role within a table."""

    cell_id: str
    row: int
    col: int
    role: str
    label: str
    slot_class: str
    is_check_only: bool = False


@dataclass
class TableSpec:
    """Structural spec for one table in the document."""

    table_id: str
    position: int
    row_count: int
    col_count: int
    zone_id: str
    table_type: str
    fields: list[TableFieldSpec] = field(default_factory=list)
    # Pass-through of additive Stage-1 hints from ``IRTable.meta`` (e.g.
    # ``{"instruction_table_candidate": True}``).  Stage 3 does not
    # reinterpret these — it only preserves them so downstream stages
    # can read structural metadata from the scaffold instead of having
    # to re-read the IR.  ``None`` when the source IR table has no meta.
    meta: dict | None = None


@dataclass
class TemplateScaffold:
    """Reusable document-shape spec extracted from a form template."""

    source_file: str
    zones: list[ZoneSpec] = field(default_factory=list)
    sections: list[SectionSpec] = field(default_factory=list)
    guidance: list[GuidanceNote] = field(default_factory=list)
    tables: list[TableSpec] = field(default_factory=list)

    def get_zone(self, zone_id: str) -> ZoneSpec | None:
        return next((z for z in self.zones if z.zone_id == zone_id), None)

    def get_section(self, heading_id: str) -> SectionSpec | None:
        return next((s for s in self.sections if s.heading_id == heading_id), None)

    def get_guidance_for_section(self, heading_id: str) -> list[GuidanceNote]:
        return [g for g in self.guidance if g.target_heading_id == heading_id]

    def get_table(self, table_id: str) -> TableSpec | None:
        return next((t for t in self.tables if t.table_id == table_id), None)


# ---------------------------------------------------------------------------
# Zone inference
# ---------------------------------------------------------------------------

_SUMMARY_TABLE_LABELS = frozenset({
    "지원사업명", "신청사업명", "주관기관", "대표이사", "사업책임자",
})


def _infer_zone_id(title: str, numbering: str) -> str:
    """Derive a stable zone_id from the depth-1 heading."""
    clean = title.strip()
    if not clean:
        return f"zone_{numbering.strip('.')}" if numbering else "zone_unknown"
    # Use numbering prefix for uniqueness
    num = numbering.strip().rstrip(".")
    return f"zone_{num}" if num else f"zone_{clean[:10]}"


def _find_zone_for_position(zones: list[ZoneSpec], position: int) -> str:
    """Find which zone a given position falls into."""
    current_zone = "zone_pre"
    for z in zones:
        if position < z.position:
            break
        current_zone = z.zone_id
    return current_zone


# ---------------------------------------------------------------------------
# Table type inference
# ---------------------------------------------------------------------------

def _classify_table(table: dict, zones: list[ZoneSpec]) -> str:
    """Classify a table's structural role."""
    cells = table.get("cells", [])
    if not cells:
        return "empty"

    col0_texts = {
        c.get("text", "").strip()
        for c in cells
        if c.get("col") == 0 and c.get("text", "").strip()
    }

    if col0_texts & _SUMMARY_TABLE_LABELS:
        return "summary_table"

    # SWOT detection
    all_texts = {
        c.get("text", "").strip().lower()
        for c in cells
        if c.get("text", "").strip()
    }
    swot_terms = {"강점", "약점", "기회", "위기", "strength", "weakness", "opportunity", "threat"}
    if sum(1 for term in swot_terms if any(term in t for t in all_texts)) >= 2:
        return "swot_table"

    row_count = max((c.get("row", 0) for c in cells), default=0) + 1
    col_count = max((c.get("col", 0) for c in cells), default=0) + 1

    if row_count <= 2 and col_count <= 2:
        return "small_table"

    return "data_table"


def _table_has_checklist_intent(table: dict) -> bool:
    """True iff any cell text in *table* signals a checklist/selection area."""
    for c in table.get("cells", []) or []:
        text = (c.get("text") or "").strip()
        if text and _CHECK_INTENT_RE.search(text):
            return True
    return False


def _is_check_only_cell(cell: dict, table: dict) -> bool:
    """Narrow rule: blank cell whose near-left is a non-empty, non-mark label.

    Applied only when the surrounding table is a checklist table (see
    :func:`_table_has_checklist_intent`) and the cell is not in column 0.
    """
    text = (cell.get("text") or "").strip()
    if text:
        return False
    row = cell.get("row", 0)
    col = cell.get("col", 0)
    if col == 0:
        return False
    for c in table.get("cells", []) or []:
        if c.get("row") == row and c.get("col") == col - 1:
            left_text = (c.get("text") or "").strip()
            if not left_text:
                return False
            # A lone check mark (like "✓") to the left is itself a check
            # cell, not a label — don't flag the adjacent blank as check-only.
            if _CHECK_MARK_ONLY_RE.match(left_text):
                return False
            return True
    return False


def _build_table_fields(table: dict, table_type: str = "") -> list[TableFieldSpec]:
    """Derive field roles for each cell in a table."""
    cells = table.get("cells", [])
    fields: list[TableFieldSpec] = []

    checklist_active = (
        table_type not in _CHECKLIST_EXCLUDED_TABLE_TYPES
        and _table_has_checklist_intent(table)
    )

    for c in cells:
        row, col = c.get("row", 0), c.get("col", 0)
        text = (c.get("text") or "").strip()
        sc = c.get("slot_class", "non_fill_target")

        if sc == "non_fill_target" and text:
            role = "label"
        elif sc == "short_value_field":
            role = "value_field"
        elif sc in ("instruction_or_example", "keyword_slot"):
            role = "instruction"
        elif sc == "detail_slot":
            role = "content_field"
        elif not text:
            role = "empty_field"
        else:
            role = "label"

        check_only = (
            checklist_active
            and not text
            and _is_check_only_cell(c, table)
        )

        fields.append(TableFieldSpec(
            cell_id=c.get("id", ""),
            row=row,
            col=col,
            role=role,
            label=text[:60],
            slot_class=sc,
            is_check_only=check_only,
        ))

    return fields


# ---------------------------------------------------------------------------
# Main extraction
# ---------------------------------------------------------------------------

def extract_template_scaffold(ir: dict) -> TemplateScaffold:
    """Extract a TemplateScaffold from a classified IR.

    The IR must have ``slot_class`` set on all units (via
    ``InvariantExtractor.extract()``).

    Args:
        ir: Classified IR dict.

    Returns:
        TemplateScaffold with zones, sections, guidance, and tables.
    """
    units = ir.get("units", [])
    source_file = ir.get("source_file", "")

    # ── 1. Zone map (depth-1 headings) ──
    zones: list[ZoneSpec] = []
    for u in units:
        if u.get("$type") == "heading" and u.get("depth") == 1:
            zid = _infer_zone_id(u.get("title", ""), u.get("numbering", ""))
            zones.append(ZoneSpec(
                zone_id=zid,
                heading_id=u["id"],
                title=u.get("title", ""),
                position=u.get("position", 0),
            ))

    # Add implicit pre-zone for content before first heading
    # (e.g. summary table, title paragraph)

    # ── 2. Section spec (all headings) ──
    heading_index: dict[str, dict] = {}
    for u in units:
        if u.get("$type") == "heading":
            heading_index[u["id"]] = u

    sections: list[SectionSpec] = []
    for u in units:
        if u.get("$type") != "heading":
            continue
        pid = get_parent_heading_id(u, units)
        zone_id = _find_zone_for_position(zones, u.get("position", 0))

        # Count children
        uid = u["id"]
        child_h = sum(
            1 for h in units
            if h.get("$type") == "heading"
            and get_parent_heading_id(h, units) == uid
        )
        child_p = sum(
            1 for p in units
            if p.get("$type") == "paragraph"
            and get_parent_heading_id(p, units) == uid
        )

        sc = u.get("slot_class", "")
        sections.append(SectionSpec(
            heading_id=uid,
            numbering=u.get("numbering", ""),
            title=u.get("title", ""),
            depth=u.get("depth", 1),
            position=u.get("position", 0),
            parent_heading_id=pid,
            zone_id=zone_id,
            child_heading_count=child_h,
            child_paragraph_count=child_p,
            is_draftable=(sc == "heading_field"),
        ))

    # Update zone subsection counts
    for z in zones:
        z.subsection_count = sum(
            1 for s in sections
            if s.zone_id == z.zone_id and s.depth == 2
        )

    # ── 3. Guidance index ──
    guidance: list[GuidanceNote] = []
    for u in units:
        if u.get("$type") != "paragraph":
            continue
        text = (u.get("text") or "").strip()
        if not text.startswith("※"):
            continue
        pid = get_parent_heading_id(u, units)
        parent_h = heading_index.get(pid) if pid else None
        ptitle = (
            f"{parent_h.get('numbering', '')} {parent_h.get('title', '')}".strip()
            if parent_h else ""
        )
        zone_id = _find_zone_for_position(zones, u.get("position", 0))
        guidance.append(GuidanceNote(
            unit_id=u["id"],
            text=text,
            target_heading_id=pid or "",
            target_heading_title=ptitle,
            zone_id=zone_id,
        ))

    # ── 4. Table specs ──
    tables: list[TableSpec] = []
    for u in units:
        if u.get("$type") != "table":
            continue
        cells = u.get("cells", [])
        if not cells:
            continue
        row_count = max((c.get("row", 0) for c in cells), default=0) + 1
        col_count = max((c.get("col", 0) for c in cells), default=0) + 1
        zone_id = _find_zone_for_position(zones, u.get("position", 0))
        ttype = _classify_table(u, zones)
        fields = _build_table_fields(u, table_type=ttype)
        # Pass-through of upstream IR hints (e.g.
        # ``instruction_table_candidate``).  Stored as None when the
        # source IR table carries no meta so the JSON shape change is
        # confined to tables that actually have hints.
        src_meta = u.get("meta") or {}
        table_meta = dict(src_meta) if src_meta else None

        tables.append(TableSpec(
            table_id=u["id"],
            position=u.get("position", 0),
            row_count=row_count,
            col_count=col_count,
            zone_id=zone_id,
            table_type=ttype,
            fields=fields,
            meta=table_meta,
        ))

    return TemplateScaffold(
        source_file=source_file,
        zones=zones,
        sections=sections,
        guidance=guidance,
        tables=tables,
    )
