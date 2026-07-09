"""IR → HTML preview renderer.

Renders the AIDA Intermediate Representation as a compact HTML fragment for
human review.  This is **not** a full-fidelity HWP/HWPX renderer — it is a
review surface for inspecting document structure, slot status, and changes.

Supported structures:
  - headings (depth 1–4)
  - paragraphs (including preserved markers)
  - simple tables (row-major; cell content shown as text)
  - slot-mode visual tagging (direct_fill / template_fill / llm_generate /
    author_manual / skip)
  - inline word-level before/after diff for changed units

Output HTML uses stable ``aida-preview-*`` class names so the frontend can
style it without knowing the semantic structure of the IR.
"""

from __future__ import annotations

import difflib
import html as _html
from typing import Iterable


# ---------------------------------------------------------------------------
# Low-level helpers
# ---------------------------------------------------------------------------

def _esc(text: str) -> str:
    """HTML-escape a string."""
    if text is None:
        return ""
    return _html.escape(str(text), quote=True)


def _class_for_fill_mode(fill_mode: str) -> str:
    """Stable CSS class suffix for a fill mode ('' if unknown)."""
    if not fill_mode:
        return ""
    return f"aida-fill-{_esc(fill_mode)}"


def _collect_patches(patches: Iterable[dict] | None) -> dict[str, dict]:
    """Index a list of patch dicts by unit_id for fast overlay lookup."""
    if not patches:
        return {}
    by_id: dict[str, dict] = {}
    for p in patches:
        if not isinstance(p, dict):
            continue
        uid = p.get("unit_id") or (p.get("target") or {}).get("unit_id", "")
        if uid:
            by_id[uid] = p
    return by_id


# ---------------------------------------------------------------------------
# Text diff
# ---------------------------------------------------------------------------

def render_text_diff_html(before: str, after: str) -> str:
    """Render a word-level before/after diff as inline HTML.

    Uses ``difflib.SequenceMatcher`` on whitespace-split tokens.  Returns a
    fragment with ``<del>`` and ``<ins>`` tags for removed/added chunks, and
    plain text for unchanged ones.  Multi-line inputs are preserved via
    ``<br>`` between lines.

    If *before* is empty, everything in *after* is rendered as insertion; if
    *after* is empty, *before* is rendered as deletion.
    """
    if not before and not after:
        return ""
    if not before:
        return f'<ins class="aida-preview-ins">{_esc(after)}</ins>'
    if not after:
        return f'<del class="aida-preview-del">{_esc(before)}</del>'

    before_words = before.split()
    after_words = after.split()
    matcher = difflib.SequenceMatcher(a=before_words, b=after_words, autojunk=False)
    parts: list[str] = []
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            parts.append(_esc(" ".join(before_words[i1:i2])))
        elif tag == "delete":
            parts.append(
                f'<del class="aida-preview-del">{_esc(" ".join(before_words[i1:i2]))}</del>'
            )
        elif tag == "insert":
            parts.append(
                f'<ins class="aida-preview-ins">{_esc(" ".join(after_words[j1:j2]))}</ins>'
            )
        elif tag == "replace":
            parts.append(
                f'<del class="aida-preview-del">{_esc(" ".join(before_words[i1:i2]))}</del>'
            )
            parts.append(
                f'<ins class="aida-preview-ins">{_esc(" ".join(after_words[j1:j2]))}</ins>'
            )
    return " ".join(p for p in parts if p)


# ---------------------------------------------------------------------------
# Unit renderers
# ---------------------------------------------------------------------------

def _render_heading(unit: dict, patch_value: str | None, fill_mode: str) -> str:
    depth = max(1, min(6, int(unit.get("depth", 1))))
    numbering = (unit.get("numbering") or "").strip()
    title = patch_value if patch_value is not None else (unit.get("title") or "")
    label = f"{numbering} {title}".strip() if numbering else title
    uid = _esc(unit.get("id", ""))
    fm_class = _class_for_fill_mode(fill_mode)
    changed_class = "aida-preview-changed" if patch_value is not None else ""
    classes = " ".join(
        c for c in [
            "aida-preview-heading",
            f"aida-preview-depth-{depth}",
            fm_class,
            changed_class,
        ] if c
    )
    before = unit.get("title") or ""
    inner: str
    if patch_value is not None and patch_value != before:
        inner = render_text_diff_html(
            (numbering + " " + before).strip() if numbering else before,
            label,
        )
    else:
        inner = _esc(label) if label else "<em>(빈 제목)</em>"
    return (
        f'<h{depth} class="{classes}" data-unit-id="{uid}">'
        f'{inner}</h{depth}>'
    )


def _render_paragraph(unit: dict, patch_value: str | None, fill_mode: str) -> str:
    uid = _esc(unit.get("id", ""))
    preserved = unit.get("preserved") or {}
    prefix = (preserved.get("prefix") or "").strip()
    before = unit.get("text") or ""
    after = patch_value if patch_value is not None else before
    rendered_before = f"{prefix} {before}".strip() if prefix else before
    rendered_after = f"{prefix} {after}".strip() if prefix else after

    fm_class = _class_for_fill_mode(fill_mode)
    changed_class = "aida-preview-changed" if (
        patch_value is not None and patch_value != before
    ) else ""
    classes = " ".join(
        c for c in ["aida-preview-paragraph", fm_class, changed_class] if c
    )

    if patch_value is not None and patch_value != before:
        body = render_text_diff_html(rendered_before, rendered_after)
    else:
        body = _esc(rendered_after) if rendered_after else "<em>(빈 단락)</em>"
    return f'<p class="{classes}" data-unit-id="{uid}">{body}</p>'


