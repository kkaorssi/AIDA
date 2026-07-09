"""Tests for the HWPX inspection renderer (Markdown + diff + debug notes)."""

from __future__ import annotations

import json

from src.pipeline.inspection import (
    render_debug_notes,
    render_diff_to_markdown,
    render_ir_to_markdown,
)


# ---------------------------------------------------------------------------
# Fixture factories — small synthetic IRs, no real HWPX needed.
# ---------------------------------------------------------------------------

def _heading(uid: str, depth: int, title: str, numbering: str = "",
             slot_class: str = "non_fill_target", position: int = 0) -> dict:
    return {
        "$type": "heading", "id": uid, "depth": depth, "title": title,
        "numbering": numbering, "slot_class": slot_class,
        "position": position, "preserved": {}, "constraints": {},
        "embedding_text": f"{numbering} {title}".strip(),
    }


def _paragraph(uid: str, text: str, *, prefix: str = "",
               slot_class: str = "detail_slot", position: int = 0) -> dict:
    return {
        "$type": "paragraph", "id": uid, "text": text,
        "slot_class": slot_class, "position": position,
        "preserved": {"prefix": prefix} if prefix else {},
        "constraints": {}, "embedding_text": text,
    }


def _cell(uid: str, row: int, col: int, text: str = "",
          slot_class: str = "non_fill_target", is_header: bool = False,
          table_id: str = "t_1") -> dict:
    return {
        "$type": "table_cell", "id": uid, "table_id": table_id,
        "row": row, "col": col, "text": text, "is_header": is_header,
        "slot_class": slot_class, "preserved": {}, "constraints": {},
    }


def _table(uid: str, cells: list[dict], position: int = 0) -> dict:
    rc = max((c["row"] for c in cells), default=0) + 1
    cc = max((c["col"] for c in cells), default=0) + 1
    return {
        "$type": "table", "id": uid, "position": position,
        "row_count": rc, "col_count": cc,
        "slot_class": "non_fill_target", "preserved": {},
        "cells": cells,
    }


def _ir(units: list[dict], source: str = "demo.hwpx") -> dict:
    return {
        "$type": "document", "source_file": source, "summary": "",
        "external_context": None,
        "style_registry": {"charPrs": {}, "fonts": {}, "styles": {}},
        "units": units,
    }


# ---------------------------------------------------------------------------
# Markdown renderer
# ---------------------------------------------------------------------------

def test_headings_render_at_correct_depth():
    ir = _ir([
        _heading("h_0", 1, "사업 개요", "1.", position=0),
        _heading("h_1", 2, "배경", "가.", position=1),
    ])
    md = render_ir_to_markdown(ir)
    assert "# 1. 사업 개요" in md
    assert "## 가. 배경" in md
    # Hidden metadata comment per heading.
    assert "unit_id=h_0" in md
    assert "unit_id=h_1" in md


def test_paragraph_with_preserved_marker_is_rendered_with_prefix():
    ir = _ir([
        _paragraph("p_1", "핵심 기능 설명", prefix="-", position=0),
    ])
    md = render_ir_to_markdown(ir)
    assert "- 핵심 기능 설명" in md
    assert "preserved.prefix=-" in md


def test_guidance_paragraph_is_blockquoted_and_marked_non_editable():
    ir = _ir([
        _paragraph("p_guide", "※ 작성 요령: 핵심기술 원리 설명",
                   slot_class="non_fill_target", position=0),
    ])
    md = render_ir_to_markdown(ir)
    assert "> ※ 작성 요령" in md
    assert "editable=False" in md
    assert "non_editable_kind=guidance" in md


def test_table_renders_as_markdown_grid_with_per_cell_metadata():
    cells = [
        _cell("tc_1_0_0", 0, 0, "항목", slot_class="non_fill_target",
              is_header=True),
        _cell("tc_1_0_1", 0, 1, "내용", slot_class="non_fill_target",
              is_header=True),
        _cell("tc_1_1_0", 1, 0, "신청사업명"),
        _cell("tc_1_1_1", 1, 1, "", slot_class="detail_slot"),
    ]
    ir = _ir([_table("t_1", cells, position=0)])
    md = render_ir_to_markdown(ir)
    # Grid header and separator.
    assert "| 항목 | 내용 |" in md
    assert "|---|---|" in md
    # Blank cell shown as placeholder.
    assert "*(빈 칸)*" in md
    # Per-cell metadata comments.
    assert "unit_id=tc_1_1_1" in md
    assert "blank=True" in md
    # Header flag on row 0.
    assert "header=True" in md


def test_checklist_cell_rendered_differently():
    cells = [
        _cell("tc_2_0_0", 0, 0, "해당 사항에 체크",
              slot_class="checklist_or_meta"),
        _cell("tc_2_0_1", 0, 1, "", slot_class="checklist_or_meta"),
    ]
    ir = _ir([_table("t_2", cells, position=0)])
    md = render_ir_to_markdown(ir)
    assert "*(체크 영역)*" in md


