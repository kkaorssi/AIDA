"""Tests for HwpxDocument multi-section support."""

from __future__ import annotations

import io
import os
import tempfile
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path

from src.hwpx_engine.hwpx_engine import HwpxDocument

FIXTURE = Path(__file__).parent / "fixtures" / "사업계획서.hwpx"

_HP = "http://www.hancom.co.kr/hwpml/2011/paragraph"
_HS = "http://www.hancom.co.kr/hwpml/2011/section"

ET.register_namespace("hp", _HP)
ET.register_namespace("hs", _HS)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_para(text: str) -> ET.Element:
    p = ET.Element(f"{{{_HP}}}p")
    run = ET.SubElement(p, f"{{{_HP}}}run")
    t = ET.SubElement(run, f"{{{_HP}}}t")
    t.text = text
    return p


def _make_section_xml(paragraphs: list[str]) -> bytes:
    """Build a minimal section XML with the given paragraphs."""
    sec = ET.Element(f"{{{_HS}}}sec")
    for text in paragraphs:
        sec.append(_make_para(text))
    return ET.tostring(sec, encoding="unicode", xml_declaration=True).encode("utf-8")


def _make_hwpx_bytes(sections: dict[str, list[str]]) -> bytes:
    """Build an in-memory HWPX zip with the given sections.

    Args:
        sections: mapping of section filename (e.g. "Contents/section0.xml")
                  to list of paragraph texts.
    """
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("mimetype", "application/hwpml-package", compress_type=zipfile.ZIP_STORED)
        for name, texts in sections.items():
            zf.writestr(name, _make_section_xml(texts))
    return buf.getvalue()


def _open_from_bytes(hwpx_bytes: bytes) -> HwpxDocument:
    """Write bytes to a temp file and open it as HwpxDocument."""
    with tempfile.NamedTemporaryFile(suffix=".hwpx", delete=False) as f:
        f.write(hwpx_bytes)
        path = f.name
    try:
        doc = HwpxDocument(path)
        doc.open()
    finally:
        os.unlink(path)
    return doc


# ---------------------------------------------------------------------------
# Single-section backward compatibility
# ---------------------------------------------------------------------------

def test_single_section_fixture_loads():
    """Single-section document must load with one section root and correct child count."""
    doc = HwpxDocument(str(FIXTURE))
    doc.open()
    assert len(doc._section_roots) == 1
    assert doc._section_offsets == [0]
    assert doc.section_root is doc._section_roots[0]
    assert len(doc.get_children()) == len(list(doc.section_root))


def test_single_section_set_global_child():
    """set_global_child must replace the element in section0 for a single-section doc."""
    doc = HwpxDocument(str(FIXTURE))
    doc.open()
    new_elem = ET.Element("test")
    doc.set_global_child(0, new_elem)
    assert doc.get_children()[0] is new_elem
    assert doc._section_roots[0][0] is new_elem


# ---------------------------------------------------------------------------
# Multi-section loading
# ---------------------------------------------------------------------------

def test_multi_section_get_children_combines_all():
    """get_children() must return children from all sections in order."""
    data = _make_hwpx_bytes({
        "Contents/section0.xml": ["para0", "para1"],
        "Contents/section1.xml": ["para2", "para3", "para4"],
    })
    doc = _open_from_bytes(data)
    assert len(doc._section_roots) == 2
    assert doc._section_offsets == [0, 2]
    children = doc.get_children()
    assert len(children) == 5


def test_multi_section_global_index_order():
    """Global child index 0-1 must address section0; 2-4 must address section1."""
    data = _make_hwpx_bytes({
        "Contents/section0.xml": ["s0p0", "s0p1"],
        "Contents/section1.xml": ["s1p0", "s1p1", "s1p2"],
    })
    doc = _open_from_bytes(data)
    children = doc.get_children()
    # Verify text content via get_children() order
    def _text(elem):
        t = elem.find(f".//{{{_HP}}}t")
        return t.text if t is not None else ""

    assert _text(children[0]) == "s0p0"
    assert _text(children[1]) == "s0p1"
    assert _text(children[2]) == "s1p0"
    assert _text(children[3]) == "s1p1"
    assert _text(children[4]) == "s1p2"


def test_multi_section_resolve_global_idx():
    """_resolve_global_idx must map global indices to correct (section, local) pairs."""
    data = _make_hwpx_bytes({
        "Contents/section0.xml": ["a", "b", "c"],   # offsets: 0,1,2
        "Contents/section1.xml": ["d", "e"],          # offsets: 3,4
    })
    doc = _open_from_bytes(data)
    assert doc._resolve_global_idx(0) == (0, 0)
    assert doc._resolve_global_idx(2) == (0, 2)
    assert doc._resolve_global_idx(3) == (1, 0)
    assert doc._resolve_global_idx(4) == (1, 1)


def test_multi_section_set_global_child_second_section():
    """set_global_child must mutate the element in section1, not section0."""
    data = _make_hwpx_bytes({
        "Contents/section0.xml": ["orig0", "orig1"],
        "Contents/section1.xml": ["orig2", "orig3"],
    })
    doc = _open_from_bytes(data)
    new_elem = ET.Element("replaced")
    doc.set_global_child(2, new_elem)  # global index 2 → section1[0]
    # section0 must be unchanged
    assert doc._section_roots[0][0] is not new_elem
    # section1[0] must be the new element
    assert doc._section_roots[1][0] is new_elem
    # get_children() must reflect the change
    assert doc.get_children()[2] is new_elem


def test_multi_section_section_root_alias_unchanged():
    """section_root must always point to section0 after open()."""
    data = _make_hwpx_bytes({
        "Contents/section0.xml": ["p0"],
        "Contents/section1.xml": ["p1"],
    })
    doc = _open_from_bytes(data)
    assert doc.section_root is doc._section_roots[0]


# ---------------------------------------------------------------------------
# save() writes all sections back
# ---------------------------------------------------------------------------

def test_save_writes_all_sections(tmp_path):
    """save() must write modified content from all sections into the output HWPX."""
    data = _make_hwpx_bytes({
        "Contents/section0.xml": ["original0"],
        "Contents/section1.xml": ["original1"],
    })
    src = tmp_path / "input.hwpx"
    src.write_bytes(data)

    doc = HwpxDocument(str(src))
    doc.open()

    # Mutate section1[0] via set_global_child
    new_elem = _make_para("modified1")
    doc.set_global_child(1, new_elem)  # global idx 1 → section1[0]

    out = tmp_path / "output.hwpx"
    doc.save(str(out))

    # Reload and verify section1 contains the modified text
    doc2 = HwpxDocument(str(out))
    doc2.open()
    t = doc2._section_roots[1][0].find(f".//{{{_HP}}}t")
    assert t is not None and t.text == "modified1"
