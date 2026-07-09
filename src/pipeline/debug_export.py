"""Per-stage debug export for the draft pipeline.

When the environment variable ``AIDA_DEBUG_EXPORT`` is truthy, one call to
``DocumentEditor.stream_draft`` writes a complete human-inspectable bundle
to disk.  The bundle lets a human walk the pipeline stage-by-stage:

source input
  → IR
  → classification
  → template scaffold
  → writing spec
  → prompt input
  → raw LLM output
  → normalization + review
  → final patch list
  → preview / output pointer

Layout (one directory per draft run)::

    debug_runs/<timestamp>_<collection>/
      00_input/
      01_ir/
      02_classification/
      03_scaffold/
      04_writing_spec/
      05_prompt/
      06_llm_output/
      07_normalized_review/
      08_patch/
      09_preview_or_output/
      index.md

Nothing is written when the env var is unset.  The ``make_exporter()``
factory returns a null object whose methods all short-circuit, so wiring
in ``editor.py`` needs no ``if enabled:`` guards.
"""

from __future__ import annotations

import json
import os
from dataclasses import asdict, is_dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

_DEBUG_ENV = "AIDA_DEBUG_EXPORT"
_DEBUG_ROOT_ENV = "AIDA_DEBUG_ROOT"
_DEFAULT_ROOT = "debug_runs"

_STAGES: tuple[str, ...] = (
    "00_input",
    "01_ir",
    "02_classification",
    "03_scaffold",
    "04_writing_spec",
    "05_prompt",
    "06_llm_output",
    "07_normalized_review",
    "08_patch",
    "09_preview_or_output",
)


def is_debug_enabled() -> bool:
    """Return True when ``AIDA_DEBUG_EXPORT`` is truthy."""
    return os.environ.get(_DEBUG_ENV, "").strip().lower() in ("1", "true", "yes", "on")


class _NullExporter:
    """No-op exporter used when debug export is disabled.

    Every ``dump_*`` / ``finalize`` call is absorbed via ``__getattr__`` so
    call sites in ``editor.py`` stay free of conditional guards.
    """

    enabled: bool = False
    run_dir: Path | None = None
    run_id: str = ""

    def __getattr__(self, _name: str):
        def _noop(*_args: Any, **_kwargs: Any) -> None:
            return None
        return _noop


