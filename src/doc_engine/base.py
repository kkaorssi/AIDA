"""Document engine protocol — the seam between AIDA and a document backend."""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from src.pipeline.patch_contract import Patch


class DocumentEngineError(Exception):
    """Raised when the engine cannot apply a patch or perform an I/O op."""


@runtime_checkable
class DocumentEngine(Protocol):
    """Interface a document engine must implement to be used by AIDA.

    Beta-scope surface:
        open(path, ir) → load a document and associate it with the AIDA IR
        apply(patch)   → apply a single engine-agnostic Patch
        save(out_path) → write the modified document

    The protocol is intentionally minimal.  Structural ops and export
    formats can be added later without churning pipeline code.
    """

    def open(self, path: str, ir: dict) -> None: ...
    def apply(self, patch: Patch) -> None: ...
    def save(self, out_path: str) -> None: ...
