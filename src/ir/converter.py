"""HWPX → IR converter.

Primary loop: doc.get_children() — never read_text() (silently skips images).
"""

from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from src.hwpx_engine import HP, HwpxDocument
from src.hwpx_engine.hwpx_engine import detect_korean_doc_level
from src.ir.schema import (
    WRITABLE_FIELDS_MAP,
    IRDocument, IRHeading, IRImage, IRParagraph,
    IRPreservedHeading, IRPreservedImage, IRPreservedParagraph,
    IRPreservedTable, IRPreservedTableCell, IRTable, IRTableCell,
)

_HWPX_TO_CM = 2.54 / 7200
_HC = "{http://www.hancom.co.kr/hwpml/2011/core}"
_HEADING_STYLE_IDS = {"2": 1, "3": 2, "4": 3}

_SECTION_PATTERNS: list[tuple[re.Pattern, int]] = [
    (re.compile(r"^[ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩ]"), 1),
    (re.compile(r"^\d+-\d+\."), 3),
    (re.compile(r"^\d+\."), 2),
]
_NUMBERING_RE = re.compile(r"^([ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩ]|\d+-\d+\.|\d+\.)\s*")

# Paragraph-level heading patterns for Korean public-document forms.
# Applied in _paragraph() when the paragraph does not use a heading styleIDRef.
# Depth assignment matches common RFP/proposal section hierarchy.
#
# The list is intentionally narrow: each entry must correspond to a
# concrete Korean form-template heading shape that has been observed in
# real fixtures.  Generic catch-alls (e.g. "any short bare title line")
# are explicitly avoided to keep promotion deterministic.
_PARA_HEADING_PATTERNS: list[tuple[re.Pattern, int]] = [
    (re.compile(r"^\d+\."), 1),                              # "1. 상용화 대상"
    (re.compile(r"^[가나다라마바사아자차카타파하]\."), 2),   # "가. 요약"
    (re.compile(r"^\(\d+\)"), 3),                            # "(1) 제품명"
    (re.compile(r"^\([가나다라마바사아자차카타파하]\)"), 4), # "(가) 기술성숙도"
    # Document-prologue title that sits ABOVE the first numbered "1." —
    # exact-match only (whitespace tolerated) so unrelated titles are
    # never promoted by this rule.
    (re.compile(r"^사업계획서\s*요약문\s*$"), 1),            # "사업계획서 요약문"
    # Year-boundary anchors inside multi-year sections (e.g. inside
    # "다. 추진 계획" the body splits into "<1차연도>" / "<2차연도>").
    # Promoted to depth 3 so they sit as siblings of "(1)" under the
    # depth-2 parent — `(1)`'s parent resolution stays unchanged.
    (re.compile(r"^<\d+차연도>"), 3),                        # "<1차연도>"
]
_PARA_HEADING_PREFIX_RE = re.compile(
    r"^(\d+\.|[가나다라마바사아자차카타파하]\."
    r"|\(\d+\)|\([가나다라마바사아자차카타파하]\))\s*"
)

# Matches paragraphs whose entire text is one or more bare structural markers
# ("─", "○", "●", "·").  When the whole text IS the marker (no content follows),
# the converter stores the marker as preserved.prefix and sets text="" so that:
#   (a) _is_draftable() sees a blank slot and schedules it for drafting, and
#   (b) reconstruction prepends the marker to the LLM-generated value, producing
#       "- generated content" instead of discarding the marker.
_BARE_MARKER_RE = re.compile(r"^[-○●·]+$")

# Matches a trailing run composed only of marker characters (-, ○, ●, ·)
# and whitespace, where the run contains at least one marker character.
# Used by _cell_text to strip fragments like "   -○  -" that creep in when
# an HWPX table cell ends with empty or marker-only <hp:p> paragraphs
# (common in form templates where the author left placeholder bullets
# under a short instruction line).
_TRAILING_MARKER_NOISE_RE = re.compile(r"\s*[-○●·][-○●·\s]*$")

