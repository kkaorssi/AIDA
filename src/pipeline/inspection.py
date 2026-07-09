"""Human-readable HWPX inspection via the existing IR.

This module renders AIDA's IR into Markdown that mimics the Korean
business-plan structure — headings, bullet markers, tables, ※-guidance —
with hidden HTML comments carrying debug metadata (slot class, fill mode,
preserved prefix, guidance counts, prompt/review/patch refs).  It is an
**inspection layer**, not a renderer: there is no visual style, no page
layout, no font fidelity.  It exists so a human can read the document's
structure alongside the pipeline's decisions without opening raw JSON.

Public API:
- ``render_ir_to_markdown(ir, metadata_lookup=None)``
- ``render_diff_to_markdown(before_ir, after_ir, metadata_lookup=None)``
- ``render_debug_notes(before_ir, after_ir, debug_metadata=None, patches=None)``
"""

from __future__ import annotations

import re
from typing import Any

_MARKER_CHARS = "-○●·"
_CHECKLIST_TEXT_RE = re.compile(
    r"해당.*(?:체크|✓|✔|선택|표시)|(?:체크|✓|✔|선택|표시).*해당|해당\s*사항\s*없|☑|☐|□"
)


# ---------------------------------------------------------------------------
# Low-level helpers
# ---------------------------------------------------------------------------

def _esc_md_cell(text: str) -> str:
    """Escape a string for safe inclusion in a Markdown table cell."""
    if text is None:
        return ""
    s = str(text).replace("\\", "\\\\").replace("|", "\\|").replace("\n", "<br>")
    return s


def _comment(parts: dict[str, Any]) -> str:
    """Render debug metadata as a hidden HTML comment — one line, compact."""
    kept = []
    for k, v in parts.items():
        if v is None or v == "" or v == []:
            continue
        if isinstance(v, (list, tuple)):
            v = ",".join(str(x) for x in v)
        s = str(v).replace("-->", "--&gt;").replace("\n", " ")
        kept.append(f"{k}={s}")
    return "<!-- " + " ".join(kept) + " -->" if kept else ""


def _unit_meta(unit: dict, extra: dict | None = None) -> dict:
    """Common metadata block for a unit."""
    preserved = unit.get("preserved") or {}
    meta: dict[str, Any] = {
        "unit_id": unit.get("id"),
        "type": unit.get("$type"),
        "slot_class": unit.get("slot_class"),
        "position": unit.get("position"),
    }
    prefix = (preserved.get("prefix") or "").strip()
    if prefix:
        meta["preserved.prefix"] = prefix
    if extra:
        meta.update(extra)
    return meta


def _non_fill_kind(text: str) -> str:
    """Best-effort classification of the visible form element."""
    t = (text or "").lstrip()
    if t.startswith("※"):
        return "guidance"
    if _CHECKLIST_TEXT_RE.search(t):
        return "checklist"
    if t.startswith(tuple(_MARKER_CHARS)):
        return "marker_label"
    return "label"


# ---------------------------------------------------------------------------
# Renderers for individual units
# ---------------------------------------------------------------------------

def _render_heading(unit: dict, meta_extra: dict | None = None) -> str:
    depth = max(1, min(6, int(unit.get("depth", 1))))
    numbering = (unit.get("numbering") or "").strip()
    title = (unit.get("title") or "").strip()
    # When the captured title is the numbering itself (e.g. a blank "(가)"
    # stub heading on the form), show the numbering once and mark the title
    # slot as empty rather than rendering "#### (가) (가)", which reads as
    # a parse bug to a human reviewer.
    if title and title != numbering:
        label = f"{numbering} {title}".strip() if numbering else title
    elif numbering:
        label = f"{numbering} _(제목 미입력)_"
    else:
        label = ""
    line = f"{'#' * depth} {label}" if label else f"{'#' * depth} (빈 제목)"
    extra = {"depth": depth}
    if numbering:
        extra["numbering"] = numbering
    if title and title == numbering:
        extra["title_equals_numbering"] = True
    if meta_extra:
        extra.update(meta_extra)
    return line + "\n" + _comment(_unit_meta(unit, extra)) + "\n"


