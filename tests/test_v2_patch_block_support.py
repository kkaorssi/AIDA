"""
Focused tests for the v2 block_index extension to PatchTarget.

Verifies:
  1. Existing patches without block_index behave identically (backward compat).
  2. PatchTarget with block_index serialises correctly.
  3. _apply_cell_block targets the correct paragraph when block_index is set.
  4. Out-of-range block_index raises a controlled DocumentEngineError.
  5. Multiple blocks in one cell can each be targeted independently.
  6. block_index=None is the default and preserves legacy behavior.
  7. unit_id parsing is unchanged — '#'/':' in unit_id still breaks _apply_cell.

No Stage 1-9 pipeline code is imported.  We exercise only:
  - src/pipeline/patch_contract.PatchTarget / PatchValue / Patch
  - src/doc_engine/hwpx_adapter.HwpxEngineAdapter._apply_cell /
      _apply_cell_block
"""

from __future__ import annotations

import xml.etree.ElementTree as ET

import pytest

from src.doc_engine.base import DocumentEngineError
from src.pipeline.patch_contract import (
    KIND_TABLE_CELL,
    OP_SET_TEXT,
    Patch,
    PatchSource,
    PatchTarget,
    PatchValue,
)

_HP = "{http://www.hancom.co.kr/hwpml/2011/paragraph}"


# ── helpers ────────────────────────────────────────────────────────────────

def _make_cell_xml(n_paragraphs: int, texts: list[str] | None = None) -> ET.Element:
    """Build a minimal <hp:tc> element with n_paragraphs <hp:p> children."""
    tc = ET.Element(f"{_HP}tc")
    sub = ET.SubElement(tc, f"{_HP}subList")
    for i in range(n_paragraphs):
        p = ET.SubElement(sub, f"{_HP}p")
        run = ET.SubElement(p, f"{_HP}run")
        t = ET.SubElement(run, f"{_HP}t")
        t.text = texts[i] if texts else f"original text {i}"
    return tc


def _read_texts(cell: ET.Element) -> list[str]:
    """Extract the first <hp:t> text from each paragraph in a cell."""
    sub = cell.find(f"{_HP}subList")
    container = sub if sub is not None else cell
    result = []
    for p in container.findall(f"{_HP}p"):
        runs = p.findall(f"{_HP}run")
        if runs:
            ts = runs[0].findall(f"{_HP}t")
            result.append(ts[0].text or "" if ts else "")
        else:
            result.append("")
    return result


def _make_patch(
    unit_id: str = "tc_2_7_1",
    text: str = "new content",
    block_index: int | None = None,
    op: str = OP_SET_TEXT,
) -> Patch:
    return Patch(
        patch_id=unit_id,
        op=op,
        target=PatchTarget(
            unit_id=unit_id,
            kind=KIND_TABLE_CELL,
            table_id="t_2",
            row=7,
            col=1,
            block_index=block_index,
        ),
        value=PatchValue(text=text),
        source=PatchSource(),
    )


class _FakeAdapter:
    """Minimal stand-in for HwpxEngineAdapter that lets us call _apply_cell_block
    without opening a real HWPX file."""

    def __init__(self) -> None:
        from src.doc_engine.hwpx_adapter import HwpxEngineAdapter
        self._adapter = HwpxEngineAdapter.__new__(HwpxEngineAdapter)

    def apply_cell_block(self, patch: Patch, cell: ET.Element) -> None:
        from src.doc_engine.hwpx_adapter import HwpxEngineAdapter
        HwpxEngineAdapter._apply_cell_block(self._adapter, patch, cell)


# ── 1. Backward compatibility — block_index defaults to None ─────────────

def test_patchtarget_default_block_index_is_none():
    t = PatchTarget(unit_id="tc_2_7_1", kind=KIND_TABLE_CELL)
    assert t.block_index is None


def test_patch_without_block_index_serialises_none():
    patch = _make_patch(block_index=None)
    d = patch.to_json_dict()
    assert d["target"]["block_index"] is None


def test_patch_with_block_index_serialises_correctly():
    patch = _make_patch(block_index=2)
    d = patch.to_json_dict()
    assert d["target"]["block_index"] == 2


# ── 2. PatchTarget with block_index stores value correctly ────────────────

def test_patchtarget_stores_block_index():
    t = PatchTarget(unit_id="tc_2_7_1", kind=KIND_TABLE_CELL, block_index=3)
    assert t.block_index == 3


def test_patchtarget_frozen_immutable():
    t = PatchTarget(unit_id="tc_2_7_1", kind=KIND_TABLE_CELL, block_index=0)
    with pytest.raises(Exception):  # frozen dataclass raises FrozenInstanceError
        t.block_index = 99  # type: ignore[misc]


# ── 3. _apply_cell_block targets the correct paragraph ───────────────────

def test_apply_cell_block_writes_to_correct_paragraph():
    cell = _make_cell_xml(4, ["A", "B", "C", "D"])
    patch = _make_patch(text="UPDATED", block_index=2)
    adapter = _FakeAdapter()
    adapter.apply_cell_block(patch, cell)
    texts = _read_texts(cell)
    assert texts == ["A", "B", "UPDATED", "D"]


