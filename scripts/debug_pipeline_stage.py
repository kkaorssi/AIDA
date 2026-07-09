#!/usr/bin/env python3
"""Stage-by-stage debug / replay runner for the AIDA pipeline.

Lets an operator freeze Stage 1 (HWPX → IR) and then replay Stage 2
(classification) and Stage 3 (scaffold) from the saved IR without
re-reading the HWPX or re-running any later stage.

Usage::

    # Stage 1 — read the HWPX, produce a frozen IR + inspection markdown.
    python scripts/debug_pipeline_stage.py stage1 \\
        --input uploads/사업계획서_양식.hwpx \\
        --out debug_stage_runs/20260424-manual

    # Stage 2 — classify the saved IR (no HWPX re-read).
    python scripts/debug_pipeline_stage.py stage2 \\
        --run debug_stage_runs/20260424-manual

    # Stage 3 — build the template scaffold from the saved classified IR.
    python scripts/debug_pipeline_stage.py stage3 \\
        --run debug_stage_runs/20260424-manual

All three stages are deterministic and LLM-free.  Every run writes
``index.md`` next to the stage directories so a human reviewer can open
one file and see what was run, where the artifacts live, and the next
command to try.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from src.ir.converter import HwpxToIR  # noqa: E402
from src.ir.utils import get_parent_heading_id  # noqa: E402
from src.pipeline.context_assembly import (  # noqa: E402
    assemble_slot_context,
    build_context_assets,
)
from src.pipeline.inspection import render_ir_to_markdown  # noqa: E402
from src.pipeline.project_brief import extract_project_brief  # noqa: E402
from src.pipeline.slot_classifier import classify_ir_units  # noqa: E402
from src.pipeline.prompt_builder import (  # noqa: E402
    build_draft_prompt,
    format_already_covered_block,
    format_guidance_block,
)
from src.pipeline.section_planner import (  # noqa: E402
    build_section_storyboard,
    format_section_role_block,
)
from src.pipeline.template_scaffold import extract_template_scaffold  # noqa: E402
from src.pipeline.writing_spec import LLM_GENERATE, build_writing_spec  # noqa: E402


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------

def _write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2, default=str),
        encoding="utf-8",
    )


def _append_jsonl(path: Path, record: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")


def _read_meta(run_dir: Path) -> dict:
    meta_path = run_dir / "00_meta.json"
    if not meta_path.exists():
        raise SystemExit(
            f"error: {meta_path} not found — run stage1 on this run first."
        )
    return json.loads(meta_path.read_text())


def _load_ir(run_dir: Path) -> dict:
    ir_path = run_dir / "01_ir" / "ir_full.json"
    if not ir_path.exists():
        raise SystemExit(
            f"error: {ir_path} not found — run stage1 on this run first."
        )
    return json.loads(ir_path.read_text())


def _asdict_safe(obj: Any) -> Any:
    from dataclasses import asdict, is_dataclass
    if is_dataclass(obj):
        return asdict(obj)
    if isinstance(obj, (list, tuple)):
        return [_asdict_safe(x) for x in obj]
    if isinstance(obj, dict):
        return {k: _asdict_safe(v) for k, v in obj.items()}
    return obj


def _count_units(ir: dict) -> tuple[int, Counter[str]]:
    types: Counter[str] = Counter()
    total = 0
    for u in ir.get("units", []) or []:
        utype = u.get("$type", "")
        types[utype] += 1
        total += 1
        if utype == "table":
            for _ in u.get("cells", []) or []:
                types["table_cell"] += 1
                total += 1
    return total, types


# ---------------------------------------------------------------------------
# Index rendering
# ---------------------------------------------------------------------------

_INDEX_HEADER = "# Stage-by-stage debug run `{run_id}`\n\n"


def _refresh_index(run_dir: Path) -> None:
    """(Re)write index.md describing what stages have produced output."""
    run_id = run_dir.name
    meta = _read_meta(run_dir) if (run_dir / "00_meta.json").exists() else {}
    parts = [
        _INDEX_HEADER.format(run_id=run_id),
        f"- Input file: `{meta.get('input_file', '(unknown)')}`\n",
        f"- Started at: `{meta.get('started_at', '(unknown)')}`\n",
        "\n## Stages\n\n",
    ]

    def _entry(stage_num: str, stage_dir: Path, title: str,
               ok_marker: str, description: str) -> str:
        if (stage_dir / ok_marker).exists() or (
            stage_dir.is_dir() and any(stage_dir.iterdir())
        ):
            flag = "**done**"
        else:
            flag = "*(not run yet)*"
        return (f"### Stage {stage_num} — {title} {flag}\n\n"
                f"- Directory: `{stage_dir.name}/`\n"
                f"- {description}\n\n")

    parts.append(_entry(
        "1", run_dir / "01_ir", "HWPX → IR",
        "ir_full.json",
        "Full IR JSON + compact unit list + BEFORE.md inspection render.",
    ))
    parts.append(_entry(
        "2", run_dir / "02_classification", "Slot classification",
        "classification.jsonl",
        "Per-unit slot_class (detail_slot / heading_field / …).",
    ))
    parts.append(_entry(
        "3", run_dir / "03_scaffold", "Template scaffold",
        "scaffold.json",
        "Zone map, guidance index, table specs, section specs.",
    ))
    parts.append(_entry(
        "4", run_dir / "04_writing_spec", "WritingSpec inspection",
        "writing_specs.jsonl",
        "Per-unit fill_mode decisions (debug-only; LLM-free).",
    ))
    parts.append(_entry(
        "5", run_dir / "05_prompt", "Prompt construction inspection",
        "prompts.jsonl",
        "Per-unit LLM prompts for `llm_generate` specs (debug-only; "
        "no LLM call).",
    ))

    parts.append(
        "\n## Next commands\n\n"
        "```bash\n"
        f"python scripts/debug_pipeline_stage.py stage2 --run {run_dir}\n"
        f"python scripts/debug_pipeline_stage.py stage3 --run {run_dir}\n"
        f"python scripts/debug_pipeline_stage.py stage4 --run {run_dir}\n"
        f"python scripts/debug_pipeline_stage.py stage5 --run {run_dir}\n"
        "```\n"
        "\n## Known limitations\n\n"
        "- Stages 4–9 (writing_spec, section storyboard, prompt build, LLM, "
        "review, reconstruction) are **not** produced by this runner.\n"
        "- Stage outputs are frozen once written; re-run the earlier stage "
        "if the input HWPX changes.\n"
        "- No LLM is called; results are fully deterministic.\n"
    )

    (run_dir / "index.md").write_text("".join(parts), encoding="utf-8")


# ---------------------------------------------------------------------------
# Stage 1 — HWPX → IR
# ---------------------------------------------------------------------------

def cmd_stage1(args: argparse.Namespace) -> int:
    input_path = Path(args.input)
    if not input_path.exists():
        raise SystemExit(f"error: input file not found: {input_path}")
    if input_path.suffix.lower() != ".hwpx":
        raise SystemExit(f"error: expected .hwpx, got {input_path}")

    run_dir = Path(args.out)
    run_dir.mkdir(parents=True, exist_ok=True)

    ir = HwpxToIR().convert(str(input_path))

    meta = {
        "run_id": run_dir.name,
        "input_file": str(input_path),
        "started_at": datetime.now().isoformat(timespec="seconds"),
        "source_file_in_ir": ir.get("source_file", ""),
    }
    _write_json(run_dir / "00_meta.json", meta)

    stage_dir = run_dir / "01_ir"
    stage_dir.mkdir(exist_ok=True)
    _write_json(stage_dir / "ir_full.json", ir)

    total, types = _count_units(ir)
    compact = []
    for u in ir.get("units", []) or []:
        utype = u.get("$type", "")
        base = {
            "unit_id": u.get("id"),
            "$type": utype,
            "position": u.get("position"),
            "preview": (u.get("text") or u.get("title")
                        or u.get("embedding_text") or "")[:120],
        }
        if utype == "heading":
            base["depth"] = u.get("depth")
            base["numbering"] = u.get("numbering")
        compact.append(base)
        if utype == "table":
            for cell in u.get("cells", []) or []:
                compact.append({
                    "unit_id": cell.get("id"),
                    "$type": "table_cell",
                    "row": cell.get("row"),
                    "col": cell.get("col"),
                    "preview": (cell.get("text") or "")[:120],
                    "blocks_count": len(cell.get("blocks") or []) or None,
                })
    _write_json(stage_dir / "units_compact.json", compact)

    (stage_dir / "BEFORE.md").write_text(
        render_ir_to_markdown(ir), encoding="utf-8",
    )

    print(f"Stage 1 complete: {total} units ({dict(types)})")
    print(f"Bundle:           {run_dir}")
    print(f"Next:             python scripts/debug_pipeline_stage.py stage2 "
          f"--run {run_dir}")

    _refresh_index(run_dir)
    return 0


# ---------------------------------------------------------------------------
# Stage 2 — classification
# ---------------------------------------------------------------------------

def cmd_stage2(args: argparse.Namespace) -> int:
    run_dir = Path(args.run)
    if not run_dir.is_dir():
        raise SystemExit(f"error: run directory not found: {run_dir}")
    ir = _load_ir(run_dir)

    # classify_ir_units mutates in place.
    classify_ir_units(ir)

    stage_dir = run_dir / "02_classification"
    stage_dir.mkdir(exist_ok=True)
    jsonl_path = stage_dir / "classification.jsonl"
    if jsonl_path.exists():
        jsonl_path.unlink()

    counts: Counter[str] = Counter()
    for u in ir.get("units", []) or []:
        utype = u.get("$type", "")
        if utype == "table":
            for cell in u.get("cells", []) or []:
                sc = cell.get("slot_class", "")
                counts[sc] += 1
                _append_jsonl(jsonl_path, {
                    "unit_id": cell.get("id"),
                    "$type": "table_cell",
                    "table_id": u.get("id"),
                    "row": cell.get("row"),
                    "col": cell.get("col"),
                    "slot_class": sc,
                    "slot_label_subtype": cell.get("slot_label_subtype", ""),
                    "is_check_only_hint": None,  # populated at stage 3
                })
        else:
            sc = u.get("slot_class", "")
            counts[sc] += 1
            _append_jsonl(jsonl_path, {
                "unit_id": u.get("id"),
                "$type": utype,
                "slot_class": sc,
            })

    # Persist the classified IR back to stage 1 so downstream stages use it.
    _write_json(run_dir / "01_ir" / "ir_full.json", ir)

    # Markdown summary — one histogram, readable without opening JSON.
    lines = ["# Stage 2 — classification\n",
             f"Total classified records: **{sum(counts.values())}**\n", ""]
    lines.append("## Histogram by `slot_class`\n")
    lines.append("| slot_class | count |")
    lines.append("|---|---:|")
    for sc, n in counts.most_common():
        lines.append(f"| `{sc or '(empty)'}` | {n} |")
    lines.append("")

    # Visibility: per-table breakdown for instruction_table_candidate
    # tables so a reviewer can see at a glance which blank cells flipped
    # to instruction_or_example via the Stage-1 → Stage-2 metadata gate.
    instr_tables = []
    for u in ir.get("units", []) or []:
        if u.get("$type") != "table":
            continue
        if not (u.get("meta") or {}).get("instruction_table_candidate"):
            continue
        per_cell: Counter[str] = Counter()
        for c in u.get("cells", []) or []:
            per_cell[c.get("slot_class", "")] += 1
        instr_tables.append((u.get("id", ""), dict(per_cell)))
    if instr_tables:
        lines.append("## Instruction-table candidates (Stage-1 hint)\n")
        lines.append("| table_id | cell slot_class counts |")
        lines.append("|---|---|")
        for tid, per_cell in instr_tables:
            rendered = ", ".join(f"{sc}={n}" for sc, n
                                 in sorted(per_cell.items()))
            lines.append(f"| `{tid}` | {rendered} |")
        lines.append("")
        lines.append(
            "Blank cells in these tables classify as "
            "`instruction_or_example` (not `detail_slot`) because the "
            "parent table is an instruction surface.\n"
        )

    lines.append("See `classification.jsonl` for per-unit records.\n")
    (stage_dir / "summary.md").write_text("\n".join(lines), encoding="utf-8")

    print(f"Stage 2 complete. slot_class histogram: {dict(counts)}")
    print(f"Bundle: {stage_dir}")
    _refresh_index(run_dir)
    return 0


# ---------------------------------------------------------------------------
# Stage 3 — template scaffold
# ---------------------------------------------------------------------------

def cmd_stage3(args: argparse.Namespace) -> int:
    run_dir = Path(args.run)
    if not run_dir.is_dir():
        raise SystemExit(f"error: run directory not found: {run_dir}")
    ir = _load_ir(run_dir)
    # Stage 3 requires classified IR — if Stage 2 didn't run, classify now.
    needs_classify = any(
        u.get("slot_class") is None and u.get("$type") not in ("image",)
        for u in ir.get("units", []) or []
    )
    if needs_classify:
        classify_ir_units(ir)

    scaffold = extract_template_scaffold(ir)
    stage_dir = run_dir / "03_scaffold"
    stage_dir.mkdir(exist_ok=True)

    _write_json(stage_dir / "scaffold.json", _asdict_safe(scaffold))
    _write_json(
        stage_dir / "guidance_index.json",
        [_asdict_safe(g) for g in getattr(scaffold, "guidance", [])],
    )
    _write_json(
        stage_dir / "table_specs.json",
        [_asdict_safe(t) for t in getattr(scaffold, "tables", [])],
    )

    # Human-readable summary.
    zones = scaffold.zones
    tables = scaffold.tables
    guidance = scaffold.guidance
    sections = scaffold.sections
    table_type_counts: Counter[str] = Counter(t.table_type for t in tables)

    lines = ["# Stage 3 — template scaffold\n"]
    lines.append(f"- Zones: **{len(zones)}**")
    lines.append(f"- Sections: **{len(sections)}**")
    lines.append(f"- ※ guidance notes: **{len(guidance)}**")
    lines.append(f"- Tables: **{len(tables)}** "
                 f"({dict(table_type_counts)})\n")

    instr_tables = [
        t for t in tables
        if getattr(t, "meta", None)
        and t.meta.get("instruction_table_candidate")
    ]
    if instr_tables:
        lines.append("## Instruction-table candidates (additive hint)\n")
        for t in instr_tables:
            lines.append(f"- `{t.table_id}` ({t.table_type})")
        lines.append("")

    # Guidance by heading title (first 5 mappings — full list in JSON).
    if guidance:
        lines.append("## Guidance attachments (sample)\n")
        lines.append("| target heading | ※ note |")
        lines.append("|---|---|")
        for g in guidance[:8]:
            target = (g.target_heading_title or g.target_heading_id or "")[:50]
            text = (g.text or "")[:60]
            lines.append(f"| `{target}` | {text} |")
        lines.append("")
        lines.append("See `guidance_index.json` for all notes.")

    (stage_dir / "summary.md").write_text("\n".join(lines), encoding="utf-8")

    print(f"Stage 3 complete. zones={len(zones)} tables={len(tables)} "
          f"guidance={len(guidance)} sections={len(sections)}")
    print(f"Bundle: {stage_dir}")
    _refresh_index(run_dir)
    return 0


# ---------------------------------------------------------------------------
# Stage 4 — WritingSpec inspection (debug-only; LLM-free)
# ---------------------------------------------------------------------------

# Default background text used when the operator does not pass
# ``--background-text``.  Mirrors the brief used by the existing baseline
# tests so the inspected WritingSpec output matches the documented
# fill-mode distribution.
_DEFAULT_BG = (
    "당사는 지앤티솔루션으로, AI 기반 문서 작성 도구인 AIDA"
    "(AI powered Document Assistant)의 상용화를 제안하고자 합니다. "
    "핵심 기술은 LLM, MLOps, RAG, IR입니다."
)


def _writing_spec_record(
    unit: dict,
    units: list[dict],
    scaffold,
    brief,
    assets,
    *,
    table_type_lookup: dict,
    is_check_only_lookup: dict,
) -> dict:
    """Return one inspection record for a single unit.

    The dict is intentionally flat and JSON-friendly; values are read
    directly off the Stage-4 ``WritingSpec`` so this view is a faithful
    debug copy with no additional interpretation.
    """
    hid = get_parent_heading_id(unit, units) or ""
    ctx = assemble_slot_context(unit, assets, parent_heading_title="")
    spec = build_writing_spec(unit, ctx, scaffold, brief, heading_id=hid)

    utype = unit.get("$type", "")
    title_or_text = (unit.get("title") or unit.get("text") or "")
    record: dict = {
        "unit_id": unit.get("id"),
        "unit_type": utype,
        "preview": title_or_text[:120],
        "heading_id": hid,
        "slot_class": spec.slot_class,
        "fill_mode": spec.fill_mode,
        "field_type": spec.field_type,
        "guidance_count": len(spec.guidance_notes),
        "zone_id": spec.zone_id,
        "direct_value": _truncate(spec.direct_value, 120),
        "skip_reason": spec.skip_reason,
        "template_source": spec.template_source,
    }
    if utype == "table_cell":
        tid = unit.get("table_id", "")
        record["table_id"] = tid
        record["row"] = unit.get("row")
        record["col"] = unit.get("col")
        record["table_type"] = table_type_lookup.get(tid, "")
        record["is_check_only"] = is_check_only_lookup.get(unit.get("id", ""), False)
    return record


def _truncate(v, limit: int = 120):
    if isinstance(v, str) and len(v) > limit:
        return v[:limit] + f"…[+{len(v) - limit} chars]"
    return v


def cmd_stage4(args: argparse.Namespace) -> int:
    run_dir = Path(args.run)
    if not run_dir.is_dir():
        raise SystemExit(f"error: run directory not found: {run_dir}")
    ir = _load_ir(run_dir)

    # WritingSpec needs the IR classified.  If Stage 2 hasn't run, do it now.
    needs_classify = any(
        u.get("slot_class") is None and u.get("$type") not in ("image",)
        for u in ir.get("units", []) or []
    )
    if needs_classify:
        classify_ir_units(ir)

    scaffold = extract_template_scaffold(ir)

    bg = args.background_text or _DEFAULT_BG
    brief = extract_project_brief(bg)
    assets = build_context_assets(brief, "", bg, ir)

    table_type_lookup = {t.table_id: t.table_type for t in scaffold.tables}
    is_check_only_lookup: dict[str, bool] = {}
    for t in scaffold.tables:
        for f in t.fields:
            is_check_only_lookup[f.cell_id] = bool(f.is_check_only)

    records: list[dict] = []
    units = ir.get("units", []) or []
    for u in units:
        utype = u.get("$type", "")
        if utype == "table":
            for c in u.get("cells", []) or []:
                records.append(_writing_spec_record(
                    c, units, scaffold, brief, assets,
                    table_type_lookup=table_type_lookup,
                    is_check_only_lookup=is_check_only_lookup,
                ))
        elif utype in ("paragraph", "heading"):
            records.append(_writing_spec_record(
                u, units, scaffold, brief, assets,
                table_type_lookup=table_type_lookup,
                is_check_only_lookup=is_check_only_lookup,
            ))

    stage_dir = run_dir / "04_writing_spec"
    stage_dir.mkdir(exist_ok=True)
    jsonl_path = stage_dir / "writing_specs.jsonl"
    if jsonl_path.exists():
        jsonl_path.unlink()
    for r in records:
        _append_jsonl(jsonl_path, r)

    # ------------------------------------------------------------------
    # summary.md — histograms + per-table breakdown + targeted samples
    # ------------------------------------------------------------------
    fill_counts: Counter[str] = Counter(r["fill_mode"] for r in records)
    per_table: dict[str, Counter[str]] = {}
    for r in records:
        if r["unit_type"] == "table_cell":
            tid = r.get("table_id", "")
            per_table.setdefault(tid, Counter())[r["fill_mode"]] += 1

    lines: list[str] = [
        "# Stage 4 — WritingSpec inspection\n",
        f"Total writing-spec records: **{len(records)}**\n",
        f"Background text (truncated): `{bg[:80]!r}`\n",
        "",
        "## Fill-mode histogram\n",
        "| fill_mode | count |",
        "|---|---:|",
    ]
    for fm, n in fill_counts.most_common():
        lines.append(f"| `{fm}` | {n} |")
    lines.append("")

    lines += ["## Per-table fill_mode histogram\n",
              "| table_id | table_type | counts |",
              "|---|---|---|"]
    for tid in sorted(per_table.keys()):
        ttype = table_type_lookup.get(tid, "")
        counts = ", ".join(
            f"{fm}={n}" for fm, n in sorted(per_table[tid].items())
        )
        lines.append(f"| `{tid}` | `{ttype}` | {counts} |")
    lines.append("")

    # Targeted samples
    by_id = {r["unit_id"]: r for r in records}

    def _sample_block(title: str, ids: list[str]) -> list[str]:
        out = [f"### {title}\n",
               "| unit_id | type | slot_class | fill_mode | field_type | guidance | preview |",
               "|---|---|---|---|---|---:|---|"]
        for uid in ids:
            r = by_id.get(uid)
            if not r:
                out.append(f"| `{uid}` | — | — | — | — | — | (not found) |")
                continue
            preview = (r.get("preview") or "").replace("|", "\\|")[:60]
            out.append(
                f"| `{uid}` | {r['unit_type']} | "
                f"{r['slot_class']} | `{r['fill_mode']}` | "
                f"{r['field_type']!r} | {r['guidance_count']} | {preview} |"
            )
        out.append("")
        return out

    lines += ["## Sample units\n"]
    lines += _sample_block(
        "Summary table `t_2`",
        ["tc_2_1_1", "tc_2_2_1", "tc_2_3_1", "tc_2_4_1",
         "tc_2_5_1", "tc_2_7_1", "tc_2_8_1", "tc_2_9_2", "tc_2_10_1"],
    )
    lines += _sample_block(
        "Instruction table `t_52`",
        ["tc_52_0_0", "tc_52_0_1", "tc_52_1_0"],
    )
    lines += _sample_block(
        "SWOT table `t_75`",
        ["tc_75_0_0", "tc_75_1_0", "tc_75_1_1", "tc_75_3_0", "tc_75_3_1"],
    )
    lines += _sample_block(
        "Check-only data table `t_85`",
        ["tc_85_0_0", "tc_85_0_1", "tc_85_1_3", "tc_85_1_5", "tc_85_1_7"],
    )
    lines += _sample_block(
        "Year-boundary anchors",
        ["h_106", "h_107", "h_108", "p_109", "h_121", "h_122"],
    )
    lines += _sample_block(
        "Stub headings",
        ["h_20", "h_22", "h_31", "h_33", "h_108"],
    )

    lines += [
        "## Observations\n",
        "- This bundle is **debug-only**: it serialises the same `WritingSpec` "
        "objects that `DocumentEditor.stream_draft` builds at runtime, "
        "but no LLM is invoked here.\n",
        "- Year-boundary anchors (`h_106`, `h_121`) are passed through as "
        "`non_fill_target → skip`.  Following `(1)/(가)` headings are "
        "indistinguishable across years at this layer; year scoping is "
        "deferred to a future Stage-3 `year_scope` enhancement.\n",
        "- `t_52` cells all `skip` because Stage 2 already converts blank "
        "instruction-table cells to `instruction_or_example` via the "
        "Stage-1 → Stage-2 metadata gate.\n",
        "- `is_check_only` cells in `t_85` are SKIP'd via the early "
        "scaffold-driven gate inside `build_writing_spec`.\n",
        "",
    ]

    (stage_dir / "summary.md").write_text("\n".join(lines), encoding="utf-8")

    print(f"Stage 4 complete. {len(records)} writing-spec records.")
    print(f"  fill_mode histogram: {dict(fill_counts)}")
    print(f"Bundle: {stage_dir}")
    _refresh_index(run_dir)
    return 0


# ---------------------------------------------------------------------------
# Stage 5 — Prompt construction inspection (debug-only; no LLM call)
# ---------------------------------------------------------------------------

def _find_unit_in_ir(ir: dict, unit_id: str) -> dict | None:
    """Locate a unit (top-level or nested table cell) by id."""
    for u in ir.get("units", []) or []:
        if u.get("id") == unit_id:
            return u
        if u.get("$type") == "table":
            for c in u.get("cells", []) or []:
                if c.get("id") == unit_id:
                    return c
    return None


def _editor_parent_heading_id(unit: dict, ir: dict) -> str | None:
    """Mirror ``DocumentEditor._get_parent_heading_id`` — table cells
    resolve through their parent table because cells lack ``position``.
    """
    if unit.get("$type") == "table_cell":
        tid = unit.get("table_id")
        parent_table = next(
            (u for u in ir.get("units", []) or [] if u.get("id") == tid), None,
        )
        if parent_table is None:
            return None
        return get_parent_heading_id(parent_table, ir.get("units", []) or [])
    return get_parent_heading_id(unit, ir.get("units", []) or [])


def _collect_editable_units(ir: dict) -> list[dict]:
    """Mirror ``editor._collect_draft_units`` for storyboard input.

    Only paragraphs / headings / table_cells whose pre-computed
    ``slot_class`` is in ``DRAFTABLE_CLASSES``.  We import the helper
    lazily to avoid pulling editor.py into the inspection runner.
    """
    from src.pipeline.editor import _collect_draft_units
    return _collect_draft_units(ir.get("units", []) or [])


def cmd_stage5(args: argparse.Namespace) -> int:
    run_dir = Path(args.run)
    if not run_dir.is_dir():
        raise SystemExit(f"error: run directory not found: {run_dir}")
    ir = _load_ir(run_dir)

    needs_classify = any(
        u.get("slot_class") is None and u.get("$type") not in ("image",)
        for u in ir.get("units", []) or []
    )
    if needs_classify:
        classify_ir_units(ir)

    scaffold = extract_template_scaffold(ir)

    bg = args.background_text or _DEFAULT_BG
    brief = extract_project_brief(bg)
    assets = build_context_assets(brief, "", bg, ir)

    # Storyboard mirrors stream_draft input (editable subset only).
    editable = _collect_editable_units(ir)
    storyboard = build_section_storyboard(editable, ir)

    table_type_lookup = {t.table_id: t.table_type for t in scaffold.tables}

    # Walk every unit; build prompts ONLY for LLM_GENERATE specs (matches
    # the editor's branching exactly — skip / direct / template / manual
    # all bypass the prompt builder via ``continue`` statements).
    units = ir.get("units", []) or []
    records: list[dict] = []
    skipped_by_table: dict[str, int] = {}

    def _build_one(unit: dict) -> None:
        hid = _editor_parent_heading_id(unit, ir)
        ctx = assemble_slot_context(unit, assets, parent_heading_title="")
        spec = build_writing_spec(
            unit, ctx, scaffold, brief, heading_id=hid or "",
        )
        if spec.fill_mode != LLM_GENERATE:
            tid = unit.get("table_id") if unit.get("$type") == "table_cell" else ""
            if tid:
                skipped_by_table[tid] = skipped_by_table.get(tid, 0) + 1
            return

        # Resolve parent heading title (mirrors editor's `parent_heading_title`).
        parent_heading_title = ""
        ph = _find_unit_in_ir(ir, hid) if hid else None
        if ph and ph.get("$type") == "heading":
            parent_heading_title = ph.get("title") or ""

        # Inject the parent table into context_units for table cells so
        # the prompt builder can see sibling cell labels.  Vector-store
        # context (Stage L2 RAG) is empty here — that's documented as a
        # limitation of this inspection mode; production runs include
        # cross-section RAG output.
        context_units: list[dict] = []
        if unit.get("$type") == "table_cell":
            tid = unit.get("table_id", "")
            parent_table = next(
                (u for u in units if u.get("id") == tid), None,
            )
            if parent_table is not None:
                context_units = [parent_table]

        unit_role = storyboard.get(unit.get("id", ""))
        role_block = format_section_role_block(unit_role)
        g_block = format_guidance_block(spec.guidance_notes)
        # Anti-repetition history is empty for inspection (no accepted
        # patches yet in a dry-run).  This matches the first iteration
        # of stream_draft, so the rendered prompt is a faithful sample.
        covered_block = format_already_covered_block([])

        msgs = build_draft_prompt(
            unit, context_units, "", bg,
            parent_heading_title=parent_heading_title,
            field_type=spec.field_type,
            section_role_block=role_block,
            brief_block=assets.brief_prompt_block,
            guidance_block=g_block,
            already_covered_block=covered_block,
        )

        utype = unit.get("$type", "")
        rec = {
            "unit_id": unit.get("id"),
            "unit_type": utype,
            "preview": (unit.get("title") or unit.get("text") or "")[:120],
            "fill_mode": spec.fill_mode,
            "field_type": spec.field_type,
            "guidance_count": len(spec.guidance_notes),
            "heading_id": hid or "",
            "parent_heading_title": parent_heading_title,
            "preserved_prefix": (
                (unit.get("preserved") or {}).get("prefix") or ""
            ),
            "system_message": msgs[0]["content"],
            "user_message": msgs[1]["content"],
        }
        if utype == "table_cell":
            rec["table_id"] = unit.get("table_id", "")
            rec["row"] = unit.get("row")
            rec["col"] = unit.get("col")
            rec["table_type"] = table_type_lookup.get(rec["table_id"], "")
        records.append(rec)

    for u in units:
        if u.get("$type") == "table":
            for c in u.get("cells", []) or []:
                _build_one(c)
        elif u.get("$type") in ("paragraph", "heading"):
            _build_one(u)

    # ------------------------------------------------------------------
    # Persist JSONL + summary.md
    # ------------------------------------------------------------------
    stage_dir = run_dir / "05_prompt"
    stage_dir.mkdir(exist_ok=True)
    jsonl_path = stage_dir / "prompts.jsonl"
    if jsonl_path.exists():
        jsonl_path.unlink()
    for r in records:
        _append_jsonl(jsonl_path, r)

    by_unit_type = Counter(r["unit_type"] for r in records)
    by_field_type = Counter(r["field_type"] for r in records)
    by_guidance = Counter(
        "with_guidance" if r["guidance_count"] > 0 else "no_guidance"
        for r in records
    )

    by_id = {r["unit_id"]: r for r in records}

    def _excerpt(uid: str, max_user_lines: int = 30) -> list[str]:
        r = by_id.get(uid)
        if not r:
            return [f"_(no prompt — `{uid}` is not an LLM_GENERATE target.)_"]
        user_lines = r["user_message"].splitlines()[:max_user_lines]
        out = [
            f"- `field_type={r['field_type']!r}` "
            f"`guidance_count={r['guidance_count']}` "
            f"`parent='{r['parent_heading_title']}'` "
            f"`preserved.prefix={r['preserved_prefix']!r}`",
            "",
            "```",
            *user_lines,
            "```",
            "",
        ]
        return out

    # Confirm the four "no prompts" guarantees.
    def _no_prompts_for_table(tid: str) -> bool:
        return all(r.get("table_id") != tid for r in records)

    no_t52 = _no_prompts_for_table("t_52")
    no_t75 = _no_prompts_for_table("t_75")
    no_t85 = _no_prompts_for_table("t_85")
    no_year_anchors = ("h_106" not in by_id) and ("h_121" not in by_id)

    lines: list[str] = [
        "# Stage 5 — Prompt construction inspection\n",
        f"Total prompts produced: **{len(records)}**\n",
        "Inspection mode (no LLM call): vector-store context is empty; "
        "the rendered prompts are faithful in shape but the "
        "`## Surrounding sections` block is reduced to the parent "
        "table only for table cells.\n",
        f"Background text (truncated): `{bg[:80]!r}`\n",
        "",
        "## Counts by unit_type\n",
        "| unit_type | count |",
        "|---|---:|",
    ]
    for k, n in by_unit_type.most_common():
        lines.append(f"| `{k}` | {n} |")
    lines.append("")

    lines += ["## Counts by field_type\n",
              "| field_type | count |",
              "|---|---:|"]
    for k, n in by_field_type.most_common():
        lines.append(f"| `{k}` | {n} |")
    lines.append("")

    lines += ["## Guidance presence\n",
              "| | count |",
              "|---|---:|"]
    for k, n in sorted(by_guidance.items()):
        lines.append(f"| `{k}` | {n} |")
    lines.append("")

    lines += [
        "## Confirmations (no-prompts guarantees)\n",
        f"- `t_52` (instruction table) produces **0** prompts: **{no_t52}**",
        f"- `t_75` (SWOT) produces **0** prompts: **{no_t75}**",
        f"- `t_85` (check-only data table) produces **0** prompts: **{no_t85}**",
        f"- `<1차연도>` / `<2차연도>` (year-boundary anchors) produce **0** prompts: "
        f"**{no_year_anchors}**",
        "",
    ]

    if skipped_by_table:
        lines += ["### Cells per table that bypassed the prompt builder\n",
                  "| table_id | bypassed cells |",
                  "|---|---:|"]
        for tid in sorted(skipped_by_table):
            lines.append(f"| `{tid}` | {skipped_by_table[tid]} |")
        lines.append("")

    lines += [
        "## Sample prompt excerpts (user message head)\n",
        "### Stub heading `h_20`\n",
        *_excerpt("h_20"),
        "### Body bullet `p_21`\n",
        *_excerpt("p_21"),
        "### Summary narrative cell `tc_2_5_1`\n",
        *_excerpt("tc_2_5_1"),
        "### Year-1 child `h_107`\n",
        *_excerpt("h_107"),
        "### Year-2 child `h_122`\n",
        *_excerpt("h_122"),
        "## Notes\n",
        "- This bundle does NOT call any LLM.  Prompts are built using "
        "the same `build_draft_prompt` path as `DocumentEditor.stream_draft`, "
        "but with empty Stage-L2 RAG context (vector store is not loaded "
        "in inspection mode).\n",
        "- Year-1 (`h_107 / h_108 / p_109`) and Year-2 (`h_122 / h_123 / "
        "p_124`) prompts are intentionally identical at this layer — "
        "year scope is a deferred Stage-3/4/5 concern (see "
        "`docs/STAGE3_SCAFFOLD_BASELINE.md` and "
        "`docs/STAGE4_WRITING_SPEC_BASELINE.md`).\n",
        "",
    ]

    (stage_dir / "summary.md").write_text("\n".join(lines), encoding="utf-8")

    print(f"Stage 5 complete. {len(records)} prompts produced.")
    print(f"  unit_type histogram: {dict(by_unit_type)}")
    print(f"  field_type histogram: {dict(by_field_type)}")
    print(f"Bundle: {stage_dir}")
    _refresh_index(run_dir)
    return 0


# ---------------------------------------------------------------------------
# CLI entry point
# ---------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Stage-by-stage debug / replay runner for AIDA."
    )
    sub = parser.add_subparsers(dest="stage", required=True)

    p1 = sub.add_parser("stage1", help="Run HWPX → IR conversion only.")
    p1.add_argument("--input", required=True, help="Source .hwpx file.")
    p1.add_argument("--out", required=True,
                    help="Output run directory (e.g. debug_stage_runs/X).")
    p1.set_defaults(func=cmd_stage1)

    p2 = sub.add_parser("stage2",
                        help="Classify the IR saved by stage1.")
    p2.add_argument("--run", required=True, help="Existing stage1 run dir.")
    p2.set_defaults(func=cmd_stage2)

    p3 = sub.add_parser("stage3",
                        help="Build the template scaffold from saved IR.")
    p3.add_argument("--run", required=True, help="Existing stage1/2 run dir.")
    p3.set_defaults(func=cmd_stage3)

    p4 = sub.add_parser("stage4",
                        help="Inspect WritingSpec output for the saved IR.")
    p4.add_argument("--run", required=True, help="Existing stage1 run dir.")
    p4.add_argument("--background-text", default=None,
                    help="Project background text used for ProjectBrief "
                         "extraction (defaults to the MVP background).")
    p4.set_defaults(func=cmd_stage4)

    p5 = sub.add_parser("stage5",
                        help="Inspect Stage-5 LLM prompts (no LLM call).")
    p5.add_argument("--run", required=True, help="Existing stage1 run dir.")
    p5.add_argument("--background-text", default=None,
                    help="Project background text used for ProjectBrief "
                         "extraction (defaults to the MVP background).")
    p5.set_defaults(func=cmd_stage5)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
