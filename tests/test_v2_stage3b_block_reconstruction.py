"""
Step 3B — EditPatch.block_index → PatchTarget.block_index plumbing.

Verifies:
  A. EditPatch accepts optional block_index (int | None = None).
  B. patch_from_edit_patch() copies block_index into PatchTarget for table_cell.
  C. Non-cell types are unaffected by the new field.
  D. Full wiring: op, shape, and target.block_index are all correct together.
  E. Pydantic v2 transparently parses block_index in MultiApproveRequest.patches.

No LLM, no filesystem, no HWPX I/O.
"""

from __future__ import annotations

from src.pipeline.models import EditPatch
from src.pipeline.patch_contract import (
    KIND_DOCUMENT,
    KIND_HEADING,
    KIND_PARAGRAPH,
    KIND_TABLE_CELL,
    OP_SET_CELL_LINES,
    OP_SET_TEXT,
    OP_SET_TITLE,
    OP_SKIP,
    patch_from_edit_patch,
)


# ═══════════════════════════════════════════════════════════════════════════
# Section A — EditPatch.block_index field contract
# ═══════════════════════════════════════════════════════════════════════════

def test_a1_edit_patch_block_index_defaults_none():
    """EditPatch created with 4 positional args has block_index=None."""
    ep = EditPatch(unit_id="tc_0_0_0", field="text", value="content", reasoning="r")
    assert ep.block_index is None


def test_a2_edit_patch_block_index_zero_stored():
    """block_index=0 is stored as 0 — falsy int must not be coerced to None."""
    ep = EditPatch(unit_id="tc_0_0_0", field="text", value="v", reasoning="r",
                   block_index=0)
    assert ep.block_index == 0
    assert ep.block_index is not None


def test_a3_edit_patch_block_index_positive_stored():
    """block_index=3 is stored verbatim."""
    ep = EditPatch(unit_id="tc_0_0_0", field="text", value="v", reasoning="r",
                   block_index=3)
    assert ep.block_index == 3


def test_a4_edit_patch_legacy_four_arg_creation_unchanged():
    """Legacy callers using 4 positional args still work; required fields unchanged."""
    ep = EditPatch("p_1", "text", "hello", "because")
    assert ep.unit_id == "p_1"
    assert ep.field == "text"
    assert ep.value == "hello"
    assert ep.reasoning == "because"
    assert ep.block_index is None


# ═══════════════════════════════════════════════════════════════════════════
# Section B — patch_from_edit_patch() copies block_index for table_cell
# ═══════════════════════════════════════════════════════════════════════════

def _cell_unit(uid: str = "tc_0_1_2") -> dict:
    return {
        "$type": "table_cell",
        "id": uid,
        "table_id": "t_0",
        "row": 1,
        "col": 2,
    }


def test_b1_cell_block_index_none_preserved():
    """block_index=None → PatchTarget.block_index is None (whole-cell, legacy)."""
    ep = EditPatch(unit_id="tc_0_1_2", field="text", value="v", reasoning="r",
                   block_index=None)
    patch = patch_from_edit_patch(ep, _cell_unit())
    assert patch.target.block_index is None


def test_b2_cell_block_index_zero_carried():
    """block_index=0 is carried into PatchTarget — falsy int must survive."""
    ep = EditPatch(unit_id="tc_0_1_2", field="text", value="v", reasoning="r",
                   block_index=0)
    patch = patch_from_edit_patch(ep, _cell_unit())
    assert patch.target.block_index == 0
    assert patch.target.block_index is not None


def test_b3_cell_block_index_positive_carried():
    """block_index=2 is carried into PatchTarget.block_index."""
    ep = EditPatch(unit_id="tc_0_1_2", field="text", value="v", reasoning="r",
                   block_index=2)
    patch = patch_from_edit_patch(ep, _cell_unit())
    assert patch.target.block_index == 2


# ═══════════════════════════════════════════════════════════════════════════
# Section C — Non-cell types: block_index on EditPatch is ignored silently
# ═══════════════════════════════════════════════════════════════════════════

def test_c1_paragraph_target_block_index_stays_none():
    """block_index on EditPatch is ignored for paragraph units."""
    ep = EditPatch(unit_id="p_5", field="text", value="v", reasoning="r",
                   block_index=1)
    unit = {"$type": "paragraph", "id": "p_5"}
    patch = patch_from_edit_patch(ep, unit)
    assert patch.op == OP_SET_TEXT
    assert patch.target.kind == KIND_PARAGRAPH
    # PatchTarget.block_index defaults to None and is not set for paragraphs
    assert patch.target.block_index is None