def test_apply_cell_block_index_zero():
    cell = _make_cell_xml(3, ["X", "Y", "Z"])
    patch = _make_patch(text="first", block_index=0)
    _FakeAdapter().apply_cell_block(patch, cell)
    assert _read_texts(cell)[0] == "first"
    assert _read_texts(cell)[1] == "Y"
    assert _read_texts(cell)[2] == "Z"


def test_apply_cell_block_last_index():
    cell = _make_cell_xml(3, ["A", "B", "C"])
    patch = _make_patch(text="last_updated", block_index=2)
    _FakeAdapter().apply_cell_block(patch, cell)
    texts = _read_texts(cell)
    assert texts == ["A", "B", "last_updated"]


# ── 4. Out-of-range block_index raises controlled error ──────────────────

def test_apply_cell_block_out_of_range_raises():
    cell = _make_cell_xml(2)
    patch = _make_patch(text="oops", block_index=5)
    with pytest.raises(DocumentEngineError, match="out of range"):
        _FakeAdapter().apply_cell_block(patch, cell)


def test_apply_cell_block_negative_index_raises():
    cell = _make_cell_xml(3)
    patch = _make_patch(text="bad", block_index=-1)
    with pytest.raises(DocumentEngineError, match="out of range"):
        _FakeAdapter().apply_cell_block(patch, cell)


def test_apply_cell_block_empty_cell_raises():
    # A cell with no paragraphs at all
    tc = ET.Element(f"{_HP}tc")
    ET.SubElement(tc, f"{_HP}subList")
    patch = _make_patch(text="x", block_index=0)
    with pytest.raises(DocumentEngineError, match="no paragraphs"):
        _FakeAdapter().apply_cell_block(patch, cell=tc)


# ── 5. Multiple blocks in one unit can be targeted independently ─────────

def test_multiple_blocks_targeted_independently():
    cell = _make_cell_xml(6, ["○A", "- b1", "- b2", "○B", "- b3", "- b4"])
    adapter = _FakeAdapter()

    adapter.apply_cell_block(_make_patch(text="○A updated", block_index=0), cell)
    adapter.apply_cell_block(_make_patch(text="- b3 updated", block_index=4), cell)

    texts = _read_texts(cell)
    assert texts[0] == "○A updated"
    assert texts[1] == "- b1"      # unchanged
    assert texts[2] == "- b2"      # unchanged
    assert texts[3] == "○B"        # unchanged
    assert texts[4] == "- b3 updated"
    assert texts[5] == "- b4"      # unchanged


# ── 6. Legacy behavior preserved when block_index is None ────────────────

def test_patch_no_block_index_leaves_unit_id_unmodified():
    patch = _make_patch(block_index=None)
    # unit_id must not contain '#' or ':' — this is the v1 contract
    assert "#" not in patch.target.unit_id
    assert ":" not in patch.target.unit_id


def test_legacy_patch_target_equality():
    t1 = PatchTarget(unit_id="tc_2_7_1", kind=KIND_TABLE_CELL, row=7, col=1)
    t2 = PatchTarget(unit_id="tc_2_7_1", kind=KIND_TABLE_CELL, row=7, col=1, block_index=None)
    # Both should be equal — block_index=None is the default
    assert t1 == t2


# ── 7. unit_id still must not contain '#' or ':' ─────────────────────────

def test_block_index_not_encoded_in_unit_id():
    """block_index must live in the field, not the unit_id string."""
    t = PatchTarget(unit_id="tc_2_7_1", kind=KIND_TABLE_CELL, block_index=0)
    # unit_id is clean — block_index is in its own field
    assert "#" not in t.unit_id
    assert t.block_index == 0


def test_hash_suffix_in_unit_id_breaks_parsing():
    """Confirm that encoding block_index into unit_id (the forbidden pattern)
    would produce a ValueError in _apply_cell — this is the exact reason
    block_index must live in PatchTarget.block_index."""
    from src.doc_engine.hwpx_adapter import HwpxEngineAdapter
    from src.doc_engine.base import DocumentEngineError

    bad_patch = Patch(
        patch_id="bad",
        op=OP_SET_TEXT,
        target=PatchTarget(unit_id="tc_2_7_1#0", kind=KIND_TABLE_CELL),
        value=PatchValue(text="x"),
    )

    adapter = HwpxEngineAdapter.__new__(HwpxEngineAdapter)
    adapter._doc = object()  # non-None sentinel so _apply_cell proceeds past doc check
    adapter._ir = {}
    adapter._children = []
    adapter._source_path = ""

    # _apply_cell parses unit_id.split("_") → parts[3] = "1#0" → int() fails
    with pytest.raises(DocumentEngineError):
        adapter._apply_cell(bad_patch, unit={})


# ── 8. Serialisation round-trip ──────────────────────────────────────────

def test_to_json_dict_includes_block_index_none():
    patch = _make_patch(block_index=None)
    d = patch.to_json_dict()
    assert "block_index" in d["target"]
    assert d["target"]["block_index"] is None


def test_to_json_dict_includes_block_index_value():
    patch = _make_patch(block_index=3)
    d = patch.to_json_dict()
    assert d["target"]["block_index"] == 3
