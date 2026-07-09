"""Stage 9 reconstruction baseline — regression guard.

This file is the **single authoritative contract** for Stage 9
(``HwpxReconstructor.apply_patch`` → ``HwpxEngineAdapter.apply`` →
``HwpxDocument.{set_cell_text_blocks, clone_para_with_text}``).
Every behavior documented in
``docs/STAGE9_RECONSTRUCTION_BASELINE.md`` is pinned here so a future
agent can regression-check by running::

    pytest tests/test_stage9_reconstruction_baseline.py -v

Stage 9 is the **patch-application layer** — given a Patch and the
original HWPX file, write the patch into the document XML and save.
It does not generate, normalize, validate, or reject content.

The baseline pins both the working behavior and the **known
architectural limitations** (1-unit = 1-element assumption, no
per-block style channel in the patch contract, textual prefix
re-application).  Future redesigns will replace this layer with
global planning + block-level patches; until then, the existing
seam is locked.

Test names carry the invariant number (S9-I1 … S9-I9) matching the
doc.
"""

from __future__ import annotations

import dataclasses
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest.mock import MagicMock

from src.doc_engine.hwpx_adapter import HwpxEngineAdapter
from src.hwpx_engine.hwpx_engine import HwpxDocument
from src.pipeline.patch_contract import (
    KIND_HEADING,
    KIND_PARAGRAPH,
    KIND_TABLE_CELL,
    OP_SET_CELL_LINES,
    OP_SET_TEXT,
    OP_SET_TITLE,
    Patch,
    PatchSource,
    PatchTarget,
    PatchValue,
)
from src.reconstruction.reconstructor import HwpxReconstructor

HP = "{http://www.hancom.co.kr/hwpml/2011/paragraph}"


# ═══════════════════════════════════════════════════════════════════════════
# Helpers — XML builders + adapter scaffold
# ═══════════════════════════════════════════════════════════════════════════

def _make_cell_xml(blocks: list[tuple[str, str, str, str]]) -> ET.Element:
    """Build an ``<hp:tc>`` cell with the given paragraph blocks.

    Each block is ``(paraPrIDRef, styleIDRef, charPrIDRef, text)``.
    """
    tc = ET.Element(f"{HP}tc")
    sub = ET.SubElement(tc, f"{HP}subList")
    for paraPr, styleID, charPr, text in blocks:
        p = ET.SubElement(sub, f"{HP}p")
        p.set("paraPrIDRef", paraPr)
        p.set("styleIDRef", styleID)
        run = ET.SubElement(p, f"{HP}run")
        run.set("charPrIDRef", charPr)
        t = ET.SubElement(run, f"{HP}t")
        t.text = text
    return tc


def _make_para_xml(text: str = "원본") -> ET.Element:
    """Build a minimal ``<hp:p>`` paragraph element."""
    p = ET.Element(f"{HP}p")
    p.set("paraPrIDRef", "81")
    p.set("styleIDRef", "0")
    run = ET.SubElement(p, f"{HP}run")
    run.set("charPrIDRef", "31")
    t = ET.SubElement(run, f"{HP}t")
    t.text = text
    return p


def _make_table_container_with_cell(cell: ET.Element) -> ET.Element:
    """Wrap a cell inside a minimal ``<...><hp:tbl>...</hp:tbl></...>``
    container — the structure that ``_apply_cell`` walks via
    ``container.find('.//{HP}tbl')`` then ``get_cell``."""
    container = ET.Element(f"{HP}root")
    tbl = ET.SubElement(container, f"{HP}tbl")
    tbl.append(cell)
    return container


def _build_adapter_for_paragraph(para: ET.Element) -> HwpxEngineAdapter:
    """Return an adapter wired to a fake doc that records
    ``clone_para_with_text`` calls and returns a deep-copy of the
    template paragraph."""
    adapter = HwpxEngineAdapter()
    adapter._doc = MagicMock()
    # Real clone path so the produced paragraph carries the new text.
    adapter._doc.clone_para_with_text.side_effect = (
        lambda template, text, paraPrIDRef=None, charPrIDRef=None,
            styleIDRef=None: HwpxDocument.clone_para_with_text(
            template, text, paraPrIDRef=paraPrIDRef,
            charPrIDRef=charPrIDRef, styleIDRef=styleIDRef,
        )
    )
    adapter._children = [para]
    return adapter