def test_multi_block_cell_renders_with_br_separated_lines():
    """A cell whose IR carries ``blocks`` must render each block on its
    own visual line inside the Markdown table so the internal ○ / - /
    ※ hierarchy is human-inspectable."""
    cells = [
        _cell("tc_x_0_0", 0, 0, "사업 목표 및 주요내용",
              slot_class="non_fill_target", is_header=False),
        {
            "$type": "table_cell", "id": "tc_x_0_1", "table_id": "t_x",
            "row": 0, "col": 1,
            "text": "○ (1차년도 주요목표)   - 주요내용1 :   - 주요내용2 :",
            "slot_class": "detail_slot",
            "preserved": {}, "constraints": {},
            "blocks": [
                {"order": 0, "type": "paragraph",
                 "text": "○ (1차년도 주요목표) 협약기간 내 성과 목표",
                 "prefix": "○"},
                {"order": 1, "type": "paragraph",
                 "text": "- 주요내용1 : 세부 계획", "prefix": "-"},
                {"order": 2, "type": "paragraph",
                 "text": "- 주요내용2 :", "prefix": "-"},
            ],
        },
    ]
    ir = _ir([_table("t_x", cells, position=0)])
    md = render_ir_to_markdown(ir)
    # The cell should render with <br>-separated lines, not the flat join.
    assert "1차년도 주요목표" in md
    assert "주요내용1" in md
    assert "<br>" in md
    # Block count should be surfaced in debug metadata.
    assert "blocks_count=3" in md


def test_heading_with_title_equal_to_numbering_renders_cleanly():
    """Form stubs like ``#### (가) (가)`` must render without the
    doubled-numbering visual noise.  The empty title is still marked so
    human reviewers can see the distinction."""
    ir = _ir([
        _heading("h_stub", depth=4, numbering="(가)",
                 title="(가)", slot_class="heading_field"),
    ])
    md = render_ir_to_markdown(ir)
    # Avoid the "#### (가) (가)" pattern.
    assert "(가) (가)" not in md
    # Numbering is still shown and the empty-title state is surfaced.
    assert "(가)" in md
    assert "제목 미입력" in md
    # Metadata comment captures the signal for downstream analysis.
    assert "title_equals_numbering=True" in md


def test_metadata_lookup_is_merged_into_unit_comments():
    ir = _ir([
        _paragraph("p_1", "내용 없음", position=0),
    ])
    md = render_ir_to_markdown(ir, metadata_lookup={
        "p_1": {
            "fill_mode": "llm_generate",
            "prompt_ref": "05_prompt/p_1.json",
            "review_status": "accepted",
        },
    })
    assert "fill_mode=llm_generate" in md
    assert "prompt_ref=05_prompt/p_1.json" in md
    assert "review_status=accepted" in md


# ---------------------------------------------------------------------------
# Diff renderer
# ---------------------------------------------------------------------------

def test_diff_flags_changed_and_unchanged_units():
    before = _ir([
        _paragraph("p_1", "이전 내용", position=0),
        _paragraph("p_2", "같은 내용", position=1),
    ])
    after = _ir([
        _paragraph("p_1", "새 내용", position=0),
        _paragraph("p_2", "같은 내용", position=1),
    ])
    md = render_diff_to_markdown(before, after)
    assert "Changed units: **1**" in md
    assert "p_1" in md
    assert "이전 내용" in md and "새 내용" in md


def test_diff_warns_when_checklist_cell_gets_content():
    before = _ir([
        _table("t_1", [
            _cell("tc_1_0_0", 0, 0, "해당 사항 체크",
                  slot_class="checklist_or_meta"),
            _cell("tc_1_0_1", 0, 1, "", slot_class="checklist_or_meta"),
        ]),
    ])
    after = _ir([
        _table("t_1", [
            _cell("tc_1_0_0", 0, 0, "해당 사항 체크",
                  slot_class="checklist_or_meta"),
            _cell("tc_1_0_1", 0, 1, "엉뚱하게 생성된 내용",
                  slot_class="checklist_or_meta"),
        ]),
    ])
    md = render_diff_to_markdown(before, after)
    assert "Check-only cell(s) received content" in md
    assert "tc_1_0_1" in md


def test_diff_warns_when_guidance_text_appears_in_after():
    before = _ir([
        _paragraph("p_1", "본문", slot_class="detail_slot", position=0),
    ])
    after = _ir([
        _paragraph("p_1", "※ 작성 요령: 이거는 안 되는 출력",
                   slot_class="detail_slot", position=0),
    ])
    md = render_diff_to_markdown(before, after)
    assert "guidance text appeared in new content" in md
    assert "p_1" in md


# ---------------------------------------------------------------------------
# Debug notes
# ---------------------------------------------------------------------------

def test_debug_notes_before_only_returns_unknown_sections():
    before = _ir([_paragraph("p_1", "x", position=0)])
    notes = render_debug_notes(before, after_ir=None)
    assert "○ / - hierarchy" in notes
    assert "UNKNOWN" in notes