def test_c2_heading_target_block_index_stays_none():
    """block_index on EditPatch is ignored for heading units."""
    ep = EditPatch(unit_id="h_2", field="title", value="Title", reasoning="r",
                   block_index=1)
    unit = {"$type": "heading", "id": "h_2"}
    patch = patch_from_edit_patch(ep, unit)
    assert patch.op == OP_SET_TITLE
    assert patch.target.kind == KIND_HEADING
    assert patch.target.block_index is None


def test_c3_document_target_block_index_stays_none():
    """block_index on EditPatch is ignored for document units."""
    ep = EditPatch(unit_id="doc_0", field="text", value="summary", reasoning="r",
                   block_index=2)
    unit = {"$type": "document", "id": "doc_0"}
    patch = patch_from_edit_patch(ep, unit)
    assert patch.op == OP_SET_TEXT
    assert patch.target.kind == KIND_DOCUMENT
    assert patch.target.block_index is None


def test_c4_skip_path_block_index_stays_none():
    """Unknown type → OP_SKIP path; PatchTarget.block_index is not set."""
    ep = EditPatch(unit_id="img_1", field="src", value="x.png", reasoning="r",
                   block_index=0)
    unit = {"$type": "image", "id": "img_1"}
    patch = patch_from_edit_patch(ep, unit)
    assert patch.op == OP_SKIP
    assert patch.target.block_index is None


# ═══════════════════════════════════════════════════════════════════════════
# Section D — Full wiring: op, shape, target.block_index consistent
# ═══════════════════════════════════════════════════════════════════════════

def test_d1_cell_single_line_with_block_index_op_and_shape():
    """Single-line cell + block_index=1 → set_text / cell_text / block_index=1."""
    ep = EditPatch(unit_id="tc_0_0_0", field="text", value="single line",
                   reasoning="r", block_index=1)
    patch = patch_from_edit_patch(ep, _cell_unit("tc_0_0_0"))
    assert patch.op == OP_SET_TEXT
    assert patch.shape == "cell_text"
    assert patch.target.kind == KIND_TABLE_CELL
    assert patch.target.block_index == 1


def test_d2_cell_multiline_with_block_index_op_and_shape():
    """Multi-line cell + block_index=1 → set_cell_lines / cell_multiline / block_index=1."""
    ep = EditPatch(unit_id="tc_0_0_0", field="text", value="line a\nline b",
                   reasoning="r", block_index=1)
    patch = patch_from_edit_patch(ep, _cell_unit("tc_0_0_0"))
    assert patch.op == OP_SET_CELL_LINES
    assert patch.shape == "cell_multiline"
    assert patch.target.block_index == 1
    assert patch.value.lines == ("line a", "line b")


def test_d3_cell_multiline_without_block_index_target_none():
    """Multi-line cell + block_index=None (default) → target.block_index is None."""
    ep = EditPatch(unit_id="tc_0_0_0", field="text", value="line a\nline b",
                   reasoning="r")
    patch = patch_from_edit_patch(ep, _cell_unit("tc_0_0_0"))
    assert patch.op == OP_SET_CELL_LINES
    assert patch.target.block_index is None


def test_d4_serialization_block_index_included_in_target():
    """to_json_dict() serializes block_index in the target dict."""
    ep = EditPatch(unit_id="tc_0_0_0", field="text", value="v", reasoning="r",
                   block_index=3)
    patch = patch_from_edit_patch(ep, _cell_unit("tc_0_0_0"))
    d = patch.to_json_dict()
    assert "block_index" in d["target"]
    assert d["target"]["block_index"] == 3


def test_d5_cell_block_index_zero_falsy_guard():
    """block_index=0 survives the falsy-int guard and reaches PatchTarget."""
    ep = EditPatch(unit_id="tc_0_0_0", field="text", value="first para",
                   reasoning="r", block_index=0)
    patch = patch_from_edit_patch(ep, _cell_unit("tc_0_0_0"))
    assert patch.target.block_index == 0
    # Confirm the dispatch condition `is not None` is satisfied
    assert patch.target.block_index is not None


