"""HWPX reconstruction: apply an EditPatch to the original HWPX file.

Phase 4: routes all applies through ``HwpxEngineAdapter`` (the document-engine
seam).  The public ``apply_patch(path, ir, edit_patch, output_path)`` API is
preserved so existing callers (API router, tests) keep working without change.
"""

from __future__ import annotations

from src.doc_engine.hwpx_adapter import HwpxEngineAdapter
from src.doc_engine.base import DocumentEngineError
from src.pipeline.models import EditPatch
from src.pipeline.patch_contract import patch_from_edit_patch


class ReconstructionError(Exception):
    """Raised when a patch cannot be applied to the document."""


class HwpxReconstructor:
    """Apply a single EditPatch to an HWPX document and write the result.

    Internally delegates to ``HwpxEngineAdapter`` — AIDA no longer depends
    directly on ``hwpx_engine`` internals here.

    Usage::

        reconstructor = HwpxReconstructor()
        out = reconstructor.apply_patch(
            original_hwpx_path="input.hwpx",
            ir=ir_dict,
            patch=edit_patch,
            output_path="output.hwpx",
        )
    """

    def apply_patch(
        self,
        original_hwpx_path: str,
        ir: dict,
        patch: EditPatch,
        output_path: str,
    ) -> str:
        """Apply *patch* to *original_hwpx_path* and save the result.

        Raises:
            ReconstructionError: if the patch cannot be applied.
        """
        unit = self._find_unit(ir, patch.unit_id)
        if unit is None:
            raise ReconstructionError(
                f"Unit '{patch.unit_id}' not found in IR."
            )

        # Convert the legacy EditPatch into an engine-agnostic Patch and apply
        # through the adapter.  Field-level legality is still validated here
        # so the public error surface stays compatible with existing tests.
        utype = unit.get("$type", "")
        self._validate_field(utype, patch.field)

        contract_patch = patch_from_edit_patch(patch, unit)

        engine = HwpxEngineAdapter()
        try:
            engine.open(original_hwpx_path, ir)
            engine.apply(contract_patch)
            if utype == "document":
                engine.copy_unchanged(output_path)
            else:
                engine.save(output_path)
        except DocumentEngineError as exc:
            raise ReconstructionError(str(exc)) from exc

        return output_path

    # ------------------------------------------------------------------
    # Validation and lookup helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _validate_field(unit_type: str, field: str) -> None:
        """Reject field/unit combinations that the engine does not support."""
        allowed = {
            "paragraph": {"text"},
            "heading": {"title"},
            "table_cell": {"text"},
            "document": {"summary"},
        }
        fields = allowed.get(unit_type)
        if fields is None:
            raise ReconstructionError(
                f"Unsupported unit type for reconstruction: '{unit_type}'"
            )
        if field not in fields:
            raise ReconstructionError(
                f"Field '{field}' is not writable on {unit_type} units."
            )

    @staticmethod
    def _find_unit(ir: dict, unit_id: str) -> dict | None:
        """Locate a unit (including the document root) in the IR by id."""
        if unit_id == "__doc__" and ir.get("$type") == "document":
            return ir
        for unit in ir.get("units", []):
            if unit.get("id") == unit_id:
                return unit
            if unit.get("$type") == "table":
                for cell in unit.get("cells", []):
                    if cell.get("id") == unit_id:
                        return cell
        return None