def test_debug_notes_reports_bullet_hierarchy_damage():
    before = _ir([
        _paragraph("p_1", "항목", prefix="-", position=0),
    ])
    after = _ir([
        # After's text starts with a DIFFERENT marker character → broken.
        _paragraph("p_1", "○ 잘못된 마커 교체", prefix="-", position=0),
    ])
    notes = render_debug_notes(before, after)
    assert "WARNING" in notes
    assert "p_1" in notes


def test_debug_notes_reports_duplicate_markers_as_damage():
    before = _ir([_paragraph("p_1", "내용", prefix="-", position=0)])
    after = _ir([_paragraph("p_1", "- - 이중 마커", prefix="-", position=0)])
    notes = render_debug_notes(before, after)
    assert "duplicated markers" in notes


def test_debug_notes_check_cell_protection_pass():
    before = _ir([
        _table("t_1", [
            _cell("tc_1_0_1", 0, 1, "", slot_class="checklist_or_meta"),
        ]),
    ])
    after = _ir([
        _table("t_1", [
            _cell("tc_1_0_1", 0, 1, "", slot_class="checklist_or_meta"),
        ]),
    ])
    notes = render_debug_notes(before, after)
    # Pass — the blank check-only cell was left blank.
    assert "Check-only cell protection" in notes
    assert "OK — check-only cells remain blank" in notes


def test_debug_notes_patch_scope_detects_mismatch():
    before = _ir([
        _paragraph("p_1", "이전", slot_class="detail_slot", position=0),
        _paragraph("p_2", "이전", slot_class="detail_slot", position=1),
    ])
    after = _ir([
        _paragraph("p_1", "이전", slot_class="detail_slot", position=0),
        _paragraph("p_2", "새 내용", slot_class="detail_slot", position=1),
    ])
    # Patches say we edited p_1 but actually p_2 changed.
    patches = [{"unit_id": "p_1", "field": "text", "value": "이전"}]
    notes = render_debug_notes(before, after, patches=patches)
    assert "patched_but_unchanged" in notes or "do not differ from before" in notes
    assert "changed_without_patch" in notes or "no corresponding debug patch" in notes
    assert "p_1" in notes and "p_2" in notes


def test_debug_notes_includes_bundle_summary_when_debug_metadata_given():
    before = _ir([_paragraph("p_1", "x", position=0)])
    notes = render_debug_notes(
        before, after_ir=None,
        debug_metadata={
            "slot_class_counts": {"detail_slot": 2, "heading_field": 1},
            "fill_mode_counts": {"llm_generate": 1, "skip": 1},
            "llm_generate_count": 1,
            "patch_count": 1,
        },
    )
    assert "detail_slot" in notes and "Fill modes" in notes
    assert "Accepted patches: 1" in notes


# ---------------------------------------------------------------------------
# CLI smoke test (imports only, no HWPX file access)
# ---------------------------------------------------------------------------

def test_cli_module_imports_without_error():
    """Guard against a broken CLI — import path must resolve."""
    import importlib.util
    repo_root = __import__("pathlib").Path(__file__).resolve().parent.parent
    spec = importlib.util.spec_from_file_location(
        "inspect_hwpx", str(repo_root / "scripts" / "inspect_hwpx.py"),
    )
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert callable(mod.main)


def test_cli_write_bundle_end_to_end(tmp_path, monkeypatch):
    """End-to-end render: invoke the render functions directly on synthetic
    IRs and write a complete bundle to tmp_path, then assert shape."""
    before = _ir([
        _heading("h_0", 1, "사업 개요", "1.", position=0),
        _paragraph("p_1", "※ 작성 요령: …", slot_class="non_fill_target",
                   position=1),
        _paragraph("p_2", "본문", prefix="-", slot_class="detail_slot",
                   position=2),
    ])
    after = _ir([
        _heading("h_0", 1, "사업 개요", "1.", position=0),
        _paragraph("p_1", "※ 작성 요령: …", slot_class="non_fill_target",
                   position=1),
        _paragraph("p_2", "수정된 본문", prefix="-",
                   slot_class="detail_slot", position=2),
    ])
    out = tmp_path / "run"
    (out / "artifacts").mkdir(parents=True)
    (out / "BEFORE.md").write_text(render_ir_to_markdown(before))
    (out / "AFTER.md").write_text(render_ir_to_markdown(after))
    (out / "DIFF.md").write_text(render_diff_to_markdown(before, after))
    (out / "DEBUG_NOTES.md").write_text(render_debug_notes(before, after))
    (out / "artifacts" / "before_ir.json").write_text(
        json.dumps(before, ensure_ascii=False)
    )

    for name in ("BEFORE.md", "AFTER.md", "DIFF.md", "DEBUG_NOTES.md"):
        assert (out / name).is_file(), f"missing: {name}"
    # Diff should pick up the one changed detail slot.
    diff_text = (out / "DIFF.md").read_text()
    assert "Changed units: **1**" in diff_text and "p_2" in diff_text
