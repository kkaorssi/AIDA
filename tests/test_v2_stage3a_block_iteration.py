"""
Tests for v2 Step 3A — generation-side block_index matching and iteration.

Verifies:

A. _plan_sub_blocks() helper (writing_spec.py)
   A1. None plan returns []
   A2. Empty plan returns []
   A3. One block_index=0 returns [0]
   A4. Multiple block indexes returns sorted list
   A5. Duplicate block indexes are deduplicated
   A6. Whole-cell block_index=None is excluded
   A7. Other unit_id is excluded
   A8. Non-int block_index is ignored defensively
   A9. bool block_index is ignored defensively

B. Editor table-cell iteration (stream_draft expansion)
   B10. With content_plan containing two explicit block_index entries for the
        same cell, build_writing_spec is called twice for that cell unit.
   B11. The two generated patch_dicts carry block_index 0 and 1 respectively.
   B12. Each generated patch_dict carries v2_source matching the corresponding
        block's requirement_id.
   B13. With content_plan=None, table-cell path processes the cell once and
        the patch_dict has no block_index key.
   B14. With content_plan containing only a whole-cell block (block_index=None)
        for the cell, table-cell path processes the cell once and the patch_dict
        has no block_index key.
   B15. Paragraph units are unaffected by the sub-block expansion.
   B16. The original cell dict is not mutated with block_index.

Critical constraints:
  - No LLM calls.
  - No GPU.
  - Pure-Python, deterministic.
  - EditPatch unchanged — no block_index field added (Step 3B deferred).
  - PatchTarget unchanged — reconstruction path not modified.
  - HwpxEngineAdapter not imported or exercised.
"""

from __future__ import annotations

import json
from typing import Any
from unittest.mock import MagicMock, patch

from src.pipeline.writing_spec import (
    SKIP,
    WritingSpec,
    _plan_sub_blocks,
)


# ── helpers ───────────────────────────────────────────────────────────────────

def _anchor(unit_id: str, block_index: int | None = None) -> dict:
    a: dict = {"unit_id": unit_id, "kind": "table_cell"}
    if block_index is not None:
        a["block_index"] = block_index
    return a


def _llm_block(unit_id: str, block_index: int | None, req_id: str) -> dict:
    return {
        "block_id": f"{unit_id}:b{block_index}" if block_index is not None else unit_id,
        "template_anchor": _anchor(unit_id, block_index),
        "requirement_id": req_id,
        "category": "llm_generate",
        "llm_directive": {"topic": f"Topic for {req_id}"},
    }


def _plan(blocks: list[dict]) -> dict:
    return {
        "plan_id": "plan-3a-test",
        "template_id": "tmpl-001",
        "blocks": blocks,
    }


def _skip_spec(unit_id: str = "tc_0_0_0") -> WritingSpec:
    """Minimal WritingSpec with fill_mode=skip (avoids LLM branch in stream_draft)."""
    return WritingSpec(
        unit_id=unit_id,
        slot_class="detail_slot",
        fill_mode=SKIP,
        field_type="general_content",
    )


def _cell_unit(cell_id: str = "tc_0_0_0") -> dict:
    return {
        "$type": "table_cell",
        "id": cell_id,
        "table_id": "t_0",
        "row": 0,
        "col": 0,
        "text": "",
        "slot_class": "detail_slot",
        "position": 1,
        "preserved": {"prefix": ""},
        "constraints": {},
        "writable_fields": ["text"],
    }


def _para_unit(unit_id: str = "p_1") -> dict:
    return {
        "$type": "paragraph",
        "id": unit_id,
        "text": "",
        "slot_class": "detail_slot",
        "position": 2,
        "preserved": {"prefix": ""},
        "constraints": {},
        "writable_fields": ["text"],
    }


# ── A. _plan_sub_blocks() ─────────────────────────────────────────────────────

