"""MemoryEngine — an in-memory DocumentEngine for seam validation and tests.

This adapter proves that the ``DocumentEngine`` protocol is backend-agnostic:
any engine that understands ``Patch`` can plug in without touching AIDA's
planning / generation / validation code.  It is intentionally trivial and
does **not** read or write any HWPX file.

Intended uses:
  1. Validate the DocumentEngine seam in tests that should not depend on
     HWPX parsing or writing.
  2. Serve as a reference implementation for a future ``RhwpAdapter`` — the
     apply/save semantics here mirror exactly what any engine needs to do.

Not intended for production use.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field

from src.doc_engine.base import DocumentEngineError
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


@dataclass
class MemoryEngineState:
    """In-memory state written by applied patches."""

    opened: bool = False
    source_path: str = ""
    texts: dict[str, str] = field(default_factory=dict)           # paragraph/cell
    titles: dict[str, str] = field(default_factory=dict)          # heading
    cell_lines: dict[str, list[str]] = field(default_factory=dict)  # cell (multi)
    summary: str = ""
    applied_ops: list[dict] = field(default_factory=list)


class MemoryEngine:
    """DocumentEngine implementation that stores patches in memory.

    Implements the same ``open / apply / save`` surface as
    ``HwpxEngineAdapter``.  ``save`` writes a JSON snapshot of the applied
    state to *out_path*.
    """

    def __init__(self) -> None:
        self._state = MemoryEngineState()
        self._ir: dict = {}

    # Convenience — tests may want to inspect internal state.
    @property
    def state(self) -> MemoryEngineState:
        return self._state

    def open(self, path: str, ir: dict) -> None:
        self._state = MemoryEngineState(opened=True, source_path=path)
        self._ir = ir

    def apply(self, patch: Patch) -> None:
        if not self._state.opened:
            raise DocumentEngineError("Cannot apply: engine not opened")
        self._state.applied_ops.append(patch.to_json_dict())

        if patch.op == OP_SKIP:
            return

        kind = patch.target.kind
        unit_id = patch.target.unit_id

        if kind == KIND_DOCUMENT:
            self._state.summary = patch.value.text
            self._ir["summary"] = patch.value.text
            return

        if not self._unit_exists(unit_id):
            raise DocumentEngineError(f"Unit '{unit_id}' not found in IR")

        if kind == KIND_PARAGRAPH:
            if patch.op != OP_SET_TEXT:
                raise DocumentEngineError(
                    f"Op '{patch.op}' not supported for paragraph target"
                )
            self._state.texts[unit_id] = patch.value.text
            return

        if kind == KIND_HEADING:
            if patch.op != OP_SET_TITLE:
                raise DocumentEngineError(
                    f"Op '{patch.op}' not supported for heading target"
                )
            self._state.titles[unit_id] = patch.value.text
            return

        if kind == KIND_TABLE_CELL:
            if patch.op == OP_SET_CELL_LINES:
                self._state.cell_lines[unit_id] = list(patch.value.lines)
                return
            if patch.op == OP_SET_TEXT:
                self._state.texts[unit_id] = patch.value.text
                return
            raise DocumentEngineError(
                f"Op '{patch.op}' not supported for table_cell target"
            )

        raise DocumentEngineError(f"Unsupported target kind: '{kind}'")

    def save(self, out_path: str) -> None:
        if not self._state.opened:
            raise DocumentEngineError("Cannot save: engine not opened")
        snapshot = {
            "source_path": self._state.source_path,
            "texts": self._state.texts,
            "titles": self._state.titles,
            "cell_lines": self._state.cell_lines,
            "summary": self._state.summary,
            "applied_ops": self._state.applied_ops,
        }
        with open(out_path, "w", encoding="utf-8") as f:
            json.dump(snapshot, f, ensure_ascii=False, indent=2)

    def _unit_exists(self, unit_id: str) -> bool:
        for u in self._ir.get("units", []):
            if u.get("id") == unit_id:
                return True
            if u.get("$type") == "table":
                for c in u.get("cells", []):
                    if c.get("id") == unit_id:
                        return True
        return False

    def snapshot(self) -> dict:
        """Return a serializable snapshot of state (for tests)."""
        return {
            "texts": dict(self._state.texts),
            "titles": dict(self._state.titles),
            "cell_lines": {k: list(v) for k, v in self._state.cell_lines.items()},
            "summary": self._state.summary,
            "applied_ops": [dict(o) for o in self._state.applied_ops],
        }


# Re-export asdict for convenience (callers inspecting MemoryEngineState).
__all__ = ["MemoryEngine", "MemoryEngineState", "asdict"]
