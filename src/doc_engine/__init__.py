"""Document engine boundary (Phase 4 + Phase 5-B spike).

Abstracts HWPX-specific rendering/apply/save behind a protocol so AIDA's
planning/generation/validation code does not depend on a specific document
engine.

Available engines:
  - ``HwpxEngineAdapter`` — default path; wraps ``HwpxDocument``.
  - ``MemoryEngine``      — in-memory seam-validation adapter (Phase 5-B).
  - ``RhwpAdapter``       — spike skeleton for rhwp (Phase 5-B, not functional).
"""

from src.doc_engine.base import DocumentEngine, DocumentEngineError
from src.doc_engine.hwpx_adapter import HwpxEngineAdapter
from src.doc_engine.memory_adapter import MemoryEngine, MemoryEngineState
from src.doc_engine.rhwp_adapter import RHWP_ENABLE_ENV, RhwpAdapter

__all__ = [
    "DocumentEngine",
    "DocumentEngineError",
    "HwpxEngineAdapter",
    "MemoryEngine",
    "MemoryEngineState",
    "RhwpAdapter",
    "RHWP_ENABLE_ENV",
]
