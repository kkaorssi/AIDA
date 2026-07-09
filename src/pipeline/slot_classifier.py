"""Unified slot classification for AIDA draft pipeline (Stage A).

Assigns each IR unit a stable ``slot_class`` that downstream stages
(draft collection, prompt building, validation) read instead of
re-deriving the target type from scattered heuristics.

Slot classes
------------
- ``short_value_field``   — person name, org name, project name, date, phone, etc.
- ``heading_field``       — structural heading that needs a concise title
- ``detail_slot``         — paragraph or cell that takes prose content
- ``keyword_slot``        — comma-separated keyword/term list
- ``instruction_or_example`` — ○-prefixed instruction to follow (format-guided)
- ``checklist_or_meta``   — check-only / selection-only area (never drafted)
- ``non_fill_target``     — authored content, guidance notes, labels, images, etc.

Classification is deterministic and runs once at upload time (inside
``InvariantExtractor.extract``).  The result is stored on each unit dict
as ``unit["slot_class"]``.
"""

from __future__ import annotations

import re

# ---------------------------------------------------------------------------
# Label sets — strong indicators for short-value fields
# ---------------------------------------------------------------------------

PERSON_FIELD_LABELS: frozenset[str] = frozenset({
    "사업책임자", "대표이사", "대표자명", "대표자", "담당자", "연구책임자",
    "참여연구원", "책임자", "성명", "이름",
})

ORG_FIELD_LABELS: frozenset[str] = frozenset({
    "기관명", "소속기관", "회사명", "단체명", "기업명", "주관기관", "위탁기관",
})

SHORT_LABEL_FIELDS: frozenset[str] = frozenset({
    "지원사업명", "사업명", "과제명", "과제번호", "사업분야", "기술분야",
    "신청사업명", "제품/서비스명", "서비스명", "제품명",
    "연락처", "전화번호", "팩스번호", "이메일", "주소", "소재지",
    "설립일", "사업기간", "신청일", "총사업비", "자기부담금", "정부출연금",
})

ALL_SHORT_VALUE_LABELS: frozenset[str] = (
    PERSON_FIELD_LABELS | ORG_FIELD_LABELS | SHORT_LABEL_FIELDS
)

# ---------------------------------------------------------------------------
# Pattern regexes
# ---------------------------------------------------------------------------

PLACEHOLDER_MARKER_RE = re.compile(r"^[-○●·]+$")

KEYWORD_FIELD_RE = re.compile(r"핵심\s*용어|키워드|keyword", re.IGNORECASE)

FORMAT_INSTRUCTION_RE = re.compile(
    r"\d+개\s*이내|쉼표로\s*구분|해당\s*사항.*(?:체크|✓|선택)"
)

CHECKLIST_RE = re.compile(
    r"해당.*(?:체크|✓|✔|선택|표시)|(?:체크|✓|✔|선택|표시).*해당"
    r"|해당\s*사항\s*없"
)

INSTRUCTION_VERBS_RE = re.compile(r"작성|기재|입력|서술|기술|요약|정리|제시|기입")

# ---------------------------------------------------------------------------
# Slot class constants
# ---------------------------------------------------------------------------

SHORT_VALUE_FIELD = "short_value_field"
HEADING_FIELD = "heading_field"
DETAIL_SLOT = "detail_slot"
KEYWORD_SLOT = "keyword_slot"
INSTRUCTION_OR_EXAMPLE = "instruction_or_example"
CHECKLIST_OR_META = "checklist_or_meta"
NON_FILL_TARGET = "non_fill_target"

DRAFTABLE_CLASSES: frozenset[str] = frozenset({
    SHORT_VALUE_FIELD,
    HEADING_FIELD,
    DETAIL_SLOT,
    KEYWORD_SLOT,
    INSTRUCTION_OR_EXAMPLE,
})

# Map slot_class → prompt-builder field type (for backward compat with
# _FIELD_TYPE_BLOCKS in prompt_builder.py).
SLOT_CLASS_TO_FIELD_TYPE: dict[str, str] = {
    SHORT_VALUE_FIELD: "short_label",
    HEADING_FIELD: "heading_title",
    DETAIL_SLOT: "general_content",
    KEYWORD_SLOT: "keyword_field",
    INSTRUCTION_OR_EXAMPLE: "instruction_template",
    CHECKLIST_OR_META: "general_content",
    NON_FILL_TARGET: "general_content",
}

# Refined mapping for short_value sub-types detected via label.
# Stored as ``unit["slot_label_subtype"]`` when a specific label match is found.
LABEL_SUBTYPE_TO_FIELD_TYPE: dict[str, str] = {
    "person": "person_identity",
    "organization": "organization_name",
    "short_label": "short_label",
}


# ---------------------------------------------------------------------------
# Table cell label lookup (extracted from prompt_builder._detect_field_type)
# ---------------------------------------------------------------------------

def _lookup_table_cell_label(
    unit: dict,
    parent_table: dict | None,
) -> str:
    """Find the structural label for a table cell from its parent table.

    Checks (in priority order):
      1. Near-left neighbour (same row, col − 1)
      2. Row header (same row, col 0)
      3. Column header (row 0, same col)

    Returns the label text (may be empty).
    """
    if parent_table is None:
        return ""
    row, col = unit.get("row", 0), unit.get("col", 0)
    cells = parent_table.get("cells", [])
    cell_map: dict[tuple[int, int], str] = {
        (c.get("row", 0), c.get("col", 0)): (c.get("text") or "").strip()
        for c in cells
    }
    near_left = cell_map.get((row, col - 1), "") if col > 0 else ""
    row_header = cell_map.get((row, 0), "") if col > 0 else ""
    col_header = cell_map.get((0, col), "")
    return near_left or row_header or col_header