# Detects a standalone "목차" (Table of Contents) title paragraph.
# Matches "목차", "목 차", "목   차", etc. — possibly surrounded by whitespace.
# When found, the converter enters TOC mode and suppresses all subsequent
# heading-pattern and empty paragraphs until the block ends (empty separator).
_TOC_TITLE_RE = re.compile(r"^목\s*차\s*$")


def _hwpx_to_cm(v: int) -> float:
    return round(v * _HWPX_TO_CM, 2)


def _detect_section_pattern(text: str) -> tuple[Optional[int], str, str]:
    stripped = text.strip()
    for pattern, depth in _SECTION_PATTERNS:
        if pattern.match(stripped):
            m = _NUMBERING_RE.match(stripped)
            if m:
                return depth, m.group(1), stripped[m.end():]
            return depth, stripped[:1], stripped[1:].strip()
    return None, "", stripped


def _extract_para_style(child: ET.Element) -> tuple[str, str, str]:
    style_id = child.get("styleIDRef", "")
    para_pr = child.get("paraPrIDRef", "")
    runs = child.findall(f"{HP}run")
    char_pr = runs[0].get("charPrIDRef", "") if runs else ""
    return style_id, para_pr, char_pr


def _extract_para_prefix(raw: str, clean: str) -> str:
    if not clean:
        return raw
    idx = raw.find(clean)
    if idx > 0:
        return raw[:idx]
    stripped_raw = raw.strip()
    idx2 = stripped_raw.find(clean)
    if idx2 > 0:
        lead = len(raw) - len(raw.lstrip())
        return raw[:lead + idx2]
    return ""


def _strip_trailing_marker_noise(text: str) -> str:
    """Strip trailing marker-only fragments from table-cell text.

    Turns ``"○ … 이해할 수   -○  -"`` into ``"○ … 이해할 수"``.  Applies
    only when meaningful content (any alphanumeric or Korean character)
    survives the strip — a cell whose entire content is a bare marker is
    left alone so downstream classification/rendering can decide what it
    means.  Leading markers (e.g. the instruction ``○`` in ``"○ 명칭 작성"``)
    are never touched.
    """
    if not text:
        return text
    cleaned = _TRAILING_MARKER_NOISE_RE.sub("", text).rstrip()
    if cleaned and any(c.isalnum() for c in cleaned):
        return cleaned
    return text


def _hp_t_text(t: ET.Element) -> str:
    """Return the full visible text of an ``<hp:t>`` element.

    HWPX stores soft line breaks and other inline control markers as
    child elements of ``<hp:t>`` (e.g. ``<hp:lineBreak/>``).  In that
    shape, the tail text after a child element is real visible text —
    but ``t.text`` only exposes the string before the first child.
    Using ``itertext()`` walks the whole sub-tree and joins text + all
    descendant text + every child's ``.tail`` in document order, which
    is the visible reading order.
    """
    return "".join(t.itertext())


def _paragraph_text(para: ET.Element) -> str:
    """Full visible text of one top-level ``<hp:p>`` paragraph.

    Replaces ``HwpxDocument._get_para_text`` for the conversion path so
    that inline ``<hp:lineBreak/>`` / ``<hp:ctrlChar/>`` children inside
    an ``<hp:t>`` run do not truncate the paragraph's text.  The engine
    helper uses ``t.text`` only and loses the text stored as the
    lineBreak's ``.tail`` — this loop collects everything.
    """
    parts: list[str] = []
    for t in para.iter(f"{HP}t"):
        chunk = _hp_t_text(t)
        if chunk:
            parts.append(chunk)
    return "".join(parts)


def _cell_text(tc: ET.Element) -> str:
    sl = tc.find(f"{HP}subList")
    container = sl if sl is not None else tc
    parts = []
    for p in container.findall(f"{HP}p"):
        for t in p.iter(f"{HP}t"):
            text = _hp_t_text(t)
            if text:
                parts.append(text)
    return _strip_trailing_marker_noise("".join(parts).strip())


