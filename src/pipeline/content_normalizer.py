"""Content normalization for structure-preserving rendering (Stage E).

Transforms LLM-generated draft values into a structure-aware form
before reconstruction writes them back into HWPX.

Key transforms:
- Strip duplicate structural markers (``- -`` → ``-``)
- Preserve multi-line child structures (``- item1\\n- item2``)
- Strip leading markers when the unit has a preserved prefix
- Strip leading heading numbering
- Split overly long single-line content into child marker items

The normalizer replaces ``_clean_draft_value()`` in ``editor.py``.
"""

from __future__ import annotations

import re

# Structural marker characters
_MARKER_CHARS = set("-○●·")
_MARKER_PREFIX_RE = re.compile(r"^[-○●·]\s*")
_DUPLICATE_MARKER_RE = re.compile(r"^([-○●·])\s*\1")


def normalize_draft_value(value: str, unit: dict) -> str:
    """Normalize a single LLM-generated value for a draftable slot.

    Args:
        value: Raw LLM output (the ``"value"`` field from the JSON response).
        unit:  The IR unit dict being filled.

    Returns:
        Cleaned value ready for EditPatch creation.  Multi-line structure
        is preserved (lines separated by ``\\n``).
    """
    if not value:
        return ""

    utype = unit.get("$type", "")
    preserved = unit.get("preserved", {})
    prefix = (preserved.get("prefix") or "").strip()

    # ── 1. Strip leading markers that duplicate the preserved prefix ──
    # Also strip for headings — heading slots semantically never carry a
    # bullet marker, but `preserved.prefix` is empty on heading_field units,
    # so an LLM-emitted "- 사업 개요" / "○ 사업 개요" would otherwise survive.
    if prefix or utype == "heading":
        value = _strip_leading_markers(value)

    # ��─ 2. Strip leading heading numbering ──
    if utype == "heading":
        numbering = (unit.get("numbering") or "").strip()
        if numbering:
            stripped = value.lstrip()
            if stripped.startswith(numbering):
                value = stripped[len(numbering):].lstrip()

    # ── 3. Handle multi-line content ──
    if "\n" in value:
        value = _normalize_multiline(value, prefix)

    # ── 4. Prevent duplicate markers at the start ──
    value = _fix_duplicate_markers(value)

    return value.strip()


def _strip_leading_markers(value: str) -> str:
    """Strip leading marker characters from value."""
    cleaned = value.lstrip()
    while cleaned and cleaned[0] in _MARKER_CHARS:
        cleaned = cleaned[1:].lstrip()
    return cleaned


def _normalize_multiline(value: str, prefix: str) -> str:
    """Normalize multi-line LLM output.

    For marker-prefix units (single-entry slots like ``- item``):
    - Strip markers from each line
    - Keep only meaningful lines
    - Collapse to first line (each slot is one entry)

    For non-prefix units (detail cells, paragraphs):
    - Preserve multi-line structure
    - Clean duplicate markers per line
    - Join with newlines
    """
    lines = [ln.strip() for ln in value.split("\n") if ln.strip()]
    if not lines:
        return value.strip()

    if prefix:
        # Marker-prefix unit: one entry per slot, take first meaningful line
        cleaned_lines: list[str] = []
        for line in lines:
            cl = _strip_leading_markers(line)
            if cl:
                cleaned_lines.append(cl)
        return cleaned_lines[0] if cleaned_lines else lines[0]

    # Non-prefix unit: preserve multi-line, clean each line
    result_lines: list[str] = []
    for line in lines:
        line = _fix_duplicate_markers(line)
        result_lines.append(line)
    return "\n".join(result_lines)


def _fix_duplicate_markers(text: str) -> str:
    """Fix duplicate leading markers such as ``- -`` → ``-`` or ``○ ○ ○`` → ``○``.

    Loops so that runs of three or more markers collapse fully (e.g.
    ``"- - - item"`` → ``"- item"``).  Bails out on the first iteration
    that makes no progress so the function always terminates.
    """
    while True:
        m = _DUPLICATE_MARKER_RE.match(text)
        if not m:
            return text
        new_text = m.group(1) + " " + text[m.end():].lstrip()
        if new_text == text:
            return text
        text = new_text


def split_for_cell_lines(value: str) -> list[str]:
    """Split a value into separate lines for multi-paragraph cell rendering.

    Returns a list of lines.  Each line becomes a separate ``<hp:p>``
    element when written by ``set_cell_text_multiline()``.

    Single-line values return a one-element list.
    """
    if "\n" not in value:
        return [value]
    return [ln for ln in value.split("\n") if ln.strip()]
