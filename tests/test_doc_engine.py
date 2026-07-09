"""Tests for the document engine boundary (Phase 4).

Confirms that ``HwpxEngineAdapter`` exposes the DocumentEngine protocol and
correctly applies engine-agnostic Patch objects to an HWPX document.  Uses the
same real-document fixture the reconstructor tests use so behavior parity is
verifiable end-to-end.
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

import pytest

from src.doc_engine.base import DocumentEngine, DocumentEngineError
from src.doc_engine.hwpx_adapter import HwpxEngineAdapter
from src.ir.converter import HwpxToIR
from src.pipeline.patch_contract import (
    KIND_HEADING,
    KIND_PARAGRAPH,
    KIND_TABLE_CELL,
    OP_SET_CELL_LINES,
    OP_SET_TEXT,
    OP_SET_TITLE,
    OP_SKIP,
    Patch,
    PatchTarget,
    PatchValue,
)


_FIXTURE_DIR = Path("tests/fixtures")


def _fixture_path(name: str) -> str:
    candidates = [_FIXTURE_DIR / name, Path("uploads") / name]
    for p in candidates:
        if p.exists():
            return str(p)
    pytest.skip(f"Fixture {name!r} not available")


def _fixture_ir(path: str) -> dict:
    ir = HwpxToIR().convert(path)
    return ir


# ═══════════════════════════════════════════════════════════════════════════
# Protocol shape
# ═══════════════════════════════════════════════════════════════════════════

def test_adapter_satisfies_protocol():
    """HwpxEngineAdapter must conform to the DocumentEngine protocol."""
    adapter = HwpxEngineAdapter()
    # Protocol check — HwpxEngineAdapter exposes open/apply/save.
    assert isinstance(adapter, DocumentEngine)


def test_apply_without_open_raises():
    """Applying a patch before open() must raise a DocumentEngineError."""
    adapter = HwpxEngineAdapter()
    p = Patch(
        patch_id="x", op=OP_SET_TEXT,
        target=PatchTarget(unit_id="p_0", kind=KIND_PARAGRAPH),
        value=PatchValue(text="x"),
    )
    with pytest.raises(DocumentEngineError):
        adapter.apply(p)


def test_save_without_open_raises():
    adapter = HwpxEngineAdapter()
    with pytest.raises(DocumentEngineError):
        adapter.save("out.hwpx")


# ═══════════════════════════════════════════════════════════════════════════
# Apply semantics with real fixture
# ═══════════════════════════════════════════════════════════════════════════

def _find_first_blank_cell_id(ir: dict) -> str | None:
    for u in ir.get("units", []):
        if u.get("$type") == "table":
            for c in u.get("cells", []):
                if not (c.get("text") or "").strip():
                    return c.get("id")
    return None


def _find_first_blank_heading_id(ir: dict) -> str | None:
    for u in ir.get("units", []):
        if u.get("$type") == "heading" and not (u.get("title") or "").strip():
            return u.get("id")
    return None


def test_apply_set_text_on_cell_roundtrip():
    path = _fixture_path("사업계획서_양식.hwpx")
    ir = _fixture_ir(path)
    cell_id = _find_first_blank_cell_id(ir)
    if cell_id is None:
        pytest.skip("No blank cell in fixture")
    parts = cell_id.split("_")
    row, col = int(parts[2]), int(parts[3])
    adapter = HwpxEngineAdapter()
    adapter.open(path, ir)
    patch = Patch(
        patch_id=cell_id,
        op=OP_SET_TEXT,
        target=PatchTarget(
            unit_id=cell_id, kind=KIND_TABLE_CELL,
            row=row, col=col,
        ),
        value=PatchValue(text="테스트 값"),
        shape="cell_text",
    )
    # Should not raise
    adapter.apply(patch)

    with tempfile.NamedTemporaryFile(suffix=".hwpx", delete=False) as tmp:
        out_path = tmp.name
    try:
        adapter.save(out_path)
        assert os.path.exists(out_path)
        assert os.path.getsize(out_path) > 0
    finally:
        os.unlink(out_path)


def test_apply_set_cell_lines_multiline():
    path = _fixture_path("사업계획서_양식.hwpx")
    ir = _fixture_ir(path)
    cell_id = _find_first_blank_cell_id(ir)
    if cell_id is None:
        pytest.skip("No blank cell in fixture")
    parts = cell_id.split("_")
    row, col = int(parts[2]), int(parts[3])
    adapter = HwpxEngineAdapter()
    adapter.open(path, ir)
    patch = Patch(
        patch_id=cell_id,
        op=OP_SET_CELL_LINES,
        target=PatchTarget(
            unit_id=cell_id, kind=KIND_TABLE_CELL,
            row=row, col=col,
        ),
        value=PatchValue(lines=("첫째 줄", "둘째 줄")),
        shape="cell_multiline",
    )
    adapter.apply(patch)  # no error


def test_apply_skip_is_noop():
    path = _fixture_path("사업계획서_양식.hwpx")
    ir = _fixture_ir(path)
    adapter = HwpxEngineAdapter()
    adapter.open(path, ir)
    # A skip patch should be accepted and do nothing (no error, no change).
    patch = Patch(
        patch_id="noop",
        op=OP_SKIP,
        target=PatchTarget(unit_id="p_0", kind=KIND_PARAGRAPH),
        value=PatchValue(),
    )
    adapter.apply(patch)


def test_apply_unknown_kind_raises():
    path = _fixture_path("사업계획서_양식.hwpx")
    ir = _fixture_ir(path)
    adapter = HwpxEngineAdapter()
    adapter.open(path, ir)
    patch = Patch(
        patch_id="bad",
        op=OP_SET_TEXT,
        target=PatchTarget(unit_id="img_0", kind="image"),
        value=PatchValue(text="x"),
    )
    with pytest.raises(DocumentEngineError):
        adapter.apply(patch)


def test_apply_missing_unit_raises():
    path = _fixture_path("사업계획서_양식.hwpx")
    ir = _fixture_ir(path)
    adapter = HwpxEngineAdapter()
    adapter.open(path, ir)
    patch = Patch(
        patch_id="bad",
        op=OP_SET_TITLE,
        target=PatchTarget(unit_id="h_999999", kind=KIND_HEADING),
        value=PatchValue(text="x"),
    )
    with pytest.raises(DocumentEngineError):
        adapter.apply(patch)
