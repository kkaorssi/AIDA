"""Tests for HwpxReconstructor."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from src.ir.converter import HwpxToIR
from src.pipeline.models import EditPatch
from src.reconstruction.reconstructor import HwpxReconstructor, ReconstructionError

FIXTURE = Path(__file__).parent / "fixtures" / "사업계획서.hwpx"


@pytest.fixture(scope="module")
def ir_doc() -> dict:
    return HwpxToIR().convert(str(FIXTURE))


@pytest.fixture
def reconstructor() -> HwpxReconstructor:
    return HwpxReconstructor()


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _first_unit(ir: dict, unit_type: str) -> dict | None:
    for u in ir.get("units", []):
        if u["$type"] == unit_type:
            return u
    return None


def _first_data_cell(ir: dict) -> dict | None:
    """Return the first non-header table cell."""
    for u in ir.get("units", []):
        if u["$type"] == "table":
            for cell in u.get("cells", []):
                if not cell.get("is_header", False):
                    return cell
    return None


# ---------------------------------------------------------------------------
# Unit-not-found
# ---------------------------------------------------------------------------

def test_unknown_unit_raises(reconstructor, ir_doc, tmp_path):
    patch = EditPatch(unit_id="p_9999", field="text", value="x", reasoning="r")
    with pytest.raises(ReconstructionError, match="not found"):
        reconstructor.apply_patch(str(FIXTURE), ir_doc, patch, str(tmp_path / "out.hwpx"))


# ---------------------------------------------------------------------------
# Paragraph
# ---------------------------------------------------------------------------

def test_patch_paragraph_creates_output(reconstructor, ir_doc, tmp_path):
    para = _first_unit(ir_doc, "paragraph")
    if para is None:
        pytest.skip("No paragraph unit in IR fixture")
    patch = EditPatch(
        unit_id=para["id"], field="text",
        value="Updated paragraph text.", reasoning="test",
    )
    out = str(tmp_path / "out_para.hwpx")
    result = reconstructor.apply_patch(str(FIXTURE), ir_doc, patch, out)
    assert result == out
    assert os.path.exists(out)
    assert os.path.getsize(out) > 0


def test_patch_paragraph_wrong_field_raises(reconstructor, ir_doc, tmp_path):
    para = _first_unit(ir_doc, "paragraph")
    if para is None:
        pytest.skip("No paragraph unit in IR fixture")
    patch = EditPatch(unit_id=para["id"], field="title", value="x", reasoning="r")
    with pytest.raises(ReconstructionError, match="not writable"):
        reconstructor.apply_patch(str(FIXTURE), ir_doc, patch, str(tmp_path / "out.hwpx"))


# ---------------------------------------------------------------------------
# Heading
# ---------------------------------------------------------------------------

def test_patch_heading_creates_output(reconstructor, ir_doc, tmp_path):
    heading = _first_unit(ir_doc, "heading")
    if heading is None:
        pytest.skip("No heading unit in IR fixture")
    patch = EditPatch(
        unit_id=heading["id"], field="title",
        value="Updated Heading Title", reasoning="test",
    )
    out = str(tmp_path / "out_heading.hwpx")
    result = reconstructor.apply_patch(str(FIXTURE), ir_doc, patch, out)
    assert result == out
    assert os.path.exists(out)
    assert os.path.getsize(out) > 0


def test_patch_heading_wrong_field_raises(reconstructor, ir_doc, tmp_path):
    heading = _first_unit(ir_doc, "heading")
    if heading is None:
        pytest.skip("No heading unit in IR fixture")
    patch = EditPatch(unit_id=heading["id"], field="text", value="x", reasoning="r")
    with pytest.raises(ReconstructionError, match="not writable"):
        reconstructor.apply_patch(str(FIXTURE), ir_doc, patch, str(tmp_path / "out.hwpx"))


# ---------------------------------------------------------------------------
# Table cell
# ---------------------------------------------------------------------------

def test_patch_table_cell_creates_output(reconstructor, ir_doc, tmp_path):
    cell = _first_data_cell(ir_doc)
    if cell is None:
        pytest.skip("No non-header table cell in IR fixture")
    patch = EditPatch(
        unit_id=cell["id"], field="text",
        value="Updated cell text", reasoning="test",
    )
    out = str(tmp_path / "out_cell.hwpx")
    result = reconstructor.apply_patch(str(FIXTURE), ir_doc, patch, out)
    assert result == out
    assert os.path.exists(out)
    assert os.path.getsize(out) > 0


def test_patch_table_cell_wrong_field_raises(reconstructor, ir_doc, tmp_path):
    cell = _first_data_cell(ir_doc)
    if cell is None:
        pytest.skip("No non-header table cell in IR fixture")
    patch = EditPatch(unit_id=cell["id"], field="title", value="x", reasoning="r")
    with pytest.raises(ReconstructionError, match="not writable"):
        reconstructor.apply_patch(str(FIXTURE), ir_doc, patch, str(tmp_path / "out.hwpx"))


# ---------------------------------------------------------------------------
# Document summary
# ---------------------------------------------------------------------------

def test_patch_document_summary_updates_ir(reconstructor, tmp_path):
    ir = HwpxToIR().convert(str(FIXTURE))
    patch = EditPatch(
        unit_id="__doc__", field="summary",
        value="New document summary.", reasoning="test",
    )
    out = str(tmp_path / "out_summary.hwpx")
    reconstructor.apply_patch(str(FIXTURE), ir, patch, out)
    assert ir["summary"] == "New document summary."
    assert os.path.exists(out)
    assert os.path.getsize(out) > 0


def test_patch_document_wrong_field_raises(reconstructor, ir_doc, tmp_path):
    patch = EditPatch(unit_id="__doc__", field="text", value="x", reasoning="r")
    with pytest.raises(ReconstructionError, match="not writable"):
        reconstructor.apply_patch(str(FIXTURE), ir_doc, patch, str(tmp_path / "out.hwpx"))
