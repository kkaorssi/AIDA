"""Tests for the AIDA_DEBUG_EXPORT observability bundle."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from src.pipeline.debug_export import (
    DebugExporter,
    is_debug_enabled,
    make_exporter,
)
from src.pipeline.editor import DocumentEditor
from src.pipeline.slot_classifier import classify_ir_units


# ---------------------------------------------------------------------------
# Environment / factory behavior
# ---------------------------------------------------------------------------

def test_make_exporter_returns_noop_when_env_unset(monkeypatch, tmp_path):
    monkeypatch.delenv("AIDA_DEBUG_EXPORT", raising=False)
    monkeypatch.setenv("AIDA_DEBUG_ROOT", str(tmp_path))

    dbg = make_exporter("any-collection")

    assert dbg.enabled is False
    # Nothing should be created on disk.
    assert not any(tmp_path.iterdir())
    # Every dump_* / finalize call must be a no-op — no exceptions.
    dbg.dump_input(collection_name="c", background_text="x")
    dbg.dump_ir({})
    dbg.dump_classification({})
    dbg.dump_scaffold(None)
    dbg.dump_writing_spec({}, MagicMock(fill_mode="llm_generate"))
    dbg.dump_prompt("u", [], {})
    dbg.dump_llm_output("u", "")
    dbg.dump_review("u", raw_value="", normalized_value="", valid=True, status="accepted")
    dbg.dump_patches([])
    dbg.dump_preview_note()
    dbg.finalize()
    assert not any(tmp_path.iterdir())


@pytest.mark.parametrize("value", ["1", "true", "YES", "On"])
def test_is_debug_enabled_truthy_values(monkeypatch, value):
    monkeypatch.setenv("AIDA_DEBUG_EXPORT", value)
    assert is_debug_enabled() is True


@pytest.mark.parametrize("value", ["", "0", "false", "no", "off", "bogus"])
def test_is_debug_enabled_falsy_values(monkeypatch, value):
    monkeypatch.setenv("AIDA_DEBUG_EXPORT", value)
    assert is_debug_enabled() is False


# ---------------------------------------------------------------------------
# DebugExporter direct surface
# ---------------------------------------------------------------------------

def test_exporter_creates_all_stage_dirs(tmp_path):
    dbg = DebugExporter("coll-1", root=tmp_path)

    for stage in (
        "00_input", "01_ir", "02_classification", "03_scaffold",
        "04_writing_spec", "05_prompt", "06_llm_output",
        "07_normalized_review", "08_patch", "09_preview_or_output",
    ):
        assert (dbg.run_dir / stage).is_dir(), f"Missing stage dir: {stage}"


def test_exporter_dump_input_and_ir_populate_stage_00_and_01(tmp_path):
    dbg = DebugExporter("c", root=tmp_path)
    ir = {
        "source_file": "x.hwpx",
        "units": [
            {"id": "h_0", "$type": "heading", "depth": 1, "title": "개요",
             "position": 0, "preserved": {}, "slot_class": "non_fill_target"},
            {"id": "p_1", "$type": "paragraph", "text": "본문.",
             "position": 1, "preserved": {}, "slot_class": "non_fill_target"},
        ],
    }

    dbg.dump_input(collection_name="c", background_text="배경입니다", source_file="x.hwpx")
    dbg.dump_ir(ir)

    meta = json.loads((dbg.run_dir / "00_input" / "meta.json").read_text())
    assert meta["collection_name"] == "c"
    assert meta["source_file"] == "x.hwpx"
    bg = (dbg.run_dir / "00_input" / "background_text.txt").read_text()
    assert bg == "배경입니다"

    ir_full = json.loads((dbg.run_dir / "01_ir" / "ir_full.json").read_text())
    assert ir_full == ir
    compact = json.loads((dbg.run_dir / "01_ir" / "units_compact.json").read_text())
    assert {u["unit_id"] for u in compact} == {"h_0", "p_1"}


def test_exporter_classification_jsonl_flattens_table_cells(tmp_path):
    dbg = DebugExporter("c", root=tmp_path)
    ir = {
        "units": [
            {"id": "t_1", "$type": "table", "slot_class": "non_fill_target",
             "cells": [
                 {"id": "tc_1_0_0", "$type": "table_cell", "row": 0, "col": 0,
                  "slot_class": "non_fill_target"},
                 {"id": "tc_1_1_1", "$type": "table_cell", "row": 1, "col": 1,
                  "slot_class": "detail_slot"},
             ]},
        ],
    }
    dbg.dump_classification(ir)
    path = dbg.run_dir / "02_classification" / "classification.jsonl"
    lines = [json.loads(ln) for ln in path.read_text().splitlines()]
    # Each cell produces one record; the table container itself is skipped.
    assert {r["unit_id"] for r in lines} == {"tc_1_0_0", "tc_1_1_1"}
    assert {r["slot_class"] for r in lines} == {"non_fill_target", "detail_slot"}


def test_exporter_finalize_writes_index_md_with_counts(tmp_path):
    dbg = DebugExporter("demo", root=tmp_path)
    dbg.dump_ir({"units": [
        {"id": "p_0", "$type": "paragraph", "slot_class": "detail_slot"},
    ]})
    dbg.dump_classification({"units": [
        {"id": "p_0", "$type": "paragraph", "slot_class": "detail_slot"},
    ]})

    # Use a small dataclass so _asdict_safe inside the exporter produces a
    # full record (MagicMock would not round-trip through asdict()).
    from dataclasses import dataclass

    @dataclass
    class _Spec:
        slot_class: str = "detail_slot"
        fill_mode: str = "llm_generate"
        field_type: str = "general_content"
        zone_id: str = ""
        table_id: str = ""
        table_type: str = ""
        cell_role: str = ""
        row_label: str = ""
        guidance_notes: tuple = ()
        direct_value: str = ""
        brief_bucket: str = ""
        template_source: str = ""
        skip_reason: str = ""

    dbg.dump_writing_spec({"id": "p_0", "$type": "paragraph"}, _Spec())
    dbg.dump_patches([{"unit_id": "p_0", "field": "text", "value": "v"}])
    dbg.finalize()

    idx = (dbg.run_dir / "index.md").read_text()
    assert "Total IR units" in idx
    assert "`detail_slot`: 1" in idx
    assert "`llm_generate`: 1" in idx
    assert "Accepted patches" in idx and "**1**" in idx


# ---------------------------------------------------------------------------
# End-to-end: stream_draft writes a bundle when env is set
# ---------------------------------------------------------------------------

_DRAFT_IR = {
    "$type": "document",
    "source_file": "demo.hwpx",
    "summary": "",
    "external_context": None,
    "style_registry": {"charPrs": {}, "fonts": {}, "styles": {}},
    "units": [
        {
            "$type": "heading", "id": "h_0", "position": 0, "depth": 1,
            "numbering": "1.", "title": "",
            "embedding_text": "1.",
            "constraints": {}, "preserved": {"styleIDRef": "2"},
            "writable_fields": ["title"],
        },
    ],
}


def _make_draft_editor(llm_json: str) -> DocumentEditor:
    mock_llm = MagicMock()
    mock_llm.stream.return_value = iter([llm_json])
    mock_store = MagicMock()
    mock_store.get_document_summary.return_value = ""
    mock_store.get_units_by_section.return_value = []
    return DocumentEditor(llm_client=mock_llm, vector_store=mock_store)


def test_stream_draft_produces_full_bundle_when_debug_enabled(monkeypatch, tmp_path):
    monkeypatch.setenv("AIDA_DEBUG_EXPORT", "1")
    monkeypatch.setenv("AIDA_DEBUG_ROOT", str(tmp_path))

    ir = json.loads(json.dumps(_DRAFT_IR))  # deep copy
    classify_ir_units(ir)

    editor = _make_draft_editor(json.dumps({"value": "사업 개요", "reasoning": "r"}))
    editor._ir_cache["demo"] = ir

    list(editor.stream_draft("demo", "배경 텍스트"))

    # Exactly one run directory under the configured root.
    runs = [p for p in tmp_path.iterdir() if p.is_dir()]
    assert len(runs) == 1
    run_dir = runs[0]

    # All ten stage directories exist.
    for stage in (
        "00_input", "01_ir", "02_classification", "03_scaffold",
        "04_writing_spec", "05_prompt", "06_llm_output",
        "07_normalized_review", "08_patch", "09_preview_or_output",
    ):
        assert (run_dir / stage).is_dir()

    # Input + IR artifacts.
    assert (run_dir / "00_input" / "meta.json").is_file()
    assert (run_dir / "01_ir" / "ir_full.json").is_file()

    # Writing spec row for h_0.
    ws = (run_dir / "04_writing_spec" / "writing_specs.jsonl").read_text()
    assert "h_0" in ws
    # Must include a fill_mode value (llm_generate for this blank heading).
    assert '"fill_mode"' in ws

    # Prompt + raw LLM output captured for the LLM_GENERATE unit.
    assert (run_dir / "05_prompt" / "h_0.json").is_file()
    assert (run_dir / "06_llm_output" / "h_0.txt").is_file()
    raw = (run_dir / "06_llm_output" / "h_0.txt").read_text()
    # Raw file preserves what the stream returned (may be \\u-escaped JSON).
    assert '"value"' in raw and '"reasoning"' in raw

    # Review row records the decoded value and the accepted status.
    review = (run_dir / "07_normalized_review" / "review.jsonl").read_text()
    assert "h_0" in review and "사업 개요" in review and "accepted" in review

    # Patches + index.
    patches = json.loads((run_dir / "08_patch" / "patches.json").read_text())
    assert patches and patches[0]["unit_id"] == "h_0"
    assert patches[0]["value"] == "사업 개요"
    idx = (run_dir / "index.md").read_text()
    assert run_dir.name in idx


def test_stream_draft_flushes_index_when_llm_raises(monkeypatch, tmp_path):
    """If the LLM stream raises mid-draft, index.md and patches.json must
    still be flushed so the partial bundle is inspectable."""
    monkeypatch.setenv("AIDA_DEBUG_EXPORT", "1")
    monkeypatch.setenv("AIDA_DEBUG_ROOT", str(tmp_path))

    def _raise(*_args, **_kwargs):
        raise RuntimeError("LLM backend unreachable")

    mock_llm = MagicMock()
    mock_llm.stream.side_effect = _raise
    mock_store = MagicMock()
    mock_store.get_document_summary.return_value = ""
    mock_store.get_units_by_section.return_value = []
    editor = DocumentEditor(llm_client=mock_llm, vector_store=mock_store)

    ir = json.loads(json.dumps(_DRAFT_IR))
    classify_ir_units(ir)
    editor._ir_cache["demo"] = ir

    with pytest.raises(RuntimeError, match="LLM backend unreachable"):
        list(editor.stream_draft("demo", "배경"))

    runs = [p for p in tmp_path.iterdir() if p.is_dir()]
    assert len(runs) == 1, "exactly one run dir must be created"
    run_dir = runs[0]
    assert (run_dir / "index.md").is_file(), "index.md must be flushed on LLM error"
    assert (run_dir / "08_patch" / "patches.json").is_file(), (
        "patches.json must be flushed on LLM error"
    )


def test_stream_draft_flushes_index_when_generator_is_closed(monkeypatch, tmp_path):
    """If the SSE client disconnects (generator .close()), the debug bundle
    must still be finalized so index.md is present for inspection."""
    monkeypatch.setenv("AIDA_DEBUG_EXPORT", "1")
    monkeypatch.setenv("AIDA_DEBUG_ROOT", str(tmp_path))

    def _slow_stream(_messages):
        # Emit one token, then expect the caller to close us.
        yield "partial"
        yield "more"

    mock_llm = MagicMock()
    mock_llm.stream.side_effect = _slow_stream
    mock_store = MagicMock()
    mock_store.get_document_summary.return_value = ""
    mock_store.get_units_by_section.return_value = []
    editor = DocumentEditor(llm_client=mock_llm, vector_store=mock_store)

    ir = json.loads(json.dumps(_DRAFT_IR))
    classify_ir_units(ir)
    editor._ir_cache["demo"] = ir

    gen = editor.stream_draft("demo", "배경")
    # Pull unit_start, then one partial token, then simulate client disconnect.
    next(gen)
    next(gen)
    gen.close()

    runs = [p for p in tmp_path.iterdir() if p.is_dir()]
    assert len(runs) == 1
    run_dir = runs[0]
    assert (run_dir / "index.md").is_file(), (
        "index.md must be flushed on generator .close() (client disconnect)"
    )
    assert (run_dir / "08_patch" / "patches.json").is_file()


def test_stream_draft_writes_no_bundle_when_debug_disabled(monkeypatch, tmp_path):
    # Ensure the env var is not set and point the root elsewhere.
    monkeypatch.delenv("AIDA_DEBUG_EXPORT", raising=False)
    monkeypatch.setenv("AIDA_DEBUG_ROOT", str(tmp_path))
    # Also guard against stray ./debug_runs writes by changing into tmp_path.
    monkeypatch.chdir(tmp_path)

    ir = json.loads(json.dumps(_DRAFT_IR))
    classify_ir_units(ir)

    editor = _make_draft_editor(json.dumps({"value": "사업 개요", "reasoning": "r"}))
    editor._ir_cache["demo"] = ir

    list(editor.stream_draft("demo", "배경 텍스트"))

    # Neither the configured AIDA_DEBUG_ROOT nor ./debug_runs should contain
    # anything: the null exporter writes nothing.
    assert not (tmp_path / "debug_runs").exists()
    assert [p.name for p in tmp_path.iterdir() if p.is_dir()] == []


# ---------------------------------------------------------------------------
# Safety: unknown collection names become safe file names
# ---------------------------------------------------------------------------

def test_safe_filename_strips_dangerous_chars(tmp_path):
    dbg = DebugExporter("../../etc/passwd", root=tmp_path)
    # The run_id must not escape the configured root.
    assert Path(dbg.run_dir).resolve().is_relative_to(tmp_path.resolve())
    assert "/" not in dbg.run_id and ".." not in dbg.run_id