def _build_adapter_for_cell(cell: ET.Element) -> HwpxEngineAdapter:
    """Return an adapter wired to a fake doc that delegates
    ``set_cell_text_blocks`` to the real implementation, and returns
    the wrapped cell from ``get_cell``."""
    container = _make_table_container_with_cell(cell)
    adapter = HwpxEngineAdapter()
    adapter._doc = MagicMock()
    adapter._doc.get_cell.return_value = cell
    adapter._doc.set_cell_text_blocks.side_effect = (
        lambda c, lines: HwpxDocument.set_cell_text_blocks(c, lines)
    )
    adapter._children = [container]
    return adapter


def _patch(*, kind: str, op: str, unit_id: str,
           text: str = "", lines: tuple[str, ...] = (),
           **kwargs) -> Patch:
    return Patch(
        patch_id=unit_id,
        op=op,
        target=PatchTarget(unit_id=unit_id, kind=kind, **kwargs),
        value=PatchValue(text=text, lines=lines),
        source=PatchSource(),
    )


# ═══════════════════════════════════════════════════════════════════════════
# S9-I1 — Paragraph patch preserves prefix reapplication
# ═══════════════════════════════════════════════════════════════════════════

def test_S9_I1_paragraph_apply_prepends_preserved_prefix():
    """``_apply_paragraph`` reads ``unit.preserved.prefix`` and prepends
    it to the patch value before writing.  Pinned because Stage 7
    deliberately strips the marker from the LLM output (``S7-I7``);
    Stage 9 must restore it."""
    para = _make_para_xml("- 원본")
    adapter = _build_adapter_for_paragraph(para)
    adapter._ir = {
        "units": [{
            "$type": "paragraph", "id": "p_0",
            "text": "", "preserved": {
                "prefix": "- ", "paraPrIDRef": "81",
                "charPrIDRef": "31", "styleIDRef": "0",
            },
        }],
    }
    adapter.apply(_patch(
        kind=KIND_PARAGRAPH, op=OP_SET_TEXT, unit_id="p_0",
        text="새 내용",
    ))
    # The text passed to the engine carries the restored prefix.
    call = adapter._doc.clone_para_with_text.call_args
    written_text = call.args[1]
    assert written_text == "- 새 내용"


def test_S9_I1_paragraph_apply_preserves_paragraph_style_attrs():
    """``paraPrIDRef``, ``styleIDRef``, ``charPrIDRef`` from the unit's
    ``preserved`` block are forwarded to ``clone_para_with_text``.  This
    pins indent / spacing / font fidelity at the engine boundary."""
    para = _make_para_xml("- 원본")
    adapter = _build_adapter_for_paragraph(para)
    adapter._ir = {
        "units": [{
            "$type": "paragraph", "id": "p_0",
            "text": "", "preserved": {
                "prefix": "- ", "paraPrIDRef": "81",
                "charPrIDRef": "31", "styleIDRef": "0",
            },
        }],
    }
    adapter.apply(_patch(
        kind=KIND_PARAGRAPH, op=OP_SET_TEXT, unit_id="p_0",
        text="새 내용",
    ))
    kwargs = adapter._doc.clone_para_with_text.call_args.kwargs
    assert kwargs.get("paraPrIDRef") == "81"
    assert kwargs.get("styleIDRef") == "0"
    assert kwargs.get("charPrIDRef") == "31"


