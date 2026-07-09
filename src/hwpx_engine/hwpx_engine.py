"""Core HWPX XML manipulation engine.

Handles all low-level operations on hwpx files:
- Reading/writing hwpx archives (ZIP of XML)
- Navigating table cells (tc > subList > p structure)
- Setting cell text while preserving styles
- Cloning paragraphs with correct styles
- Removing linesegarray for auto-recalculation
- Inserting images (BinData + header + section + manifest)
"""

import copy
import os
import re
import struct
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Optional

# hwpx XML namespaces
HP = '{http://www.hancom.co.kr/hwpml/2011/paragraph}'
HS = '{http://www.hancom.co.kr/hwpml/2011/section}'
HC = '{http://www.hancom.co.kr/hwpml/2011/core}'
HA = '{http://www.hancom.co.kr/hwpml/2011/anchorObject}'
HML = '{http://www.hancom.co.kr/hwpml/2011/head}'

# Register namespaces to preserve them during serialization
_NS_MAP = [
    ('hp', 'http://www.hancom.co.kr/hwpml/2011/paragraph'),
    ('hs', 'http://www.hancom.co.kr/hwpml/2011/section'),
    ('hc', 'http://www.hancom.co.kr/hwpml/2011/core'),
    ('ha', 'http://www.hancom.co.kr/hwpml/2011/anchorObject'),
    ('hp10', 'http://www.hancom.co.kr/hwpml/2016/paragraph'),
    ('hml', 'http://www.hancom.co.kr/hwpml/2011/head'),
]

for _prefix, _uri in _NS_MAP:
    ET.register_namespace(_prefix, _uri)


# -- Korean government document hierarchy detection --

# Patterns ordered by priority
_KR_MAIN_NUM = re.compile(r'^(\d+)\)\s*')           # 1), 2), 3)
_KR_SUB_GA = re.compile(r'^([가-힣])\.\s*')           # 가., 나., 다., 라., 마.
_KR_SUB_PAREN = re.compile(r'^\((\d+)\)\s*')          # (1), (2), (3)
_KR_SUB_ORDINAL = re.compile(r'^(첫째|둘째|셋째|넷째|다섯째)[,.]?\s*')  # 첫째, 둘째
_KR_DETAIL_BULLET = re.compile(r'^[·•]\s*')            # ·, •


def detect_korean_doc_level(text: str, prev_level: str = 'main') -> tuple:
    """Detect hierarchy level from Korean government document numbering.

    Args:
        text: Raw paragraph text.
        prev_level: Level of the previous paragraph ('main', 'sub', 'detail').

    Returns:
        (level, clean_text) where level is 'main', 'sub', or 'detail',
        and clean_text has numbering prefixes removed.

    Korean government document hierarchy:
        main (ㅇ): 1), 2), 3) or unnumbered topic sentences
        sub  (-):  가., 나., 다. / (1), (2), (3) / 첫째, 둘째
        detail (*): bullets (·, *) or plain text under sub-level
    """
    stripped = text.strip()
    if not stripped:
        return ('main', stripped)

    # 1) 아라비아 숫자 + 닫는 괄호: 1), 2), 3) → main
    m = _KR_MAIN_NUM.match(stripped)
    if m:
        return ('main', stripped[m.end():].strip())

    # 가., 나., 다., 라., 마. → sub
    _GA_SET = set('가나다라마바사아자차카타파하')
    m = _KR_SUB_GA.match(stripped)
    if m and m.group(1) in _GA_SET:
        return ('sub', stripped[m.end():].strip())

    # (1), (2), (3) → sub
    m = _KR_SUB_PAREN.match(stripped)
    if m:
        return ('sub', stripped[m.end():].strip())

    # 첫째, 둘째 → sub (접두어 유지)
    m = _KR_SUB_ORDINAL.match(stripped)
    if m:
        return ('sub', stripped)

    # 명시적 - 접두어 → sub
    if stripped.startswith('- ') or stripped.startswith('- '):
        return ('sub', stripped[2:].strip())

    # · 또는 * 접두어 → detail
    m = _KR_DETAIL_BULLET.match(stripped)
    if m:
        return ('detail', stripped[m.end():].strip())
    if stripped.startswith('* '):
        return ('detail', stripped[2:].strip())

    # 컨텍스트 기반: 이전이 sub이면 일반 문장은 detail
    if prev_level == 'sub':
        return ('detail', stripped)
    if prev_level == 'detail':
        return ('detail', stripped)

    return ('main', stripped)


