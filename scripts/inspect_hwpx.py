#!/usr/bin/env python3
"""Inspect an HWPX file (optionally a before/after pair) and produce a
human-readable Markdown bundle under ``inspection_runs/<run_id>/``.

Usage::

    python scripts/inspect_hwpx.py --before path/to/before.hwpx
    python scripts/inspect_hwpx.py --before before.hwpx --after after.hwpx
    python scripts/inspect_hwpx.py --before before.hwpx \\
        --debug-run debug_runs/20260423-141036_사업계획서_양식

Reuses the existing ``HwpxToIR`` converter + ``classify_ir_units`` so the
inspection bundle reflects the exact same IR AIDA's drafting pipeline sees.

Output layout::

    inspection_runs/<timestamp>_<name>/
      BEFORE.md
      AFTER.md             (only when --after is given)
      DIFF.md              (only when both --before and --after are given)
      DEBUG_NOTES.md
      artifacts/
        before_ir.json
        after_ir.json      (only when --after is given)
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

# Allow running from repo root without `poetry run`.
_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from src.ir.converter import HwpxToIR  # noqa: E402
from src.pipeline.inspection import (  # noqa: E402
    render_debug_notes,
    render_diff_to_markdown,
    render_ir_to_markdown,
)
from src.pipeline.invariants import InvariantExtractor  # noqa: E402


def _convert(path: Path) -> dict:
    if not path.exists():
        raise SystemExit(f"error: file not found: {path}")
    if not path.suffix.lower() == ".hwpx":
        raise SystemExit(f"error: expected a .hwpx file, got: {path}")
    ir = HwpxToIR().convert(str(path))
    InvariantExtractor.extract(ir, collection_name=path.stem)
    return ir


def _load_debug_run(debug_run_dir: Path) -> tuple[dict[str, dict], dict[str, Any], list[dict]]:
    """Load per-unit metadata + bundle-level summary + patches from a debug run.

    Returns (metadata_lookup, summary_counts, patches).  Any missing file
    degrades the result silently — the Markdown still renders.
    """
    meta: dict[str, dict] = {}
    summary: dict[str, Any] = {
        "slot_class_counts": {},
        "fill_mode_counts": {},
        "llm_generate_count": 0,
        "patch_count": 0,
    }
    patches: list[dict] = []

    ws_path = debug_run_dir / "04_writing_spec" / "writing_specs.jsonl"
    if ws_path.exists():
        fm_counts: dict[str, int] = {}
        llm_n = 0
        for line in ws_path.read_text().splitlines():
            rec = json.loads(line)
            uid = rec.get("unit_id")
            if uid:
                meta.setdefault(uid, {}).update({
                    "fill_mode": rec.get("fill_mode"),
                    "field_type": rec.get("field_type"),
                    "guidance_count": rec.get("guidance_count"),
                    "zone_id": rec.get("zone_id"),
                    "table_type": rec.get("table_type"),
                    "row_label": rec.get("row_label"),
                    "skip_reason": rec.get("skip_reason"),
                })
            fm = rec.get("fill_mode") or ""
            fm_counts[fm] = fm_counts.get(fm, 0) + 1
            if fm == "llm_generate":
                llm_n += 1
        summary["fill_mode_counts"] = fm_counts
        summary["llm_generate_count"] = llm_n

    cls_path = debug_run_dir / "02_classification" / "classification.jsonl"
    if cls_path.exists():
        sc_counts: dict[str, int] = {}
        for line in cls_path.read_text().splitlines():
            rec = json.loads(line)
            sc = rec.get("slot_class") or ""
            sc_counts[sc] = sc_counts.get(sc, 0) + 1
        summary["slot_class_counts"] = sc_counts

    prompt_dir = debug_run_dir / "05_prompt"
    if prompt_dir.is_dir():
        for p in prompt_dir.glob("*.json"):
            uid = p.stem
            meta.setdefault(uid, {})["prompt_ref"] = f"05_prompt/{p.name}"

    llm_dir = debug_run_dir / "06_llm_output"
    if llm_dir.is_dir():
        for p in llm_dir.glob("*.txt"):
            uid = p.stem
            meta.setdefault(uid, {})["raw_output_ref"] = f"06_llm_output/{p.name}"

    review_path = debug_run_dir / "07_normalized_review" / "review.jsonl"
    if review_path.exists():
        for line in review_path.read_text().splitlines():
            rec = json.loads(line)
            uid = rec.get("unit_id")
            if uid:
                meta.setdefault(uid, {}).update({
                    "review_status": rec.get("status"),
                    "review_valid": rec.get("valid"),
                    "review_error": rec.get("error"),
                })

    patches_path = debug_run_dir / "08_patch" / "patches.json"
    if patches_path.exists():
        try:
            patches = json.loads(patches_path.read_text())
        except json.JSONDecodeError:
            patches = []
        for p in patches:
            uid = p.get("unit_id")
            if uid:
                meta.setdefault(uid, {})["patch_value"] = _truncate(p.get("value"), 160)
                meta.setdefault(uid, {})["patch_field"] = p.get("field")
        summary["patch_count"] = len(patches)

    return meta, summary, patches


def _truncate(v: Any, limit: int) -> Any:
    if isinstance(v, str) and len(v) > limit:
        return v[:limit] + f"…[+{len(v) - limit} chars]"
    return v


def _run_id(before_path: Path) -> str:
    ts = datetime.now().strftime("%Y%m%d-%H%M%S")
    safe = "".join(c for c in before_path.stem if c.isalnum() or c in "-_")[:40] or "run"
    return f"{ts}_{safe}"


def _make_out_dir(root: Path, run_id: str) -> Path:
    out = root / run_id
    (out / "artifacts").mkdir(parents=True, exist_ok=True)
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Produce a human-readable Markdown inspection of HWPX IR."
    )
    parser.add_argument("--before", required=True, type=Path, help="HWPX file to inspect.")
    parser.add_argument("--after", type=Path, default=None,
                        help="Optional second HWPX; enables DIFF.md.")
    parser.add_argument("--debug-run", type=Path, default=None,
                        help="Optional debug_runs/<run_id> folder. Merges "
                             "prompt/review/patch metadata into BEFORE.md comments.")
    parser.add_argument("--out-root", type=Path, default=Path("inspection_runs"),
                        help="Output root (default: inspection_runs/).")
    args = parser.parse_args(argv)

    before_ir = _convert(args.before)
    after_ir = _convert(args.after) if args.after else None

    metadata_lookup: dict[str, dict] = {}
    debug_summary: dict[str, Any] = {}
    patches: list[dict] = []
    if args.debug_run:
        if not args.debug_run.is_dir():
            raise SystemExit(f"error: --debug-run not a directory: {args.debug_run}")
        metadata_lookup, debug_summary, patches = _load_debug_run(args.debug_run)

    out_dir = _make_out_dir(args.out_root, _run_id(args.before))

    (out_dir / "BEFORE.md").write_text(
        render_ir_to_markdown(before_ir, metadata_lookup=metadata_lookup),
        encoding="utf-8",
    )
    (out_dir / "artifacts" / "before_ir.json").write_text(
        json.dumps(before_ir, ensure_ascii=False, indent=2), encoding="utf-8",
    )

    if after_ir is not None:
        (out_dir / "AFTER.md").write_text(
            render_ir_to_markdown(after_ir, metadata_lookup=metadata_lookup),
            encoding="utf-8",
        )
        (out_dir / "artifacts" / "after_ir.json").write_text(
            json.dumps(after_ir, ensure_ascii=False, indent=2), encoding="utf-8",
        )
        (out_dir / "DIFF.md").write_text(
            render_diff_to_markdown(before_ir, after_ir,
                                    metadata_lookup=metadata_lookup),
            encoding="utf-8",
        )

    (out_dir / "DEBUG_NOTES.md").write_text(
        render_debug_notes(
            before_ir, after_ir,
            debug_metadata=debug_summary or None,
            patches=patches or None,
        ),
        encoding="utf-8",
    )

    # Surface the path to stdout for scripting.
    print(str(out_dir))
    return 0


if __name__ == "__main__":
    sys.exit(main())