def _render_paragraph(unit: dict, meta_extra: dict | None = None) -> str:
    preserved = unit.get("preserved") or {}
    prefix = (preserved.get("prefix") or "").strip()
    text = (unit.get("text") or "").strip()

    # Guidance ※ rendered as blockquote to visually distinguish from editable text.
    if text.startswith("※"):
        body_line = f"> {text}"
        meta_extra = {**(meta_extra or {}), "editable": False,
                      "non_editable_kind": "guidance"}
        return body_line + "\n" + _comment(_unit_meta(unit, meta_extra)) + "\n"

    # Plain bullet: respect preserved marker prefix.
    if prefix:
        body = f"{prefix} {text}" if text else f"{prefix} (빈 단락)"
    elif text:
        body = text
    else:
        body = "(빈 단락)"
    return body + "\n" + _comment(_unit_meta(unit, meta_extra or {})) + "\n"


def _cell_is_probably_check(cell: dict, table: dict) -> bool:
    """Heuristic: row-0 or col-0 in the same row/column contains a check marker.

    This is a pure inspection-side hint and is independent of slot_class.
    Used only to surface "probable check cell" hints in the Markdown output.
    """
    cells = table.get("cells", []) or []
    row, col = cell.get("row", 0), cell.get("col", 0)
    siblings: list[str] = []
    for c in cells:
        if c is cell:
            continue
        if c.get("row", -1) == row or c.get("col", -1) == col or \
           c.get("row", -1) == 0 or c.get("col", -1) == 0:
            siblings.append((c.get("text") or "").strip())
    return any(_CHECKLIST_TEXT_RE.search(s) for s in siblings if s)


def _render_table(unit: dict, meta_lookup: dict[str, dict] | None = None) -> str:
    cells = unit.get("cells", []) or []
    if not cells:
        return ""
    row_count = max((c.get("row", 0) for c in cells), default=-1) + 1
    col_count = max((c.get("col", 0) for c in cells), default=-1) + 1

    grid: dict[tuple[int, int], dict] = {}
    for c in cells:
        grid[(c.get("row", 0), c.get("col", 0))] = c

    # Build the Markdown table.
    lines: list[str] = []
    tid = unit.get("id", "")
    lines.append(f"**표 `{tid}`** ({row_count} × {col_count})")
    lines.append("")

    # Build header row (row 0).  Markdown requires a header + separator.
    header_cells = [grid.get((0, c)) for c in range(col_count)]
    header_texts = [_cell_display(h) for h in header_cells]
    lines.append("| " + " | ".join(header_texts) + " |")
    lines.append("|" + "|".join(["---"] * col_count) + "|")

    # Body rows (row 1+).
    for r in range(1, row_count):
        row_cells = [grid.get((r, c)) for c in range(col_count)]
        lines.append("| " + " | ".join(_cell_display(c) for c in row_cells) + " |")

    lines.append("")

    # Per-cell debug comments — one line per cell, in grid order.
    for r in range(row_count):
        for c in range(col_count):
            cell = grid.get((r, c))
            if cell is None:
                continue
            meta = _unit_meta(cell, {
                "table_id": tid,
                "row": r,
                "col": c,
                "blank": not (cell.get("text") or "").strip(),
            })
            if r == 0:
                meta["header"] = True
            if _cell_is_probably_check(cell, unit):
                meta["probable_check_zone"] = True
            blocks = cell.get("blocks") or []
            if len(blocks) > 1:
                meta["blocks_count"] = len(blocks)
            extra = (meta_lookup or {}).get(cell.get("id", ""), {})
            if extra:
                meta.update(extra)
            lines.append(_comment(meta))
    lines.append("")
    return "\n".join(lines) + "\n"