class HwpxDocument:
    """Represents an opened hwpx document for manipulation."""

    def __init__(self, path: str):
        self.path = path
        self.zfiles: dict[str, bytes] = {}
        self.section_root: Optional[ET.Element] = None
        self.header_root: Optional[ET.Element] = None
        self._charpr_cache: dict[str, dict] = {}
        self._font_cache: dict[str, str] = {}
        # Multi-section support: all section roots and their global child offsets.
        self._section_roots: list[ET.Element] = []
        self._section_offsets: list[int] = []

    def open(self):
        """Read hwpx file into memory."""
        with zipfile.ZipFile(self.path, 'r') as zf:
            self.zfiles = {n: zf.read(n) for n in zf.namelist()}

        # Discover and load all section XML files in numeric order.
        section_names = sorted(
            (n for n in self.zfiles if re.match(r'Contents/section\d+\.xml$', n)),
            key=lambda n: int(re.search(r'(\d+)', Path(n).stem).group(1)),
        )
        if not section_names:
            section_names = ['Contents/section0.xml']

        self._section_roots = []
        self._section_offsets = []
        offset = 0
        for name in section_names:
            root = ET.fromstring(self.zfiles[name].decode('utf-8'))
            self._section_offsets.append(offset)
            self._section_roots.append(root)
            offset += len(root)

        # Keep section_root as alias for section0 — used by many insert/remove
        # methods that only operate on the first section.
        self.section_root = self._section_roots[0] if self._section_roots else None

        if 'Contents/header.xml' in self.zfiles:
            self.header_root = ET.fromstring(
                self.zfiles['Contents/header.xml'].decode('utf-8')
            )
            self._build_style_cache()

    # -- Style cache --

    def _build_style_cache(self):
        """Build charPrIDRef -> style info cache from header.xml."""
        if self.header_root is None:
            return

        # Font ID -> name
        for elem in self.header_root.iter():
            tag = elem.tag.split('}')[-1] if '}' in elem.tag else elem.tag
            if tag == 'font':
                fid = elem.get('id')
                face = elem.get('face')
                if fid and face:
                    self._font_cache[fid] = face

        # CharPr definitions
        for elem in self.header_root.iter():
            tag = elem.tag.split('}')[-1] if '}' in elem.tag else elem.tag
            if tag == 'charPr':
                cid = elem.get('id')
                if not cid:
                    continue
                height = elem.get('height', '0')
                bold = any(
                    c.tag.split('}')[-1] == 'bold'
                    for c in elem
                )
                fontref_hangul = '?'
                for child in elem:
                    if child.tag.split('}')[-1] == 'fontRef':
                        fontref_hangul = child.get('hangul', '?')
                        break

                self._charpr_cache[cid] = {
                    'height': int(height),
                    'pt': round(int(height) / 100, 1),
                    'bold': bold,
                    'font_id': fontref_hangul,
                    'font_name': self._font_cache.get(fontref_hangul, '?'),
                }

    def get_charpr_info(self, charpr_id: str) -> dict:
        """Get style info for a charPrIDRef value."""
        return self._charpr_cache.get(charpr_id, {})

    def get_all_charpr(self) -> dict[str, dict]:
        """Get all charPr definitions."""
        return dict(self._charpr_cache)

    def get_font_map(self) -> dict[str, str]:
        """Get font ID -> name mapping."""
        return dict(self._font_cache)

    # -- Children / table helpers --

    def get_children(self) -> list[ET.Element]:
        """Get all direct children across all sections (paragraphs and table containers).

        The returned list is ordered by section then by document position within
        each section.  The position of child ``i`` in this list corresponds to
        the global child index embedded in IR unit IDs (``p_i``, ``h_i``, etc.).
        """
        result: list[ET.Element] = []
        for root in self._section_roots:
            result.extend(root)
        return result

    def _resolve_global_idx(self, global_idx: int) -> tuple[int, int]:
        """Map a global child index to ``(section_index, local_index)``."""
        for sec_idx in range(len(self._section_offsets) - 1, -1, -1):
            if global_idx >= self._section_offsets[sec_idx]:
                local_idx = global_idx - self._section_offsets[sec_idx]
                return sec_idx, local_idx
        raise IndexError(f"Global child index {global_idx} is out of range.")

    def set_global_child(self, global_idx: int, new_elem: ET.Element) -> None:
        """Replace the child at *global_idx* with *new_elem* in the correct section."""
        sec_idx, local_idx = self._resolve_global_idx(global_idx)
        self._section_roots[sec_idx][local_idx] = new_elem

    def get_tables(self) -> list[tuple[int, ET.Element]]:
        """Get all tables with their child index."""
        result = []
        for i, child in enumerate(self.section_root):
            tbl = child.find(f'.//{HP}tbl')
            if tbl is not None:
                result.append((i, tbl))
        return result

    def find_table_by_header(self, header_text: str, tables=None) -> tuple[int, Optional[ET.Element]]:
        """Find a table by text in its first row."""
        if tables is None:
            tables = self.get_tables()
        for idx, (pi, tbl) in enumerate(tables):
            rows = list(tbl.findall(f'{HP}tr'))
            if rows:
                texts = [t.text for t in rows[0].iter(f'{HP}t') if t.text]
                first = ''.join(texts)
                if header_text in first:
                    return idx, tbl
        return -1, None

    def find_para_by_text(self, search_text: str, start: int = 0) -> int:
        """Find paragraph index containing search_text."""
        children = list(self.section_root)
        for i in range(start, len(children)):
            for t in children[i].iter(f'{HP}t'):
                if t.text and search_text in t.text:
                    return i
        return -1

    def find_placeholder_paras(self, after_idx: int, max_look: int = 10) -> list[int]:
        """Find placeholder paragraphs (ㅇ, -, *) after given index."""
        children = list(self.section_root)
        result = []
        for i in range(after_idx + 1, min(after_idx + max_look, len(children))):
            child = children[i]
            if child.find(f'.//{HP}tbl') is not None:
                break
            texts = [t.text for t in child.iter(f'{HP}t') if t.text]
            text = ''.join(texts).strip()
            if (text in ['ㅇ', 'ㅇ ', '-', '- ', '*', '* ', '']
                    or text.startswith('ㅇ ') or text.startswith('- ')
                    or text.startswith('* ')):
                result.append(i)
        return result

    # -- Cell operations --

    @staticmethod
    def get_cell(tbl: ET.Element, r: int, c: int) -> Optional[ET.Element]:
        """Get table cell at row r, col c."""
        rows = list(tbl.findall(f'{HP}tr'))
        if r < len(rows):
            cells = list(rows[r].findall(f'{HP}tc'))
            if c < len(cells):
                return cells[c]
        return None

    @staticmethod
    def set_cell_text(cell: ET.Element, text: str) -> bool:
        """Replace ALL text in a cell. Handles tc > subList > p structure."""
        subList = cell.find(f'{HP}subList')
        container = subList if subList is not None else cell

        paras = list(container.findall(f'{HP}p'))
        if not paras:
            return False

        first_para = paras[0]
        runs = list(first_para.findall(f'{HP}run'))
        if runs:
            t_elems = list(runs[0].findall(f'{HP}t'))
            if t_elems:
                t_elems[0].text = str(text)
                for t in t_elems[1:]:
                    runs[0].remove(t)
            else:
                t = ET.SubElement(runs[0], f'{HP}t')
                t.text = str(text)
            for run in runs[1:]:
                first_para.remove(run)
        else:
            for p in paras[1:]:
                r = p.find(f'{HP}run')
                if r is not None:
                    new_run = copy.deepcopy(r)
                    t_elems = list(new_run.findall(f'{HP}t'))
                    if t_elems:
                        t_elems[0].text = str(text)
                        for t in t_elems[1:]:
                            new_run.remove(t)
                    first_para.append(new_run)
                    break

        for p in paras[1:]:
            container.remove(p)

        # Remove linesegarray for auto-recalculation
        for lsa in first_para.findall(f'{HP}linesegarray'):
            first_para.remove(lsa)

        return True

    @staticmethod
    def set_cell_text_multiline(cell: ET.Element, lines: list[str]) -> bool:
        """Write multiple lines as separate ``<hp:p>`` elements in a cell.

        Each line becomes its own paragraph, preserving visible line breaks
        in Hangul/HWPX rendering (which ignores ``\\n`` inside a single
        ``<hp:t>`` element).

        Args:
            cell:  The ``<hp:tc>`` element.
            lines: List of text strings, one per paragraph.

        Returns:
            True on success, False if the cell has no paragraph template.
        """
        if not lines:
            return False
        if len(lines) == 1:
            return HwpxDocument.set_cell_text(cell, lines[0])

        subList = cell.find(f'{HP}subList')
        container = subList if subList is not None else cell

        paras = list(container.findall(f'{HP}p'))
        if not paras:
            return False

        template_para = paras[0]

        # Remove all existing paragraphs
        for p in paras:
            container.remove(p)

        # Create one paragraph per line using the template
        for line_text in lines:
            new_p = copy.deepcopy(template_para)
            for lsa in new_p.findall(f'{HP}linesegarray'):
                new_p.remove(lsa)
            runs = list(new_p.findall(f'{HP}run'))
            if runs:
                t_elems = list(runs[0].findall(f'{HP}t'))
                if t_elems:
                    t_elems[0].text = str(line_text)
                    for t in t_elems[1:]:
                        runs[0].remove(t)
                else:
                    t = ET.SubElement(runs[0], f'{HP}t')
                    t.text = str(line_text)
                for run in runs[1:]:
                    new_p.remove(run)
            container.append(new_p)

        return True

    def fill_cell(self, tbl: ET.Element, r: int, c: int, text: str) -> bool:
        """Fill a table cell at (r, c) with text."""
        cell = self.get_cell(tbl, r, c)
        if cell is not None:
            return self.set_cell_text(cell, text)
        return False

    @staticmethod
    def set_cell_text_blocks(cell: ET.Element, lines: list[str]) -> bool:
        """Write *lines* into a cell, preserving per-paragraph block structure.

        Replaces the text of each existing ``<hp:p>`` paragraph in document
        order, retaining that paragraph's ``paraPrIDRef`` / ``styleIDRef``
        and its first ``<hp:run>``'s ``charPrIDRef``.  This is the
        structure-preserving counterpart to ``set_cell_text`` /
        ``set_cell_text_multiline``: instead of deleting paragraphs after
        the first (``set_cell_text``) or cloning the first as a uniform
        template (``set_cell_text_multiline``), it writes line-by-line
        into the existing block layout.

        Layout rules:
          - ``len(lines) == len(paras)`` — write each line into ``paras[i]``
            in place; per-paragraph styles preserved verbatim.
          - ``len(lines) < len(paras)`` — write into ``paras[:N]``, then
            EMPTY each ``paras[N:]`` (set its first ``<hp:t>`` to ``""``).
            Original ``paraPrIDRef`` and surrounding XML on the empty
            paragraphs is retained, so the cell preserves its visual
            height.
          - ``len(lines) > len(paras)`` — write into ``paras[:M]``, then
            APPEND deep-copy clones of the **last** original paragraph
            for the remaining lines.  Each appended paragraph inherits
            the last paragraph's ``paraPrIDRef`` / ``styleIDRef``.

        ``set_cell_text`` and ``set_cell_text_multiline`` are intentionally
        unchanged so legacy callers (spike tools, internal scripts) keep
        their original behavior.  The Stage-9 adapter (``_apply_cell``)
        routes both ``OP_SET_TEXT`` and ``OP_SET_CELL_LINES`` through this
        function.

        Args:
            cell:  The ``<hp:tc>`` element.
            lines: List of text strings, one per output paragraph.  An
                   empty list is treated as a no-op (returns ``True`` and
                   leaves the cell untouched).

        Returns:
            ``True`` on success, ``False`` if the cell has no paragraph
            template (``len(paras) == 0``) — extremely unusual.
        """
        if not lines:
            return True

        subList = cell.find(f'{HP}subList')
        container = subList if subList is not None else cell
        paras = list(container.findall(f'{HP}p'))
        if not paras:
            return False

        n_paras = len(paras)
        n_lines = len(lines)

        def _write_text_in_paragraph(p: ET.Element, text: str) -> None:
            # Force 한글 to recompute layout on open.
            for lsa in p.findall(f'{HP}linesegarray'):
                p.remove(lsa)
            runs = list(p.findall(f'{HP}run'))
            if runs:
                first_run = runs[0]
                t_elems = list(first_run.findall(f'{HP}t'))
                if t_elems:
                    t_elems[0].text = str(text)
                    for t in t_elems[1:]:
                        first_run.remove(t)
                else:
                    t = ET.SubElement(first_run, f'{HP}t')
                    t.text = str(text)
                # Drop any secondary runs in this paragraph; per-block
                # contract is one logical run per output paragraph.
                for run in runs[1:]:
                    p.remove(run)
            else:
                # Empty paragraph — create a minimal run.
                new_run = ET.SubElement(p, f'{HP}run')
                t = ET.SubElement(new_run, f'{HP}t')
                t.text = str(text)

        common = min(n_lines, n_paras)
        for i in range(common):
            _write_text_in_paragraph(paras[i], lines[i])

        if n_lines < n_paras:
            # Empty trailing paragraphs but keep their structure so the
            # original cell height / paraPr layout is preserved.
            for i in range(n_lines, n_paras):
                _write_text_in_paragraph(paras[i], "")

        if n_lines > n_paras:
            template = paras[-1]
            for line_text in lines[n_paras:]:
                new_p = copy.deepcopy(template)
                _write_text_in_paragraph(new_p, line_text)
                container.append(new_p)

        return True

    # -- Paragraph operations --

    @staticmethod
    def clone_para_with_text(
        template_para: ET.Element,
        text: str,
        paraPrIDRef: Optional[str] = None,
        charPrIDRef: Optional[str] = None,
        styleIDRef: Optional[str] = None,
    ) -> ET.Element:
        """Deep copy a paragraph and set its text with correct style.

        Args:
            template_para: Paragraph element to clone structure from
            text: Text content
            paraPrIDRef: Paragraph property ID (line spacing, alignment)
            charPrIDRef: Character property ID (font, size)
            styleIDRef: Style ID (한글 F6 style - 바탕글, 개요1, 본문, 표내용 등)
        """
        new_para = copy.deepcopy(template_para)
        new_para.set('pageBreak', '0')

        # Remove linesegarray - 한글 recalculates on open
        for lsa in new_para.findall(f'{HP}linesegarray'):
            new_para.remove(lsa)

        # Apply explicit styles (styleIDRef is critical for proper 한글 rendering)
        if styleIDRef is not None:
            new_para.set('styleIDRef', str(styleIDRef))
        if paraPrIDRef is not None:
            new_para.set('paraPrIDRef', str(paraPrIDRef))
        if charPrIDRef is not None:
            for run in new_para.findall(f'{HP}run'):
                run.set('charPrIDRef', str(charPrIDRef))

        # Set text
        runs = list(new_para.findall(f'{HP}run'))
        if runs:
            t_elems = list(runs[0].findall(f'{HP}t'))
            if t_elems:
                t_elems[0].text = str(text)
                for t in t_elems[1:]:
                    runs[0].remove(t)
            else:
                t = ET.SubElement(runs[0], f'{HP}t')
                t.text = str(text)
            for run in runs[1:]:
                new_para.remove(run)

        return new_para

    # -- Bulk operations --

    def delete_elements(self, indices: list[int]):
        """Delete children at given indices (processed in reverse order)."""
        children = list(self.section_root)
        for idx in sorted(indices, reverse=True):
            if idx < len(children):
                try:
                    self.section_root.remove(children[idx])
                except ValueError:
                    pass

    def delete_tables_by_index(self, table_indices: list[int]):
        """Delete tables by their index in the tables list."""
        tables = self.get_tables()
        children = list(self.section_root)
        para_indices = []
        for ti in table_indices:
            if ti < len(tables):
                para_idx = tables[ti][0]
                para_indices.append(para_idx)
        self.delete_elements(para_indices)

    def insert_paragraphs(
        self,
        insert_pos: int,
        lines: list[str],
        template_para: ET.Element,
        style_fn=None,
    ) -> int:
        """Insert multiple paragraphs at position with style function.

        Args:
            insert_pos: Position in root to insert at
            lines: Text lines to insert
            template_para: Paragraph element to clone structure from
            style_fn: Optional function(line) -> {'paraPr': str, 'charPr': str, 'style': str}
                       The 'style' key maps to styleIDRef (한글 F6 스타일)

        Returns:
            Number of paragraphs inserted
        """
        count = 0
        for i, line in enumerate(lines):
            if not line.strip():
                continue
            paraPr = None
            charPr = None
            styleID = None
            if style_fn:
                style = style_fn(line)
                paraPr = style.get('paraPr')
                charPr = style.get('charPr')
                styleID = style.get('style')
            new_para = self.clone_para_with_text(
                template_para, line,
                paraPrIDRef=paraPr, charPrIDRef=charPr,
                styleIDRef=styleID
            )
            self.section_root.insert(insert_pos + count, new_para)
            count += 1
        return count

    def normalize_fonts(self, min_height: int = 900, target_charpr: str = '27',
                        root_only: bool = True) -> int:
        """Normalize small fonts to a target charPrIDRef.

        Args:
            min_height: Minimum font height (in hundredths of pt). Below this gets fixed.
            target_charpr: charPrIDRef to use for replacement
            root_only: If True, only fix root-level paragraphs (not table cells)

        Returns:
            Number of runs fixed
        """
        fixed = 0
        if root_only:
            for child in self.section_root:
                if child.find(f'.//{HP}tbl') is not None:
                    continue
                for run in child.findall(f'{HP}run'):
                    cid = run.get('charPrIDRef', '')
                    info = self._charpr_cache.get(cid, {})
                    if info and info.get('height', 9999) < min_height:
                        run.set('charPrIDRef', target_charpr)
                        fixed += 1
        else:
            for run in self.section_root.iter(f'{HP}run'):
                cid = run.get('charPrIDRef', '')
                info = self._charpr_cache.get(cid, {})
                if info and info.get('height', 9999) < min_height:
                    run.set('charPrIDRef', target_charpr)
                    fixed += 1
        return fixed

    # ── Heading/Body style application ──

    def _find_style_id_by_name(self, name: str) -> Optional[str]:
        """Find style ID by name in header.xml styles."""
        if self.header_root is None:
            return None
        HH = '{http://www.hancom.co.kr/hwpml/2011/head}'
        for s in self.header_root.iter():
            if s.tag.split('}')[-1] == 'style':
                if s.get('name', '') == name:
                    return s.get('id', '')
        return None

    def setup_styles_from_template(self) -> dict:
        """Analyze actual text formatting in the template and create named styles.

        Scans the template's paragraphs to find how headings (Ⅰ, 1., 1-1.),
        body text (ㅇ, -, *), and table cells are actually formatted.
        Then creates/updates named styles (개요1/2/3, ㅇ주요, -하위, *세부, 표헤더, 표내용)
        using the EXISTING charPr/paraPr IDs from the template.

        Returns:
            dict mapping role -> {'styleIDRef', 'charPrIDRef', 'paraPrIDRef'}
        """
        if self.header_root is None:
            return {}

        HH = '{http://www.hancom.co.kr/hwpml/2011/head}'
        refList = self.header_root.find(f'{HH}refList')
        styles_elem = refList.find(f'{HH}styles')

        # Step 1: Scan template paragraphs for actual formatting per role
        role_formats = {}  # role -> (charPrIDRef, paraPrIDRef)
        children = list(self.section_root)

        for child in children:
            # Table headers
            if child.find(f'.//{HP}tbl') is not None:
                for tbl in child.iter(f'{HP}tbl'):
                    trs = [c for c in tbl if c.tag.endswith('}tr')]
                    if not trs:
                        continue
                    # First row = header
                    for tc in trs[0]:
                        if not tc.tag.endswith('}tc'):
                            continue
                        for p in tc.iter(f'{HP}p'):
                            runs = list(p.findall(f'{HP}run'))
                            if runs:
                                texts = [t.text for t in p.iter(f'{HP}t') if t.text]
                                text = ''.join(texts).strip()
                                cid = runs[0].get('charPrIDRef', '')
                                pid = p.get('paraPrIDRef', '')
                                if text and cid:
                                    # Detect table header vs section header
                                    info = self._charpr_cache.get(cid, {})
                                    if info.get('bold') and info.get('height', 0) <= 1200:
                                        if '표헤더' not in role_formats:
                                            role_formats['표헤더'] = (cid, pid)
                                    elif not info.get('bold') and info.get('height', 0) <= 1100:
                                        if '표내용' not in role_formats:
                                            role_formats['표내용'] = (cid, pid)
                            break
                        break
                continue

            # Root-level paragraphs
            texts = [t.text for t in child.iter(f'{HP}t') if t.text]
            text = ''.join(texts).strip()
            if not text:
                continue

            runs = list(child.findall(f'{HP}run'))
            if not runs:
                continue
            cid = runs[0].get('charPrIDRef', '')
            pid = child.get('paraPrIDRef', '')

            # Detect role by text pattern
            # IMPORTANT: preserve the EXACT original text (with whitespace prefix)
            # to capture indentation pattern like ' ㅇ ', '  - ', '    * '
            raw_text = ''.join(texts)  # NOT stripped - preserves leading spaces

            if text.startswith('ㅇ') and 'ㅇ주요' not in role_formats:
                role_formats['ㅇ주요'] = (cid, pid)
                # Capture prefix pattern: everything before and including the marker
                # e.g. ' ㅇ ' from raw_text
                idx_marker = raw_text.find('ㅇ')
                if idx_marker >= 0:
                    role_formats['ㅇ주요_prefix'] = raw_text[:idx_marker + 1] + ' '
            elif (text.startswith('- ') or text == '-') and '-하위' not in role_formats:
                role_formats['-하위'] = (cid, pid)
                idx_marker = raw_text.find('-')
                if idx_marker >= 0:
                    role_formats['-하위_prefix'] = raw_text[:idx_marker + 1] + ' '
            elif (text.startswith('* ') or text == '*') and '*세부' not in role_formats:
                role_formats['*세부'] = (cid, pid)
                idx_marker = raw_text.find('*')
                if idx_marker >= 0:
                    role_formats['*세부_prefix'] = raw_text[:idx_marker + 1] + ' '
            elif any(text.startswith(f'{a}-{b}') for a in range(1, 10) for b in range(1, 10)):
                if '소목차' not in role_formats:
                    role_formats['소목차'] = (cid, pid)

        # Also scan table-embedded section headers (like "1. 과제 개요")
        for child in children:
            if child.find(f'.//{HP}tbl') is None:
                continue
            for tbl in child.iter(f'{HP}tbl'):
                trs = [c for c in tbl if c.tag.endswith('}tr')]
                for tr in trs[:1]:
                    for tc in tr:
                        if not tc.tag.endswith('}tc'):
                            continue
                        for p in tc.iter(f'{HP}p'):
                            runs = list(p.findall(f'{HP}run'))
                            texts = [t.text for t in p.iter(f'{HP}t') if t.text]
                            text = ''.join(texts).strip()
                            if not runs or not text:
                                continue
                            cid = runs[0].get('charPrIDRef', '')
                            info = self._charpr_cache.get(cid, {})
                            # Large bold = 대목차 (Ⅰ, Ⅱ)
                            if info.get('height', 0) >= 1400 and info.get('bold'):
                                if '대목차' not in role_formats:
                                    role_formats['대목차'] = (cid, p.get('paraPrIDRef', ''))
                            # 13pt non-bold with heading text = 중목차 (1., 2.)
                            elif info.get('height', 0) >= 1200 and not info.get('bold'):
                                t = text.strip()
                                if any(t.startswith(f'{n}.') for n in range(1, 10)):
                                    if '중목차' not in role_formats:
                                        role_formats['중목차'] = (cid, p.get('paraPrIDRef', ''))
                        break

        # Step 2: Clean existing custom styles (keep 0-13 built-in)
        keep_ids = set(str(i) for i in range(14))
        to_remove = [s for s in styles_elem if s.get('id', '') not in keep_ids]
        for s in to_remove:
            styles_elem.remove(s)

        # Step 3: Create named styles from detected formats
        # IMPORTANT: 한글은 style id가 아닌 목록 INDEX로 스타일을 참조함
        # 기본 스타일 0-13 (14개) 유지 → next_id는 14부터 시작해야 인덱스=ID 일치
        style_map = {}
        next_id = 14

        def add_style(sid, name, eng, charPr, paraPr):
            s = ET.SubElement(styles_elem, f'{HH}style')
            s.set('id', str(sid))
            s.set('type', 'PARA')
            s.set('name', name)
            s.set('engName', eng)
            s.set('paraPrIDRef', str(paraPr))
            s.set('charPrIDRef', str(charPr))
            s.set('nextStyleIDRef', str(sid))
            s.set('langID', '1042')
            s.set('lockForm', '0')
            return {'styleIDRef': str(sid), 'charPrIDRef': str(charPr), 'paraPrIDRef': str(paraPr)}

        # Update 개요1/2/3
        if '대목차' in role_formats:
            cid, pid = role_formats['대목차']
            for s in styles_elem:
                if s.get('id') == '2':
                    s.set('charPrIDRef', cid)
                    s.set('paraPrIDRef', pid)
            style_map['개요1'] = {'styleIDRef': '2', 'charPrIDRef': cid, 'paraPrIDRef': pid}

        if '중목차' in role_formats:
            cid, pid = role_formats['중목차']
            for s in styles_elem:
                if s.get('id') == '3':
                    s.set('charPrIDRef', cid)
                    s.set('paraPrIDRef', pid)
            style_map['개요2'] = {'styleIDRef': '3', 'charPrIDRef': cid, 'paraPrIDRef': pid}

        if '소목차' in role_formats:
            cid, pid = role_formats['소목차']
            for s in styles_elem:
                if s.get('id') == '4':
                    s.set('charPrIDRef', cid)
                    s.set('paraPrIDRef', pid)
            style_map['개요3'] = {'styleIDRef': '4', 'charPrIDRef': cid, 'paraPrIDRef': pid}

        # Add custom styles
        role_style_map = [
            ('표내용', '표내용', 'TableBody'),
            ('표헤더', '표헤더', 'TableHeader'),
            ('ㅇ주요', 'ㅇ 주요항목', 'MainPoint'),
            ('-하위', '- 하위항목', 'SubPoint'),
            ('*세부', '* 세부항목', 'DetailPoint'),
        ]

        for role_key, name, eng in role_style_map:
            if role_key in role_formats:
                cid, pid = role_formats[role_key]
                result = add_style(next_id, name, eng, cid, pid)
                # Include detected prefix pattern in the result
                prefix_key = f'{role_key}_prefix'
                if prefix_key in role_formats:
                    result['prefix'] = role_formats[prefix_key]
                style_map[role_key] = result
                next_id += 1

        styles_elem.set('itemCnt', str(len(list(styles_elem))))

        # Write back header.xml
        header_xml = ET.tostring(self.header_root, encoding='unicode', xml_declaration=True)
        self.zfiles['Contents/header.xml'] = header_xml.encode('utf-8')

        return style_map

    def apply_heading_styles(
        self,
        heading_rules: Optional[list[dict]] = None,
        body_style_id: str = '1',
    ) -> dict:
        """Apply proper 개요/본문 styles to document headings and body text.

        한글 문서의 올바른 스타일 계층:
        - 대목차 (Ⅰ, Ⅱ, Ⅲ): 개요1 (styleIDRef=2)
        - 중목차 (1., 2., 3.): 개요2 (styleIDRef=3)
        - 소목차 (1-1., 3-2.): 개요3 (styleIDRef=4)
        - 본문: 본문 (styleIDRef=1)

        Sets BOTH styleIDRef on paragraph AND charPrIDRef on runs
        to match the style's default charPr. This prevents run-level
        overrides from breaking the style appearance.

        Args:
            heading_rules: Custom rules as list of dicts:
                [{'patterns': [...], 'styleIDRef': '2', 'charPrIDRef': '239'}, ...]
                If None, uses default Korean heading patterns.
            body_style_id: styleIDRef for body text (default '1' = 본문)

        Returns:
            dict with counts: {'headings': {level: count}, 'body': count}
        """
        # Build style → charPrIDRef map from header.xml
        style_charpr_map = {}
        if self.header_root is not None:
            HH = '{http://www.hancom.co.kr/hwpml/2011/head}'
            styles_elem = self.header_root.find(f'{HH}refList')
            if styles_elem is not None:
                for s in styles_elem.iter():
                    if s.tag.split('}')[-1] == 'style':
                        sid = s.get('id', '')
                        cpr = s.get('charPrIDRef', '')
                        if sid and cpr:
                            style_charpr_map[sid] = cpr

        if heading_rules is None:
            heading_rules = [
                # 소목차 먼저! (1-1., 1-2., 3-1. 등) → 개요3
                # 반드시 대목차(1.)보다 먼저 매칭해야 "1-1."이 "1."로 잘못 잡히지 않음
                {
                    'patterns': [f'{a}-{b}.' for a in range(1, 10) for b in range(1, 10)] +
                                [f'{a}-{b} ' for a in range(1, 10) for b in range(1, 10)],
                    'startswith': True,
                    'styleIDRef': '4',  # 개요3
                    'charPrIDRef': style_charpr_map.get('4', ''),
                    'label': '개요3(소목차)',
                },
                # 대목차: 1., 2., 3. ... → 개요1
                {
                    'patterns': [f'{n}.' for n in range(1, 10)] +
                                [f'{n} ' for n in range(1, 10)],
                    'startswith': True,
                    'styleIDRef': '2',  # 개요1
                    'charPrIDRef': style_charpr_map.get('2', ''),
                    'label': '개요1(대목차)',
                },
                # ㅇ 주요항목 → find by name in styles
                {
                    'patterns': ['ㅇ ', 'ㅇ\t'],
                    'startswith': True,
                    'styleIDRef': self._find_style_id_by_name('ㅇ 주요항목') or '16',
                    'charPrIDRef': style_charpr_map.get(self._find_style_id_by_name('ㅇ 주요항목') or '16', ''),
                    'label': 'ㅇ주요항목',
                },
                # - 하위항목 → find by name in styles
                {
                    'patterns': ['- '],
                    'startswith': True,
                    'styleIDRef': self._find_style_id_by_name('- 하위항목') or '17',
                    'charPrIDRef': style_charpr_map.get(self._find_style_id_by_name('- 하위항목') or '17', ''),
                    'label': '-하위항목',
                },
            ]

        children = list(self.section_root)
        counts = {'headings': {}, 'body': 0}

        for child in children:
            # Skip table-containing paragraphs
            if child.find(f'.//{HP}tbl') is not None:
                continue

            texts = [t.text for t in child.iter(f'{HP}t') if t.text]
            text = ''.join(texts).strip()
            if not text:
                continue

            matched = False
            for rule in heading_rules:
                patterns = rule['patterns']
                use_startswith = rule.get('startswith', False)

                for pat in patterns:
                    is_match = text.startswith(pat)
                    if is_match:
                        # Set styleIDRef on paragraph
                        child.set('styleIDRef', rule['styleIDRef'])
                        # Also set charPrIDRef on ALL runs to match style's default
                        rule_charpr = rule.get('charPrIDRef', '')
                        if rule_charpr:
                            for run in child.findall(f'{HP}run'):
                                run.set('charPrIDRef', rule_charpr)
                        label = rule.get('label', rule['styleIDRef'])
                        counts['headings'][label] = counts['headings'].get(label, 0) + 1
                        matched = True
                        break
                if matched:
                    break

            # Apply body style to non-heading paragraphs
            if not matched:
                current_style = child.get('styleIDRef', '0')
                # Only change if it's currently 바탕글(0) - don't touch template styles
                if current_style == '0':
                    child.set('styleIDRef', body_style_id)
                    # Also set run charPrIDRef to body style's charPr
                    body_charpr = style_charpr_map.get(body_style_id, '')
                    if body_charpr:
                        for run in child.findall(f'{HP}run'):
                            run.set('charPrIDRef', body_charpr)
                    counts['body'] += 1

        return counts

    # ── BorderFill dynamic creation ──

    def create_border_fill(
        self,
        border_type: str = 'SOLID',
        border_width: str = '0.12 mm',
        border_color: str = '#000000',
        fill_color: Optional[str] = None,
        left: Optional[str] = None,
        right: Optional[str] = None,
        top: Optional[str] = None,
        bottom: Optional[str] = None,
    ) -> str:
        """Create a new borderFill definition in header.xml.

        Args:
            border_type: NONE, SOLID, DASH, DOT, etc.
            border_width: e.g. '0.12 mm', '0.4 mm'
            border_color: e.g. '#000000'
            fill_color: Background color e.g. '#E5E5E5', None=transparent
            left/right/top/bottom: Per-side override (type/width/color as 'SOLID/0.12 mm/#000000')

        Returns:
            The new borderFillIDRef (string ID)
        """
        if self.header_root is None:
            return '1'

        HH = '{http://www.hancom.co.kr/hwpml/2011/head}'
        HC_NS = '{http://www.hancom.co.kr/hwpml/2011/core}'

        refList = self.header_root.find(f'{HH}refList')
        borderFills = refList.find(f'{HH}borderFills')

        # Get next ID
        current_count = int(borderFills.get('itemCnt', '0'))
        new_id = str(current_count + 1)

        bf = ET.SubElement(borderFills, f'{HH}borderFill')
        bf.set('id', new_id)
        bf.set('threeD', '0')
        bf.set('shadow', '0')
        bf.set('centerLine', 'NONE')
        bf.set('breakCellSeparateLine', '0')

        # Slash/backSlash
        for name in ('slash', 'backSlash'):
            s = ET.SubElement(bf, f'{HC_NS}{name}')
            s.set('type', 'NONE')
            s.set('Crooked', '0')
            s.set('isCounter', '0')

        # Borders (left, right, top, bottom)
        def parse_border(spec):
            if spec and '/' in spec:
                parts = spec.split('/')
                return parts[0].strip(), parts[1].strip(), parts[2].strip() if len(parts) > 2 else border_color
            return border_type, border_width, border_color

        for side, override in [('leftBorder', left), ('rightBorder', right),
                                ('topBorder', top), ('bottomBorder', bottom)]:
            bt, bw, bc = parse_border(override)
            b = ET.SubElement(bf, f'{HC_NS}{side}')
            b.set('type', bt)
            b.set('width', bw)
            b.set('color', bc)

        # Diagonal
        d = ET.SubElement(bf, f'{HC_NS}diagonal')
        d.set('type', 'NONE')
        d.set('width', '0')
        d.set('color', '#000000')

        # Fill brush
        fb = ET.SubElement(bf, f'{HC_NS}fillBrush')
        wb = ET.SubElement(fb, f'{HC_NS}winBrush')
        if fill_color:
            # Convert hex color to BGR integer
            if fill_color.startswith('#'):
                hex_val = fill_color.lstrip('#')
                r = int(hex_val[0:2], 16)
                g = int(hex_val[2:4], 16)
                b = int(hex_val[4:6], 16)
                bgr_int = b * 65536 + g * 256 + r
                wb.set('faceColor', str(bgr_int))
            else:
                wb.set('faceColor', fill_color)
        else:
            wb.set('faceColor', '4294967295')  # transparent
        wb.set('hatchColor', '0')
        wb.set('hatchStyle', 'NONE')
        wb.set('alpha', '0')

        # Update itemCnt
        borderFills.set('itemCnt', str(current_count + 1))

        # Write back header.xml
        header_xml = ET.tostring(self.header_root, encoding='unicode', xml_declaration=True)
        self.zfiles['Contents/header.xml'] = header_xml.encode('utf-8')

        return new_id

    # ── Caption ──

    def add_caption(
        self,
        caption_type: str = '표',
        number: int = 1,
        text: str = '',
        insert_after_text: Optional[str] = None,
        insert_at_index: Optional[int] = None,
        paraPrIDRef: str = '0',
        charPrIDRef: str = '0',
        styleIDRef: str = '0',
    ) -> bool:
        """Add a caption paragraph (e.g., '표 1. 성과지표', '그림 1. 시스템 개념도').

        Args:
            caption_type: '표' or '그림' or custom prefix
            number: Caption number
            text: Caption description text
            insert_after_text: Insert after paragraph containing this text
            insert_at_index: Insert at this child index
            paraPrIDRef, charPrIDRef, styleIDRef: Style references

        Returns:
            True if caption was added
        """
        import random

        caption_text = f'{caption_type} {number}. {text}' if text else f'{caption_type} {number}.'

        para = ET.Element(f'{HP}p')
        para.set('id', str(random.randint(1000000000, 2147483647)))
        para.set('paraPrIDRef', paraPrIDRef)
        para.set('styleIDRef', styleIDRef)
        para.set('pageBreak', '0')
        para.set('columnBreak', '0')
        para.set('merged', '0')

        run = ET.SubElement(para, f'{HP}run')
        run.set('charPrIDRef', charPrIDRef)
        t = ET.SubElement(run, f'{HP}t')
        t.text = caption_text

        if insert_after_text:
            idx = self.find_para_by_text(insert_after_text)
            if idx >= 0:
                self.section_root.insert(idx + 1, para)
                return True
        elif insert_at_index is not None:
            self.section_root.insert(insert_at_index, para)
            return True
        else:
            self.section_root.append(para)
            return True
        return False

    # ── Page number ──

    def set_page_number(
        self,
        position: str = 'BOTTOM_CENTER',
        start_number: int = 1,
        show_on_first: bool = True,
    ) -> bool:
        """Configure page number display in section properties.

        Args:
            position: BOTTOM_CENTER, BOTTOM_LEFT, BOTTOM_RIGHT,
                      TOP_CENTER, TOP_LEFT, TOP_RIGHT
            start_number: Starting page number
            show_on_first: Whether to show on first page

        Returns:
            True if configured successfully
        """
        # Find secPr element
        secPr = None
        for child in self.section_root:
            for elem in child.iter(f'{HP}secPr'):
                secPr = elem
                break
            if secPr is not None:
                break

        if secPr is None:
            return False

        # Update startNum
        startNum = secPr.find(f'{HP}startNum')
        if startNum is not None:
            startNum.set('page', str(start_number))

        # Update visibility for first page
        visibility = secPr.find(f'{HP}visibility')
        if visibility is not None:
            visibility.set('hideFirstPageNum', '0' if show_on_first else '1')

        # Map position to header/footer margin settings
        # Page numbers in hwpx are typically added via footer content
        # For programmatic approach, we add a footer paragraph with page number field
        pagePr = secPr.find(f'{HP}pagePr')
        if pagePr is not None:
            margin = pagePr.find(f'{HP}margin')
            if margin is not None:
                # Ensure footer margin is set (at least 1000 units ≈ 3.5mm)
                current_footer = int(margin.get('footer', '0'))
                if current_footer < 1000:
                    margin.set('footer', '1417')  # ~5mm

        return True

    # ── Table of Contents ──

    def generate_toc(
        self,
        insert_at_index: int = 0,
        title: str = '목  차',
        title_paraPr: str = '0',
        title_charPr: str = '0',
        title_styleIDRef: str = '0',
        entry_paraPr: str = '0',
        entry_charPr: str = '0',
        entry_styleIDRef: str = '0',
        max_depth: int = 3,
    ) -> int:
        """Generate a static table of contents from document headings.

        Scans the document for paragraphs with heading-style styleIDRef
        (개요 1-7 or template-specific heading styles) and creates
        a TOC paragraph list.

        Args:
            insert_at_index: Where to insert the TOC
            title: TOC title text
            title_paraPr/charPr/styleIDRef: Style for the title
            entry_paraPr/charPr/styleIDRef: Style for entries
            max_depth: Maximum heading depth to include

        Returns:
            Number of TOC entries created
        """
        import random

        # Collect headings from document
        # Look for paragraphs with heading-like styleIDRef or specific text patterns
        children = list(self.section_root)
        headings = []

        for i, child in enumerate(children):
            if child.find(f'.//{HP}tbl') is not None:
                continue

            sid = child.get('styleIDRef', '0')
            texts = [t.text for t in child.iter(f'{HP}t') if t.text]
            text = ''.join(texts).strip()

            if not text:
                continue

            # Detect headings by style or text pattern
            level = 0
            # Check for known heading styles (개요 1-7 = styleIDRef 2-8)
            if sid in ('2', '3', '4', '5', '6', '7', '8'):
                level = int(sid) - 1  # 개요1=level1, 개요2=level2, etc.
            # Check for section number patterns
            elif any(text.startswith(p) for p in ['Ⅰ ', 'Ⅱ ', 'Ⅲ ', 'Ⅳ ', 'Ⅴ ', 'Ⅵ ']):
                level = 1
            elif any(text.startswith(f'{n}.') for n in range(1, 10)):
                level = 2
            elif any(text.startswith(f'{n}-') for n in range(1, 10)):
                level = 3

            if 0 < level <= max_depth:
                headings.append((level, text[:60]))

        if not headings:
            return 0

        # Create TOC title
        title_para = ET.Element(f'{HP}p')
        title_para.set('id', str(random.randint(1000000000, 2147483647)))
        title_para.set('paraPrIDRef', title_paraPr)
        title_para.set('styleIDRef', title_styleIDRef)
        title_para.set('pageBreak', '0')
        title_para.set('columnBreak', '0')
        title_para.set('merged', '0')

        run = ET.SubElement(title_para, f'{HP}run')
        run.set('charPrIDRef', title_charPr)
        t = ET.SubElement(run, f'{HP}t')
        t.text = title

        self.section_root.insert(insert_at_index, title_para)

        # Create TOC entries
        count = 0
        for level, heading_text in headings:
            indent = '  ' * (level - 1)
            entry_text = f'{indent}{heading_text}'

            entry_para = ET.Element(f'{HP}p')
            entry_para.set('id', str(random.randint(1000000000, 2147483647)))
            entry_para.set('paraPrIDRef', entry_paraPr)
            entry_para.set('styleIDRef', entry_styleIDRef)
            entry_para.set('pageBreak', '0')
            entry_para.set('columnBreak', '0')
            entry_para.set('merged', '0')

            run = ET.SubElement(entry_para, f'{HP}run')
            run.set('charPrIDRef', entry_charPr)
            t = ET.SubElement(run, f'{HP}t')
            t.text = entry_text

            self.section_root.insert(insert_at_index + count + 1, entry_para)
            count += 1

        return count

    # ── Table creation ──

    def create_table(
        self,
        headers: list[str],
        rows: list[list[str]],
        insert_after_text: Optional[str] = None,
        insert_at_index: Optional[int] = None,
        col_widths: Optional[list[int]] = None,
        header_style: Optional[dict] = None,
        body_style: Optional[dict] = None,
        table_width_cm: float = 16.0,
        border_fill_id: str = '6',
        header_border_fill_id: Optional[str] = '13',
    ) -> bool:
        """Create a new table and insert it into the document.

        Args:
            headers: List of header cell texts
            rows: List of rows, each row is a list of cell texts
            insert_after_text: Insert after paragraph containing this text
            insert_at_index: Insert at this child index
            col_widths: Column widths in hwpx units (auto-calculated if None)
            header_style: {'paraPr': str, 'charPr': str, 'styleIDRef': str} for header
            body_style: Same for body cells
            table_width_cm: Total table width in cm
            border_fill_id: borderFillIDRef for body cells (default '6' = solid 0.12mm)
            header_border_fill_id: borderFillIDRef for header cells (default '13' = solid + gray bg)

        Returns:
            True if table was created successfully
        """
        import random

        num_cols = len(headers)
        num_rows = 1 + len(rows)  # header + data rows
        tbl_width = int(table_width_cm * 2835)
        row_height = 2000  # default row height

        # Default styles
        if header_style is None:
            header_style = {'paraPr': '87', 'charPr': '121', 'styleIDRef': '67'}
        if body_style is None:
            body_style = {'paraPr': '54', 'charPr': '122', 'styleIDRef': '0'}

        # Calculate column widths
        if col_widths is None:
            col_w = tbl_width // num_cols
            col_widths = [col_w] * num_cols
            # Adjust last column for rounding
            col_widths[-1] = tbl_width - col_w * (num_cols - 1)

        tbl_id = str(random.randint(1000000000, 2147483647))

        # Build table XML
        tbl = ET.Element(f'{HP}tbl')
        tbl.set('id', tbl_id)
        tbl.set('zOrder', '0')
        tbl.set('numberingType', 'TABLE')
        tbl.set('textWrap', 'TOP_AND_BOTTOM')
        tbl.set('textFlow', 'BOTH_SIDES')
        tbl.set('lock', '0')
        tbl.set('dropcapstyle', 'None')
        tbl.set('pageBreak', 'NONE')
        tbl.set('repeatHeader', '1')
        tbl.set('rowCnt', str(num_rows))
        tbl.set('colCnt', str(num_cols))
        tbl.set('cellSpacing', '0')
        tbl.set('borderFillIDRef', '6')
        tbl.set('noAdjust', '0')

        # Table size/position
        total_h = row_height * num_rows
        sz = ET.SubElement(tbl, f'{HP}sz')
        sz.set('width', str(tbl_width))
        sz.set('widthRelTo', 'ABSOLUTE')
        sz.set('height', str(total_h))
        sz.set('heightRelTo', 'ABSOLUTE')
        sz.set('protect', '0')

        pos = ET.SubElement(tbl, f'{HP}pos')
        pos.set('treatAsChar', '1')
        pos.set('affectLSpacing', '0')
        pos.set('flowWithText', '1')
        pos.set('allowOverlap', '0')
        pos.set('holdAnchorAndSO', '0')
        pos.set('vertRelTo', 'PARA')
        pos.set('horzRelTo', 'COLUMN')
        pos.set('vertAlign', 'TOP')
        pos.set('horzAlign', 'LEFT')
        pos.set('vertOffset', '0')
        pos.set('horzOffset', '0')

        for margin_name in ('outMargin', 'inMargin'):
            m = ET.SubElement(tbl, f'{HP}{margin_name}')
            m.set('left', '140')
            m.set('right', '140')
            m.set('top', '140')
            m.set('bottom', '140')

        def make_cell(text, row_idx, col_idx, style, width,
                      border_fill_id='6', is_header_row=False):
            tc = ET.Element(f'{HP}tc')
            # Cell attributes (borderFillIDRef is ON tc, not a child element)
            tc.set('borderFillIDRef', str(border_fill_id))
            tc.set('header', '1' if is_header_row else '0')
            tc.set('hasMargin', '0')
            tc.set('protect', '0')
            tc.set('editable', '0')
            tc.set('dirty', '0')

            # subList with paragraph (must be first child)
            sl = ET.SubElement(tc, f'{HP}subList')
            sl.set('id', '')
            sl.set('textDirection', 'HORIZONTAL')
            sl.set('lineWrap', 'BREAK')
            sl.set('vertAlign', 'CENTER')
            sl.set('linkListIDRef', '0')
            sl.set('linkListNextIDRef', '0')
            sl.set('textWidth', '0')
            sl.set('textHeight', '0')
            sl.set('hasTextRef', '0')
            sl.set('hasNumRef', '0')

            p = ET.SubElement(sl, f'{HP}p')
            p.set('id', '2147483648')
            p.set('paraPrIDRef', style['paraPr'])
            p.set('styleIDRef', style.get('styleIDRef', '0'))
            p.set('pageBreak', '0')
            p.set('columnBreak', '0')
            p.set('merged', '0')

            run = ET.SubElement(p, f'{HP}run')
            run.set('charPrIDRef', style['charPr'])

            t = ET.SubElement(run, f'{HP}t')
            t.text = str(text)

            # Cell metadata (strict order: cellAddr, cellSpan, cellSz, cellMargin)
            addr = ET.SubElement(tc, f'{HP}cellAddr')
            addr.set('colAddr', str(col_idx))
            addr.set('rowAddr', str(row_idx))

            span = ET.SubElement(tc, f'{HP}cellSpan')
            span.set('colSpan', '1')
            span.set('rowSpan', '1')

            csz = ET.SubElement(tc, f'{HP}cellSz')
            csz.set('width', str(width))
            csz.set('height', str(row_height))

            cm = ET.SubElement(tc, f'{HP}cellMargin')
            cm.set('left', '141')
            cm.set('right', '141')
            cm.set('top', '141')
            cm.set('bottom', '141')

            return tc

        # Header row
        tr_header = ET.SubElement(tbl, f'{HP}tr')
        hbf = header_border_fill_id or border_fill_id
        for ci, header_text in enumerate(headers):
            tc = make_cell(header_text, 0, ci, header_style, col_widths[ci],
                          border_fill_id=hbf, is_header_row=True)
            tr_header.append(tc)

        # Data rows
        for ri, row_data in enumerate(rows):
            tr = ET.SubElement(tbl, f'{HP}tr')
            for ci in range(num_cols):
                text = row_data[ci] if ci < len(row_data) else ''
                tc = make_cell(text, ri + 1, ci, body_style, col_widths[ci],
                              border_fill_id=border_fill_id)
                tr.append(tc)

        # Wrap table in a paragraph
        para_id = str(random.randint(1000000000, 2147483647))
        wrapper = ET.Element(f'{HP}p')
        wrapper.set('id', para_id)
        wrapper.set('paraPrIDRef', '0')
        wrapper.set('styleIDRef', '0')
        wrapper.set('pageBreak', '0')
        wrapper.set('columnBreak', '0')
        wrapper.set('merged', '0')

        run = ET.SubElement(wrapper, f'{HP}run')
        run.set('charPrIDRef', '0')
        run.append(tbl)
        t = ET.SubElement(run, f'{HP}t')

        # Insert into document
        if insert_after_text:
            idx = self.find_para_by_text(insert_after_text)
            if idx >= 0:
                self.section_root.insert(idx + 1, wrapper)
            else:
                self.section_root.append(wrapper)
        elif insert_at_index is not None:
            self.section_root.insert(insert_at_index, wrapper)
        else:
            self.section_root.append(wrapper)

        return True

    # ── Summary (요약서) guide text replacement ──

    def fill_summary_guide_cells(
        self,
        data: dict[str, str],
    ) -> int:
        """Fill 요약서 by replacing guide text cells (파란 * 줄).

        In Korean government templates, 요약서 has guide cells starting with '*'
        that indicate where to write content. This method finds those cells
        and replaces the guide text with actual content.

        Args:
            data: Mapping of guide text prefix → replacement content.
                  e.g. {'* 본 과제 추진': '사업목적 내용...'}
                  Keys are matched using startswith on the cell text.

        Returns:
            Number of cells filled
        """
        filled = 0
        # Find 요약서 table (20 rows, first row contains '과제' and '사업')
        for child in self.section_root:
            tbl = child.find(f'.//{HP}tbl')
            if tbl is None:
                continue
            rows = list(tbl.findall(f'{HP}tr'))
            if len(rows) != 20:
                continue
            ft = ''.join([t.text for t in rows[0].iter(f'{HP}t') if t.text])
            if '과제' not in ft or '사업' not in ft:
                continue

            # Scan all cells for guide text starting with '*'
            for ri, row in enumerate(rows):
                cells = list(row.findall(f'{HP}tc'))
                for ci, cell in enumerate(cells):
                    subList = cell.find(f'{HP}subList')
                    container = subList if subList is not None else cell
                    paras = list(container.findall(f'{HP}p'))
                    if not paras:
                        continue
                    # Get cell text
                    cell_texts = [t.text for t in paras[0].iter(f'{HP}t') if t.text]
                    cell_text = ''.join(cell_texts).strip()

                    if not cell_text.startswith('*'):
                        continue

                    # Check if any data key matches this guide text
                    for guide_prefix, content in data.items():
                        if cell_text.startswith(guide_prefix):
                            self.set_cell_text(cell, content)
                            filled += 1
                            break
            break  # Only process first matching table

        return filled

    # ── Page break ──

    def add_page_break(
        self,
        after_text: Optional[str] = None,
        at_index: Optional[int] = None,
    ) -> bool:
        """Insert a page break.

        Sets pageBreak='1' on the paragraph after the specified text,
        or at the specified index.
        """
        if after_text:
            idx = self.find_para_by_text(after_text)
            if idx >= 0:
                children = list(self.section_root)
                if idx + 1 < len(children):
                    children[idx + 1].set('pageBreak', '1')
                    return True
        elif at_index is not None:
            children = list(self.section_root)
            if at_index < len(children):
                children[at_index].set('pageBreak', '1')
                return True
        return False

    # ── Text replace ──

    def replace_text(self, find_text: str, replace_with: str, max_count: int = 0) -> int:
        """Find and replace text throughout the document.

        Args:
            find_text: Text to find
            replace_with: Replacement text
            max_count: Maximum replacements (0 = unlimited)

        Returns:
            Number of replacements made
        """
        count = 0
        for t_elem in self.section_root.iter(f'{HP}t'):
            if t_elem.text and find_text in t_elem.text:
                t_elem.text = t_elem.text.replace(find_text, replace_with)
                count += 1
                if max_count > 0 and count >= max_count:
                    break
        return count

    # ── Table with merged cells ──

    def create_merged_table(
        self,
        cell_data: list[dict],
        num_cols: int,
        insert_after_text: Optional[str] = None,
        insert_at_index: Optional[int] = None,
        col_widths: Optional[list[int]] = None,
        table_width_cm: float = 16.0,
        border_fill_id: str = '6',
        default_style: Optional[dict] = None,
    ) -> bool:
        """Create a table with merged cells (colSpan/rowSpan).

        Args:
            cell_data: List of cell definitions, each is a dict:
                {
                    'row': int, 'col': int,
                    'text': str,
                    'colSpan': int (default 1),
                    'rowSpan': int (default 1),
                    'borderFillIDRef': str (optional),
                    'style': {'paraPr': str, 'charPr': str, 'styleIDRef': str} (optional)
                }
            num_cols: Total number of columns
            insert_after_text: Insert after paragraph containing this text
            insert_at_index: Insert at this child index
            col_widths: Column widths in hwpx units
            table_width_cm: Total table width in cm
            border_fill_id: Default borderFillIDRef for cells
            default_style: Default style for cells

        Returns:
            True if table was created successfully
        """
        import random

        if default_style is None:
            default_style = {'paraPr': '54', 'charPr': '122', 'styleIDRef': '0'}

        tbl_width = int(table_width_cm * 2835)
        row_height = 2000

        if col_widths is None:
            col_w = tbl_width // num_cols
            col_widths = [col_w] * num_cols
            col_widths[-1] = tbl_width - col_w * (num_cols - 1)

        # Determine number of rows
        max_row = max(c['row'] for c in cell_data) if cell_data else 0
        for c in cell_data:
            end_row = c['row'] + c.get('rowSpan', 1) - 1
            max_row = max(max_row, end_row)
        num_rows = max_row + 1

        # Build occupied map (which cells are covered by spans)
        occupied = set()
        for c in cell_data:
            r, col = c['row'], c['col']
            rs = c.get('rowSpan', 1)
            cs = c.get('colSpan', 1)
            for dr in range(rs):
                for dc in range(cs):
                    if dr == 0 and dc == 0:
                        continue
                    occupied.add((r + dr, col + dc))

        tbl_id = str(random.randint(1000000000, 2147483647))

        tbl = ET.Element(f'{HP}tbl')
        tbl.set('id', tbl_id)
        tbl.set('zOrder', '0')
        tbl.set('numberingType', 'TABLE')
        tbl.set('textWrap', 'TOP_AND_BOTTOM')
        tbl.set('textFlow', 'BOTH_SIDES')
        tbl.set('lock', '0')
        tbl.set('dropcapstyle', 'None')
        tbl.set('pageBreak', 'CELL')
        tbl.set('repeatHeader', '1')
        tbl.set('rowCnt', str(num_rows))
        tbl.set('colCnt', str(num_cols))
        tbl.set('cellSpacing', '0')
        tbl.set('borderFillIDRef', border_fill_id)
        tbl.set('noAdjust', '0')

        total_h = row_height * num_rows
        sz = ET.SubElement(tbl, f'{HP}sz')
        sz.set('width', str(tbl_width))
        sz.set('widthRelTo', 'ABSOLUTE')
        sz.set('height', str(total_h))
        sz.set('heightRelTo', 'ABSOLUTE')
        sz.set('protect', '0')

        pos = ET.SubElement(tbl, f'{HP}pos')
        pos.set('treatAsChar', '1')
        pos.set('affectLSpacing', '0')
        pos.set('flowWithText', '1')
        pos.set('allowOverlap', '0')
        pos.set('holdAnchorAndSO', '0')
        pos.set('vertRelTo', 'PARA')
        pos.set('horzRelTo', 'COLUMN')
        pos.set('vertAlign', 'TOP')
        pos.set('horzAlign', 'LEFT')
        pos.set('vertOffset', '0')
        pos.set('horzOffset', '0')

        for mn in ('outMargin', 'inMargin'):
            m = ET.SubElement(tbl, f'{HP}{mn}')
            m.set('left', '140')
            m.set('right', '140')
            m.set('top', '140')
            m.set('bottom', '140')

        # Index cell_data by (row, col)
        cell_map = {}
        for c in cell_data:
            cell_map[(c['row'], c['col'])] = c

        # Build rows
        for ri in range(num_rows):
            tr = ET.SubElement(tbl, f'{HP}tr')
            for ci in range(num_cols):
                if (ri, ci) in occupied:
                    continue  # Skip cells covered by spans

                cell_info = cell_map.get((ri, ci))
                text = cell_info['text'] if cell_info else ''
                cs = cell_info.get('colSpan', 1) if cell_info else 1
                rs = cell_info.get('rowSpan', 1) if cell_info else 1
                bf = cell_info.get('borderFillIDRef', border_fill_id) if cell_info else border_fill_id
                style = cell_info.get('style', default_style) if cell_info else default_style

                # Calculate merged width/height
                merged_w = sum(col_widths[ci:ci + cs])
                merged_h = row_height * rs

                tc = ET.Element(f'{HP}tc')
                tc.set('borderFillIDRef', str(bf))
                tc.set('header', '1' if ri == 0 else '0')
                tc.set('hasMargin', '0')
                tc.set('protect', '0')
                tc.set('editable', '0')
                tc.set('dirty', '0')

                sl = ET.SubElement(tc, f'{HP}subList')
                sl.set('id', '')
                sl.set('textDirection', 'HORIZONTAL')
                sl.set('lineWrap', 'BREAK')
                sl.set('vertAlign', 'CENTER')
                sl.set('linkListIDRef', '0')
                sl.set('linkListNextIDRef', '0')
                sl.set('textWidth', '0')
                sl.set('textHeight', '0')
                sl.set('hasTextRef', '0')
                sl.set('hasNumRef', '0')

                p = ET.SubElement(sl, f'{HP}p')
                p.set('id', '2147483648')
                p.set('paraPrIDRef', style.get('paraPr', '0'))
                p.set('styleIDRef', style.get('styleIDRef', '0'))
                p.set('pageBreak', '0')
                p.set('columnBreak', '0')
                p.set('merged', '0')

                run = ET.SubElement(p, f'{HP}run')
                run.set('charPrIDRef', style.get('charPr', '0'))
                t = ET.SubElement(run, f'{HP}t')
                t.text = str(text)

                addr = ET.SubElement(tc, f'{HP}cellAddr')
                addr.set('colAddr', str(ci))
                addr.set('rowAddr', str(ri))

                span = ET.SubElement(tc, f'{HP}cellSpan')
                span.set('colSpan', str(cs))
                span.set('rowSpan', str(rs))

                csz = ET.SubElement(tc, f'{HP}cellSz')
                csz.set('width', str(merged_w))
                csz.set('height', str(merged_h))

                cm = ET.SubElement(tc, f'{HP}cellMargin')
                cm.set('left', '141')
                cm.set('right', '141')
                cm.set('top', '141')
                cm.set('bottom', '141')

                tr.append(tc)

        # Wrap in paragraph
        para_id = str(random.randint(1000000000, 2147483647))
        wrapper = ET.Element(f'{HP}p')
        wrapper.set('id', para_id)
        wrapper.set('paraPrIDRef', '0')
        wrapper.set('styleIDRef', '0')
        wrapper.set('pageBreak', '0')
        wrapper.set('columnBreak', '0')
        wrapper.set('merged', '0')

        run = ET.SubElement(wrapper, f'{HP}run')
        run.set('charPrIDRef', '0')
        run.append(tbl)
        ET.SubElement(run, f'{HP}t')

        if insert_after_text:
            idx = self.find_para_by_text(insert_after_text)
            if idx >= 0:
                self.section_root.insert(idx + 1, wrapper)
            else:
                self.section_root.append(wrapper)
        elif insert_at_index is not None:
            self.section_root.insert(insert_at_index, wrapper)
        else:
            self.section_root.append(wrapper)

        return True

    # ── Header/Footer (머리말/꼬리말) ──

    def set_header_footer(
        self,
        header_text: Optional[str] = None,
        footer_text: Optional[str] = None,
        paraPrIDRef: str = '0',
        charPrIDRef: str = '0',
        styleIDRef: str = '10',
    ) -> bool:
        """Set header and/or footer text for the document.

        Creates paragraphs in the masterPage area via secPr.
        In hwpx, headers/footers are defined as paragraphs referenced
        from the section properties.

        Args:
            header_text: Text for page header (None = no change)
            footer_text: Text for page footer (None = no change)
            paraPrIDRef: Paragraph style for header/footer
            charPrIDRef: Character style for header/footer
            styleIDRef: Style ID (10=머리말, 11=꼬리말)
        """
        import random

        # Find secPr
        secPr = None
        secPr_parent = None
        for child in self.section_root:
            for elem in child.iter(f'{HP}secPr'):
                secPr = elem
                secPr_parent = child
                break
            if secPr is not None:
                break

        if secPr is None:
            return False

        # Ensure pagePr margin has space for header/footer
        pagePr = secPr.find(f'{HP}pagePr')
        if pagePr is not None:
            margin = pagePr.find(f'{HP}margin')
            if margin is not None:
                if header_text and int(margin.get('header', '0')) < 1417:
                    margin.set('header', '4251')
                if footer_text and int(margin.get('footer', '0')) < 1417:
                    margin.set('footer', '4251')

        # For header: insert a paragraph right after secPr's parent with header content
        # In practice, hwpx headers/footers work best when edited in 한글 directly.
        # We add a simple text paragraph that serves as a visual header/footer.

        if header_text:
            para = ET.Element(f'{HP}p')
            para.set('id', str(random.randint(1000000000, 2147483647)))
            para.set('paraPrIDRef', paraPrIDRef)
            para.set('styleIDRef', '10')  # 머리말 style
            para.set('pageBreak', '0')
            para.set('columnBreak', '0')
            para.set('merged', '0')
            run = ET.SubElement(para, f'{HP}run')
            run.set('charPrIDRef', charPrIDRef)
            t = ET.SubElement(run, f'{HP}t')
            t.text = header_text
            # Insert at beginning of document
            self.section_root.insert(1, para)

        if footer_text:
            para = ET.Element(f'{HP}p')
            para.set('id', str(random.randint(1000000000, 2147483647)))
            para.set('paraPrIDRef', paraPrIDRef)
            para.set('styleIDRef', '11')  # 꼬리말 style
            para.set('pageBreak', '0')
            para.set('columnBreak', '0')
            para.set('merged', '0')
            run = ET.SubElement(para, f'{HP}run')
            run.set('charPrIDRef', charPrIDRef)
            t = ET.SubElement(run, f'{HP}t')
            t.text = footer_text
            # Append at end
            self.section_root.append(para)

        return True

    # ── Footnote/Endnote (각주/미주) ──

    def add_footnote(
        self,
        after_text: str,
        note_text: str,
        note_type: str = 'footnote',
        paraPrIDRef: str = '0',
        charPrIDRef: str = '0',
    ) -> bool:
        """Add a footnote or endnote marker and content.

        In hwpx, footnotes use hp:ctrl with footnote elements.
        This creates a simplified footnote as a superscript number
        with the note text appended at the paragraph level.

        Args:
            after_text: Add footnote after the paragraph containing this text
            note_text: The footnote content text
            note_type: 'footnote' or 'endnote'
            paraPrIDRef, charPrIDRef: Style references
        """
        import random

        idx = self.find_para_by_text(after_text)
        if idx < 0:
            return False

        children = list(self.section_root)
        target_para = children[idx]

        # Count existing footnotes to determine number
        fn_count = 0
        for child in children:
            for t in child.iter(f'{HP}t'):
                if t.text and t.text.strip().startswith('[주'):
                    fn_count += 1
        fn_num = fn_count + 1

        # Add superscript marker to the target paragraph's last run
        runs = list(target_para.findall(f'{HP}run'))
        if runs:
            last_run = runs[-1]
            # Find the last t element
            t_elems = list(last_run.findall(f'{HP}t'))
            if t_elems:
                current = t_elems[-1].text or ''
                t_elems[-1].text = current + f' [{fn_num}]'

        # Create footnote content paragraph
        note_para = ET.Element(f'{HP}p')
        note_para.set('id', str(random.randint(1000000000, 2147483647)))
        note_para.set('paraPrIDRef', paraPrIDRef)
        note_para.set('styleIDRef', '12' if note_type == 'footnote' else '13')
        note_para.set('pageBreak', '0')
        note_para.set('columnBreak', '0')
        note_para.set('merged', '0')

        run = ET.SubElement(note_para, f'{HP}run')
        run.set('charPrIDRef', charPrIDRef)
        t = ET.SubElement(run, f'{HP}t')
        t.text = f'[주{fn_num}] {note_text}'

        # Insert footnote text right after the target paragraph
        self.section_root.insert(idx + 1, note_para)
        return True

    # ── Bullet/Numbered list (글머리 기호/번호 목록) ──

    def add_list(
        self,
        items: list[str],
        list_type: str = 'bullet',
        insert_after_text: Optional[str] = None,
        insert_at_index: Optional[int] = None,
        paraPrIDRef: str = '0',
        charPrIDRef: str = '0',
        styleIDRef: str = '0',
        indent_per_level: int = 800,
    ) -> int:
        """Add a bullet or numbered list.

        Args:
            items: List items. Prefix with spaces for nesting (2 spaces = 1 level)
            list_type: 'bullet' (●, ○, -), 'number' (1., 2., 3.), 'roman' (i, ii, iii)
            insert_after_text: Insert after this text
            insert_at_index: Insert at this index
            paraPrIDRef, charPrIDRef, styleIDRef: Style references
            indent_per_level: Indent in hwpx units per nesting level

        Returns:
            Number of list items inserted
        """
        import random

        bullets = {'bullet': ['●', '○', '-', '·'], 'number': [], 'roman': []}
        counters = [0, 0, 0, 0]  # per-level counters

        # Find insertion point
        insert_pos = len(list(self.section_root))
        if insert_after_text:
            idx = self.find_para_by_text(insert_after_text)
            if idx >= 0:
                insert_pos = idx + 1
        elif insert_at_index is not None:
            insert_pos = insert_at_index

        count = 0
        for item in items:
            # Determine nesting level from leading spaces
            stripped = item.lstrip()
            level = (len(item) - len(stripped)) // 2

            # Generate prefix
            if list_type == 'bullet':
                prefix = bullets['bullet'][min(level, 3)] + ' '
            elif list_type == 'number':
                counters[level] += 1
                # Reset deeper levels
                for deeper in range(level + 1, 4):
                    counters[deeper] = 0
                prefix = f'{counters[level]}. '
            elif list_type == 'roman':
                counters[level] += 1
                roman_map = {1: 'i', 2: 'ii', 3: 'iii', 4: 'iv', 5: 'v',
                             6: 'vi', 7: 'vii', 8: 'viii', 9: 'ix', 10: 'x'}
                prefix = f'{roman_map.get(counters[level], str(counters[level]))}. '
            else:
                prefix = ''

            text = prefix + stripped

            para = ET.Element(f'{HP}p')
            para.set('id', str(random.randint(1000000000, 2147483647)))
            para.set('paraPrIDRef', paraPrIDRef)
            para.set('styleIDRef', styleIDRef)
            para.set('pageBreak', '0')
            para.set('columnBreak', '0')
            para.set('merged', '0')

            run = ET.SubElement(para, f'{HP}run')
            run.set('charPrIDRef', charPrIDRef)
            t = ET.SubElement(run, f'{HP}t')
            t.text = text

            self.section_root.insert(insert_pos + count, para)
            count += 1

        return count

    # ── Column layout (다단) ──

    def set_columns(
        self,
        col_count: int = 2,
        gap: int = 1134,
        after_text: Optional[str] = None,
        at_index: Optional[int] = None,
    ) -> bool:
        """Insert a column layout change (다단 편집).

        In hwpx, column layout is controlled by hp:ctrl > hp:colPr.

        Args:
            col_count: Number of columns (1=single, 2=double, etc.)
            gap: Gap between columns in hwpx units (1134 ≈ 4mm)
            after_text: Insert column break after this text
            at_index: Insert at this child index
        """
        import random

        # Create a paragraph with colPr control
        para = ET.Element(f'{HP}p')
        para.set('id', str(random.randint(1000000000, 2147483647)))
        para.set('paraPrIDRef', '0')
        para.set('styleIDRef', '0')
        para.set('pageBreak', '0')
        para.set('columnBreak', '0')
        para.set('merged', '0')

        run = ET.SubElement(para, f'{HP}run')
        run.set('charPrIDRef', '0')

        ctrl = ET.SubElement(run, f'{HP}ctrl')
        colPr = ET.SubElement(ctrl, f'{HP}colPr')
        colPr.set('id', '')
        colPr.set('type', 'NEWSPAPER')
        colPr.set('layout', 'LEFT')
        colPr.set('colCount', str(col_count))
        colPr.set('sameSz', '1')
        colPr.set('sameGap', str(gap))

        t = ET.SubElement(run, f'{HP}t')

        if after_text:
            idx = self.find_para_by_text(after_text)
            if idx >= 0:
                self.section_root.insert(idx + 1, para)
                return True
        elif at_index is not None:
            self.section_root.insert(at_index, para)
            return True
        return False

    # ── Watermark (워터마크) ──

    def add_watermark(
        self,
        text: str = 'DRAFT',
        insert_at_index: int = 1,
        paraPrIDRef: str = '0',
        charPrIDRef: str = '0',
    ) -> bool:
        """Add a text watermark paragraph.

        Creates a light-colored, large text paragraph that serves
        as a visual watermark. For true watermarks (behind text on every page),
        한글's masterPage feature is required.

        Args:
            text: Watermark text
            insert_at_index: Where to insert
            paraPrIDRef, charPrIDRef: Style references
        """
        import random

        para = ET.Element(f'{HP}p')
        para.set('id', str(random.randint(1000000000, 2147483647)))
        para.set('paraPrIDRef', paraPrIDRef)
        para.set('styleIDRef', '0')
        para.set('pageBreak', '0')
        para.set('columnBreak', '0')
        para.set('merged', '0')

        run = ET.SubElement(para, f'{HP}run')
        run.set('charPrIDRef', charPrIDRef)
        t = ET.SubElement(run, f'{HP}t')
        t.text = text

        self.section_root.insert(insert_at_index, para)
        return True

    # ── Image operations ──

    @staticmethod
    def _get_image_dimensions(image_path: str) -> tuple[int, int]:
        """Get image dimensions (width, height) in pixels from file header."""
        ext = Path(image_path).suffix.lower()
        with open(image_path, 'rb') as f:
            data = f.read(32)

        if ext == '.png':
            if data[:8] == b'\x89PNG\r\n\x1a\n':
                w = struct.unpack('>I', data[16:20])[0]
                h = struct.unpack('>I', data[20:24])[0]
                return w, h
        elif ext in ('.jpg', '.jpeg'):
            with open(image_path, 'rb') as f:
                f.read(2)  # SOI marker
                while True:
                    marker = f.read(2)
                    if len(marker) < 2:
                        break
                    if marker[0] != 0xFF:
                        break
                    if marker[1] in (0xC0, 0xC1, 0xC2):
                        f.read(3)  # length + precision
                        h = struct.unpack('>H', f.read(2))[0]
                        w = struct.unpack('>H', f.read(2))[0]
                        return w, h
                    else:
                        length = struct.unpack('>H', f.read(2))[0]
                        f.read(length - 2)
        elif ext == '.bmp':
            if data[:2] == b'BM':
                w = struct.unpack('<I', data[18:22])[0]
                h = abs(struct.unpack('<i', data[22:26])[0])
                return w, h

        # Fallback: assume 800x600
        return 800, 600

    def insert_image(
        self,
        image_path: str,
        insert_after_text: Optional[str] = None,
        insert_at_index: Optional[int] = None,
        width_cm: float = 15.0,
        height_cm: Optional[float] = None,
        image_id: Optional[str] = None,
        text_wrap: str = 'TOP_AND_BOTTOM',
        paraPrIDRef: str = '0',
        charPrIDRef: str = '0',
    ) -> str:
        """Insert an image into the document.

        Uses verified hwpx pic structure (from sample analysis).
        Modifies: BinData/, content.hpf, section0.xml. No header.xml changes.

        Args:
            image_path: Path to the image file (PNG, JPG, BMP)
            insert_after_text: Insert after paragraph containing this text
            insert_at_index: Insert at this child index (alternative)
            width_cm: Display width in centimeters (default 15cm)
            height_cm: Display height in cm (auto from aspect ratio if None)
            image_id: Unique ID for the image (auto-generated if None)
            text_wrap: Text wrapping: TOP_AND_BOTTOM, SQUARE, NONE, etc.
            paraPrIDRef: Paragraph style for the image paragraph
            charPrIDRef: Character style for the image run

        Returns:
            The image_id used
        """
        img_path = Path(image_path)
        if not img_path.exists():
            raise FileNotFoundError(f"Image not found: {image_path}")

        fmt = img_path.suffix.lower().lstrip('.')
        mime_map = {'png': 'image/png', 'jpg': 'image/jpeg', 'jpeg': 'image/jpeg',
                    'bmp': 'image/bmp', 'gif': 'image/gif'}
        mime = mime_map.get(fmt, f'image/{fmt}')

        # Generate unique image ID
        if image_id is None:
            existing = [k for k in self.zfiles.keys() if k.startswith('BinData/')]
            image_id = f'image{len(existing) + 1}'

        bin_path = f'BinData/{image_id}.{fmt}'

        # Get image dimensions
        px_w, px_h = self._get_image_dimensions(image_path)
        # Display size: 1 cm = 2835 hwpx units
        disp_w = int(width_cm * 2835)
        if height_cm is not None:
            disp_h = int(height_cm * 2835)
        else:
            disp_h = int(disp_w * px_h / px_w) if px_w > 0 else disp_w
        # orgSz = display size (matches sample_pic.hwpx pattern)
        org_w = disp_w
        org_h = disp_h
        # imgDim/imgClip use fixed 30000-based scale
        dim_w = 30000
        dim_h = int(dim_w * px_h / px_w) if px_w > 0 else 15000

        # Generate unique IDs
        import random
        pic_id = str(random.randint(1000000000, 2147483647))
        inst_id = str(random.randint(1000000000, 2147483647))
        para_id = str(random.randint(1000000000, 2147483647))

        # 1. Add image binary to BinData/
        with open(image_path, 'rb') as f:
            self.zfiles[bin_path] = f.read()

        # 2. Update content.hpf manifest (NO header.xml modification needed)
        if 'Contents/content.hpf' in self.zfiles:
            hpf = self.zfiles['Contents/content.hpf'].decode('utf-8')
            item_xml = f'<opf:item id="{image_id}" href="{bin_path}" media-type="{mime}" isEmbeded="1"/>'
            for close_tag in ['</opf:manifest>', '</manifest>']:
                if close_tag in hpf:
                    hpf = hpf.replace(close_tag, f'{item_xml}{close_tag}')
                    break
            self.zfiles['Contents/content.hpf'] = hpf.encode('utf-8')

        # 3. Build pic XML string (verified structure from sample)
        # Uses string injection to avoid namespace issues with ElementTree
        img_name = img_path.name
        pic_xml = (
            f'<hp:p id="{para_id}" paraPrIDRef="{paraPrIDRef}" styleIDRef="0"'
            f' pageBreak="0" columnBreak="0" merged="0">'
            f'<hp:run charPrIDRef="{charPrIDRef}">'
            f'<hp:pic id="{pic_id}" zOrder="0" numberingType="PICTURE"'
            f' textWrap="{text_wrap}" textFlow="BOTH_SIDES" lock="0"'
            f' dropcapstyle="None" href="" groupLevel="0" instid="{inst_id}" reverse="0">'
            f'<hp:offset x="0" y="0"/>'
            f'<hp:orgSz width="{org_w}" height="{org_h}"/>'
            f'<hp:curSz width="0" height="0"/>'
            f'<hp:flip horizontal="0" vertical="0"/>'
            f'<hp:rotationInfo angle="0"/>'
            f'<hp:renderingInfo>'
            f'<hc:transMatrix e1="1" e2="0" e3="0" e4="0" e5="1" e6="0"/>'
            f'<hc:scaMatrix e1="1" e2="0" e3="0" e4="0" e5="1" e6="0"/>'
            f'<hc:rotMatrix e1="1" e2="0" e3="0" e4="0" e5="1" e6="0"/>'
            f'</hp:renderingInfo>'
            f'<hp:imgRect>'
            f'<hc:pt0 x="0" y="0"/>'
            f'<hc:pt1 x="{disp_w}" y="0"/>'
            f'<hc:pt2 x="{disp_w}" y="{disp_h}"/>'
            f'<hc:pt3 x="0" y="{disp_h}"/>'
            f'</hp:imgRect>'
            f'<hp:imgClip left="0" right="{dim_w}" top="0" bottom="{dim_h}"/>'
            f'<hp:inMargin left="0" right="0" top="0" bottom="0"/>'
            f'<hp:imgDim dimwidth="{dim_w}" dimheight="{dim_h}"/>'
            f'<hc:img binaryItemIDRef="{image_id}" bright="0" contrast="0"'
            f' effect="REAL_PIC" alpha="0"/>'
            f'<hp:effects/>'
            f'<hp:sz width="{disp_w}" widthRelTo="ABSOLUTE"'
            f' height="{disp_h}" heightRelTo="ABSOLUTE" protect="0"/>'
            f'<hp:pos treatAsChar="1" affectLSpacing="0" flowWithText="1"'
            f' allowOverlap="1" holdAnchorAndSO="0"'
            f' vertRelTo="PARA" horzRelTo="PARA"'
            f' vertAlign="TOP" horzAlign="LEFT"'
            f' vertOffset="0" horzOffset="0"/>'
            f'<hp:outMargin left="0" right="0" top="0" bottom="0"/>'
            f'<hp:shapeComment/>'
            f'</hp:pic>'
            f'<hp:t/>'
            f'</hp:run></hp:p>'
        )

        # Store pic XML for injection during save (string-based, not ET-based)
        if not hasattr(self, '_pending_pic_inserts'):
            self._pending_pic_inserts = []

        # Determine insertion target
        insert_target = None
        if insert_after_text:
            insert_target = ('after_text', insert_after_text)
        elif insert_at_index is not None:
            insert_target = ('at_index', insert_at_index)
        else:
            insert_target = ('end', None)

        self._pending_pic_inserts.append((pic_xml, insert_target))
        return image_id

    # -- Content extraction operations --

    def _get_para_text(self, para: ET.Element) -> str:
        """Extract all text from a paragraph element."""
        texts = []
        for t in para.iter(f'{HP}t'):
            if t.text:
                texts.append(t.text)
        return ''.join(texts)

    def _get_context_text(self, child_idx: int, direction: int, count: int = 2) -> str:
        """Get text from paragraphs before/after a given child index.

        Args:
            child_idx: Index of the reference child element.
            direction: -1 for before, +1 for after.
            count: Number of paragraphs to collect context from.

        Returns:
            Concatenated text from surrounding paragraphs.
        """
        children = self.get_children()
        texts = []
        for offset in range(1, count + 1):
            idx = child_idx + (direction * offset)
            if 0 <= idx < len(children):
                child = children[idx]
                if child.find(f'.//{HP}tbl') is not None:
                    continue
                if child.find(f'.//{HP}pic') is not None:
                    continue
                text = self._get_para_text(child).strip()
                if text:
                    texts.append(text)
        return ' '.join(texts)

    def _extract_table_data(self, tbl: ET.Element) -> dict:
        """Extract structured data from a table element.

        Returns:
            Dict with rows, cols, header_text, and data (2D array of cell text).
        """
        rows = list(tbl.findall(f'{HP}tr'))
        if not rows:
            return {'rows': 0, 'cols': 0, 'header_text': '', 'data': []}

        # Header text from first row
        header_texts = [t.text for t in rows[0].iter(f'{HP}t') if t.text]
        header_text = ''.join(header_texts).strip()

        # Extract all cell data
        data = []
        max_cols = 0
        for row in rows:
            cells = list(row.findall(f'{HP}tc'))
            row_data = []
            for cell in cells:
                subList = cell.find(f'{HP}subList')
                container = subList if subList is not None else cell
                cell_texts = []
                for p in container.findall(f'{HP}p'):
                    for t in p.iter(f'{HP}t'):
                        if t.text:
                            cell_texts.append(t.text)
                row_data.append(''.join(cell_texts).strip())
            data.append(row_data)
            max_cols = max(max_cols, len(row_data))

        return {
            'rows': len(rows),
            'cols': max_cols,
            'header_text': header_text[:80],
            'data': data,
        }

    def extract_all(self, output_dir: str) -> dict:
        """Extract ALL content from the document: text, images, and tables.

        Args:
            output_dir: Directory to save extracted image files.

        Returns:
            Dict with sections, images, and tables lists.
        """
        os.makedirs(output_dir, exist_ok=True)
        children = list(self.section_root)

        sections = []
        images = []
        tables = []
        table_idx = 0

        for i, child in enumerate(children):
            para_pr = child.get('paraPrIDRef', '?')
            # Collect charPrIDRef from runs
            char_prs = []
            for run in child.findall(f'{HP}run'):
                cid = run.get('charPrIDRef', '')
                if cid and cid not in char_prs:
                    char_prs.append(cid)
            char_pr = char_prs[0] if char_prs else '?'

            is_table = child.find(f'.//{HP}tbl') is not None
            is_image = child.find(f'.//{HP}pic') is not None

            text = self._get_para_text(child).strip()

            sections.append({
                'index': i,
                'text': text[:200],
                'paraPrIDRef': para_pr,
                'charPrIDRef': char_pr,
                'is_table': is_table,
                'is_image': is_image,
            })

            # Extract table data
            if is_table:
                tbl = child.find(f'.//{HP}tbl')
                if tbl is not None:
                    tbl_data = self._extract_table_data(tbl)
                    tbl_data['index'] = table_idx
                    tables.append(tbl_data)
                    table_idx += 1

            # Extract images
            if is_image:
                for pic in child.iter(f'{HP}pic'):
                    img_elem = pic.find(f'.//{HC}img')
                    if img_elem is None:
                        continue
                    bin_ref = img_elem.get('binaryItemIDRef', '')
                    if not bin_ref:
                        continue

                    # Find the matching BinData file
                    saved_path = ''
                    img_format = ''
                    size_bytes = 0
                    for zname in self.zfiles:
                        if zname.startswith('BinData/') and bin_ref in zname:
                            img_data = self.zfiles[zname]
                            img_format = zname.rsplit('.', 1)[-1] if '.' in zname else 'bin'
                            size_bytes = len(img_data)
                            saved_path = os.path.join(output_dir, f'{bin_ref}.{img_format}')
                            with open(saved_path, 'wb') as f:
                                f.write(img_data)
                            break

                    context_before = self._get_context_text(i, -1, 2)
                    context_after = self._get_context_text(i, +1, 2)

                    images.append({
                        'image_id': bin_ref,
                        'format': img_format,
                        'size_bytes': size_bytes,
                        'context_before': context_before,
                        'context_after': context_after,
                        'saved_path': saved_path,
                    })

        return {
            'sections': sections,
            'images': images,
            'tables': tables,
        }

    def extract_images(self, output_dir: str) -> list[dict]:
        """Extract only images from the document with position context.

        Args:
            output_dir: Directory to save extracted image files.

        Returns:
            List of dicts with image_id, format, size_bytes, context_before,
            context_after, and saved_path.
        """
        os.makedirs(output_dir, exist_ok=True)
        children = list(self.section_root)
        images = []

        for i, child in enumerate(children):
            for pic in child.iter(f'{HP}pic'):
                img_elem = pic.find(f'.//{HC}img')
                if img_elem is None:
                    continue
                bin_ref = img_elem.get('binaryItemIDRef', '')
                if not bin_ref:
                    continue

                saved_path = ''
                img_format = ''
                size_bytes = 0
                for zname in self.zfiles:
                    if zname.startswith('BinData/') and bin_ref in zname:
                        img_data = self.zfiles[zname]
                        img_format = zname.rsplit('.', 1)[-1] if '.' in zname else 'bin'
                        size_bytes = len(img_data)
                        saved_path = os.path.join(output_dir, f'{bin_ref}.{img_format}')
                        with open(saved_path, 'wb') as f:
                            f.write(img_data)
                        break

                context_before = self._get_context_text(i, -1, 2)
                context_after = self._get_context_text(i, +1, 2)

                images.append({
                    'image_id': bin_ref,
                    'format': img_format,
                    'size_bytes': size_bytes,
                    'context_before': context_before,
                    'context_after': context_after,
                    'saved_path': saved_path,
                })

        return images

    def read_text(self) -> list[dict]:
        """Read text content organized by logical sections.

        Returns:
            List of dicts with section_type, text, paraPrIDRef, charPrIDRef,
            and child_index for each text block.
        """
        children = list(self.section_root)
        result = []

        for i, child in enumerate(children):
            para_pr = child.get('paraPrIDRef', '?')
            char_prs = []
            for run in child.findall(f'{HP}run'):
                cid = run.get('charPrIDRef', '')
                if cid and cid not in char_prs:
                    char_prs.append(cid)
            char_pr = char_prs[0] if char_prs else '?'

            # Determine section type
            is_table = child.find(f'.//{HP}tbl') is not None
            is_image = child.find(f'.//{HP}pic') is not None

            if is_table:
                # Extract table header text
                tbl = child.find(f'.//{HP}tbl')
                if tbl is not None:
                    rows = list(tbl.findall(f'{HP}tr'))
                    if rows:
                        header_texts = [t.text for t in rows[0].iter(f'{HP}t') if t.text]
                        result.append({
                            'child_index': i,
                            'section_type': 'table_header',
                            'text': ''.join(header_texts).strip()[:200],
                            'paraPrIDRef': para_pr,
                            'charPrIDRef': char_pr,
                        })
                continue

            if is_image:
                continue

            text = self._get_para_text(child).strip()
            if not text:
                continue

            # Classify: heading if bold or large font
            section_type = 'body'
            if char_pr != '?':
                info = self._charpr_cache.get(char_pr, {})
                if info:
                    if info.get('bold') or info.get('height', 0) >= 1200:
                        section_type = 'heading'

            result.append({
                'child_index': i,
                'section_type': section_type,
                'text': text[:200],
                'paraPrIDRef': para_pr,
                'charPrIDRef': char_pr,
            })

        return result

    def delete_tables_by_header(self, header_texts: list[str]) -> int:
        """Delete tables matching any of the given header texts.

        Args:
            header_texts: List of text strings to match against first row of tables.

        Returns:
            Number of tables deleted.
        """
        tables = self.get_tables()
        deleted = 0

        para_indices = []
        for header in header_texts:
            for pi, tbl in tables:
                rows = list(tbl.findall(f'{HP}tr'))
                if rows:
                    texts = [t.text for t in rows[0].iter(f'{HP}t') if t.text]
                    first = ''.join(texts)
                    if header in first:
                        para_indices.append(pi)
                        deleted += 1
                        break

        self.delete_elements(para_indices)
        return deleted

    def apply_template_styles(
        self,
        template_doc: 'HwpxDocument',
        content: dict,
        include_images: bool = True,
        include_tables: bool = True,
        image_dir: str = '',
    ):
        """Apply template styles to content and build the output document.

        Replaces all root children with content paragraphs styled from the template.

        Args:
            template_doc: Opened HwpxDocument used as the style source.
            content: Dict with 'sections' (list of text blocks), 'images' (list),
                     and 'tables' (list) as returned by extract_all.
            include_images: Whether to re-insert images from source.
            include_tables: Whether to re-insert table structures from source.
            image_dir: Directory containing extracted images.
        """
        # Analyze template styles: collect paraPrIDRef/charPrIDRef patterns
        template_children = list(template_doc.section_root)
        template_styles = []
        template_para = None

        for child in template_children:
            if child.find(f'.//{HP}tbl') is not None:
                continue
            if child.find(f'.//{HP}pic') is not None:
                continue
            para_pr = child.get('paraPrIDRef', '0')
            char_pr = '0'
            for run in child.findall(f'{HP}run'):
                char_pr = run.get('charPrIDRef', '0')
                break
            text = self._get_para_text(child).strip()
            if text:
                template_styles.append({
                    'paraPrIDRef': para_pr,
                    'charPrIDRef': char_pr,
                    'is_heading': False,
                })
                if template_para is None:
                    template_para = child

        # Classify template styles: heading vs body
        for ts in template_styles:
            info = template_doc.get_charpr_info(ts['charPrIDRef'])
            if info and (info.get('bold') or info.get('height', 0) >= 1200):
                ts['is_heading'] = True

        # Find default heading and body styles from template
        heading_style = None
        body_style = None
        for ts in template_styles:
            if ts['is_heading'] and heading_style is None:
                heading_style = ts
            elif not ts['is_heading'] and body_style is None:
                body_style = ts

        if body_style is None and template_styles:
            body_style = template_styles[0]
        if heading_style is None:
            heading_style = body_style

        # Need a template paragraph element to clone from
        if template_para is None:
            if template_children:
                template_para = template_children[0]
            else:
                return

        # Clear existing content from this document
        for child in list(self.section_root):
            self.section_root.remove(child)

        # Build content paragraphs with template styles
        sections = content.get('sections', [])
        content_tables = content.get('tables', []) if include_tables else []
        content_images = content.get('images', []) if include_images else []

        # Track which table/image indices we have processed
        table_queue = list(content_tables)
        image_queue = list(content_images)

        for sec in sections:
            if sec.get('is_table') and table_queue:
                # Re-insert a table from source: create placeholder paragraph
                tbl_data = table_queue.pop(0)
                style = body_style or {'paraPrIDRef': '0', 'charPrIDRef': '0'}
                header = tbl_data.get('header_text', '[Table]')
                new_para = self.clone_para_with_text(
                    template_para, f'[Table: {header}]',
                    paraPrIDRef=style['paraPrIDRef'],
                    charPrIDRef=style['charPrIDRef'],
                )
                self.section_root.append(new_para)
                continue

            if sec.get('is_image') and image_queue:
                img_info = image_queue.pop(0)
                saved = img_info.get('saved_path', '')
                if saved and os.path.exists(saved):
                    # Insert image using existing mechanism
                    self.insert_image(
                        image_path=saved,
                        insert_at_index=None,
                    )
                    # Image will be injected at end during save
                continue

            text = sec.get('text', '').strip()
            if not text:
                continue

            # Determine style based on section type
            sec_type = sec.get('section_type', 'body')
            if sec_type == 'heading' and heading_style:
                style = heading_style
            else:
                style = body_style or {'paraPrIDRef': '0', 'charPrIDRef': '0'}

            new_para = self.clone_para_with_text(
                template_para, text,
                paraPrIDRef=style['paraPrIDRef'],
                charPrIDRef=style['charPrIDRef'],
            )
            self.section_root.append(new_para)

    # -- Tool 12: replace_text --

    def replace_text(self, find: str, replace: str, match_case: bool = True) -> int:
        """Find and replace text across the entire document.

        Iterates ALL hp:t elements in section_root (both root paragraphs
        and table cells).

        Args:
            find: Text string to search for.
            replace: Replacement text string.
            match_case: If True, perform case-sensitive matching.

        Returns:
            Number of replacements made.
        """
        count = 0
        for t_elem in self.section_root.iter(f'{HP}t'):
            if t_elem.text is None:
                continue
            if match_case:
                if find in t_elem.text:
                    t_elem.text = t_elem.text.replace(find, replace)
                    count += 1
            else:
                import re
                pattern = re.compile(re.escape(find), re.IGNORECASE)
                new_text = pattern.sub(replace, t_elem.text)
                if new_text != t_elem.text:
                    t_elem.text = new_text
                    count += 1
        return count

    # -- Tool 13: add_paragraph --

    def add_paragraph(
        self,
        text: str,
        insert_after_text: Optional[str] = None,
        insert_at_index: Optional[int] = None,
        paraPrIDRef: str = '0',
        charPrIDRef: str = '0',
    ) -> bool:
        """Insert a new paragraph at a specific position with specified style.

        Finds a nearby paragraph to use as structural template (deep copy),
        sets text, paraPrIDRef, charPrIDRef, removes linesegarray, and
        inserts at the specified position.

        Args:
            text: Text content for the new paragraph.
            insert_after_text: Insert after the paragraph containing this text.
            insert_at_index: Insert at this child index (alternative).
            paraPrIDRef: Paragraph style reference ID.
            charPrIDRef: Character style reference ID.

        Returns:
            True if the paragraph was successfully inserted.
        """
        children = list(self.section_root)
        if not children:
            return False

        # Determine insertion position and find template paragraph
        insert_pos = len(children)  # default: append at end
        template_para = None

        if insert_after_text is not None:
            idx = self.find_para_by_text(insert_after_text)
            if idx >= 0:
                insert_pos = idx + 1
                template_para = children[idx]
            else:
                return False
        elif insert_at_index is not None:
            insert_pos = min(insert_at_index, len(children))
            # Use nearby paragraph as template
            if insert_pos > 0:
                template_para = children[insert_pos - 1]
            else:
                template_para = children[0]

        # Fallback template: first non-table child
        if template_para is None:
            for child in children:
                if child.find(f'.//{HP}tbl') is None:
                    template_para = child
                    break
        if template_para is None:
            template_para = children[0]

        # Clone and configure the new paragraph
        new_para = self.clone_para_with_text(
            template_para, text,
            paraPrIDRef=paraPrIDRef,
            charPrIDRef=charPrIDRef,
        )

        self.section_root.insert(insert_pos, new_para)
        return True

    # -- Tool 14: add_table --

    def add_table(
        self,
        headers: list[str],
        rows: list[list[str]],
        insert_after_text: Optional[str] = None,
        clone_from_header: Optional[str] = None,
    ) -> bool:
        """Create and insert a new table.

        If clone_from_header is provided, finds an existing table, deep copies it,
        resizes rows, and fills data. Otherwise builds a minimal table from scratch.

        Args:
            headers: List of header column texts.
            rows: List of data rows, each a list of cell texts.
            insert_after_text: Insert after the paragraph containing this text.
            clone_from_header: Header text of an existing table to clone structure from.

        Returns:
            True if the table was successfully created and inserted.
        """
        children = list(self.section_root)
        total_rows = 1 + len(rows)  # header row + data rows
        num_cols = len(headers)

        if clone_from_header:
            # Clone existing table
            _, source_tbl = self.find_table_by_header(clone_from_header)
            if source_tbl is None:
                return False

            # Find the parent paragraph that contains this table
            source_para = None
            for child in children:
                if child.find(f'.//{HP}tbl') is source_tbl:
                    source_para = child
                    break
            if source_para is None:
                return False

            new_para = copy.deepcopy(source_para)
            new_tbl = new_para.find(f'.//{HP}tbl')
            if new_tbl is None:
                return False

            existing_rows = list(new_tbl.findall(f'{HP}tr'))

            # Adjust row count: use last data row as template for adding
            if len(existing_rows) > 1:
                template_row = existing_rows[-1]
            else:
                template_row = existing_rows[0] if existing_rows else None

            # Remove excess rows or add missing rows
            while len(list(new_tbl.findall(f'{HP}tr'))) > total_rows:
                rows_now = list(new_tbl.findall(f'{HP}tr'))
                new_tbl.remove(rows_now[-1])

            while len(list(new_tbl.findall(f'{HP}tr'))) < total_rows:
                if template_row is not None:
                    new_row = copy.deepcopy(template_row)
                    new_tbl.append(new_row)

            # Fill headers in row 0
            final_rows = list(new_tbl.findall(f'{HP}tr'))
            if final_rows:
                header_cells = list(final_rows[0].findall(f'{HP}tc'))
                for ci, htext in enumerate(headers):
                    if ci < len(header_cells):
                        self.set_cell_text(header_cells[ci], htext)

            # Fill data rows
            for ri, row_data in enumerate(rows):
                if ri + 1 < len(final_rows):
                    data_cells = list(final_rows[ri + 1].findall(f'{HP}tc'))
                    for ci, ctext in enumerate(row_data):
                        if ci < len(data_cells):
                            self.set_cell_text(data_cells[ci], ctext)

            # Remove linesegarray from all paragraphs in the new table
            for p in new_tbl.iter(f'{HP}p'):
                for lsa in list(p.findall(f'{HP}linesegarray')):
                    p.remove(lsa)

            # Also remove from wrapper paragraph
            for lsa in new_para.findall(f'{HP}linesegarray'):
                new_para.remove(lsa)

        else:
            # Build minimal table from scratch
            # Find any paragraph to use as wrapper template
            wrapper_para = None
            for child in children:
                if child.find(f'.//{HP}tbl') is not None:
                    wrapper_para = child
                    break

            if wrapper_para is not None:
                new_para = copy.deepcopy(wrapper_para)
                # Replace the table inside
                old_tbl = new_para.find(f'.//{HP}tbl')
                if old_tbl is not None:
                    # Clear old rows
                    for old_row in list(old_tbl.findall(f'{HP}tr')):
                        old_tbl.remove(old_row)
                    new_tbl = old_tbl
                else:
                    new_tbl = ET.SubElement(new_para, f'{HP}tbl')
            else:
                # Create from scratch with minimal structure
                import random
                para_id = str(random.randint(1000000000, 2147483647))
                new_para = ET.SubElement(self.section_root, f'{HP}p')
                new_para.set('id', para_id)
                new_para.set('paraPrIDRef', '0')
                new_para.set('styleIDRef', '0')
                new_para.set('pageBreak', '0')
                new_para.set('columnBreak', '0')
                new_para.set('merged', '0')
                run_elem = ET.SubElement(new_para, f'{HP}run')
                run_elem.set('charPrIDRef', '0')
                new_tbl = ET.SubElement(run_elem, f'{HP}tbl')
                # Remove from section_root since we will insert at position later
                self.section_root.remove(new_para)

            # Need a cell template - look for any existing table cell
            cell_template = None
            for existing_tbl_child in children:
                etbl = existing_tbl_child.find(f'.//{HP}tbl')
                if etbl is not None:
                    erow = etbl.find(f'{HP}tr')
                    if erow is not None:
                        cell_template = erow.find(f'{HP}tc')
                        break

            # Build rows
            for ri in range(total_rows):
                tr = ET.SubElement(new_tbl, f'{HP}tr')
                row_texts = headers if ri == 0 else (rows[ri - 1] if ri - 1 < len(rows) else [])
                for ci in range(num_cols):
                    if cell_template is not None:
                        tc = copy.deepcopy(cell_template)
                        tr.append(tc)
                    else:
                        tc = ET.SubElement(tr, f'{HP}tc')
                        sub_list = ET.SubElement(tc, f'{HP}subList')
                        p = ET.SubElement(sub_list, f'{HP}p')
                        p.set('paraPrIDRef', '0')
                        p.set('styleIDRef', '0')
                        p.set('pageBreak', '0')
                        p.set('columnBreak', '0')
                        p.set('merged', '0')
                        run = ET.SubElement(p, f'{HP}run')
                        run.set('charPrIDRef', '0')
                        t = ET.SubElement(run, f'{HP}t')
                        t.text = ''
                    cell_text = row_texts[ci] if ci < len(row_texts) else ''
                    self.set_cell_text(tc, cell_text)

            # Remove linesegarray from all paragraphs in new table
            for p in new_tbl.iter(f'{HP}p'):
                for lsa in list(p.findall(f'{HP}linesegarray')):
                    p.remove(lsa)
            for lsa in new_para.findall(f'{HP}linesegarray'):
                new_para.remove(lsa)

        # Insert at position
        insert_pos = len(list(self.section_root))
        if insert_after_text is not None:
            idx = self.find_para_by_text(insert_after_text)
            if idx >= 0:
                insert_pos = idx + 1

        self.section_root.insert(insert_pos, new_para)
        return True

    # -- Tool 15: add_page_break --

    def add_page_break(
        self,
        after_text: Optional[str] = None,
        at_index: Optional[int] = None,
    ) -> bool:
        """Insert a page break at a specific position.

        Sets the 'pageBreak' attribute to '1' on the target paragraph.

        Args:
            after_text: Set page break on the paragraph containing this text.
            at_index: Set page break on the paragraph at this child index.

        Returns:
            True if the page break was successfully set.
        """
        children = list(self.section_root)
        target = None

        if after_text is not None:
            idx = self.find_para_by_text(after_text)
            if idx >= 0:
                target = children[idx]
        elif at_index is not None:
            if 0 <= at_index < len(children):
                target = children[at_index]

        if target is None:
            return False

        target.set('pageBreak', '1')
        return True

    # -- Tool 16: validate_fill --

    def validate_fill(self, placeholders: Optional[list[str]] = None) -> dict:
        """Check for unfilled/empty cells and placeholder text in the document.

        Args:
            placeholders: List of placeholder strings to detect.
                Defaults to common Korean document placeholders.

        Returns:
            Dict with unfilled_cells, placeholder_found, and total_issues.
        """
        if placeholders is None:
            placeholders = ['○○○', '○○', 'OOO', '___', '※', '작성 요령', '삭제']

        unfilled_cells: list[dict] = []
        placeholder_found: list[dict] = []

        # Scan all table cells
        tables = self.get_tables()
        for table_idx, (_, tbl) in enumerate(tables):
            tbl_rows = list(tbl.findall(f'{HP}tr'))
            for ri, row in enumerate(tbl_rows):
                cells = list(row.findall(f'{HP}tc'))
                for ci, cell in enumerate(cells):
                    sub_list = cell.find(f'{HP}subList')
                    container = sub_list if sub_list is not None else cell
                    cell_texts = []
                    for p in container.findall(f'{HP}p'):
                        for t in p.iter(f'{HP}t'):
                            if t.text:
                                cell_texts.append(t.text)
                    cell_text = ''.join(cell_texts).strip()

                    # Check empty
                    if not cell_text:
                        unfilled_cells.append({
                            'table_index': table_idx,
                            'row': ri,
                            'col': ci,
                            'current_text': '',
                        })
                    else:
                        # Check placeholder
                        for ph in placeholders:
                            if ph in cell_text:
                                placeholder_found.append({
                                    'table_index': table_idx,
                                    'row': ri,
                                    'col': ci,
                                    'text': cell_text[:100],
                                    'location': 'table_cell',
                                })
                                break

        # Scan root paragraphs for placeholder text
        children = list(self.section_root)
        for i, child in enumerate(children):
            if child.find(f'.//{HP}tbl') is not None:
                continue
            text = self._get_para_text(child).strip()
            if not text:
                continue
            for ph in placeholders:
                if ph in text:
                    placeholder_found.append({
                        'index': i,
                        'text': text[:100],
                        'location': 'paragraph',
                    })
                    break

        total_issues = len(unfilled_cells) + len(placeholder_found)
        return {
            'unfilled_cells': unfilled_cells,
            'placeholder_found': placeholder_found,
            'total_issues': total_issues,
        }

    # -- Tool 17: export_to_markdown --

    def export_to_markdown(self) -> str:
        """Convert hwpx document to markdown format.

        Iterates all root children in order. Text paragraphs are detected
        as heading vs body by style (bold/large = heading). Tables are
        converted to markdown table format. Images get placeholder text.

        Returns:
            Complete markdown string.
        """
        children = list(self.section_root)
        md_lines: list[str] = []

        for child in children:
            is_table = child.find(f'.//{HP}tbl') is not None
            is_image = child.find(f'.//{HP}pic') is not None

            if is_image:
                # Find image ID
                for pic in child.iter(f'{HP}pic'):
                    img_elem = pic.find(f'.//{HC}img')
                    if img_elem is not None:
                        bin_ref = img_elem.get('binaryItemIDRef', 'unknown')
                        md_lines.append(f'[이미지: {bin_ref}]')
                        md_lines.append('')
                continue

            if is_table:
                tbl = child.find(f'.//{HP}tbl')
                if tbl is not None:
                    tbl_data = self._extract_table_data(tbl)
                    data = tbl_data.get('data', [])
                    if data:
                        # Header row
                        header = data[0]
                        md_lines.append('| ' + ' | '.join(header) + ' |')
                        md_lines.append('| ' + ' | '.join(['---'] * len(header)) + ' |')
                        # Data rows
                        for row in data[1:]:
                            # Pad row to match header length
                            padded = row + [''] * (len(header) - len(row))
                            md_lines.append('| ' + ' | '.join(padded[:len(header)]) + ' |')
                        md_lines.append('')
                continue

            # Text paragraph
            text = self._get_para_text(child).strip()
            if not text:
                md_lines.append('')
                continue

            # Detect heading by style
            char_prs = []
            for run in child.findall(f'{HP}run'):
                cid = run.get('charPrIDRef', '')
                if cid:
                    char_prs.append(cid)

            is_heading = False
            heading_level = 2
            if char_prs:
                info = self._charpr_cache.get(char_prs[0], {})
                if info:
                    height = info.get('height', 0)
                    bold = info.get('bold', False)
                    if bold or height >= 1200:
                        is_heading = True
                        if height >= 1800:
                            heading_level = 1
                        elif height >= 1400:
                            heading_level = 2
                        else:
                            heading_level = 3

            if is_heading:
                md_lines.append(f'{"#" * heading_level} {text}')
            else:
                md_lines.append(text)
            md_lines.append('')

        return '\n'.join(md_lines)

    # -- Tool 19: merge_sections --

    def merge_from(
        self,
        other_doc: 'HwpxDocument',
        start_text: Optional[str] = None,
        end_text: Optional[str] = None,
    ):
        """Merge content from another HwpxDocument into this one.

        Extracts paragraphs from other_doc (optionally between start_text
        and end_text), deep copies each into self.section_root, and copies
        any BinData images referenced by those paragraphs.

        Args:
            other_doc: Source HwpxDocument to merge content from.
            start_text: If provided, start copying from paragraph containing this text.
            end_text: If provided, stop copying at paragraph containing this text.
        """
        other_children = list(other_doc.section_root)

        # Determine range
        start_idx = 0
        end_idx = len(other_children)

        if start_text is not None:
            idx = other_doc.find_para_by_text(start_text)
            if idx >= 0:
                start_idx = idx

        if end_text is not None:
            idx = other_doc.find_para_by_text(end_text, start=start_idx + 1)
            if idx >= 0:
                end_idx = idx

        # Collect image references from the paragraphs being copied
        image_refs = set()
        for i in range(start_idx, end_idx):
            child = other_children[i]
            for img_elem in child.iter(f'{HC}img'):
                bin_ref = img_elem.get('binaryItemIDRef', '')
                if bin_ref:
                    image_refs.add(bin_ref)

        # Copy BinData images
        for ref in image_refs:
            for zname, zdata in other_doc.zfiles.items():
                if zname.startswith('BinData/') and ref in zname:
                    self.zfiles[zname] = zdata
                    # Update content.hpf manifest
                    if 'Contents/content.hpf' in self.zfiles:
                        hpf = self.zfiles['Contents/content.hpf'].decode('utf-8')
                        if ref not in hpf:
                            fmt = zname.rsplit('.', 1)[-1] if '.' in zname else 'bin'
                            mime_map = {
                                'png': 'image/png', 'jpg': 'image/jpeg',
                                'jpeg': 'image/jpeg', 'bmp': 'image/bmp',
                                'gif': 'image/gif',
                            }
                            mime = mime_map.get(fmt, f'image/{fmt}')
                            item_xml = (
                                f'<opf:item id="{ref}" href="{zname}"'
                                f' media-type="{mime}" isEmbeded="1"/>'
                            )
                            for close_tag in ['</opf:manifest>', '</manifest>']:
                                if close_tag in hpf:
                                    hpf = hpf.replace(close_tag, f'{item_xml}{close_tag}')
                                    break
                            self.zfiles['Contents/content.hpf'] = hpf.encode('utf-8')
                    break

        # Deep copy paragraphs into self
        for i in range(start_idx, end_idx):
            new_elem = copy.deepcopy(other_children[i])
            self.section_root.append(new_elem)

    # -- Tool 20: copy_table_style --

    def copy_table_with_data(
        self,
        source_header: str,
        new_headers: list[str],
        new_rows: list[list[str]],
        insert_after_text: Optional[str] = None,
    ) -> bool:
        """Clone an existing table's style/structure and fill with new data.

        Finds a source table by header text, deep copies it, adjusts
        row count, fills new headers and data, removes linesegarray,
        and inserts at position.

        Args:
            source_header: Header text of the source table to clone.
            new_headers: List of new header column texts.
            new_rows: List of data rows, each a list of cell texts.
            insert_after_text: Insert after the paragraph containing this text.

        Returns:
            True if the table was successfully created and inserted.
        """
        children = list(self.section_root)
        _, source_tbl = self.find_table_by_header(source_header)
        if source_tbl is None:
            return False

        # Find the parent paragraph that contains this table
        source_para = None
        for child in children:
            if child.find(f'.//{HP}tbl') is source_tbl:
                source_para = child
                break
        if source_para is None:
            return False

        # Deep copy the entire parent paragraph
        new_para = copy.deepcopy(source_para)
        new_tbl = new_para.find(f'.//{HP}tbl')
        if new_tbl is None:
            return False

        total_rows = 1 + len(new_rows)
        existing_rows = list(new_tbl.findall(f'{HP}tr'))

        # Use last data row (or first row) as template for cloning
        if len(existing_rows) > 1:
            template_row = existing_rows[-1]
        else:
            template_row = existing_rows[0] if existing_rows else None

        # Remove excess rows
        while len(list(new_tbl.findall(f'{HP}tr'))) > total_rows:
            rows_now = list(new_tbl.findall(f'{HP}tr'))
            new_tbl.remove(rows_now[-1])

        # Add missing rows
        while len(list(new_tbl.findall(f'{HP}tr'))) < total_rows:
            if template_row is not None:
                cloned_row = copy.deepcopy(template_row)
                new_tbl.append(cloned_row)

        # Fill headers in row 0
        final_rows = list(new_tbl.findall(f'{HP}tr'))
        if final_rows:
            header_cells = list(final_rows[0].findall(f'{HP}tc'))
            for ci, htext in enumerate(new_headers):
                if ci < len(header_cells):
                    self.set_cell_text(header_cells[ci], htext)

        # Fill data rows
        for ri, row_data in enumerate(new_rows):
            if ri + 1 < len(final_rows):
                data_cells = list(final_rows[ri + 1].findall(f'{HP}tc'))
                for ci, ctext in enumerate(row_data):
                    if ci < len(data_cells):
                        self.set_cell_text(data_cells[ci], ctext)

        # Remove linesegarray from all paragraphs in the new table
        for p in new_tbl.iter(f'{HP}p'):
            for lsa in list(p.findall(f'{HP}linesegarray')):
                p.remove(lsa)

        # Remove linesegarray from wrapper paragraph
        for lsa in new_para.findall(f'{HP}linesegarray'):
            new_para.remove(lsa)

        # Insert at position
        insert_pos = len(list(self.section_root))
        if insert_after_text is not None:
            # Re-read children to get current state
            current_children = list(self.section_root)
            for i, ch in enumerate(current_children):
                for t in ch.iter(f'{HP}t'):
                    if t.text and insert_after_text in t.text:
                        insert_pos = i + 1
                        break
                if insert_pos != len(current_children):
                    break

        self.section_root.insert(insert_pos, new_para)
        return True

    def save(self, output_path: str):
        """Save modified document to a new hwpx file."""
        xml_str = ET.tostring(self._section_roots[0], encoding='unicode', xml_declaration=True)

        # Ensure hc namespace is declared on root (needed for pic elements)
        if hasattr(self, '_pending_pic_inserts') and self._pending_pic_inserts:
            if 'xmlns:hc=' not in xml_str[:500]:
                xml_str = xml_str.replace(
                    '<hs:sec ',
                    '<hs:sec xmlns:hc="http://www.hancom.co.kr/hwpml/2011/core" ',
                    1
                )

            # Inject pic paragraphs via string manipulation
            for pic_xml, target in self._pending_pic_inserts:
                if target[0] == 'end':
                    xml_str = xml_str.replace('</hs:sec>', pic_xml + '</hs:sec>')
                elif target[0] == 'after_text':
                    search_text = target[1]
                    # Find the paragraph containing the text, insert after its closing </hp:p>
                    idx = xml_str.find(search_text)
                    if idx >= 0:
                        # Find next </hp:p> after the text
                        close_idx = xml_str.find('</hp:p>', idx)
                        if close_idx >= 0:
                            insert_at = close_idx + len('</hp:p>')
                            xml_str = xml_str[:insert_at] + pic_xml + xml_str[insert_at:]
                        else:
                            xml_str = xml_str.replace('</hs:sec>', pic_xml + '</hs:sec>')
                    else:
                        xml_str = xml_str.replace('</hs:sec>', pic_xml + '</hs:sec>')
                elif target[0] == 'at_index':
                    # Find the nth </hp:p> and insert after it
                    target_idx = target[1]
                    pos = 0
                    for _ in range(target_idx):
                        found = xml_str.find('</hp:p>', pos)
                        if found < 0:
                            break
                        pos = found + len('</hp:p>')
                    if pos > 0:
                        xml_str = xml_str[:pos] + pic_xml + xml_str[pos:]
                    else:
                        xml_str = xml_str.replace('</hs:sec>', pic_xml + '</hs:sec>')

            self._pending_pic_inserts.clear()

        self.zfiles['Contents/section0.xml'] = xml_str.encode('utf-8')

        # Write back any additional sections that may have been patched.
        section_names = sorted(
            (n for n in self.zfiles if re.match(r'Contents/section\d+\.xml$', n)),
            key=lambda n: int(re.search(r'(\d+)', Path(n).stem).group(1)),
        )
        for i, name in enumerate(section_names[1:], 1):
            if i < len(self._section_roots):
                sec_xml = ET.tostring(
                    self._section_roots[i], encoding='unicode', xml_declaration=True
                )
                self.zfiles[name] = sec_xml.encode('utf-8')

        if os.path.exists(output_path):
            os.remove(output_path)

        with zipfile.ZipFile(output_path, 'w', zipfile.ZIP_DEFLATED) as zout:
            for name, data in self.zfiles.items():
                if name == 'mimetype':
                    zout.writestr(name, data, compress_type=zipfile.ZIP_STORED)
                else:
                    zout.writestr(name, data)

        return os.path.getsize(output_path)


