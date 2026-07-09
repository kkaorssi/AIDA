"""RhwpAdapter — Phase 5-B spike skeleton.

Status: **not functional**.  ``rhwp`` is not installed in this environment
(no PyPI package, no source in the repo or sibling directories, no Rust
toolchain).  This module exists to:

1. Lock in the signature match against ``DocumentEngine`` so a future
   implementation cannot drift from the seam.
2. Document the exact integration contract every future rhwp-backed engine
   must satisfy.
3. Fail loudly and specifically when someone tries to use it before rhwp
   is available, so the blockage is diagnosable rather than silent.

Usage: importable, instantiable, and passes the ``DocumentEngine`` protocol
check.  Calling ``open`` / ``apply`` / ``save`` raises
``DocumentEngineError`` until a real rhwp binding is wired in.

Integration contract (what the future implementation MUST do)
-------------------------------------------------------------

For each Phase-4 beta patch op, rhwp must provide a matching primitive.
The table below lists the AIDA side of the contract — the rhwp side is TBD
and is exactly the blocker this spike identifies.

| AIDA op            | Patch shape       | AIDA needs from rhwp                    |
|--------------------|-------------------|-----------------------------------------|
| ``set_text``       | paragraph / cell  | Replace the text of a specific paragraph|
|                    |                   | or cell while preserving run styling.   |
| ``set_title``      | heading           | Replace the title of a heading          |
|                    |                   | paragraph; preserve the numbering prefix|
|                    |                   | layout.                                 |
| ``set_cell_lines`` | multi-line cell   | Replace a cell's content with one       |
|                    |                   | paragraph per line, preserving cell     |
|                    |                   | borders / width.                        |
| ``skip``           | any               | No-op (caller-side).                    |

The adapter's target locators are AIDA IR unit IDs (``p_{idx}``,
``h_{idx}``, ``tc_{tbl}_{row}_{col}``).  rhwp must expose either:

- a way to address children by global index (matching AIDA's ``p_{idx}``
  scheme), or
- a stable document tree that AIDA can walk to resolve locators.

Style preservation
------------------

AIDA currently relies on the HWPX engine to preserve ``paraPrIDRef``,
``charPrIDRef``, and ``styleIDRef`` on cloned paragraphs.  A real rhwp
implementation must preserve equivalent run-level style attributes when
replacing text; otherwise heading numbering, list markers, and font
settings will be lost on every patch.

Unblocking this spike
---------------------

1. Make rhwp available in the environment (pip / submodule / FFI binding).
2. Map each entry in the table above to an rhwp API call.
3. Replace ``_not_available()`` with real implementations.
4. Add integration tests mirroring ``test_doc_engine.py`` but parameterised
   over both adapters.
"""

from __future__ import annotations

import os
from typing import Any

from src.doc_engine.base import DocumentEngineError
from src.pipeline.patch_contract import Patch


RHWP_ENABLE_ENV = "AIDA_RHWP_ENABLED"


def _rhwp_probe() -> tuple[bool, str]:
    """Check whether rhwp is available.

    Returns:
        (available, reason) — ``available`` is True only if a binding can be
        imported successfully.  ``reason`` carries a short explanation for
        failure modes, useful in error messages.
    """
    try:
        import rhwp  # type: ignore  # noqa: F401
    except ImportError as exc:
        return False, f"rhwp not importable: {exc}"
    return True, ""


class RhwpAdapter:
    """DocumentEngine stub for rhwp.

    The class *does* conform to the ``DocumentEngine`` protocol signature-
    wise.  Every call raises ``DocumentEngineError`` until rhwp is present
    and the ``AIDA_RHWP_ENABLED`` environment variable is set.
    """

    def __init__(self) -> None:
        self._available, self._probe_reason = _rhwp_probe()
        self._enabled = os.environ.get(RHWP_ENABLE_ENV, "").lower() in (
            "1", "true", "yes",
        )
        self._ir: dict = {}
        self._source_path: str = ""

    # ------------------------------------------------------------------
    # DocumentEngine protocol
    # ------------------------------------------------------------------

    def open(self, path: str, ir: dict) -> None:
        self._guard()
        self._source_path = path
        self._ir = ir
        # Future: self._doc = rhwp.open(path)
        self._not_available("open")

    def apply(self, patch: Patch) -> None:
        self._guard()
        # Future: dispatch on patch.target.kind / patch.op to rhwp primitives.
        self._not_available(f"apply(op={patch.op}, kind={patch.target.kind})")

    def save(self, out_path: str) -> None:
        self._guard()
        # Future: self._doc.save(out_path)
        self._not_available("save")

    # ------------------------------------------------------------------
    # Introspection helpers (safe to call without rhwp)
    # ------------------------------------------------------------------

    def is_available(self) -> bool:
        """Return True if rhwp is importable AND the env flag is set."""
        return self._available and self._enabled

    def status(self) -> dict[str, Any]:
        """Return a diagnostic dict describing why the adapter cannot run."""
        return {
            "available": self._available,
            "enabled": self._enabled,
            "probe_reason": self._probe_reason,
            "env_flag": RHWP_ENABLE_ENV,
        }

    # ------------------------------------------------------------------
    # Internal
    # ------------------------------------------------------------------

    def _guard(self) -> None:
        if not self._enabled:
            raise DocumentEngineError(
                f"RhwpAdapter disabled: set {RHWP_ENABLE_ENV}=1 to opt in "
                f"(adapter is a spike skeleton; see module docstring)"
            )
        if not self._available:
            raise DocumentEngineError(
                f"RhwpAdapter unavailable: {self._probe_reason}. "
                f"Install or vendor rhwp before enabling {RHWP_ENABLE_ENV}."
            )

    def _not_available(self, op_label: str) -> None:
        raise DocumentEngineError(
            f"RhwpAdapter.{op_label}: not implemented yet. "
            f"See src/doc_engine/rhwp_adapter.py for the integration contract."
        )


__all__ = ["RhwpAdapter", "RHWP_ENABLE_ENV"]