def _cell_display(cell: dict | None) -> str:
    """Human-readable cell content for the Markdown grid.

    When the cell carries a ``blocks`` list (i.e. its HWPX source had
    multiple internal paragraphs), each block is rendered on its own
    line using ``<br>`` so the hierarchy of ○ / - entries inside a
    single cell is visible to a human reviewer.
    """
    if cell is None:
        return ""
    text = (cell.get("text") or "").strip()
    if not text:
        sc = cell.get("slot_class", "")
        if sc == "checklist_or_meta":
            return "*(체크 영역)*"
        return "*(빈 칸)*"
    blocks = cell.get("blocks") or []
    if len(blocks) > 1:
        lines = [_esc_md_cell(b.get("text", "")) for b in blocks
                 if (b.get("text") or "").strip()]
        if lines:
            return "<br>".join(lines)
    return _esc_md_cell(text)


# ---------------------------------------------------------------------------
# Whole-document renderer
# ---------------------------------------------------------------------------

def render_ir_to_markdown(
    ir: dict,
    metadata_lookup: dict[str, dict] | None = None,
) -> str:
    """Render an IR dict as Markdown with hidden debug comments per unit.

    Args:
        ir:              The IR dict (produced by ``HwpxToIR().convert()``;
                         expected to have ``slot_class`` set on every unit via
                         ``classify_ir_units()``).
        metadata_lookup: Optional per-unit extras — maps ``unit_id`` to a dict
                         of debug fields (fill_mode, prompt_ref, review_status,
                         patch_value, …) that are merged into the unit's HTML
                         comment.
    """
    metadata_lookup = metadata_lookup or {}
    units = ir.get("units", []) or []
    out: list[str] = []
    src = ir.get("source_file") or "(unknown)"
    out.append(f"# Document inspection — `{src}`")
    out.append("")
    out.append(f"- Units: **{_count_units(ir)}**")
    out.append("- Generated by: `src.pipeline.inspection.render_ir_to_markdown`")
    out.append("")
    out.append("---")
    out.append("")

    for unit in units:
        utype = unit.get("$type", "")
        extra = metadata_lookup.get(unit.get("id", ""), {})
        if utype == "heading":
            out.append(_render_heading(unit, extra))
        elif utype == "paragraph":
            out.append(_render_paragraph(unit, extra))
        elif utype == "table":
            out.append(_render_table(unit, metadata_lookup))
        # Images and documents are skipped in structural Markdown.
    return "\n".join(out).rstrip() + "\n"


# ---------------------------------------------------------------------------
# Diff renderer
# ---------------------------------------------------------------------------

def _iter_addressable(ir: dict):
    """Yield (unit_id, unit_dict, is_cell, parent_table_id) for every text-bearing unit."""
    for u in ir.get("units", []) or []:
        utype = u.get("$type", "")
        if utype in ("paragraph", "heading"):
            yield u.get("id", ""), u, False, ""
        elif utype == "table":
            tid = u.get("id", "")
            for cell in u.get("cells", []) or []:
                yield cell.get("id", ""), cell, True, tid


def _unit_text(u: dict) -> str:
    utype = u.get("$type", "")
    if utype == "heading":
        return (u.get("title") or "").strip()
    return (u.get("text") or "").strip()