# -- Tool 18: compare_documents (standalone function) --

def compare_hwpx(path_a: str, path_b: str) -> dict:
    """Compare two hwpx files and find differences.

    Opens both documents and compares text content paragraph by paragraph.
    Reports added, removed, and modified paragraphs, plus table and image
    count differences.

    Args:
        path_a: Path to the first hwpx file.
        path_b: Path to the second hwpx file.

    Returns:
        Dict with added, removed, modified lists and a summary string.
    """
    doc_a = HwpxDocument(path_a)
    doc_a.open()
    doc_b = HwpxDocument(path_b)
    doc_b.open()

    # Extract paragraph texts from both documents
    def _extract_texts(doc: HwpxDocument) -> list[str]:
        texts = []
        for child in doc.section_root:
            para_texts = []
            for t in child.iter(f'{HP}t'):
                if t.text:
                    para_texts.append(t.text)
            texts.append(''.join(para_texts).strip())
        return texts

    texts_a = _extract_texts(doc_a)
    texts_b = _extract_texts(doc_b)

    # Compare paragraph by paragraph
    added: list[dict] = []
    removed: list[dict] = []
    modified: list[dict] = []

    max_len = max(len(texts_a), len(texts_b))
    for i in range(max_len):
        text_a = texts_a[i] if i < len(texts_a) else None
        text_b = texts_b[i] if i < len(texts_b) else None

        if text_a is None and text_b is not None:
            added.append({'index': i, 'text': text_b[:200]})
        elif text_a is not None and text_b is None:
            removed.append({'index': i, 'text': text_a[:200]})
        elif text_a != text_b:
            modified.append({
                'index': i,
                'before': (text_a or '')[:200],
                'after': (text_b or '')[:200],
            })

    # Compare table and image counts
    tables_a = len(doc_a.get_tables())
    tables_b = len(doc_b.get_tables())

    images_a = sum(
        1 for child in doc_a.section_root
        if child.find(f'.//{HP}pic') is not None
    )
    images_b = sum(
        1 for child in doc_b.section_root
        if child.find(f'.//{HP}pic') is not None
    )

    summary_parts = []
    summary_parts.append(f"Paragraphs: {len(texts_a)} -> {len(texts_b)}")
    summary_parts.append(f"Tables: {tables_a} -> {tables_b}")
    summary_parts.append(f"Images: {images_a} -> {images_b}")
    summary_parts.append(
        f"Changes: {len(added)} added, {len(removed)} removed, {len(modified)} modified"
    )

    return {
        'added': added,
        'removed': removed,
        'modified': modified,
        'tables_a': tables_a,
        'tables_b': tables_b,
        'images_a': images_a,
        'images_b': images_b,
        'summary': ' | '.join(summary_parts),
    }