# ═══════════════════════════════════════════════════════════════════════════
# Section E — Pydantic v2 parse: MultiApproveRequest transparently accepts
#             block_index in the patches list
# ═══════════════════════════════════════════════════════════════════════════

def test_e1_multi_approve_request_parses_block_index():
    """MultiApproveRequest.patches parses EditPatch with block_index via Pydantic v2."""
    from src.api.models import MultiApproveRequest

    payload = {
        "patches": [
            {
                "unit_id": "tc_0_0_0",
                "field": "text",
                "value": "content",
                "reasoning": "r",
                "block_index": 2,
            }
        ],
        "output_filename": "out.hwpx",
    }
    req = MultiApproveRequest.model_validate(payload)
    assert len(req.patches) == 1
    ep = req.patches[0]
    assert ep.unit_id == "tc_0_0_0"
    assert ep.block_index == 2


def test_e2_multi_approve_request_omitted_block_index_defaults_none():
    """MultiApproveRequest.patches parses legacy EditPatch (no block_index key)."""
    from src.api.models import MultiApproveRequest

    payload = {
        "patches": [
            {
                "unit_id": "tc_0_0_0",
                "field": "text",
                "value": "content",
                "reasoning": "r",
            }
        ],
        "output_filename": "out.hwpx",
    }
    req = MultiApproveRequest.model_validate(payload)
    assert req.patches[0].block_index is None


def test_e3_multi_approve_request_block_index_zero_parses():
    """MultiApproveRequest.patches correctly parses block_index=0 (falsy)."""
    from src.api.models import MultiApproveRequest

    payload = {
        "patches": [
            {
                "unit_id": "tc_0_0_0",
                "field": "text",
                "value": "first",
                "reasoning": "r",
                "block_index": 0,
            }
        ],
        "output_filename": "out.hwpx",
    }
    req = MultiApproveRequest.model_validate(payload)
    assert req.patches[0].block_index == 0
    assert req.patches[0].block_index is not None


# ═══════════════════════════════════════════════════════════════════════════
# Section F — Browser round-trip simulation
#
# static/index.html stores d.patch verbatim (state.draftPatches.push(d.patch))
# and sends combinedPatches to /approve/multi without field projection.
# This test simulates that contract using a realistic server patch_dict that
# includes both block_index and v2_source (as emitted by the LLM_GENERATE path
# in editor.py), confirms v2_source is silently ignored by Pydantic, and
# verifies the full chain to PatchTarget.block_index.
# ═══════════════════════════════════════════════════════════════════════════

def test_f1_browser_round_trip_block_index_survives_with_v2_source():
    """Simulate browser pass-through: server patch_dict → MultiApproveRequest →
    patch_from_edit_patch() → PatchTarget.block_index.

    The payload includes v2_source (an additive key the server emits in the
    LLM_GENERATE path) to confirm Pydantic v2 silently ignores unknown keys
    while preserving block_index.
    """
    from src.api.models import MultiApproveRequest

    # Mirrors the patch_dict structure emitted by editor.py for an LLM_GENERATE
    # table-cell unit that has block_index injected by Step 3A and v2_source
    # attached by _attach_v2_source_to_patch_dict().
    server_patch_dict = {
        "unit_id": "tc_0_1_2",
        "field": "text",
        "value": "sub-block content",
        "reasoning": "r",
        "block_index": 1,
        "v2_source": {
            "requirement_id": "REQ-001",
            "block_id": "tc_0_1_2:b1",
            "category": "evidence_fill",
            "fill_mode": "llm_generate",
        },
    }

    # Simulate browser POST body (combinedPatches serialized verbatim)
    approve_payload = {
        "patches": [server_patch_dict],
        "output_filename": "out.hwpx",
    }

    # Pydantic parse: block_index must survive; v2_source must be silently ignored
    req = MultiApproveRequest.model_validate(approve_payload)
    ep = req.patches[0]
    assert ep.unit_id == "tc_0_1_2"
    assert ep.block_index == 1
    assert not hasattr(ep, "v2_source")  # extra key silently dropped

    # Full chain: patch_from_edit_patch() must set PatchTarget.block_index
    unit = {
        "$type": "table_cell",
        "id": "tc_0_1_2",
        "table_id": "t_0",
        "row": 1,
        "col": 2,
    }
    patch = patch_from_edit_patch(ep, unit)
    assert patch.target.block_index == 1
    assert patch.target.kind == KIND_TABLE_CELL