def render_diff_to_markdown(
    before_ir: dict,
    after_ir: dict,
    metadata_lookup: dict[str, dict] | None = None,
) -> str:
    """Render a unit-by-unit diff between two IRs as Markdown.

    Shows changed / added / removed units.  Highlights two likely defects:
    ※-guidance text appearing in generated/changed content, and previously
    non-editable checklist cells receiving prose.
    """
    metadata_lookup = metadata_lookup or {}
    before_by_id = {uid: u for uid, u, *_ in _iter_addressable(before_ir)}
    after_by_id = {uid: u for uid, u, *_ in _iter_addressable(after_ir)}

    all_ids = list(before_by_id.keys())
    for uid in after_by_id:
        if uid not in before_by_id:
            all_ids.append(uid)

    changed: list[dict] = []
    added: list[str] = []
    removed: list[str] = []
    warnings_check: list[str] = []
    warnings_guidance: list[str] = []

    for uid in all_ids:
        b = before_by_id.get(uid)
        a = after_by_id.get(uid)
        if b is None:
            added.append(uid)
            continue
        if a is None:
            removed.append(uid)
            continue
        bt, at = _unit_text(b), _unit_text(a)
        if bt == at:
            continue
        changed.append({
            "unit_id": uid,
            "type": b.get("$type", ""),
            "slot_class": b.get("slot_class", ""),
            "before": bt,
            "after": at,
        })
        if b.get("slot_class") == "checklist_or_meta" and at:
            warnings_check.append(uid)
        if "※" in at and "※" not in bt:
            warnings_guidance.append(uid)

    out: list[str] = [
        "# Diff — before → after",
        "",
        f"- Changed units: **{len(changed)}**",
        f"- Added units:   **{len(added)}**",
        f"- Removed units: **{len(removed)}**",
        "",
    ]
    if warnings_check:
        out += [
            f"> ⚠ Check-only cell(s) received content: `{', '.join(warnings_check)}`",
            "",
        ]
    if warnings_guidance:
        out += [
            f"> ⚠ ※-guidance text appeared in new content for: `{', '.join(warnings_guidance)}`",
            "",
        ]
    out += ["---", "", "## Changed units", ""]

    if not changed:
        out.append("_No text changes._")
    for c in changed:
        uid = c["unit_id"]
        extra = metadata_lookup.get(uid, {})
        out.append(f"### `{uid}` ({c['type']} / {c['slot_class']})")
        out.append("")
        out.append("**Before:**")
        out.append("")
        out.append("```")
        out.append(c["before"] or "(empty)")
        out.append("```")
        out.append("")
        out.append("**After:**")
        out.append("")
        out.append("```")
        out.append(c["after"] or "(empty)")
        out.append("```")
        out.append("")
        if extra:
            out.append(_comment({"unit_id": uid, **extra}))
            out.append("")

    if added:
        out += ["## Added units", "", ", ".join(f"`{u}`" for u in added), ""]
    if removed:
        out += ["## Removed units", "", ", ".join(f"`{u}`" for u in removed), ""]

    return "\n".join(out).rstrip() + "\n"


# ---------------------------------------------------------------------------
# Debug notes — structured quality checklist
# ---------------------------------------------------------------------------

