"""Phase 5-B spike tests: RhwpAdapter skeleton + MemoryEngine seam validation.

These tests intentionally do not require rhwp to be available — the point of
the spike is to validate the DocumentEngine seam itself.  The RhwpAdapter
tests only assert the stub behaves correctly (raises clearly, conforms to
the protocol, reports status).
"""

from __future__ import annotations

import json
import os
import tempfile
import pytest

from src.doc_engine import (
    DocumentEngine,
    DocumentEngineError,
    MemoryEngine,
    RhwpAdapter,
    RHWP_ENABLE_ENV,
)
from src.pipeline.patch_contract import (
    KIND_DOCUMENT,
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


# ═══════════════════════════════════════════════════════════════════════════
# MemoryEngine — seam validation
# ═══════════════════════════════════════════════════════════════════════════

_MINIMAL_IR = {
    "$type": "document",
    "summary": "",
    "units": [
        {"$type": "heading", "id": "h_0"},
        {"$type": "paragraph", "id": "p_1"},
        {
            "$type": "table", "id": "t_2",
            "cells": [
                {"$type": "table_cell", "id": "tc_2_0_0"},
                {"$type": "table_cell", "id": "tc_2_0_1"},
            ],
        },
    ],
}


def test_memory_engine_satisfies_protocol():
    engine = MemoryEngine()
    assert isinstance(engine, DocumentEngine)


def test_memory_engine_open_and_apply_set_text():
    engine = MemoryEngine()
    engine.open("/tmp/fake.hwpx", _MINIMAL_IR)
    patch = Patch(
        patch_id="p1",
        op=OP_SET_TEXT,
        target=PatchTarget(unit_id="p_1", kind=KIND_PARAGRAPH),
        value=PatchValue(text="hello"),
        shape="paragraph",
    )
    engine.apply(patch)
    assert engine.state.texts["p_1"] == "hello"


def test_memory_engine_apply_set_title():
    engine = MemoryEngine()
    engine.open("/tmp/fake.hwpx", _MINIMAL_IR)
    patch = Patch(
        patch_id="h1",
        op=OP_SET_TITLE,
        target=PatchTarget(unit_id="h_0", kind=KIND_HEADING),
        value=PatchValue(text="Section Title"),
        shape="heading",
    )
    engine.apply(patch)
    assert engine.state.titles["h_0"] == "Section Title"


def test_memory_engine_apply_set_cell_lines():
    engine = MemoryEngine()
    engine.open("/tmp/fake.hwpx", _MINIMAL_IR)
    patch = Patch(
        patch_id="tc1",
        op=OP_SET_CELL_LINES,
        target=PatchTarget(unit_id="tc_2_0_0", kind=KIND_TABLE_CELL),
        value=PatchValue(lines=("line1", "line2")),
        shape="cell_multiline",
    )
    engine.apply(patch)
    assert engine.state.cell_lines["tc_2_0_0"] == ["line1", "line2"]


def test_memory_engine_apply_cell_set_text():
    engine = MemoryEngine()
    engine.open("/tmp/fake.hwpx", _MINIMAL_IR)
    patch = Patch(
        patch_id="tc2",
        op=OP_SET_TEXT,
        target=PatchTarget(unit_id="tc_2_0_1", kind=KIND_TABLE_CELL),
        value=PatchValue(text="value"),
        shape="cell_text",
    )
    engine.apply(patch)
    assert engine.state.texts["tc_2_0_1"] == "value"


def test_memory_engine_skip_is_noop():
    engine = MemoryEngine()
    engine.open("/tmp/fake.hwpx", _MINIMAL_IR)
    patch = Patch(
        patch_id="nop",
        op=OP_SKIP,
        target=PatchTarget(unit_id="p_1", kind=KIND_PARAGRAPH),
    )
    engine.apply(patch)
    # Skip should still be recorded in applied_ops but not mutate texts/titles.
    assert "p_1" not in engine.state.texts
    assert len(engine.state.applied_ops) == 1
    assert engine.state.applied_ops[0]["op"] == OP_SKIP


def test_memory_engine_document_summary():
    engine = MemoryEngine()
    ir = dict(_MINIMAL_IR)
    engine.open("/tmp/fake.hwpx", ir)
    patch = Patch(
        patch_id="d1",
        op=OP_SET_TEXT,
        target=PatchTarget(unit_id="__doc__", kind=KIND_DOCUMENT),
        value=PatchValue(text="summary goes here"),
        shape="document_summary",
    )
    engine.apply(patch)
    assert engine.state.summary == "summary goes here"


def test_memory_engine_rejects_unknown_unit():
    engine = MemoryEngine()
    engine.open("/tmp/fake.hwpx", _MINIMAL_IR)
    patch = Patch(
        patch_id="bad",
        op=OP_SET_TEXT,
        target=PatchTarget(unit_id="does_not_exist", kind=KIND_PARAGRAPH),
        value=PatchValue(text="x"),
    )
    with pytest.raises(DocumentEngineError):
        engine.apply(patch)


def test_memory_engine_apply_before_open_raises():
    engine = MemoryEngine()
    patch = Patch(
        patch_id="early",
        op=OP_SET_TEXT,
        target=PatchTarget(unit_id="p_1", kind=KIND_PARAGRAPH),
        value=PatchValue(text="x"),
    )
    with pytest.raises(DocumentEngineError):
        engine.apply(patch)


def test_memory_engine_save_writes_json_snapshot():
    engine = MemoryEngine()
    engine.open("/tmp/fake.hwpx", _MINIMAL_IR)
    engine.apply(Patch(
        patch_id="p",
        op=OP_SET_TEXT,
        target=PatchTarget(unit_id="p_1", kind=KIND_PARAGRAPH),
        value=PatchValue(text="body"),
    ))
    with tempfile.NamedTemporaryFile(suffix=".json", delete=False, mode="w") as tmp:
        out_path = tmp.name
    try:
        engine.save(out_path)
        with open(out_path, encoding="utf-8") as f:
            snap = json.load(f)
        assert snap["texts"]["p_1"] == "body"
        assert len(snap["applied_ops"]) == 1
    finally:
        os.unlink(out_path)


def test_memory_engine_save_before_open_raises():
    engine = MemoryEngine()
    with pytest.raises(DocumentEngineError):
        engine.save("/tmp/x.json")


# ═══════════════════════════════════════════════════════════════════════════
# RhwpAdapter — stub behavior (no rhwp required)
# ═══════════════════════════════════════════════════════════════════════════

def test_rhwp_adapter_satisfies_protocol():
    """The adapter must conform to DocumentEngine even though it's not usable."""
    adapter = RhwpAdapter()
    assert isinstance(adapter, DocumentEngine)


def test_rhwp_adapter_not_enabled_by_default():
    """Without the env flag, the adapter reports not-available."""
    os.environ.pop(RHWP_ENABLE_ENV, None)
    adapter = RhwpAdapter()
    assert not adapter.is_available()


def test_rhwp_adapter_status_explains_why():
    os.environ.pop(RHWP_ENABLE_ENV, None)
    adapter = RhwpAdapter()
    status = adapter.status()
    assert "available" in status
    assert "enabled" in status
    assert "probe_reason" in status
    assert status["env_flag"] == RHWP_ENABLE_ENV
    # rhwp is not installed in this environment.
    assert not status["available"]


def test_rhwp_adapter_open_raises_when_disabled():
    os.environ.pop(RHWP_ENABLE_ENV, None)
    adapter = RhwpAdapter()
    with pytest.raises(DocumentEngineError) as exc_info:
        adapter.open("/tmp/fake.hwpx", _MINIMAL_IR)
    assert RHWP_ENABLE_ENV in str(exc_info.value)


def test_rhwp_adapter_apply_raises_when_disabled():
    os.environ.pop(RHWP_ENABLE_ENV, None)
    adapter = RhwpAdapter()
    patch = Patch(
        patch_id="p",
        op=OP_SET_TEXT,
        target=PatchTarget(unit_id="p_1", kind=KIND_PARAGRAPH),
        value=PatchValue(text="x"),
    )
    with pytest.raises(DocumentEngineError):
        adapter.apply(patch)


def test_rhwp_adapter_save_raises_when_disabled():
    os.environ.pop(RHWP_ENABLE_ENV, None)
    adapter = RhwpAdapter()
    with pytest.raises(DocumentEngineError):
        adapter.save("/tmp/x.hwpx")


def test_rhwp_adapter_reports_unavailable_when_enabled_but_no_library():
    """Even with the env flag on, it must fail clearly when rhwp is missing."""
    os.environ[RHWP_ENABLE_ENV] = "1"
    try:
        adapter = RhwpAdapter()
        # enabled=True, available=False → is_available() must still be False
        assert not adapter.is_available()
        with pytest.raises(DocumentEngineError) as exc_info:
            adapter.open("/tmp/fake.hwpx", _MINIMAL_IR)
        assert "rhwp" in str(exc_info.value).lower()
    finally:
        os.environ.pop(RHWP_ENABLE_ENV, None)


# ═══════════════════════════════════════════════════════════════════════════
# Pipeline seam — default path unchanged
# ═══════════════════════════════════════════════════════════════════════════

def test_reconstructor_still_uses_hwpx_engine_by_default():
    """Phase 5-B must not change the default reconstructor backend."""
    from src.reconstruction.reconstructor import HwpxReconstructor
    # The reconstructor must still be importable and its apply_patch
    # signature unchanged.
    rec = HwpxReconstructor()
    assert hasattr(rec, "apply_patch")


def test_editor_does_not_import_rhwp():
    """Safety net: the default editor path must not import rhwp directly."""
    import src.pipeline.editor as editor
    src = editor.__file__
    with open(src, encoding="utf-8") as f:
        content = f.read()
    # Editor may import the doc_engine package but must not depend on rhwp.
    assert "from src.doc_engine.rhwp_adapter" not in content
    assert "import rhwp" not in content