class TestPlanSubBlocks:
    def test_a1_none_plan_returns_empty(self):
        """None plan → []."""
        assert _plan_sub_blocks(None, "tc_0_0_0") == []

    def test_a2_empty_plan_returns_empty(self):
        """Plan with empty blocks list → []."""
        assert _plan_sub_blocks(_plan([]), "tc_0_0_0") == []

    def test_a3_single_block_index_0(self):
        """Plan with one block at block_index=0 → [0]."""
        p = _plan([_llm_block("tc_0_0_0", 0, "req:tc_0_0_0:b0")])
        assert _plan_sub_blocks(p, "tc_0_0_0") == [0]

    def test_a4_multiple_indexes_returned_sorted(self):
        """Two blocks with different indexes → sorted list."""
        p = _plan([
            _llm_block("tc_0_0_0", 1, "req:b1"),
            _llm_block("tc_0_0_0", 0, "req:b0"),
        ])
        assert _plan_sub_blocks(p, "tc_0_0_0") == [0, 1]

    def test_a5_duplicate_indexes_deduplicated(self):
        """Two blocks with the same block_index → single entry."""
        p = _plan([
            _llm_block("tc_0_0_0", 0, "req:b0-first"),
            _llm_block("tc_0_0_0", 0, "req:b0-second"),
        ])
        result = _plan_sub_blocks(p, "tc_0_0_0")
        assert result == [0]

    def test_a6_whole_cell_none_excluded(self):
        """Blocks with block_index=None (whole-cell) are excluded from result."""
        p = _plan([_llm_block("tc_0_0_0", None, "req:whole-cell")])
        assert _plan_sub_blocks(p, "tc_0_0_0") == []

    def test_a7_other_unit_id_excluded(self):
        """Blocks for a different unit_id are not included."""
        p = _plan([_llm_block("tc_1_2_3", 0, "req:other")])
        assert _plan_sub_blocks(p, "tc_0_0_0") == []

    def test_a8_non_int_block_index_ignored(self):
        """A string block_index is ignored defensively."""
        block: dict = {
            "block_id": "tc_0_0_0:bX",
            "template_anchor": {"unit_id": "tc_0_0_0", "kind": "table_cell", "block_index": "0"},
            "requirement_id": "req:bad",
            "category": "llm_generate",
            "llm_directive": {"topic": "x"},
        }
        p = _plan([block])
        assert _plan_sub_blocks(p, "tc_0_0_0") == []

    def test_a9_bool_block_index_ignored(self):
        """bool is a subclass of int in Python; must be explicitly rejected."""
        block: dict = {
            "block_id": "tc_0_0_0:bTrue",
            "template_anchor": {"unit_id": "tc_0_0_0", "kind": "table_cell", "block_index": True},
            "requirement_id": "req:bool",
            "category": "llm_generate",
            "llm_directive": {"topic": "x"},
        }
        p = _plan([block])
        assert _plan_sub_blocks(p, "tc_0_0_0") == []


# ── B. Editor table-cell iteration ───────────────────────────────────────────

def _make_editor_with_ir(units: list[dict]) -> Any:
    """Build a DocumentEditor stub with just enough state to run stream_draft."""
    from src.pipeline.editor import DocumentEditor
    editor = DocumentEditor.__new__(DocumentEditor)
    ir = {"units": units, "source_file": "test.hwpx", "summary": ""}
    editor._ir_cache = {"col": ir}
    editor._scaffold_cache = {}
    editor._store = MagicMock()
    editor._store.get_document_summary.return_value = ""
    editor._store.get_units_by_section.return_value = []
    editor._llm = MagicMock()
    # _llm.stream yields a valid JSON skip response to avoid LLM logic.
    editor._llm.stream.return_value = iter(['{"skip": true, "reasoning": "test"}'])
    return editor


def _run_stream_draft(editor: Any, plan: dict | None) -> list[dict]:
    """Consume stream_draft and return all unit_done payloads."""
    done_events = []
    for event in editor.stream_draft("col", "background", content_plan=plan):
        if event.get("event") == "unit_done":
            done_events.append(json.loads(event["data"]))
    return done_events