def render_debug_notes(
    before_ir: dict,
    after_ir: dict | None = None,
    *,
    debug_metadata: dict | None = None,
    patches: list[dict] | None = None,
) -> str:
    """Produce a DEBUG_NOTES.md with a quality checklist.

    Each item is marked OK / WARNING / UNKNOWN with evidence where possible.
    When ``after_ir`` is absent, checks that require comparison return
    UNKNOWN.
    """
    notes: list[str] = [
        "# DEBUG_NOTES",
        "",
        "## Quality checklist",
        "",
    ]

    has_after = after_ir is not None

    # 1) ○/- hierarchy survival
    notes.append("### ○ / - hierarchy")
    if not has_after:
        notes.append("- UNKNOWN (no `after` provided).")
    else:
        broken = _bullet_hierarchy_broken(before_ir, after_ir)
        if broken:
            notes.append(
                f"- ⚠ WARNING — {len(broken)} unit(s) had preserved marker in "
                f"before but changed text now starts with another marker:"
            )
            for uid, ev in broken[:10]:
                notes.append(f"  - `{uid}` — {ev}")
        else:
            notes.append("- OK — no marker-prefix units observed with duplicated markers.")
    notes.append("")

    # 2) ※ guidance preservation
    notes.append("### ※ guidance preservation")
    if not has_after:
        notes.append("- UNKNOWN (no `after` provided).")
    else:
        leaked = _guidance_leak(before_ir, after_ir)
        if leaked:
            notes.append(f"- ⚠ WARNING — ※ appeared in new content: `{', '.join(leaked)}`")
        else:
            notes.append("- OK — no ※ leaked into changed content.")
    notes.append("")

    # 3) Check-only cells blank
    notes.append("### Check-only cell protection")
    if not has_after:
        notes.append("- UNKNOWN (no `after` provided).")
    else:
        violated = _check_cells_filled(before_ir, after_ir)
        if violated:
            notes.append(
                f"- ⚠ WARNING — {len(violated)} check-classified cell(s) received "
                f"new text: `{', '.join(violated)}`"
            )
        else:
            notes.append("- OK — check-only cells remain blank or unchanged.")
    notes.append("")

    # 4) Meaningful body editing
    notes.append("### Body editing coverage")
    if not has_after:
        notes.append("- UNKNOWN (no `after` provided).")
    else:
        edited, total = _body_edit_coverage(before_ir, after_ir)
        if total == 0:
            notes.append("- UNKNOWN — no body slots found in before IR.")
        else:
            pct = round(100 * edited / max(1, total))
            mark = "OK" if pct >= 25 else "⚠ WARNING"
            notes.append(
                f"- {mark} — {edited} / {total} detail-slot/heading units changed ({pct}%)."
            )
    notes.append("")

    # 5) Patch scope vs changed units
    notes.append("### Patch scope match")
    if patches is None:
        notes.append("- UNKNOWN (no debug patches provided).")
    elif not has_after:
        notes.append("- UNKNOWN (no `after` provided).")
    else:
        mismatch = _patch_scope_mismatch(patches, before_ir, after_ir)
        if mismatch["patched_but_unchanged"]:
            notes.append(
                f"- ⚠ WARNING — {len(mismatch['patched_but_unchanged'])} patch target(s) "
                f"reported accepted but do not differ from before: "
                f"`{', '.join(mismatch['patched_but_unchanged'][:10])}`"
            )
        if mismatch["changed_without_patch"]:
            notes.append(
                f"- ⚠ WARNING — {len(mismatch['changed_without_patch'])} unit(s) changed "
                f"with no corresponding debug patch: "
                f"`{', '.join(mismatch['changed_without_patch'][:10])}`"
            )
        if not mismatch["patched_but_unchanged"] and not mismatch["changed_without_patch"]:
            notes.append("- OK — every accepted patch maps to a changed unit, and vice versa.")
    notes.append("")

    # 6) Debug-bundle signals (informational)
    notes.append("## Debug-bundle signals (informational)")
    if debug_metadata:
        fm = debug_metadata.get("fill_mode_counts") or {}
        sc = debug_metadata.get("slot_class_counts") or {}
        llm = debug_metadata.get("llm_generate_count", 0)
        patch_n = debug_metadata.get("patch_count", 0)
        notes.append(f"- Fill modes: {dict(fm)}")
        notes.append(f"- Slot classes: {dict(sc)}")
        notes.append(f"- LLM-generate attempts: {llm}")
        notes.append(f"- Accepted patches: {patch_n}")
    else:
        notes.append("- No debug-run metadata supplied; rerun with `--debug-run` to populate.")
    notes.append("")

    # 7) Notes on visual fidelity
    notes.append("## Visual fidelity caveat")
    notes.append(
        "- This inspection is **IR-derived Markdown only** — no HWPX page "
        "layout, fonts, or spacing are verified."
    )
    notes.append(
        "- Visual SVG/PDF export is not currently available in this "
        "environment (rhwp binding unavailable; LibreOffice cannot read HWPX). "
        "See `docs/ARCHITECTURE.md` §Known Limitations."
    )
    notes.append("")

    return "\n".join(notes).rstrip() + "\n"


# ---------------------------------------------------------------------------
# Quality-check helpers
# ---------------------------------------------------------------------------