def test_S9_I1_paragraph_apply_handles_empty_prefix():
    """When ``preserved.prefix`` is missing or empty, no prefix is
    prepended — the value reaches the engine unchanged."""
    para = _make_para_xml("원본")
    adapter = _build_adapter_for_paragraph(para)
    adapter._ir = {
        "units": [{
            "$type": "paragraph", "id": "p_0",
            "text": "", "preserved": {
                "prefix": "", "paraPrIDRef": "81",
                "charPrIDRef": "31", "styleIDRef": "0",
            },
        }],
    }
    adapter.apply(_patch(
        kind=KIND_PARAGRAPH, op=OP_SET_TEXT, unit_id="p_0",
        text="새 내용",
    ))
    written_text = adapter._doc.clone_para_with_text.call_args.args[1]
    assert written_text == "새 내용"


# ═══════════════════════════════════════════════════════════════════════════
# S9-I2 — Heading patch preserves numbering + generated title
# ═══════════════════════════════════════════════════════════════════════════

def test_S9_I2_heading_table_wrapped_writes_numbering_plus_title():
    """All 80 headings in the MVP fixture have ``styleIDRef='0'`` (not in
    ``_PARA_HEADING_STYLE_IDS = {'2','3','4'}``), so heading patches go
    through the **table-wrapped** branch — the heading title is written
    into cell (0, 0) of the wrapping table.  The text written carries
    ``numbering + " " + value``."""
    cell = _make_cell_xml([("63", "0", "31", "(가)")])
    adapter = _build_adapter_for_cell(cell)
    # _apply_heading uses children[child_idx] then container.find('.//tbl');
    # adapter._children[0] already wraps the cell (built by _build_adapter_for_cell).
    adapter._ir = {
        "units": [{
            "$type": "heading", "id": "h_0",
            "depth": 4, "numbering": "(가)", "title": "(가)",
            "preserved": {
                "styleIDRef": "0", "paraPrIDRef": "73", "charPrIDRef": "31",
            },
        }],
    }
    adapter.apply(_patch(
        kind=KIND_HEADING, op=OP_SET_TITLE, unit_id="h_0",
        text="AIDA",
    ))
    # Heading routes via set_cell_text in _apply_heading (legacy path).
    call = adapter._doc.set_cell_text.call_args
    written_text = call.args[1]
    assert written_text == "(가) AIDA"
    # And it was written into the wrapping cell.
    written_cell = call.args[0]
    assert written_cell is cell


def test_S9_I2_heading_paragraph_style_writes_numbering_plus_title():
    """Headings whose ``styleIDRef in {'2','3','4'}`` route through the
    paragraph-clone path.  The text passed to ``clone_para_with_text``
    is ``numbering + " " + value``.  This branch is currently inactive
    on the MVP fixture but pinned for forward-compatibility."""
    para = _make_para_xml("(가)")
    para.set("styleIDRef", "2")
    adapter = _build_adapter_for_paragraph(para)
    adapter._ir = {
        "units": [{
            "$type": "heading", "id": "h_0",
            "numbering": "(가)", "title": "(가)",
            "preserved": {
                "styleIDRef": "2", "paraPrIDRef": "73", "charPrIDRef": "31",
            },
        }],
    }
    adapter.apply(_patch(
        kind=KIND_HEADING, op=OP_SET_TITLE, unit_id="h_0",
        text="AIDA",
    ))
    written_text = adapter._doc.clone_para_with_text.call_args.args[1]
    assert written_text == "(가) AIDA"


def test_S9_I2_heading_apply_handles_empty_numbering():
    """When numbering is missing, the value reaches the engine unchanged
    — no spurious leading whitespace."""
    cell = _make_cell_xml([("63", "0", "31", "(any)")])
    adapter = _build_adapter_for_cell(cell)
    adapter._ir = {
        "units": [{
            "$type": "heading", "id": "h_0",
            "numbering": "", "title": "",
            "preserved": {"styleIDRef": "0", "paraPrIDRef": "73"},
        }],
    }
    adapter.apply(_patch(
        kind=KIND_HEADING, op=OP_SET_TITLE, unit_id="h_0",
        text="단순 제목",
    ))
    written_text = adapter._doc.set_cell_text.call_args.args[1]
    assert written_text == "단순 제목"


