"""Smoke tests for the stage-by-stage debug runner.

Only exercises the real fixture when it is available; otherwise the
tests skip.  The runner is a thin orchestration script over components
that are already covered by their own unit tests, so this file just
verifies the CLI plumbing and on-disk layout.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parent.parent
_SCRIPT = _REPO_ROOT / "scripts" / "debug_pipeline_stage.py"
_REAL_TEMPLATE = _REPO_ROOT / "uploads" / "사업계획서_양식.hwpx"


def _load_script():
    spec = importlib.util.spec_from_file_location(
        "debug_pipeline_stage", str(_SCRIPT),
    )
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_script_imports_and_exposes_main():
    mod = _load_script()
    assert callable(mod.main)
    assert callable(mod.cmd_stage1)
    assert callable(mod.cmd_stage2)
    assert callable(mod.cmd_stage3)


@pytest.mark.skipif(
    not _REAL_TEMPLATE.exists(),
    reason="Real template fixture not available.",
)
def test_stage1_creates_ir_bundle(tmp_path):
    mod = _load_script()
    run_dir = tmp_path / "run1"
    rc = mod.main(["stage1", "--input", str(_REAL_TEMPLATE),
                   "--out", str(run_dir)])
    assert rc == 0
    assert (run_dir / "00_meta.json").is_file()
    assert (run_dir / "01_ir" / "ir_full.json").is_file()
    assert (run_dir / "01_ir" / "units_compact.json").is_file()
    assert (run_dir / "01_ir" / "BEFORE.md").is_file()
    assert (run_dir / "index.md").is_file()
    meta = json.loads((run_dir / "00_meta.json").read_text())
    assert meta["input_file"] == str(_REAL_TEMPLATE)


@pytest.mark.skipif(
    not _REAL_TEMPLATE.exists(),
    reason="Real template fixture not available.",
)
def test_stage2_builds_classification_from_saved_ir(tmp_path):
    mod = _load_script()
    run_dir = tmp_path / "run2"
    mod.main(["stage1", "--input", str(_REAL_TEMPLATE),
              "--out", str(run_dir)])
    rc = mod.main(["stage2", "--run", str(run_dir)])
    assert rc == 0
    jsonl = run_dir / "02_classification" / "classification.jsonl"
    assert jsonl.is_file()
    lines = [json.loads(ln) for ln in jsonl.read_text().splitlines()]
    assert lines, "classification.jsonl must have records"
    slot_classes = {r.get("slot_class") for r in lines}
    # Core classes must appear on the real fixture.
    assert "non_fill_target" in slot_classes
    assert "detail_slot" in slot_classes
    assert (run_dir / "02_classification" / "summary.md").is_file()


@pytest.mark.skipif(
    not _REAL_TEMPLATE.exists(),
    reason="Real template fixture not available.",
)
def test_stage3_builds_scaffold_from_saved_ir(tmp_path):
    mod = _load_script()
    run_dir = tmp_path / "run3"
    mod.main(["stage1", "--input", str(_REAL_TEMPLATE),
              "--out", str(run_dir)])
    mod.main(["stage2", "--run", str(run_dir)])
    rc = mod.main(["stage3", "--run", str(run_dir)])
    assert rc == 0
    stage = run_dir / "03_scaffold"
    for name in ("scaffold.json", "guidance_index.json",
                 "table_specs.json", "summary.md"):
        assert (stage / name).is_file(), f"missing: {name}"
    scaffold = json.loads((stage / "scaffold.json").read_text())
    assert scaffold["tables"], "scaffold must expose tables"


def test_stage2_fails_clearly_without_stage1(tmp_path):
    """Running stage2 before stage1 must surface a readable error."""
    mod = _load_script()
    run_dir = tmp_path / "empty"
    run_dir.mkdir()
    with pytest.raises(SystemExit) as exc:
        mod.main(["stage2", "--run", str(run_dir)])
    assert "stage1" in str(exc.value).lower() or "not found" in str(exc.value)


@pytest.mark.skipif(
    not _REAL_TEMPLATE.exists(),
    reason="Real template fixture not available.",
)
def test_stage3_auto_classifies_when_stage2_skipped(tmp_path):
    """Stage 3 must run even if the operator skipped Stage 2; the
    scaffold extractor needs classified IR so the runner runs the
    classifier itself when slot_class is missing."""
    mod = _load_script()
    run_dir = tmp_path / "skip_stage2"
    mod.main(["stage1", "--input", str(_REAL_TEMPLATE),
              "--out", str(run_dir)])
    # No stage2 call.
    rc = mod.main(["stage3", "--run", str(run_dir)])
    assert rc == 0
    assert (run_dir / "03_scaffold" / "scaffold.json").is_file()