# Extracts the leading marker of a single paragraph inside a table cell —
# e.g. "○" from "○ (1차년도 주요목표) …" or "-" from "  - 주요내용1 : …".
# Only returns the first marker character; used to populate IR cell blocks'
# ``prefix`` field for inspection.
_CELL_BLOCK_PREFIX_RE = re.compile(r"^\s*([-○●·])(?:\s|$)")

# Matches a block whose visible text is ONLY marker characters plus
# whitespace (e.g. ``"-"``, ``"○"``, ``"- ○ -"``).  Used to drop trailing
# marker-only blocks that mirror the noise the paragraph-level cleanup
# already strips from the flat cell ``text``.
_MARKER_ONLY_BLOCK_RE = re.compile(r"^[-○●·\s]+$")

# Additive Stage-1 hint: when any cell text declares the table is about
# how-to-write rather than content (Korean form templates commonly put
# these labels in row 0 or col 0), emit an
# ``IRTable.meta["instruction_table_candidate"] = True`` hint.  The hint
# is metadata only — no routing / classification impact in this task.
_INSTRUCTION_TABLE_KEYWORDS_RE = re.compile(
    r"작성\s*요령|유의\s*사항|작성\s*방법|기재\s*요령|참고\s*사항"
)


def _cell_blocks(tc: ET.Element) -> list[dict]:
    """Extract the cell's internal paragraphs as structured blocks.

    Each returned entry corresponds to one ``<hp:p>`` inside the cell and
    carries:

      - ``order``: 0-based index in the cell
      - ``type``:  always ``"paragraph"`` today
      - ``text``:  the paragraph's joined run text (verbatim, stripped)
      - ``prefix``: a single marker character (``-``/``○``/``●``/``·``) if
        the paragraph visibly starts with one, else ``""``
      - ``style_id`` / ``para_pr``: for debugging parity with reconstruction

    Empty / whitespace-only paragraphs are skipped — HWPX often keeps
    trailing blank ``<hp:p>`` entries as padding and they carry no
    inspection value.  The concatenated ``text`` the classic ``_cell_text``
    helper returns stays the single source of truth for all downstream
    consumers; blocks are additive.
    """
    sl = tc.find(f"{HP}subList")
    container = sl if sl is not None else tc
    blocks: list[dict] = []
    order = 0
    for p in container.findall(f"{HP}p"):
        parts = []
        for t in p.iter(f"{HP}t"):
            chunk = _hp_t_text(t)
            if chunk:
                parts.append(chunk)
        text = "".join(parts).strip()
        if not text:
            continue
        m = _CELL_BLOCK_PREFIX_RE.match(text)
        prefix = m.group(1) if m else ""
        blocks.append({
            "order": order,
            "type": "paragraph",
            "text": text,
            "prefix": prefix,
            "style_id": p.get("styleIDRef", ""),
            "para_pr": p.get("paraPrIDRef", ""),
        })
        order += 1

    # Drop trailing blocks that carry only marker characters (e.g. lone
    # "-" or "○" paragraphs) when at least one meaningful block remains.
    # This mirrors the cell-level trailing-noise cleanup applied to the
    # flat ``text``; without it, ``blocks`` and ``text`` disagree.  If
    # every block is marker-only (unusual template shape) we preserve
    # them all to avoid silently destroying intent.
    meaningful_idx = [
        i for i, b in enumerate(blocks)
        if not _MARKER_ONLY_BLOCK_RE.match(b["text"])
    ]
    if meaningful_idx and meaningful_idx[-1] < len(blocks) - 1:
        blocks = blocks[: meaningful_idx[-1] + 1]
    return blocks


def _cell_style(tc: ET.Element) -> tuple[str, str, str]:
    sl = tc.find(f"{HP}subList")
    container = sl if sl is not None else tc
    p = container.find(f"{HP}p")
    if p is None:
        return "", "", ""
    run = p.find(f"{HP}run")
    return p.get("styleIDRef", ""), p.get("paraPrIDRef", ""), \
           (run.get("charPrIDRef", "") if run is not None else "")