# ═══════════════════════════════════════════════════════════════════════════
# S9-I3 — Table cell single-line patch replaces cell text in para[0]
# ═══════════════════════════════════════════════════════════════════════════

def test_S9_I3_single_line_patch_replaces_first_paragraph_text():
    """``OP_SET_TEXT`` on a single-paragraph cell rewrites the text in
    place — the same observable result as legacy ``set_cell_text`` for
    single-paragraph cells (heading wrappers, simple data cells)."""
    cell = _make_cell_xml([("63", "0", "31", "원본")])
    adapter = _build_adapter_for_cell(cell)
    adapter._ir = {
        "units": [{
            "$type": "table", "id": "t_0",
            "cells": [{
                "$type": "table_cell", "id": "tc_0_0_0",
                "table_id": "t_0", "row": 0, "col": 0,
                "text": "", "preserved": {},
            }],
        }],
    }
    adapter.apply(_patch(
        kind=KIND_TABLE_CELL, op=OP_SET_TEXT, unit_id="tc_0_0_0",
        text="새 내용",
    ))
    paras = cell.find(f"{HP}subList").findall(f"{HP}p")
    assert len(paras) == 1
    assert paras[0].find(f"{HP}run").find(f"{HP}t").text == "새 내용"


def test_S9_I3_single_line_patch_on_multiparagraph_cell_keeps_layout():
    """Multi-paragraph cell + single-line ``OP_SET_TEXT`` (the production
    ``tc_2_7_1`` case): para[0] gets the new text, paras[1:] are
    EMPTIED but KEPT.  The cell retains its 6-paragraph geometry and
    each paragraph's original ``paraPrIDRef`` survives — preserving the
    cell's visual height post-fix."""
    cell = _make_cell_xml([
        ("63", "0", "31", "○ 원래 헤더 1"),
        ("63", "0", "31", "- 원래 항목 1"),
        ("63", "0", "31", "- 원래 항목 2"),
        ("63", "0", "31", "○ 원래 헤더 2"),
        ("63", "0", "31", "- 원래 항목 3"),
        ("63", "0", "31", "- 원래 항목 4"),
    ])
    adapter = _build_adapter_for_cell(cell)
    adapter._ir = {
        "units": [{
            "$type": "table", "id": "t_0",
            "cells": [{
                "$type": "table_cell", "id": "tc_0_0_0",
                "table_id": "t_0", "row": 0, "col": 0,
                "text": "", "preserved": {},
            }],
        }],
    }
    adapter.apply(_patch(
        kind=KIND_TABLE_CELL, op=OP_SET_TEXT, unit_id="tc_0_0_0",
        text="LLM 단일 문장.",
    ))
    paras = cell.find(f"{HP}subList").findall(f"{HP}p")
    # Geometry preserved.
    assert len(paras) == 6
    # Per-paragraph paraPrIDRef preserved (no flatten).
    for p in paras:
        assert p.get("paraPrIDRef") == "63"
    # First paragraph carries the patch text.
    assert paras[0].find(f"{HP}run").find(f"{HP}t").text == "LLM 단일 문장."
    # Trailing paragraphs are emptied (NOT deleted, NOT carrying
    # original instructional content).
    for p in paras[1:]:
        assert p.find(f"{HP}run").find(f"{HP}t").text == ""


# ═══════════════════════════════════════════════════════════════════════════
# S9-I4 — Table cell multiline patch writes multiple paragraphs
# ═══════════════════════════════════════════════════════════════════════════