class DebugExporter:
    """Write per-stage debug artifacts for one draft run."""

    enabled: bool = True

    def __init__(self, collection_name: str, root: Path | str | None = None) -> None:
        root_path = Path(root or os.environ.get(_DEBUG_ROOT_ENV, _DEFAULT_ROOT))
        ts = datetime.now().strftime("%Y%m%d-%H%M%S")
        safe = _safe_filename(collection_name, maxlen=40)
        self.run_id = f"{ts}_{safe}" if safe else ts
        self.run_dir = root_path / self.run_id
        for stage in _STAGES:
            (self.run_dir / stage).mkdir(parents=True, exist_ok=True)
        self._collection_name = collection_name
        self._total_units = 0
        self._slot_class_counts: dict[str, int] = {}
        self._fill_mode_counts: dict[str, int] = {}
        self._llm_generate_count = 0
        self._patch_count = 0

    # ------------------------------------------------------------------
    # Stage dumps
    # ------------------------------------------------------------------

    def dump_input(
        self,
        *,
        collection_name: str,
        background_text: str,
        source_file: str = "",
        content_plan: dict | None = None,
    ) -> None:
        stage = self._stage("00_input")
        meta: dict = {
            "run_id": self.run_id,
            "collection_name": collection_name,
            "source_file": source_file,
            "started_at": datetime.now().isoformat(timespec="seconds"),
        }
        # v2 — record plan identity without dumping the full plan body.
        if content_plan is not None:
            meta["content_plan_id"] = content_plan.get("plan_id", "")
            blocks = content_plan.get("blocks")
            meta["content_plan_blocks"] = len(blocks) if isinstance(blocks, list) else 0
        _write_json(stage / "meta.json", meta)
        (stage / "background_text.txt").write_text(
            background_text or "", encoding="utf-8"
        )

    def dump_ir(self, ir: dict) -> None:
        stage = self._stage("01_ir")
        _write_json(stage / "ir_full.json", ir)
        units = ir.get("units", []) or []
        compact: list[dict] = []
        for u in units:
            utype = u.get("$type", "")
            base = {
                "unit_id": u.get("id"),
                "$type": utype,
                "position": u.get("position"),
                "preview": _preview_text(u),
                "preserved_prefix": ((u.get("preserved") or {}).get("prefix") or ""),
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
                        "table_id": u.get("id"),
                        "row": cell.get("row"),
                        "col": cell.get("col"),
                        "preview": _preview_text(cell),
                    })
        _write_json(stage / "units_compact.json", compact)
        self._total_units = len(compact)

    def dump_classification(self, ir: dict) -> None:
        stage = self._stage("02_classification")
        path = stage / "classification.jsonl"
        # Reset file in case of multiple calls (shouldn't happen, but be safe).
        if path.exists():
            path.unlink()
        counts: dict[str, int] = {}
        for u in ir.get("units", []) or []:
            utype = u.get("$type", "")
            if utype == "table":
                for cell in u.get("cells", []) or []:
                    sc = cell.get("slot_class", "")
                    counts[sc] = counts.get(sc, 0) + 1
                    _append_jsonl(path, {
                        "unit_id": cell.get("id"),
                        "$type": "table_cell",
                        "table_id": u.get("id"),
                        "row": cell.get("row"),
                        "col": cell.get("col"),
                        "slot_class": sc,
                        "slot_label_subtype": cell.get("slot_label_subtype", ""),
                    })
            else:
                sc = u.get("slot_class", "")
                counts[sc] = counts.get(sc, 0) + 1
                _append_jsonl(path, {
                    "unit_id": u.get("id"),
                    "$type": utype,
                    "slot_class": sc,
                })
        self._slot_class_counts = counts

    def dump_scaffold(self, scaffold: Any) -> None:
        stage = self._stage("03_scaffold")
        if scaffold is None:
            (stage / "NONE.txt").write_text(
                "No template scaffold was cached for this collection.\n",
                encoding="utf-8",
            )
            return
        try:
            _write_json(stage / "scaffold.json", _asdict_safe(scaffold))
        except Exception as exc:  # pragma: no cover — defensive
            (stage / "NONE.txt").write_text(
                f"Scaffold present but could not serialize: {exc}\n",
                encoding="utf-8",
            )
            return
        guidance = [_asdict_safe(g) for g in getattr(scaffold, "guidance", []) or []]
        _write_json(stage / "guidance_index.json", guidance)
        tables = [_asdict_safe(t) for t in getattr(scaffold, "tables", []) or []]
        _write_json(stage / "table_specs.json", tables)

    def dump_writing_spec(self, unit: dict, spec: Any) -> None:
        stage = self._stage("04_writing_spec")
        spec_dict = _asdict_safe(spec)
        record = {
            "unit_id": unit.get("id"),
            "$type": unit.get("$type"),
            "slot_class": spec_dict.get("slot_class"),
            "fill_mode": spec_dict.get("fill_mode"),
            "field_type": spec_dict.get("field_type"),
            "zone_id": spec_dict.get("zone_id"),
            "table_id": spec_dict.get("table_id"),
            "table_type": spec_dict.get("table_type"),
            "cell_role": spec_dict.get("cell_role"),
            "row_label": spec_dict.get("row_label"),
            "guidance_count": len(spec_dict.get("guidance_notes") or ()),
            "direct_value": _truncate(spec_dict.get("direct_value"), 200),
            "brief_bucket": spec_dict.get("brief_bucket"),
            "template_source": spec_dict.get("template_source"),
            "skip_reason": spec_dict.get("skip_reason"),
        }
        _append_jsonl(stage / "writing_specs.jsonl", record)
        fm = record["fill_mode"] or ""
        self._fill_mode_counts[fm] = self._fill_mode_counts.get(fm, 0) + 1
        if fm == "llm_generate":
            self._llm_generate_count += 1

    def dump_prompt(
        self,
        unit_id: str,
        messages: list[dict],
        marker_info: dict,
    ) -> None:
        stage = self._stage("05_prompt")
        path = stage / f"{_safe_filename(unit_id)}.json"
        _write_json(path, {
            "unit_id": unit_id,
            "marker_info": marker_info,
            "messages": messages,
        })

    def dump_llm_output(self, unit_id: str, raw: str) -> None:
        stage = self._stage("06_llm_output")
        path = stage / f"{_safe_filename(unit_id)}.txt"
        path.write_text(raw or "", encoding="utf-8")

    def dump_review(
        self,
        unit_id: str,
        *,
        raw_value: str,
        normalized_value: str,
        valid: bool,
        error: str = "",
        status: str = "",
    ) -> None:
        """Record normalization + review outcome for one LLM unit.

        ``status`` is a short tag: "accepted", "rejected", "skipped",
        "parse_failed", …
        """
        stage = self._stage("07_normalized_review")
        _append_jsonl(stage / "review.jsonl", {
            "unit_id": unit_id,
            "status": status,
            "valid": valid,
            "error": error,
            "raw_value": _truncate(raw_value, 2000),
            "normalized_value": _truncate(normalized_value, 2000),
        })

    def dump_patches(self, patches: list[dict]) -> None:
        stage = self._stage("08_patch")
        _write_json(stage / "patches.json", patches)
        self._patch_count = len(patches)

    def dump_preview_note(self, note: str = "") -> None:
        stage = self._stage("09_preview_or_output")
        default = (
            "The HTML preview and the reconstructed HWPX output are produced by "
            "separate endpoints — /documents/{collection}/preview and "
            "/documents/{collection}/approve/multi — that run after the draft "
            "stream ends.  The draft stream alone does NOT create either "
            "artifact.\n\n"
            "To capture them manually, call those endpoints against the same "
            "collection and save the response body / output file next to this "
            "README.\n"
        )
        (stage / "README.txt").write_text(note or default, encoding="utf-8")

    # ------------------------------------------------------------------
    # Index
    # ------------------------------------------------------------------

    def finalize(self) -> None:
        idx = self.run_dir / "index.md"
        lines: list[str] = [
            f"# Debug run `{self.run_id}`",
            "",
            f"Collection: `{self._collection_name}`",
            "",
            "## Counts",
            "",
            f"- Total IR units (incl. table cells): **{self._total_units}**",
            f"- LLM-generate slots this run: **{self._llm_generate_count}**",
            f"- Accepted patches (all fill modes): **{self._patch_count}**",
            "",
            "### Classification (`slot_class`)",
            "",
        ]
        if self._slot_class_counts:
            for sc, n in sorted(self._slot_class_counts.items(), key=lambda kv: -kv[1]):
                lines.append(f"- `{sc}`: {n}")
        else:
            lines.append("- (no units classified)")
        lines += ["", "### Fill modes (`WritingSpec.fill_mode`)", ""]
        if self._fill_mode_counts:
            for fm, n in sorted(self._fill_mode_counts.items(), key=lambda kv: -kv[1]):
                lines.append(f"- `{fm}`: {n}")
        else:
            lines.append("- (no writing specs built)")
        lines += [
            "",
            "## Stages",
            "",
            "| # | Directory | Artifact(s) | What it shows |",
            "|---|-----------|-------------|----------------|",
            "| 00 | `00_input/` | `meta.json`, `background_text.txt` | Run metadata + the exact background text |",
            "| 01 | `01_ir/` | `ir_full.json`, `units_compact.json` | Raw IR + a compact unit-by-unit summary |",
            "| 02 | `02_classification/` | `classification.jsonl` | Per-unit `slot_class` and (for cells) table location |",
            "| 03 | `03_scaffold/` | `scaffold.json`, `guidance_index.json`, `table_specs.json` | Zones, ※-guidance index, table specs |",
            "| 04 | `04_writing_spec/` | `writing_specs.jsonl` | Per-unit fill-mode decision + rationale |",
            "| 05 | `05_prompt/` | `<unit_id>.json` | Exact messages sent to the LLM (LLM_GENERATE only) |",
            "| 06 | `06_llm_output/` | `<unit_id>.txt` | Raw model output (LLM_GENERATE only) |",
            "| 07 | `07_normalized_review/` | `review.jsonl` | raw → normalized → valid/invalid + error |",
            "| 08 | `08_patch/` | `patches.json` | Final accepted patch list |",
            "| 09 | `09_preview_or_output/` | `README.txt` | Pointer — preview/output is produced by separate endpoints |",
            "",
        ]
        idx.write_text("\n".join(lines), encoding="utf-8")

    # ------------------------------------------------------------------
    # Internal
    # ------------------------------------------------------------------

    def _stage(self, name: str) -> Path:
        return self.run_dir / name