def _build_style_registry(doc: HwpxDocument) -> dict:
    charPrs = {}
    for cid, info in doc.get_all_charpr().items():
        charPrs[cid] = {"pt": info.get("pt", 0.0), "bold": info.get("bold", False),
                        "font": info.get("font_name", "")}
    styles = {}
    if doc.header_root is not None:
        for elem in doc.header_root.iter():
            tag = elem.tag.split("}")[-1] if "}" in elem.tag else elem.tag
            if tag == "style":
                sid = elem.get("id", "")
                if sid:
                    styles[sid] = {"name": elem.get("name", ""),
                                   "paraPrIDRef": elem.get("paraPrIDRef", ""),
                                   "charPrIDRef": elem.get("charPrIDRef", "")}
    return {"charPrs": charPrs, "fonts": doc.get_font_map(), "styles": styles}


def _is_heading_table(tbl: ET.Element) -> bool:
    rows = tbl.findall(f"{HP}tr")
    if not rows or len(rows) > 2:
        return False
    cells = rows[0].findall(f"{HP}tc")
    if not cells:
        return False
    depth, _, _ = _detect_section_pattern(_cell_text(cells[0]))
    return depth is not None


class HwpxToIR:
    def convert(self, hwpx_path: str) -> dict:
        doc = HwpxDocument(hwpx_path)
        doc.open()
        style_registry = _build_style_registry(doc)
        units: list[Any] = []
        prev_level = "main"
        position = 0
        _toc_mode = False  # True while inside a "목차" title block

        for child_idx, child in enumerate(doc.get_children()):
            tbl_elem = child.find(f".//{HP}tbl")
            pic_elem = child.find(f".//{HP}pic")

            if tbl_elem is not None:
                # Tables always terminate TOC mode — a table cannot be a TOC entry.
                _toc_mode = False
                unit = self._table_or_heading(child_idx, position, child, tbl_elem, doc)
                if unit is not None:
                    units.append(unit)
                    position += 1
            elif pic_elem is not None:
                # Images also terminate TOC mode.
                _toc_mode = False
                units.append(self._image(child_idx, position, child, pic_elem, doc))
                position += 1
            else:
                raw = _paragraph_text(child)
                stripped = raw.strip()

                # --- TOC block detection ---
                # A "목차" title paragraph (e.g. "목   차") begins a TOC block.
                # All subsequent paragraphs (including heading-pattern ones) are
                # suppressed until an empty paragraph terminates the block.
                # This prevents TOC navigation entries from polluting the IR tree
                # and ChromaDB index with duplicates of real body headings.
                if not _toc_mode and _TOC_TITLE_RE.match(stripped):
                    _toc_mode = True
                    continue  # skip the "목차" title paragraph itself
                if _toc_mode:
                    if not stripped:
                        _toc_mode = False  # empty separator ends the TOC block
                    continue  # skip TOC entries and the terminating empty line

                style_id, para_pr, char_pr = _extract_para_style(child)
                if style_id in _HEADING_STYLE_IDS:
                    units.append(self._heading_para(child_idx, position, raw, style_id, para_pr, char_pr))
                    position += 1
                else:
                    unit, prev_level = self._paragraph(child_idx, position, raw, style_id, para_pr, char_pr, prev_level)
                    if unit is not None:
                        units.append(unit)
                        position += 1

        return IRDocument(
            source_file=Path(hwpx_path).name,
            created_at=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            summary="",
            external_context=None,
            style_registry=style_registry,
            units=units,
            writable_fields=WRITABLE_FIELDS_MAP["document"],
        ).to_dict()

    def convert_to_file(self, hwpx_path: str, output_path: str) -> None:
        with open(output_path, "w", encoding="utf-8") as f:
            json.dump(self.convert(hwpx_path), f, ensure_ascii=False, indent=2)

    def _heading_para(self, idx, pos, raw, style_id, para_pr, char_pr):
        depth = _HEADING_STYLE_IDS[style_id]
        text = raw.strip()
        _, numbering, title = _detect_section_pattern(text)
        numbering = numbering or ""
        title = title or text
        return IRHeading(id=f"h_{idx}", position=pos, depth=depth, numbering=numbering,
                         title=title, embedding_text=f"{numbering} {title}".strip(),
                         constraints={"max_chars": 60, "required": True},
                         preserved=IRPreservedHeading(style_id, para_pr, char_pr),
                         writable_fields=WRITABLE_FIELDS_MAP["heading"])

    def _paragraph(self, idx, pos, raw, style_id, para_pr, char_pr, prev_level):
        stripped = raw.strip()
        if not stripped:
            return None, prev_level
        # Detect Korean public-document numbering patterns as implicit headings.
        # Only checked when the paragraph did not already match a heading styleIDRef
        # (that path goes through _heading_para, not here).
        for pattern, depth in _PARA_HEADING_PATTERNS:
            if pattern.match(stripped):
                m = _PARA_HEADING_PREFIX_RE.match(stripped)
                if m:
                    numbering = m.group(1)
                    title = stripped[m.end():]
                else:
                    numbering = ""
                    title = stripped
                return IRHeading(
                    id=f"h_{idx}", position=pos, depth=depth, numbering=numbering,
                    title=title or stripped, embedding_text=stripped,
                    constraints={"max_chars": 60, "required": True},
                    preserved=IRPreservedHeading(style_id, para_pr, char_pr),
                    writable_fields=WRITABLE_FIELDS_MAP["heading"],
                ), prev_level
        # Bare structural marker slot: the whole text is a marker ("-", "○", etc.)
        # and there is no following content on the same paragraph.  Preserve the
        # marker as prefix so reconstruction writes "<marker> <generated value>"
        # rather than silently discarding it.  Set text="" so draftability sees
        # a blank slot.
        if _BARE_MARKER_RE.fullmatch(stripped):
            return IRParagraph(
                id=f"p_{idx}", position=pos, level="sub", text="",
                embedding_text="",
                constraints={"max_chars": None, "required": True},
                preserved=IRPreservedParagraph(style_id, para_pr, char_pr, stripped + " "),
                writable_fields=WRITABLE_FIELDS_MAP["paragraph"],
            ), prev_level
        level, clean = detect_korean_doc_level(stripped, prev_level)
        prefix = _extract_para_prefix(raw, clean)
        return IRParagraph(id=f"p_{idx}", position=pos, level=level, text=clean,
                           embedding_text=clean,
                           constraints={"max_chars": None, "required": True},
                           preserved=IRPreservedParagraph(style_id, para_pr, char_pr, prefix),
                           writable_fields=WRITABLE_FIELDS_MAP["paragraph"]), level

    def _table_or_heading(self, idx, pos, child, tbl, doc):
        if _is_heading_table(tbl):
            return self._table_as_heading(idx, pos, tbl, child)
        return self._table(idx, pos, tbl, doc)

    def _table_as_heading(self, idx, pos, tbl, child):
        rows = tbl.findall(f"{HP}tr")
        if not rows:
            return None
        cells = rows[0].findall(f"{HP}tc")
        if not cells:
            return None
        text = _cell_text(cells[0])
        depth, numbering, title = _detect_section_pattern(text)
        if depth is None:
            depth, numbering, title = 1, "", text
        style_id, para_pr, char_pr = _cell_style(cells[0])
        if not style_id:
            style_id, para_pr, char_pr = _extract_para_style(child)
        return IRHeading(id=f"h_{idx}", position=pos, depth=depth, numbering=numbering,
                         title=title, embedding_text=f"{numbering} {title}".strip(),
                         constraints={"max_chars": 60, "required": True},
                         preserved=IRPreservedHeading(style_id, para_pr, char_pr),
                         writable_fields=WRITABLE_FIELDS_MAP["heading"])

    def _table(self, idx, pos, tbl, doc):
        rows = tbl.findall(f"{HP}tr")
        if not rows:
            return None
        row_count = len(rows)
        col_count = max((len(r.findall(f"{HP}tc")) for r in rows), default=0)
        if col_count == 0:
            return None
        tbl_data = doc._extract_table_data(tbl)
        header_text = tbl_data.get("header_text", "").strip()
        sz_elem = tbl.find(f"{HP}sz")
        cells = []
        all_texts = []
        for r_idx, tr in enumerate(rows):
            for c_idx, tc in enumerate(tr.findall(f"{HP}tc")):
                text = _cell_text(tc)
                all_texts.append(text)
                blocks = _cell_blocks(tc)
                # Only store ``blocks`` when there is more than one paragraph
                # inside the cell — single-paragraph cells gain nothing from
                # the extra shape and keep the IR payload small.
                cell_blocks = blocks if len(blocks) > 1 else None
                span_elem = tc.find(f"{HP}cellSpan")
                col_span = int(span_elem.get("colSpan", "1")) if span_elem is not None else 1
                row_span = int(span_elem.get("rowSpan", "1")) if span_elem is not None else 1
                style_id, para_pr, char_pr = _cell_style(tc)
                cells.append(IRTableCell(
                    id=f"tc_{idx}_{r_idx}_{c_idx}", table_id=f"t_{idx}",
                    row=r_idx, col=c_idx, is_header=(r_idx == 0), text=text,
                    embedding_text=text, constraints={"max_chars": None, "required": True},
                    preserved=IRPreservedTableCell(col_span, row_span, style_id, para_pr, char_pr,
                                                   tc.get("borderFillIDRef", "")),
                    writable_fields=WRITABLE_FIELDS_MAP["table_cell"],
                    blocks=cell_blocks))
        table_meta: dict | None = None
        if any(
            t and _INSTRUCTION_TABLE_KEYWORDS_RE.search(t) for t in all_texts
        ):
            table_meta = {"instruction_table_candidate": True}
        return IRTable(
            id=f"t_{idx}", position=pos, caption=header_text or None,
            row_count=row_count, col_count=col_count,
            embedding_text=" | ".join(t for t in all_texts if t),
            cells=cells,
            preserved=IRPreservedTable(idx, tbl.get("borderFillIDRef", ""),
                                       int(sz_elem.get("width", "0")) if sz_elem is not None else 0),
            meta=table_meta,
        )

    def _image(self, idx, pos, child, pic, doc):
        img_elem = pic.find(f".//{_HC}img")
        bin_ref = img_elem.get("binaryItemIDRef", "") if img_elem is not None else ""
        binary_item_id = ""
        img_format = ""
        for zname in doc.zfiles:
            if zname.startswith("BinData/") and bin_ref in zname:
                binary_item_id = zname
                img_format = zname.rsplit(".", 1)[-1].lower() if "." in zname else "bin"
                break
        sz_elem = pic.find(f"{HP}sz")
        w_hwpx = int(sz_elem.get("width", "0")) if sz_elem is not None else 0
        h_hwpx = int(sz_elem.get("height", "0")) if sz_elem is not None else 0
        w_cm = _hwpx_to_cm(w_hwpx) if w_hwpx and img_format not in ("wmf", "emf") else None
        h_cm = _hwpx_to_cm(h_hwpx) if h_hwpx and img_format not in ("wmf", "emf") else None
        ctx_b = doc._get_context_text(idx, -1, 2)
        ctx_a = doc._get_context_text(idx, +1, 2)
        dim = f" {w_cm}x{h_cm}cm" if w_cm and h_cm else ""
        return IRImage(id=f"img_{idx}", position=pos, format=img_format,
                       width_cm=w_cm, height_cm=h_cm,
                       context_before=ctx_b, context_after=ctx_a,
                       embedding_text=f"[이미지: {img_format}{dim}] 앞: {ctx_b} 뒤: {ctx_a}".strip(),
                       preserved=IRPreservedImage(binary_item_id, w_hwpx, h_hwpx, idx))