def test_S9_I4_cell_lines_patch_writes_n_paragraphs_with_per_paragraph_style():
    """``OP_SET_CELL_LINES`` with N strings, applied to a cell with N
    original paragraphs of distinct styles, writes each line into the
    corresponding paragraph **preserving the original per-paragraph
    paraPrIDRef** — the post-fix structure-preserving behavior."""
    cell = _make_cell_xml([
        ("63", "0", "31", "○ 원래 헤더"),
        ("70", "0", "32", "- 원래 항목 1"),
        ("70", "0", "32", "- 원래 항목 2"),
    ])
    adapter = _build_adapter_for_cell(cell)
    adapter._ir = {
        "units": [{
            "$type": "table", "id": "t_0",
            "cells": [{
                "$type": "table_cell", "id": "tc_0_0_0",
                "table_id": "t_0", "row": 0, "col": 0,
                "text": "", "preserved": {},
            }],
        }],
    }
    adapter.apply(_patch(
        kind=KIND_TABLE_CELL, op=OP_SET_CELL_LINES, unit_id="tc_0_0_0",
        lines=("새 헤더", "새 항목 1", "새 항목 2"),
    ))
    paras = cell.find(f"{HP}subList").findall(f"{HP}p")
    assert len(paras) == 3
    # Per-paragraph paraPrIDRef preserved (NOT flattened to paras[0]).
    assert [p.get("paraPrIDRef") for p in paras] == ["63", "70", "70"]
    # All three lines written.
    rendered = [p.find(f"{HP}run").find(f"{HP}t").text for p in paras]
    assert rendered == ["새 헤더", "새 항목 1", "새 항목 2"]


def test_S9_I4_cell_lines_patch_more_lines_appends_clones_of_last():
    """When the LLM emits more lines than the original cell has
    paragraphs, the extra lines are appended as deep-copy clones of the
    LAST original paragraph — they inherit ``paras[-1]``'s
    ``paraPrIDRef`` / ``styleIDRef``."""
    cell = _make_cell_xml([
        ("63", "0", "31", "원래 1"),
        ("70", "0", "32", "원래 2"),
    ])
    adapter = _build_adapter_for_cell(cell)
    adapter._ir = {
        "units": [{
            "$type": "table", "id": "t_0",
            "cells": [{
                "$type": "table_cell", "id": "tc_0_0_0",
                "table_id": "t_0", "row": 0, "col": 0,
                "text": "", "preserved": {},
            }],
        }],
    }
    adapter.apply(_patch(
        kind=KIND_TABLE_CELL, op=OP_SET_CELL_LINES, unit_id="tc_0_0_0",
        lines=("새 1", "새 2", "새 3", "새 4"),
    ))
    paras = cell.find(f"{HP}subList").findall(f"{HP}p")
    assert len(paras) == 4
    # First two keep their own paraPr; appended two inherit paras[-1]='70'.
    assert [p.get("paraPrIDRef") for p in paras] == ["63", "70", "70", "70"]


# ═══════════════════════════════════════════════════════════════════════════
# S9-I5 — Limitation: original block content alternation NOT recovered
# ═══════════════════════════════════════════════════════════════════════════

def test_S9_I5_single_line_patch_does_not_recover_original_block_text():
    """**Documented limitation.** When a multi-paragraph cell receives a
    flat single-line patch, Stage 9 does NOT heuristically split the
    text by `○ ` / `- ` markers to reconstruct the original alternation.
    The original cell's per-block text (○-header / − bullet / …) is
    OVERWRITTEN — the cell ends with one filled paragraph + N-1 empty
    paragraphs.  Recovering the original ○/-/-/○/-/- shape from a
    single LLM string would require either a Stage-4 block-level
    generation contract or a Stage-9 heuristic split — both deferred
    to a future global-planning architecture."""
    original_blocks = [
        ("63", "0", "31", "○ (1차년도 주요목표) 협약기간 내 …"),
        ("63", "0", "31", "- 주요내용1 : 사업 목표 …"),
        ("63", "0", "31", "- 주요내용2 :"),
    ]
    cell = _make_cell_xml(original_blocks)
    adapter = _build_adapter_for_cell(cell)
    adapter._ir = {
        "units": [{
            "$type": "table", "id": "t_0",
            "cells": [{
                "$type": "table_cell", "id": "tc_0_0_0",
                "table_id": "t_0", "row": 0, "col": 0,
                "text": "", "preserved": {},
            }],
        }],
    }
    adapter.apply(_patch(
        kind=KIND_TABLE_CELL, op=OP_SET_TEXT, unit_id="tc_0_0_0",
        text="LLM 단일 문장.",
    ))
    paras = cell.find(f"{HP}subList").findall(f"{HP}p")
    rendered = [p.find(f"{HP}run").find(f"{HP}t").text for p in paras]
    # Original ○/− alternation overwritten — only para[0] has new text.
    assert rendered == ["LLM 단일 문장.", "", ""]
    # The original instructional block content is NOT recovered.
    for block in original_blocks:
        assert block[3] not in rendered, (
            f"Original block text {block[3]!r} unexpectedly recovered — "
            f"Stage 9 must not auto-restore original cell content"
        )