# ---------------------------------------------------------------------------
# Factory and helpers
# ---------------------------------------------------------------------------

def make_exporter(collection_name: str) -> DebugExporter | _NullExporter:
    """Return a real ``DebugExporter`` when the env var is on, else a no-op."""
    if is_debug_enabled():
        return DebugExporter(collection_name)
    return _NullExporter()


def _safe_filename(raw: str, *, maxlen: int = 60) -> str:
    cleaned = "".join(c if c.isalnum() or c in "-_" else "_" for c in (raw or ""))
    return cleaned[:maxlen] or ""


def _preview_text(u: dict, limit: int = 120) -> str:
    for key in ("text", "title", "embedding_text"):
        v = u.get(key)
        if v:
            return str(v)[:limit]
    return ""


def _truncate(v: Any, limit: int) -> Any:
    if isinstance(v, str) and len(v) > limit:
        return v[:limit] + f"…[+{len(v) - limit} chars]"
    return v


def _asdict_safe(obj: Any) -> Any:
    if is_dataclass(obj):
        return asdict(obj)
    if isinstance(obj, (list, tuple)):
        return [_asdict_safe(x) for x in obj]
    if isinstance(obj, dict):
        return {k: _asdict_safe(v) for k, v in obj.items()}
    return obj


def _write_json(path: Path, data: Any) -> None:
    path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2, default=str),
        encoding="utf-8",
    )


def _append_jsonl(path: Path, record: dict) -> None:
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")