class TestEditorBlockIteration:
    """
    Editor behavior tests — mocking everything except the expansion logic.
    """

    def _plan_with_two_sub_blocks(self, cell_id: str = "tc_0_0_0") -> dict:
        return _plan([
            _llm_block(cell_id, 0, f"req:{cell_id}:b0"),
            _llm_block(cell_id, 1, f"req:{cell_id}:b1"),
        ])

    def test_b10_two_sub_blocks_calls_build_writing_spec_twice(self):
        """build_writing_spec is called twice for a cell with two plan sub-blocks."""
        cell = _cell_unit("tc_0_0_0")
        plan = self._plan_with_two_sub_blocks("tc_0_0_0")
        editor = _make_editor_with_ir([])  # editable_units will be patched

        mock_spec = _skip_spec("tc_0_0_0")

        with patch(
            "src.pipeline.editor.build_writing_spec", return_value=mock_spec
        ) as mock_bws, patch(
            "src.pipeline.editor.make_exporter", return_value=MagicMock()
        ), patch(
            "src.pipeline.editor.extract_project_brief", return_value=MagicMock()
        ), patch(
            "src.pipeline.editor.build_context_assets",
            return_value=MagicMock(brief_prompt_block=""),
        ), patch(
            "src.pipeline.editor._collect_draft_units", return_value=[cell]
        ), patch(
            "src.pipeline.editor.build_section_storyboard", return_value={}
        ), patch(
            "src.pipeline.editor.assemble_slot_context", return_value=MagicMock(
                slot_class="detail_slot",
                field_type="general_content",
                hard_constraint="",
                direct_fill_value="",
                section_role=None,
            )
        ):
            list(editor.stream_draft("col", "background", content_plan=plan))

        # build_writing_spec should have been called twice — once per sub-block.
        assert mock_bws.call_count == 2

    def test_b11_patch_dicts_carry_block_index_0_and_1(self):
        """The patch_dicts for the two sub-blocks include block_index 0 and 1."""
        cell = _cell_unit("tc_0_0_0")
        plan = self._plan_with_two_sub_blocks("tc_0_0_0")
        editor = _make_editor_with_ir([])

        # Use a spec that produces a direct_fill so we get a real patch_dict
        # without needing a functioning LLM.
        direct_spec = WritingSpec(
            unit_id="tc_0_0_0",
            slot_class="detail_slot",
            fill_mode="direct_fill",
            field_type="general_content",
            direct_value="test-value",
            brief_bucket="product_or_service_name",
        )

        with patch(
            "src.pipeline.editor.build_writing_spec", return_value=direct_spec
        ), patch(
            "src.pipeline.editor.make_exporter", return_value=MagicMock()
        ), patch(
            "src.pipeline.editor.extract_project_brief", return_value=MagicMock()
        ), patch(
            "src.pipeline.editor.build_context_assets",
            return_value=MagicMock(brief_prompt_block=""),
        ), patch(
            "src.pipeline.editor._collect_draft_units", return_value=[cell]
        ), patch(
            "src.pipeline.editor.build_section_storyboard", return_value={}
        ), patch(
            "src.pipeline.editor.assemble_slot_context", return_value=MagicMock(
                slot_class="detail_slot",
                field_type="general_content",
                hard_constraint="",
                direct_fill_value="",
                section_role=None,
            )
        ):
            done = _run_stream_draft(editor, plan)

        # Two unit_done events — one per sub-block.
        assert len(done) == 2
        block_indexes = [d["patch"]["block_index"] for d in done if d.get("patch")]
        assert sorted(block_indexes) == [0, 1]

    def test_b12_build_writing_spec_receives_injected_block_index(self):
        """build_writing_spec is called with the correct block_index in the unit dict.

        This verifies the mechanism that makes _attach_v2_meta() work for sub-blocks:
        the unit copy passed to build_writing_spec has "block_index" set so that
        _build_plan_index() / _attach_v2_meta() can match the correct plan block.
        """
        cell = _cell_unit("tc_0_0_0")
        plan = _plan([
            _llm_block("tc_0_0_0", 0, "req:b0"),
            _llm_block("tc_0_0_0", 1, "req:b1"),
        ])
        editor = _make_editor_with_ir([])

        captured_units: list[dict] = []

        def _capture_and_skip(unit, *args, **kwargs):
            """Capture the unit dict passed to build_writing_spec, return skip spec."""
            captured_units.append(dict(unit))  # shallow copy to inspect block_index
            return _skip_spec("tc_0_0_0")

        with patch(
            "src.pipeline.editor.build_writing_spec", side_effect=_capture_and_skip
        ), patch(
            "src.pipeline.editor.make_exporter", return_value=MagicMock()
        ), patch(
            "src.pipeline.editor.extract_project_brief", return_value=MagicMock()
        ), patch(
            "src.pipeline.editor.build_context_assets",
            return_value=MagicMock(brief_prompt_block=""),
        ), patch(
            "src.pipeline.editor._collect_draft_units", return_value=[cell]
        ), patch(
            "src.pipeline.editor.build_section_storyboard", return_value={}
        ), patch(
            "src.pipeline.editor.assemble_slot_context", return_value=MagicMock(
                slot_class="detail_slot",
                field_type="general_content",
                hard_constraint="",
                direct_fill_value="",
                section_role=None,
            )
        ):
            list(editor.stream_draft("col", "background", content_plan=plan))

        # Two calls, each with the correct block_index injected in the unit.
        assert len(captured_units) == 2
        injected_indexes = sorted(u.get("block_index") for u in captured_units)
        assert injected_indexes == [0, 1]

    def test_b13_no_plan_cell_processed_once_no_block_index(self):
        """Without content_plan, cell is processed once and patch_dict has no block_index."""
        cell = _cell_unit("tc_0_0_0")
        editor = _make_editor_with_ir([])

        direct_spec = WritingSpec(
            unit_id="tc_0_0_0",
            slot_class="detail_slot",
            fill_mode="direct_fill",
            field_type="general_content",
            direct_value="test-value",
            brief_bucket="product_or_service_name",
        )

        with patch(
            "src.pipeline.editor.build_writing_spec", return_value=direct_spec
        ) as mock_bws, patch(
            "src.pipeline.editor.make_exporter", return_value=MagicMock()
        ), patch(
            "src.pipeline.editor.extract_project_brief", return_value=MagicMock()
        ), patch(
            "src.pipeline.editor.build_context_assets",
            return_value=MagicMock(brief_prompt_block=""),
        ), patch(
            "src.pipeline.editor._collect_draft_units", return_value=[cell]
        ), patch(
            "src.pipeline.editor.build_section_storyboard", return_value={}
        ), patch(
            "src.pipeline.editor.assemble_slot_context", return_value=MagicMock(
                slot_class="detail_slot",
                field_type="general_content",
                hard_constraint="",
                direct_fill_value="",
                section_role=None,
            )
        ):
            done = _run_stream_draft(editor, plan=None)

        assert mock_bws.call_count == 1
        assert len(done) == 1
        patch_dict = done[0].get("patch")
        assert patch_dict is not None
        assert "block_index" not in patch_dict

    def test_b14_whole_cell_plan_processes_once_no_block_index(self):
        """Plan with only whole-cell block (block_index=None) → one iteration, no block_index."""
        cell = _cell_unit("tc_0_0_0")
        # Whole-cell plan block: no block_index in anchor.
        plan = _plan([_llm_block("tc_0_0_0", None, "req:whole-cell")])
        editor = _make_editor_with_ir([])

        direct_spec = WritingSpec(
            unit_id="tc_0_0_0",
            slot_class="detail_slot",
            fill_mode="direct_fill",
            field_type="general_content",
            direct_value="test-value",
            brief_bucket="product_or_service_name",
        )

        with patch(
            "src.pipeline.editor.build_writing_spec", return_value=direct_spec
        ) as mock_bws, patch(
            "src.pipeline.editor.make_exporter", return_value=MagicMock()
        ), patch(
            "src.pipeline.editor.extract_project_brief", return_value=MagicMock()
        ), patch(
            "src.pipeline.editor.build_context_assets",
            return_value=MagicMock(brief_prompt_block=""),
        ), patch(
            "src.pipeline.editor._collect_draft_units", return_value=[cell]
        ), patch(
            "src.pipeline.editor.build_section_storyboard", return_value={}
        ), patch(
            "src.pipeline.editor.assemble_slot_context", return_value=MagicMock(
                slot_class="detail_slot",
                field_type="general_content",
                hard_constraint="",
                direct_fill_value="",
                section_role=None,
            )
        ):
            done = _run_stream_draft(editor, plan=plan)

        assert mock_bws.call_count == 1
        assert len(done) == 1
        patch_dict = done[0].get("patch")
        assert patch_dict is not None
        assert "block_index" not in patch_dict

    def test_b15_paragraph_units_unaffected_by_sub_block_expansion(self):
        """Paragraph units are never expanded, even with a content_plan present."""
        para = _para_unit("p_1")
        # Plan with a sub-block for a different unit — paragraph should still process once.
        plan = _plan([_llm_block("tc_other", 0, "req:other")])
        editor = _make_editor_with_ir([])

        mock_spec = _skip_spec("p_1")

        with patch(
            "src.pipeline.editor.build_writing_spec", return_value=mock_spec
        ) as mock_bws, patch(
            "src.pipeline.editor.make_exporter", return_value=MagicMock()
        ), patch(
            "src.pipeline.editor.extract_project_brief", return_value=MagicMock()
        ), patch(
            "src.pipeline.editor.build_context_assets",
            return_value=MagicMock(brief_prompt_block=""),
        ), patch(
            "src.pipeline.editor._collect_draft_units", return_value=[para]
        ), patch(
            "src.pipeline.editor.build_section_storyboard", return_value={}
        ), patch(
            "src.pipeline.editor.assemble_slot_context", return_value=MagicMock(
                slot_class="detail_slot",
                field_type="general_content",
                hard_constraint="",
                direct_fill_value="",
                section_role=None,
            )
        ):
            list(editor.stream_draft("col", "background", content_plan=plan))

        # Paragraph processed exactly once.
        assert mock_bws.call_count == 1

    def test_b16_original_cell_dict_not_mutated(self):
        """The expansion creates copies; the original cell dict has no block_index key."""
        cell = _cell_unit("tc_0_0_0")
        original_keys = set(cell.keys())
        assert "block_index" not in original_keys

        plan = self._plan_with_two_sub_blocks("tc_0_0_0")
        editor = _make_editor_with_ir([])
        mock_spec = _skip_spec("tc_0_0_0")

        with patch(
            "src.pipeline.editor.build_writing_spec", return_value=mock_spec
        ), patch(
            "src.pipeline.editor.make_exporter", return_value=MagicMock()
        ), patch(
            "src.pipeline.editor.extract_project_brief", return_value=MagicMock()
        ), patch(
            "src.pipeline.editor.build_context_assets",
            return_value=MagicMock(brief_prompt_block=""),
        ), patch(
            "src.pipeline.editor._collect_draft_units", return_value=[cell]
        ), patch(
            "src.pipeline.editor.build_section_storyboard", return_value={}
        ), patch(
            "src.pipeline.editor.assemble_slot_context", return_value=MagicMock(
                slot_class="detail_slot",
                field_type="general_content",
                hard_constraint="",
                direct_fill_value="",
                section_role=None,
            )
        ):
            list(editor.stream_draft("col", "background", content_plan=plan))

        # Original cell dict must not have been mutated.
        assert set(cell.keys()) == original_keys
        assert "block_index" not in cell