def test_S9_I5_one_unit_one_element_assumption_pinned():
    """The patch contract assumes one writing target per IR unit.  A
    multi-paragraph cell is one unit at the patch level, so a single
    Patch object cannot carry per-block text/style.  Pinned by the
    ``Patch`` dataclass shape — exactly one ``op`` and one
    ``PatchValue`` per Patch."""
    p = Patch(
        patch_id="x",
        op=OP_SET_TEXT,
        target=PatchTarget(unit_id="x", kind=KIND_TABLE_CELL),
        value=PatchValue(text="x"),
        source=PatchSource(),
    )
    fields = {f.name for f in dataclasses.fields(p)}
    # No "blocks" / "block_values" / "per_block_styles" channel.
    assert "blocks" not in fields
    assert "block_values" not in fields
    assert "per_block_styles" not in fields
    # Patch carries exactly one op, one target, one value.
    assert "op" in fields
    assert "target" in fields
    assert "value" in fields


# ═══════════════════════════════════════════════════════════════════════════
# S9-I6 — Limitation: patch contract carries text/lines only (no per-block
# styles)
# ═══════════════════════════════════════════════════════════════════════════

def test_S9_I6_patch_value_carries_text_and_lines_only():
    """``PatchValue`` exposes only ``text: str`` and ``lines: tuple[str, ...]``.
    There is no per-block ``paraPrIDRef`` / ``styleIDRef`` /
    ``charPrIDRef`` channel in the patch.  Stage 9 therefore CANNOT
    write per-block styles different from the original cell template
    — appended paragraphs always inherit the last existing paragraph's
    style, and replaced paragraphs keep their own original style."""
    pv = PatchValue(text="x", lines=("a", "b"))
    fields = {f.name for f in dataclasses.fields(pv)}
    assert fields == {"text", "lines"}
    # No metadata channel for per-block formatting.
    assert "styles" not in fields
    assert "para_pr_ids" not in fields
    assert "block_metadata" not in fields


def test_S9_I6_appended_paragraphs_inherit_last_paragraph_style():
    """Concrete pinning of the no-per-block-style consequence: when
    Stage 9 needs to APPEND paragraphs (lines > original count), the
    appended ones use the LAST original paragraph as template.  They
    cannot carry a different paraPrIDRef from that template."""
    cell = _make_cell_xml([
        ("AAA", "0", "31", "원래"),
    ])
    adapter = _build_adapter_for_cell(cell)
    adapter._ir = {
        "units": [{
            "$type": "table", "id": "t_0",
            "cells": [{
                "$type": "table_cell", "id": "tc_0_0_0",
                "table_id": "t_0", "row": 0, "col": 0,
                "text": "", "preserved": {},
            }],
        }],
    }
    adapter.apply(_patch(
        kind=KIND_TABLE_CELL, op=OP_SET_CELL_LINES, unit_id="tc_0_0_0",
        lines=("a", "b", "c"),
    ))
    paras = cell.find(f"{HP}subList").findall(f"{HP}p")
    # All three paragraphs share the original's paraPr — Stage 9 cannot
    # invent a different style for the appended ones because the patch
    # contract does not carry one.
    assert all(p.get("paraPrIDRef") == "AAA" for p in paras)


# ═══════════════════════════════════════════════════════════════════════════
# S9-I7 — Reconstruction does NOT call the LLM
# ═══════════════════════════════════════════════════════════════════════════