def _bullet_hierarchy_broken(before_ir: dict, after_ir: dict) -> list[tuple[str, str]]:
    """Find units whose preserved.prefix in before no longer appears cleanly in after."""
    findings: list[tuple[str, str]] = []
    before_by = {uid: u for uid, u, *_ in _iter_addressable(before_ir)}
    after_by = {uid: u for uid, u, *_ in _iter_addressable(after_ir)}
    for uid, b in before_by.items():
        prefix = ((b.get("preserved") or {}).get("prefix") or "").strip()
        if not prefix:
            continue
        a = after_by.get(uid)
        if a is None:
            continue
        at = _unit_text(a)
        # If the new text now begins with a DIFFERENT marker, flag it.
        if at and at[0] in _MARKER_CHARS and not at.startswith(prefix):
            findings.append((uid, f"prefix was '{prefix}', new text starts with '{at[0]}'"))
        # Duplicated markers (e.g. "- - item") are a simpler shape failure.
        if re.match(rf"^([{re.escape(_MARKER_CHARS)}])\s*\1", at):
            findings.append((uid, "duplicated markers at start of new text"))
    return findings


def _guidance_leak(before_ir: dict, after_ir: dict) -> list[str]:
    """Units where ※ appears in after's text but not in before's."""
    out: list[str] = []
    before_by = {uid: u for uid, u, *_ in _iter_addressable(before_ir)}
    after_by = {uid: u for uid, u, *_ in _iter_addressable(after_ir)}
    for uid, a in after_by.items():
        at = _unit_text(a)
        if "※" not in at:
            continue
        bt = _unit_text(before_by.get(uid, {}))
        if "※" not in bt:
            out.append(uid)
    return out


def _check_cells_filled(before_ir: dict, after_ir: dict) -> list[str]:
    """Cells classified as checklist in before that now carry text in after."""
    out: list[str] = []
    before_by = {uid: u for uid, u, *_ in _iter_addressable(before_ir)}
    after_by = {uid: u for uid, u, *_ in _iter_addressable(after_ir)}
    for uid, b in before_by.items():
        if b.get("slot_class") != "checklist_or_meta":
            continue
        a = after_by.get(uid)
        if a is None:
            continue
        if _unit_text(a) and _unit_text(a) != _unit_text(b):
            out.append(uid)
    return out


def _body_edit_coverage(before_ir: dict, after_ir: dict) -> tuple[int, int]:
    """Return (edited, total) count for detail_slot + heading_field units."""
    before_by = {uid: u for uid, u, *_ in _iter_addressable(before_ir)}
    after_by = {uid: u for uid, u, *_ in _iter_addressable(after_ir)}
    total = 0
    edited = 0
    for uid, b in before_by.items():
        if b.get("slot_class") not in ("detail_slot", "heading_field"):
            continue
        total += 1
        a = after_by.get(uid)
        if a is not None and _unit_text(a) != _unit_text(b):
            edited += 1
    return edited, total


def _patch_scope_mismatch(
    patches: list[dict],
    before_ir: dict,
    after_ir: dict,
) -> dict[str, list[str]]:
    """Compare accepted patch ids against actually-changed unit ids."""
    before_by = {uid: u for uid, u, *_ in _iter_addressable(before_ir)}
    after_by = {uid: u for uid, u, *_ in _iter_addressable(after_ir)}
    changed_ids = {
        uid for uid, b in before_by.items()
        if uid in after_by and _unit_text(after_by[uid]) != _unit_text(b)
    }
    patched_ids = {p.get("unit_id") for p in patches if p.get("unit_id")}
    return {
        "patched_but_unchanged": sorted(patched_ids - changed_ids),
        "changed_without_patch": sorted(changed_ids - patched_ids),
    }


# ---------------------------------------------------------------------------
# Utilities
# ---------------------------------------------------------------------------

def _count_units(ir: dict) -> int:
    n = 0
    for u in ir.get("units", []) or []:
        n += 1
        if u.get("$type") == "table":
            n += len(u.get("cells", []) or [])
    return n
