"""Document analysis functions extracted from MCP server."""

import json
import os
from collections import Counter

from src.hwpx_engine import HwpxDocument, HP


def analyze_template(template_path: str) -> dict:
    """Analyze an HWPX template to extract its structure, styles, and content areas.

    Returns dict with:
    - table_count: Number of tables
    - tables: List of tables with header text and row/col counts
    - styles: charPrIDRef -> font info mapping
    - fonts: Font ID -> name mapping
    - content_areas: Free-form content sections with their styles
    - font_distribution: Font size usage statistics
    """
    doc = HwpxDocument(template_path)
    doc.open()

    # Tables analysis
    tables_info = []
    tables = doc.get_tables()
    for idx, (child_idx, tbl) in enumerate(tables):
        rows = list(tbl.findall(f'{HP}tr'))
        header_texts = []
        if rows:
            header_texts = [t.text for t in rows[0].iter(f'{HP}t') if t.text]
        cols = 0
        if rows:
            cols = len(list(rows[0].findall(f'{HP}tc')))
        tables_info.append({
            'index': idx,
            'child_index': child_idx,
            'rows': len(rows),
            'cols': cols,
            'header': ''.join(header_texts)[:80],
        })

    # Content areas (root-level paragraphs between tables)
    content_areas = []
    children = doc.get_children()
    for i, child in enumerate(children):
        has_tbl = child.find(f'.//{HP}tbl') is not None
        if has_tbl:
            continue
        texts = []
        char_ids = []
        for run in child.iter(f'{HP}run'):
            cid = run.get('charPrIDRef', '?')
            char_ids.append(cid)
            for t in run.findall(f'{HP}t'):
                if t.text:
                    texts.append(t.text)
        text = ''.join(texts).strip()
        if not text:
            continue

        para_pr = child.get('paraPrIDRef', '?')
        style_id = child.get('styleIDRef', '?')
        unique_chars = list(dict.fromkeys(char_ids))[:3]

        # Get font info for first charPr
        font_info = ''
        if unique_chars:
            info = doc.get_charpr_info(unique_chars[0])
            if info:
                font_info = f"{info['pt']}pt {info['font_name']}"
                if info['bold']:
                    font_info += ' BOLD'

        content_areas.append({
            'index': i,
            'paraPrIDRef': para_pr,
            'charPrIDRef': unique_chars,
            'font': font_info,
            'text': text[:60],
        })

    # Font distribution
    font_dist = Counter()
    for run in doc.section_root.iter(f'{HP}run'):
        cid = run.get('charPrIDRef', '')
        info = doc.get_charpr_info(cid)
        if info:
            key = f"{info['pt']}pt {info['font_name']}"
            if info['bold']:
                key += ' BOLD'
            font_dist[key] += 1

    # Key styles summary
    charpr_all = doc.get_all_charpr()
    styles_summary = {}
    for cid, info in charpr_all.items():
        styles_summary[cid] = {
            'pt': info['pt'],
            'font': info['font_name'],
            'bold': info['bold'],
        }

    result = {
        'template_path': template_path,
        'total_children': len(children),
        'table_count': len(tables),
        'tables': tables_info,
        'content_areas': content_areas,
        'font_distribution': dict(font_dist.most_common(20)),
        'fonts': doc.get_font_map(),
        'styles': styles_summary,
    }
    return result


def inspect_output(hwpx_path: str) -> dict:
    """Inspect an HWPX file for style consistency and potential issues.

    Returns:
    - font_distribution: Font size/name usage counts
    - issues: List of potential problems (small fonts, mixed fonts, etc.)
    - table_count: Number of tables
    - paragraph_count: Number of root-level paragraphs
    """
    doc = HwpxDocument(hwpx_path)
    doc.open()

    issues = []

    # Font distribution
    font_dist = Counter()
    small_font_runs = 0
    total_runs = 0

    # Check root-level paragraphs
    root_fonts = Counter()
    for child in doc.section_root:
        if child.find(f'.//{HP}tbl') is not None:
            continue
        for run in child.findall(f'{HP}run'):
            total_runs += 1
            cid = run.get('charPrIDRef', '')
            info = doc.get_charpr_info(cid)
            if info:
                key = f"{info['pt']}pt {info['font_name']}"
                if info['bold']:
                    key += ' BOLD'
                root_fonts[key] += 1
                if info['height'] < 900:
                    small_font_runs += 1

    # Check table cells
    table_fonts = Counter()
    for run in doc.section_root.iter(f'{HP}run'):
        cid = run.get('charPrIDRef', '')
        info = doc.get_charpr_info(cid)
        if info:
            key = f"{info['pt']}pt {info['font_name']}"
            if info['bold']:
                key += ' BOLD'
            font_dist[key] += 1

    if small_font_runs > 0:
        issues.append(f"{small_font_runs} root-level runs with font < 9pt")

    # Check for mixed font families in root paragraphs
    font_families = set()
    for key in root_fonts:
        parts = key.split(' ')
        if len(parts) >= 2:
            font_families.add(parts[1])
    if len(font_families) > 2:
        issues.append(f"Mixed font families in body text: {font_families}")

    tables = doc.get_tables()
    children = doc.get_children()
    para_count = sum(1 for c in children if c.find(f'.//{HP}tbl') is None)

    result = {
        'file_path': hwpx_path,
        'file_size': os.path.getsize(hwpx_path),
        'table_count': len(tables),
        'paragraph_count': para_count,
        'total_children': len(children),
        'font_distribution': dict(font_dist.most_common(20)),
        'root_paragraph_fonts': dict(root_fonts.most_common(10)),
        'issues': issues if issues else ['No issues found'],
    }
    return result