def test_S9_I7_reconstruction_modules_do_not_import_llm_clients():
    """Reconstruction is a pure XML-transform layer.  No LLM clients,
    no routing, no network primitives."""
    sources = {
        "reconstructor": Path("src/reconstruction/reconstructor.py").read_text(),
        "adapter": Path("src/doc_engine/hwpx_adapter.py").read_text(),
        "patch_contract": Path("src/pipeline/patch_contract.py").read_text(),
    }
    forbidden = [
        "from src.llm",
        "import src.llm",
        "OpenAIClient",
        "AnthropicClient",
        "VLLMClient",
        "LLMClient",
        "ModelRouter",
        "import openai",
        "import anthropic",
        "httpx",
        "requests",
        "urllib",
    ]
    for name, src in sources.items():
        for f in forbidden:
            assert f not in src, (
                f"unexpected LLM/network reference in {name}: {f!r}"
            )


# ═══════════════════════════════════════════════════════════════════════════
# S9-I8 — Reconstruction does NOT review / reject content
# ═══════════════════════════════════════════════════════════════════════════

def test_S9_I8_reconstruction_does_not_import_review_modules():
    """Reconstruction must not import ``draft_review`` or ``validator``.
    Quality decisions are Stage 8's seam; Stage 9 receives only patches
    that already passed review."""
    sources = {
        "reconstructor": Path("src/reconstruction/reconstructor.py").read_text(),
        "adapter": Path("src/doc_engine/hwpx_adapter.py").read_text(),
    }
    forbidden = [
        "from src.pipeline.draft_review",
        "import src.pipeline.draft_review",
        "review_draft_output",
        "check_heading_contract",
        "check_bullet_entry_shape",
        "check_sibling_repetition",
        "validate_semantic",
    ]
    for name, src in sources.items():
        for f in forbidden:
            assert f not in src, (
                f"unexpected review-module reference in {name}: {f!r}"
            )


def test_S9_I8_reconstruction_does_not_filter_by_content_quality():
    """``apply_patch`` applies any structurally-valid patch, regardless
    of content.  No length cap, no instruction-contamination filter,
    no repetition check."""
    cell = _make_cell_xml([("63", "0", "31", "원본")])
    adapter = _build_adapter_for_cell(cell)
    adapter._ir = {
        "units": [{
            "$type": "table", "id": "t_0",
            "cells": [{
                "$type": "table_cell", "id": "tc_0_0_0",
                "table_id": "t_0", "row": 0, "col": 0,
                "text": "", "preserved": {},
            }],
        }],
    }
    # A "low-quality" patch (very long, contains instruction markers)
    # is still applied — Stage 9 has no opinion on content.
    bad_text = ("※ 작성 요령에 따라 매우매우 긴 텍스트 " * 100)
    adapter.apply(_patch(
        kind=KIND_TABLE_CELL, op=OP_SET_TEXT, unit_id="tc_0_0_0",
        text=bad_text,
    ))
    written = cell.find(f"{HP}subList").find(f"{HP}p").find(f"{HP}run").find(f"{HP}t").text
    assert written == bad_text, "Stage 9 must apply patches as-is"


# ═══════════════════════════════════════════════════════════════════════════
# S9-I9 — Reconstruction consumes accepted patches only
# ═══════════════════════════════════════════════════════════════════════════

def test_S9_I9_unknown_unit_id_raises_reconstruction_error():
    """Reconstruction raises ``ReconstructionError`` when the patch's
    ``unit_id`` is not present in the IR.  Pinned because this is the
    only "rejection" Stage 9 ever performs — a structural lookup
    failure, not a content judgment."""
    from src.pipeline.models import EditPatch
    from src.reconstruction.reconstructor import ReconstructionError

    r = HwpxReconstructor()
    ir = {"units": []}
    patch = EditPatch(
        unit_id="p_does_not_exist", field="text",
        value="x", reasoning="y",
    )
    try:
        r.apply_patch("/tmp/dummy.hwpx", ir, patch, "/tmp/out.hwpx")
    except ReconstructionError as exc:
        assert "not found" in str(exc).lower()
    else:
        raise AssertionError("expected ReconstructionError")