def _match_short_value_label(label_text: str) -> str:
    """Return the label subtype if *label_text* matches a known short-value pattern.

    Returns ``"person"``, ``"organization"``, ``"short_label"``, or ``""``.
    """
    if not label_text:
        return ""
    for lbl in PERSON_FIELD_LABELS:
        if lbl in label_text:
            return "person"
    for lbl in ORG_FIELD_LABELS:
        if lbl in label_text:
            return "organization"
    for lbl in SHORT_LABEL_FIELDS:
        if lbl in label_text:
            return "short_label"
    return ""


# ---------------------------------------------------------------------------
# Main classifier
# ---------------------------------------------------------------------------

def classify_unit(unit: dict, *, parent_table: dict | None = None) -> str:
    """Assign a slot class to *unit*.

    This is the single source of truth for target classification.
    Called once per unit at upload time from ``InvariantExtractor``.

    The function also sets ``unit["slot_label_subtype"]`` when a specific
    short-value label match is found (e.g. ``"person"``, ``"organization"``).

    Args:
        unit:         IR unit dict (heading, paragraph, table_cell, table, image, …).
        parent_table: For ``table_cell`` units, the parent table dict containing
                      all sibling cells (needed for label lookup).

    Returns:
        One of the slot class constants.
    """
    utype = unit.get("$type", "")

    # ── Images and tables (container) are never fill targets ──
    if utype in ("image", "table", "document"):
        return NON_FILL_TARGET

    # ── Headings ──
    if utype == "heading":
        title = (unit.get("title") or "").strip()
        numbering = (unit.get("numbering") or "").strip()
        if not title or title == numbering:
            return HEADING_FIELD
        return NON_FILL_TARGET

    # ── Table cells ──
    if utype == "table_cell":
        text = (unit.get("text") or "").strip()

        # Blank cell — classify via label lookup
        if not text:
            label = _lookup_table_cell_label(unit, parent_table)
            subtype = _match_short_value_label(label)
            if subtype:
                unit["slot_label_subtype"] = subtype
                return SHORT_VALUE_FIELD
            # Instruction-only tables (Stage-1 metadata hint on the parent
            # table): blank cells in such tables are padding inside an
            # instruction surface, not body content.  Classify as
            # instruction_or_example so downstream routing treats them
            # like other instruction cells instead of drafting prose
            # into them.  Runs AFTER identity-label lookup so the rare
            # case of an identity cell inside an instruction table still
            # stays short_value_field.
            if parent_table is not None:
                meta = parent_table.get("meta") or {}
                if meta.get("instruction_table_candidate"):
                    return INSTRUCTION_OR_EXAMPLE
            return DETAIL_SLOT

        # ○-prefixed cell — check for checklist / keyword / instruction
        if text.startswith("○"):
            body = text[1:].strip()
            if not body:
                return DETAIL_SLOT
            if CHECKLIST_RE.search(body):
                return CHECKLIST_OR_META
            if KEYWORD_FIELD_RE.search(body):
                return KEYWORD_SLOT
            if FORMAT_INSTRUCTION_RE.search(body):
                return INSTRUCTION_OR_EXAMPLE
            if INSTRUCTION_VERBS_RE.search(body) or len(body) > 20:
                return INSTRUCTION_OR_EXAMPLE
            return NON_FILL_TARGET

        # Non-empty, non-○ cell — already has content
        return NON_FILL_TARGET

    # ── Paragraphs ──
    if utype == "paragraph":
        text = (unit.get("text") or "").strip()

        if not text:
            return DETAIL_SLOT

        # Bare structural marker (e.g. lone "-" or "○")
        if PLACEHOLDER_MARKER_RE.fullmatch(text):
            return DETAIL_SLOT

        if text.startswith("○"):
            body = text[1:].strip()
            if not body:
                return DETAIL_SLOT
            if CHECKLIST_RE.search(body):
                return CHECKLIST_OR_META
            if KEYWORD_FIELD_RE.search(body):
                return KEYWORD_SLOT
            if FORMAT_INSTRUCTION_RE.search(body):
                return INSTRUCTION_OR_EXAMPLE
            if len(body) <= 20 and not INSTRUCTION_VERBS_RE.search(body):
                return NON_FILL_TARGET
            return INSTRUCTION_OR_EXAMPLE

        # ※-prefixed guidance, or any other non-empty paragraph → not draftable
        return NON_FILL_TARGET

    # ── Unknown unit type ──
    return NON_FILL_TARGET


def classify_ir_units(ir: dict) -> None:
    """Classify all units in *ir* in-place, setting ``slot_class`` on each.

    For table cells, the parent table is resolved automatically.
    """
    units = ir.get("units", [])
    for unit in units:
        utype = unit.get("$type", "")
        if utype == "table":
            unit["slot_class"] = classify_unit(unit)
            for cell in unit.get("cells", []):
                cell["slot_class"] = classify_unit(cell, parent_table=unit)
        else:
            unit["slot_class"] = classify_unit(unit)
