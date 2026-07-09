"""IR dataclass definitions matching docs/IR_SPEC.md."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Optional

# Single source of truth for which field each unit type exposes for editing.
# Imported by src/ir/converter.py (to populate writable_fields on units) and
# by src/pipeline/steps.py (to derive FIELD_MAP).
WRITABLE_FIELDS_MAP: dict[str, list[str]] = {
    "paragraph":  ["text"],
    "heading":    ["title"],
    "document":   ["summary"],
    "table_cell": ["text"],
}


@dataclass
class IRPreservedParagraph:
    styleIDRef: str
    paraPrIDRef: str
    charPrIDRef: str
    prefix: str

    def to_dict(self) -> dict:
        return {"styleIDRef": self.styleIDRef, "paraPrIDRef": self.paraPrIDRef,
                "charPrIDRef": self.charPrIDRef, "prefix": self.prefix}


@dataclass
class IRPreservedHeading:
    styleIDRef: str
    paraPrIDRef: str
    charPrIDRef: str

    def to_dict(self) -> dict:
        return {"styleIDRef": self.styleIDRef, "paraPrIDRef": self.paraPrIDRef,
                "charPrIDRef": self.charPrIDRef}


@dataclass
class IRPreservedTable:
    child_index: int
    border_fill_id: str
    table_width_hwpx: int

    def to_dict(self) -> dict:
        return {"child_index": self.child_index, "border_fill_id": self.border_fill_id,
                "table_width_hwpx": self.table_width_hwpx}


@dataclass
class IRPreservedTableCell:
    col_span: int
    row_span: int
    styleIDRef: str
    paraPrIDRef: str
    charPrIDRef: str
    border_fill_id: str

    def to_dict(self) -> dict:
        return {"col_span": self.col_span, "row_span": self.row_span,
                "styleIDRef": self.styleIDRef, "paraPrIDRef": self.paraPrIDRef,
                "charPrIDRef": self.charPrIDRef, "border_fill_id": self.border_fill_id}


@dataclass
class IRPreservedImage:
    binary_item_id: str
    width_hwpx: int
    height_hwpx: int
    child_index: int

    def to_dict(self) -> dict:
        return {"binary_item_id": self.binary_item_id, "width_hwpx": self.width_hwpx,
                "height_hwpx": self.height_hwpx, "child_index": self.child_index}


@dataclass
class IRParagraph:
    id: str
    position: int
    level: str
    text: str
    embedding_text: str
    constraints: dict
    preserved: IRPreservedParagraph
    writable_fields: list[str]

    def to_dict(self) -> dict:
        return {"$type": "paragraph", "id": self.id, "position": self.position,
                "level": self.level, "text": self.text, "embedding_text": self.embedding_text,
                "constraints": self.constraints, "preserved": self.preserved.to_dict(),
                "writable_fields": self.writable_fields}


@dataclass
class IRHeading:
    id: str
    position: int
    depth: int
    numbering: str
    title: str
    embedding_text: str
    constraints: dict
    preserved: IRPreservedHeading
    writable_fields: list[str]

    def to_dict(self) -> dict:
        return {"$type": "heading", "id": self.id, "position": self.position,
                "depth": self.depth, "numbering": self.numbering, "title": self.title,
                "embedding_text": self.embedding_text, "constraints": self.constraints,
                "preserved": self.preserved.to_dict(),
                "writable_fields": self.writable_fields}


@dataclass
class IRTableCell:
    id: str
    table_id: str
    row: int
    col: int
    is_header: bool
    text: str
    embedding_text: str
    constraints: dict
    preserved: IRPreservedTableCell
    writable_fields: list[str]
    # Inspection-only structured view of the cell's internal paragraphs.
    # Flat ``text`` stays as the single source of truth for all existing
    # consumers (writing_spec, prompt_builder, reconstruction).  ``blocks``
    # is additive metadata: one entry per ``<hp:p>`` inside the cell.
    blocks: list[dict] | None = None

    def to_dict(self) -> dict:
        out = {"$type": "table_cell", "id": self.id, "table_id": self.table_id,
               "row": self.row, "col": self.col, "is_header": self.is_header,
               "text": self.text, "embedding_text": self.embedding_text,
               "constraints": self.constraints, "preserved": self.preserved.to_dict(),
               "writable_fields": self.writable_fields}
        if self.blocks:
            out["blocks"] = list(self.blocks)
        return out


@dataclass
class IRTable:
    id: str
    position: int
    caption: Optional[str]
    row_count: int
    col_count: int
    embedding_text: str
    cells: list[IRTableCell]
    preserved: IRPreservedTable
    # Additive Stage-1 hints that later stages may read but must not
    # depend on for routing (classification / fill_mode / SKIP stay
    # untouched).  Keys are inspection-grade only; e.g.
    # ``{"instruction_table_candidate": True}`` is set when the cell
    # text includes typical "작성요령 / 유의사항 / 작성방법" form
    # meta-titles so a downstream stage can later decide what to do.
    meta: Optional[dict] = None

    def to_dict(self) -> dict:
        out = {"$type": "table", "id": self.id, "position": self.position,
               "caption": self.caption, "row_count": self.row_count,
               "col_count": self.col_count, "embedding_text": self.embedding_text,
               "cells": [c.to_dict() for c in self.cells],
               "preserved": self.preserved.to_dict()}
        if self.meta:
            out["meta"] = dict(self.meta)
        return out


@dataclass
class IRImage:
    id: str
    position: int
    format: str
    width_cm: Optional[float]
    height_cm: Optional[float]
    context_before: str
    context_after: str
    embedding_text: str
    preserved: IRPreservedImage

    def to_dict(self) -> dict:
        return {"$type": "image", "id": self.id, "position": self.position,
                "format": self.format, "width_cm": self.width_cm,
                "height_cm": self.height_cm, "context_before": self.context_before,
                "context_after": self.context_after, "embedding_text": self.embedding_text,
                "preserved": self.preserved.to_dict()}


@dataclass
class IRDocument:
    source_file: str
    created_at: str
    summary: str
    external_context: None
    style_registry: dict
    units: list[Any]
    writable_fields: list[str]

    def to_dict(self) -> dict:
        return {"$type": "document", "source_file": self.source_file,
                "created_at": self.created_at, "summary": self.summary,
                "external_context": self.external_context,
                "style_registry": self.style_registry,
                "units": [u.to_dict() for u in self.units],
                "writable_fields": self.writable_fields}