def test_S9_I9_invalid_field_raises_reconstruction_error():
    """``_validate_field`` rejects field/unit-type mismatches at the
    structural seam (e.g. asking to write ``title`` on a paragraph).
    No content inspection.  Pinned to lock the structural-only
    rejection contract."""
    from src.pipeline.models import EditPatch
    from src.reconstruction.reconstructor import ReconstructionError

    r = HwpxReconstructor()
    ir = {"units": [{
        "$type": "paragraph", "id": "p_0",
        "text": "", "preserved": {},
    }]}
    patch = EditPatch(
        unit_id="p_0", field="title",  # paragraph + title = invalid
        value="x", reasoning="y",
    )
    try:
        r.apply_patch("/tmp/dummy.hwpx", ir, patch, "/tmp/out.hwpx")
    except ReconstructionError as exc:
        msg = str(exc).lower()
        assert "title" in msg or "field" in msg or "writable" in msg
    else:
        raise AssertionError("expected ReconstructionError")


def test_S9_I9_apply_patch_has_no_quality_filtering_logic():
    """Source inspection: ``HwpxReconstructor.apply_patch`` performs
    only structural validation (`_validate_field`, `_find_unit`) and
    delegates to the engine.  No length / repetition / contamination
    checks live at this layer."""
    src = Path("src/reconstruction/reconstructor.py").read_text()
    # No content-quality terms in the reconstruction module.
    forbidden = [
        "max_chars",
        "FIELD_TYPE_MAX_CHARS",
        "similarity",
        "repetition",
        "instruction_contamination",
        "no_op",
        "forbidden",
    ]
    for f in forbidden:
        assert f not in src, (
            f"unexpected content-quality reference in reconstructor: {f!r}"
        )


# ═══════════════════════════════════════════════════════════════════════════
# Stage-9 baseline self-check
# ═══════════════════════════════════════════════════════════════════════════

def test_S9_baseline_summary():
    """Aggregate check — failing this means at least one S9-I* invariant
    regressed.  Use the individual numbered tests to localise."""
    # S9-I1 / S9-I2 — text composition
    para = _make_para_xml("- 원본")
    adapter = _build_adapter_for_paragraph(para)
    adapter._ir = {"units": [{
        "$type": "paragraph", "id": "p_0",
        "text": "", "preserved": {"prefix": "- ", "paraPrIDRef": "81",
                                   "charPrIDRef": "31", "styleIDRef": "0"},
    }]}
    adapter.apply(_patch(kind=KIND_PARAGRAPH, op=OP_SET_TEXT,
                         unit_id="p_0", text="새 내용"))
    assert adapter._doc.clone_para_with_text.call_args.args[1] == "- 새 내용"

    # S9-I3 / S9-I4 / S9-I5 — cell behavior pinned
    cell = _make_cell_xml([("63", "0", "31", "원본 1"),
                            ("63", "0", "31", "원본 2")])
    adapter = _build_adapter_for_cell(cell)
    adapter._ir = {"units": [{
        "$type": "table", "id": "t_0", "cells": [{
            "$type": "table_cell", "id": "tc_0_0_0",
            "table_id": "t_0", "row": 0, "col": 0,
            "text": "", "preserved": {},
        }],
    }]}
    adapter.apply(_patch(kind=KIND_TABLE_CELL, op=OP_SET_TEXT,
                         unit_id="tc_0_0_0", text="단일 라인"))
    paras = cell.find(f"{HP}subList").findall(f"{HP}p")
    assert len(paras) == 2  # geometry preserved
    assert paras[0].find(f"{HP}run").find(f"{HP}t").text == "단일 라인"
    assert paras[1].find(f"{HP}run").find(f"{HP}t").text == ""

    # S9-I6 — patch value shape pinned
    fields = {f.name for f in dataclasses.fields(PatchValue("x", ()))}
    assert fields == {"text", "lines"}