def _render_cell(
    cell: dict,
    patches_by_unit_id: dict[str, dict],
) -> tuple[str, str]:
    """Return (tag, html) for a table cell.

    ``tag`` is 'th' for header cells, 'td' otherwise.  Choice is based on
    ``cell.is_header`` when set; otherwise falls back to row 0.
    """
    uid = cell.get("id", "")
    patch = patches_by_unit_id.get(uid)
    patch_value = patch.get("value") if patch else None
    fill_mode = (patch or {}).get("fill_mode", "")

    before = cell.get("text") or ""
    after = patch_value if patch_value is not None else before

    if cell.get("is_header") or cell.get("row", -1) == 0:
        tag = "th"
    else:
        tag = "td"

    fm_class = _class_for_fill_mode(fill_mode)
    changed_class = "aida-preview-changed" if (
        patch_value is not None and patch_value != before
    ) else ""
    classes = " ".join(
        c for c in ["aida-preview-cell", fm_class, changed_class] if c
    )

    if patch_value is not None and patch_value != before:
        body = render_text_diff_html(before, after)
    else:
        body = _esc(after) if after else "<em>(빈 칸)</em>"
    return tag, (
        f'<{tag} class="{classes}" data-unit-id="{_esc(uid)}">'
        f'{body}</{tag}>'
    )


def _render_table(unit: dict, patches_by_unit_id: dict[str, dict]) -> str:
    row_count = int(unit.get("row_count", 0))
    col_count = int(unit.get("col_count", 0))
    cells = unit.get("cells") or []

    if not cells:
        return ""

    # Build a row/col → cell map.  Cells missing from the grid render as empty.
    by_rc: dict[tuple[int, int], dict] = {}
    max_row = row_count - 1 if row_count else 0
    max_col = col_count - 1 if col_count else 0
    for c in cells:
        r = int(c.get("row", 0))
        cc = int(c.get("col", 0))
        by_rc[(r, cc)] = c
        if r > max_row:
            max_row = r
        if cc > max_col:
            max_col = cc

    rows_html: list[str] = []
    for r in range(max_row + 1):
        row_parts: list[str] = []
        for c in range(max_col + 1):
            cell = by_rc.get((r, c))
            if cell is None:
                row_parts.append('<td class="aida-preview-cell aida-preview-empty"></td>')
            else:
                _, cell_html = _render_cell(cell, patches_by_unit_id)
                row_parts.append(cell_html)
        rows_html.append(f"<tr>{''.join(row_parts)}</tr>")

    uid = _esc(unit.get("id", ""))
    return (
        f'<table class="aida-preview-table" data-unit-id="{uid}">'
        f'{"".join(rows_html)}</table>'
    )


def render_unit_html(
    unit: dict,
    *,
    patch_value: str | None = None,
    fill_mode: str = "",
    patches_by_unit_id: dict[str, dict] | None = None,
) -> str:
    """Render a single IR unit as an HTML fragment.

    For table units, individual cell patches are looked up via
    ``patches_by_unit_id``.  For paragraph/heading units, ``patch_value`` and
    ``fill_mode`` are used directly.
    """
    utype = unit.get("$type", "")
    if utype == "heading":
        return _render_heading(unit, patch_value, fill_mode)
    if utype == "paragraph":
        return _render_paragraph(unit, patch_value, fill_mode)
    if utype == "table":
        return _render_table(unit, patches_by_unit_id or {})
    return ""


# ---------------------------------------------------------------------------
# Document / section renderer
# ---------------------------------------------------------------------------

def _section_unit_ids(ir: dict, section_id: str) -> set[str]:
    """Return the set of unit IDs belonging to a section (heading + body).

    A section consists of the target heading and all units between it and
    the next heading of equal-or-shallower depth.
    """
    units = ir.get("units", [])
    target: dict | None = None
    target_idx = -1
    for i, u in enumerate(units):
        if u.get("$type") == "heading" and u.get("id") == section_id:
            target = u
            target_idx = i
            break
    if target is None:
        return set()

    target_depth = int(target.get("depth", 1))
    ids = {target["id"]}
    for u in units[target_idx + 1:]:
        if u.get("$type") == "heading" and int(u.get("depth", 1)) <= target_depth:
            break
        ids.add(u.get("id", ""))
    return ids


def render_document_html(
    ir: dict,
    *,
    patches: Iterable[dict] | None = None,
    section_id: str | None = None,
) -> str:
    """Render the whole document (or one section) as HTML.

    Args:
        ir:         IR dict (as produced by ``HwpxToIR``).
        patches:    Iterable of patch dicts (each has ``unit_id`` / ``value``
                    / optional ``fill_mode``) to overlay onto the IR.
        section_id: Optional heading id to restrict output to that section.

    Returns:
        HTML fragment (no ``<html>``/``<body>`` wrapper).
    """
    patches_by_id = _collect_patches(patches)
    units = ir.get("units", [])
    scoped_ids: set[str] | None = (
        _section_unit_ids(ir, section_id) if section_id else None
    )

    parts: list[str] = ['<div class="aida-preview">']
    for u in units:
        uid = u.get("id", "")
        if scoped_ids is not None and uid not in scoped_ids:
            continue
        utype = u.get("$type", "")
        if utype not in ("heading", "paragraph", "table"):
            continue
        if utype == "table":
            parts.append(_render_table(u, patches_by_id))
            continue

        patch = patches_by_id.get(uid)
        patch_value = patch.get("value") if patch else None
        fill_mode = (patch or {}).get("fill_mode", "")

        if utype == "paragraph":
            parts.append(_render_paragraph(u, patch_value, fill_mode))
        elif utype == "heading":
            parts.append(_render_heading(u, patch_value, fill_mode))
    parts.append("</div>")
    return "".join(parts)
