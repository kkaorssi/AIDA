"""HwpxEngineAdapter — implements DocumentEngine over HwpxDocument.

Uses only the 8 public methods of ``HwpxDocument`` that the drafting pipeline
actually needs: ``open``, ``save``, ``get_children``, ``set_global_child``,
``clone_para_with_text``, ``get_cell``, ``set_cell_text``,
``set_cell_text_multiline``.  The rest of ``hwpx_engine.py`` is unused by
this adapter.
"""

from __future__ import annotations

import shutil
from typing import Any

from src.doc_engine.base import DocumentEngineError
from src.hwpx_engine.hwpx_engine import HwpxDocument
from src.pipeline.patch_contract import (
    KIND_DOCUMENT,
    KIND_HEADING,
    KIND_PARAGRAPH,
    KIND_TABLE_CELL,
    OP_SET_CELL_LINES,
    OP_SET_TEXT,
    OP_SET_TITLE,
    OP_SKIP,
    Patch,
)

_HP = "{http://www.hancom.co.kr/hwpml/2011/paragraph}"
_PARA_HEADING_STYLE_IDS = {"2", "3", "4"}


class HwpxEngineAdapter:
    """DocumentEngine implementation wrapping HwpxDocument."""

    def __init__(self) -> None:
        self._doc: HwpxDocument | None = None
        self._ir: dict = {}
        self._children: list[Any] = []
        self._source_path: str = ""

    def open(self, path: str, ir: dict) -> None:
        self._source_path = path
        self._doc = HwpxDocument(path)
        self._doc.open()
        self._children = self._doc.get_children()
        self._ir = ir

    def apply(self, patch: Patch) -> None:
        if self._doc is None:
            raise DocumentEngineError("Cannot apply: document not opened")
        if patch.op == OP_SKIP:
            return

        kind = patch.target.kind
        if kind == KIND_DOCUMENT:
            # Document summary lives only in the IR; no XML change needed.
            self._ir["summary"] = patch.value.text
            return

        unit = self._find_unit(patch.target.unit_id)
        if unit is None:
            raise DocumentEngineError(
                f"Unit '{patch.target.unit_id}' not found in IR"
            )

        if kind == KIND_PARAGRAPH:
            self._apply_paragraph(patch, unit)
        elif kind == KIND_HEADING:
            self._apply_heading(patch, unit)
        elif kind == KIND_TABLE_CELL:
            self._apply_cell(patch, unit)
        else:
            raise DocumentEngineError(f"Unsupported target kind: '{kind}'")

    def save(self, out_path: str) -> None:
        if self._doc is None:
            raise DocumentEngineError("Cannot save: document not opened")
        self._doc.save(out_path)

    def copy_unchanged(self, out_path: str) -> None:
        """Copy the source file unchanged to *out_path* (for document-only patches)."""
        if self._source_path and out_path != self._source_path:
            shutil.copy2(self._source_path, out_path)

    # ------------------------------------------------------------------
    # Internal: IR lookup + op dispatch
    # ------------------------------------------------------------------

    def _find_unit(self, unit_id: str) -> dict | None:
        if unit_id == "__doc__" and self._ir.get("$type") == "document":
            return self._ir
        for unit in self._ir.get("units", []):
            if unit.get("id") == unit_id:
                return unit
            if unit.get("$type") == "table":
                for cell in unit.get("cells", []):
                    if cell.get("id") == unit_id:
                        return cell
        return None

    @staticmethod
    def _child_index_from_id(unit_id: str) -> int:
        parts = unit_id.split("_")
        try:
            return int(parts[1])
        except (IndexError, ValueError) as exc:
            raise DocumentEngineError(
                f"Cannot parse child index from unit_id '{unit_id}'"
            ) from exc

    def _apply_paragraph(self, patch: Patch, unit: dict) -> None:
        if patch.op != OP_SET_TEXT:
            raise DocumentEngineError(
                f"Op '{patch.op}' not supported for paragraph target"
            )
        child_idx = self._child_index_from_id(patch.target.unit_id)
        if child_idx >= len(self._children):
            raise DocumentEngineError(
                f"child_idx {child_idx} out of range "
                f"(document has {len(self._children)} children)"
            )
        preserved = unit.get("preserved") or {}
        prefix = preserved.get("prefix", "")
        new_text = (prefix + patch.value.text) if prefix else patch.value.text
        new_para = self._doc.clone_para_with_text(  # type: ignore[union-attr]
            self._children[child_idx],
            new_text,
            paraPrIDRef=preserved.get("paraPrIDRef"),
            charPrIDRef=preserved.get("charPrIDRef"),
            styleIDRef=preserved.get("styleIDRef"),
        )
        self._doc.set_global_child(child_idx, new_para)  # type: ignore[union-attr]

    def _apply_heading(self, patch: Patch, unit: dict) -> None:
        if patch.op != OP_SET_TITLE:
            raise DocumentEngineError(
                f"Op '{patch.op}' not supported for heading target"
            )
        child_idx = self._child_index_from_id(patch.target.unit_id)
        if child_idx >= len(self._children):
            raise DocumentEngineError(
                f"child_idx {child_idx} out of range "
                f"(document has {len(self._children)} children)"
            )
        preserved = unit.get("preserved") or {}
        style_id = preserved.get("styleIDRef", "")
        numbering = unit.get("numbering", "")
        new_text = (
            (numbering + " " + patch.value.text).strip()
            if numbering else patch.value.text
        )

        if style_id in _PARA_HEADING_STYLE_IDS:
            new_para = self._doc.clone_para_with_text(  # type: ignore[union-attr]
                self._children[child_idx],
                new_text,
                paraPrIDRef=preserved.get("paraPrIDRef"),
                charPrIDRef=preserved.get("charPrIDRef"),
                styleIDRef=style_id,
            )
            self._doc.set_global_child(child_idx, new_para)  # type: ignore[union-attr]
            return

        # Table-wrapped heading: write into cell (0, 0)
        container = self._children[child_idx]
        tbl = container.find(f".//{_HP}tbl")
        if tbl is None:
            raise DocumentEngineError(
                f"Expected table element at child_idx {child_idx} "
                f"for heading '{patch.target.unit_id}'"
            )
        cell = self._doc.get_cell(tbl, 0, 0)  # type: ignore[union-attr]
        if cell is None:
            raise DocumentEngineError(
                f"Table at child_idx {child_idx} has no cell (0, 0)"
            )
        if not self._doc.set_cell_text(cell, new_text):  # type: ignore[union-attr]
            raise DocumentEngineError(
                f"set_cell_text failed for heading '{patch.target.unit_id}'"
            )

    def _apply_cell(self, patch: Patch, unit: dict) -> None:
        if patch.op not in (OP_SET_TEXT, OP_SET_CELL_LINES):
            raise DocumentEngineError(
                f"Op '{patch.op}' not supported for table_cell target"
            )
        parts = patch.target.unit_id.split("_")
        if len(parts) < 4:
            raise DocumentEngineError(
                f"Malformed table_cell unit_id: '{patch.target.unit_id}'"
            )
        try:
            child_idx = int(parts[1])
            row = int(parts[2])
            col = int(parts[3])
        except ValueError as exc:
            raise DocumentEngineError(
                f"Cannot parse indices from unit_id '{patch.target.unit_id}'"
            ) from exc

        if child_idx >= len(self._children):
            raise DocumentEngineError(
                f"child_idx {child_idx} out of range "
                f"(document has {len(self._children)} children)"
            )
        container = self._children[child_idx]
        tbl = container.find(f".//{_HP}tbl")
        if tbl is None:
            raise DocumentEngineError(
                f"No table element found at child_idx {child_idx} "
                f"for cell '{patch.target.unit_id}'"
            )
        cell = self._doc.get_cell(tbl, row, col)  # type: ignore[union-attr]
        if cell is None:
            raise DocumentEngineError(
                f"Cell ({row}, {col}) not found in table at child_idx {child_idx}"
            )

        # v2 block-level path: when block_index is set, write only to the
        # paragraph at that index and leave all other paragraphs untouched.
        if patch.target.block_index is not None:
            self._apply_cell_block(patch, cell)
            return

        # Legacy path (block_index is None) — behavior unchanged from v1.
        # Both OP_SET_TEXT and OP_SET_CELL_LINES route through the
        # structure-preserving block writer.  Single-line patches become a
        # 1-element list; the writer keeps trailing original paragraphs
        # (empties their text) so multi-paragraph cells (e.g. tc_2_7_1's
        # 6-block instructional cell) retain their visual block layout
        # instead of collapsing to one paragraph.
        if patch.op == OP_SET_CELL_LINES:
            lines = list(patch.value.lines)
        else:  # OP_SET_TEXT
            lines = [patch.value.text]

        if not self._doc.set_cell_text_blocks(cell, lines):  # type: ignore[union-attr]
            raise DocumentEngineError(
                f"set_cell_text_blocks failed for cell "
                f"'{patch.target.unit_id}'"
            )

    def _apply_cell_block(self, patch: Patch, cell: object) -> None:
        """Write only to the single paragraph at patch.target.block_index.

        All other paragraphs in the cell are left completely untouched.
        This is the v2 surgical block-level write path introduced alongside
        PatchTarget.block_index (docs/V2_GLOBAL_PLAN_SCHEMA.md §7).
        """
        import xml.etree.ElementTree as ET  # local import; adapter already uses lxml compat
        block_index = patch.target.block_index  # guaranteed non-None by caller
        text = patch.value.text  # block-level patches carry a single text value

        subList = cell.find(f"{_HP}subList")  # type: ignore[union-attr]
        container = subList if subList is not None else cell
        paras = list(container.findall(f"{_HP}p"))  # type: ignore[union-attr]

        if not paras:
            raise DocumentEngineError(
                f"Cell '{patch.target.unit_id}' has no paragraphs; "
                f"cannot apply block_index={block_index}"
            )
        if block_index < 0 or block_index >= len(paras):
            raise DocumentEngineError(
                f"block_index={block_index} out of range for cell "
                f"'{patch.target.unit_id}' (cell has {len(paras)} paragraphs)"
            )

        target_para = paras[block_index]
        # Remove linesegarray so 한글 recomputes layout on open.
        for lsa in target_para.findall(f"{_HP}linesegarray"):
            target_para.remove(lsa)
        runs = list(target_para.findall(f"{_HP}run"))
        if runs:
            first_run = runs[0]
            t_elems = list(first_run.findall(f"{_HP}t"))
            if t_elems:
                t_elems[0].text = str(text)
                for t in t_elems[1:]:
                    first_run.remove(t)
            else:
                t = ET.SubElement(first_run, f"{_HP}t")
                t.text = str(text)
            for run in runs[1:]:
                target_para.remove(run)
        else:
            new_run = ET.SubElement(target_para, f"{_HP}run")
            t = ET.SubElement(new_run, f"{_HP}t")
            t.text = str(text)
