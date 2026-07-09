"""Pipeline data models."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional


@dataclass
class EditPatch:
    """LLM-produced edit proposal for a single IR unit field.

    All four fields are required in the LLM response JSON.
    """
    unit_id: str    # e.g. "p_42", "h_3", "tc_0_1_0"
    field: str      # "text" | "title" | "summary"
    value: str      # new content proposed by the LLM
    reasoning: str  # explanation of the edit (for user review)
    # v2 additive field — 0-based paragraph index for sub-cell block targeting.
    # None (default) preserves legacy whole-cell behavior.
    # When present, patch_from_edit_patch() copies this into PatchTarget.block_index
    # so HwpxEngineAdapter._apply_cell_block() is reachable via the approve path.
    block_index: int | None = None


@dataclass
class EditResult:
    """Outcome of a full edit pipeline run."""
    patch: Optional[EditPatch]  # None if all retries failed to produce a valid patch
    before: str                 # original content before edit
    after: str                  # proposed content after edit
    valid: bool                 # True if patch passed constraint validation
    retry_count: int            # number of retries consumed (0 = first attempt succeeded)
    error: Optional[str]        # validation error message; None if valid
