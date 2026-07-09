"""Content manipulation functions extracted from MCP server."""

import json
import re
from typing import Optional

from src.hwpx_engine import HwpxDocument, HP
from src.parsers import parse_markdown_file


# ── Domain constants ──

# 표지 셀 매핑: 필드명 → (row, tc_index)
COVER_CELL_MAP = {
    'ai_models': (1, 1), 'opensource_sw': (1, 3),
    'industry': (2, 1), 'title': (3, 1),
    'org_name': (4, 2), 'org_reg': (4, 4),
    'org_addr': (5, 1), 'org_web': (5, 3),
    'pm_name': (6, 3), 'pm_title': (6, 5),
    'deputy_name': (9, 2), 'deputy_title': (9, 4),
}

# 요약서 가이드 매핑: summary 필드 → 가이드 텍스트 prefix
SUMMARY_GUIDE_MAP = {
    'purpose': '* 본 과제 추진',
    'necessity': '* 본 과제의 필요성',
    'history': '* 오픈소스(SW, 모델) 기반 AI 솔루션·서비스 개발추진',
    'content': '* 오픈소스(SW, 모델) 기반 AI 솔루션·서비스 개발·실증',
    'effect': '* AI 솔루션·서비스 도입으로 인한',
}

# 기본 섹션 매핑: 마크다운 섹션키 → 양식 내 검색 텍스트
DEFAULT_SECTION_MAP = {
    '1-1': '1-1.',
    '1-2': '1-2.',
    '2': '2. 사업목표',
    '3-1': '3-1.',
    '3-2': '3-2.',
    '3-3': '3-3.',
    '3-4': '3-4',
    '4-1': '4-1.',
    '4-2': '4-2.',
    '성과목표': '1-1. 성과지표',
    '품질보안': '2. 품질',
    '결과물': '3. 결과물',
    '사회적책임': '일자리 창출 외',
    '추진조직': '1-1. 기관 소개',
    '추진일정': '2. 추진 일정',
}

# 테이블 헤더 매핑: YAML 테이블명 → 양식 테이블 헤더 검색 텍스트
TABLE_HEADER_MAP = {
    '성과지표': '지표 정의',
    '성과지표근거': '목표치 설정 근거',
    '오픈소스AI': '허깅페이스 등 공용 저장소',
    '오픈소스SW': '깃허브 등 공용 저장소',
    '추진일정': '추진내용',
    '결과물귀속': '소유권',
}


# ── Helper functions ──

def _extract_section(md_text: str, start_marker: str, end_markers: list[str]) -> list[str]:
    """Extract lines between start_marker and any of end_markers."""
    lines = md_text.split('\n')
    collecting = False
    result = []
    for line in lines:
        if start_marker in line:
            collecting = True
            continue
        if collecting:
            if any(em in line for em in end_markers):
                break
            result.append(line)
    while result and not result[0].strip():
        result.pop(0)
    while result and not result[-1].strip():
        result.pop()
    return result


def _clean_md_lines(lines: list[str]) -> list[str]:
    """Clean markdown lines for hwpx insertion."""
    clean = []
    for line in lines:
        s = line.strip()
        if s.startswith('#'):
            continue
        if s.startswith('|--') or s.startswith('|---'):
            continue
        if s == '---':
            continue
        if s:
            s = s.replace('**', '')
            clean.append(s)
    return clean


# ── Main functions ──

def fill_template(
    template_path: str,
    markdown_path: str,
    output_path: str,
    delete_table_indices: Optional[list[int]] = None,
    sections: Optional[list[dict]] = None,
    table_fills: Optional[list[dict]] = None,
    styles: Optional[dict] = None,
    delete_section_markers: Optional[list[tuple[str, str]]] = None,
    normalize_min_pt: float = 9.0,
) -> dict:
    """Fill an HWPX template with content from a markdown file.

    This tool:
    1. Deletes specified guide/instruction tables
    2. Fills free-form content sections with markdown text (with correct styles)
    3. Fills structured table cells with specific data
    4. Deletes specified sections
    5. Normalizes font sizes
    6. Saves the result

    Use analyze_template first to determine the correct style mappings and table indices.

    Args:
        template_path: Path to the HWPX template file
        markdown_path: Path to the markdown content file
        output_path: Path for the output HWPX file
        delete_table_indices: Indices of tables to delete (e.g., guide/instruction tables)
        sections: List of dicts with keys: template_search, md_start, md_ends
        table_fills: List of dicts with keys: find_by, cells (list of {row, col, text})
        styles: Dict with keys: main_paraPr, main_charPr, main_style, main_prefix,
                sub_paraPr, sub_charPr, sub_style, sub_prefix,
                detail_paraPr, detail_charPr, detail_style, detail_prefix
        delete_section_markers: Pairs of (start_text, end_text) to delete sections between
        normalize_min_pt: Minimum font size in pt. Smaller fonts get normalized.
    """
    if delete_table_indices is None:
        delete_table_indices = []
    if sections is None:
        sections = []
    if table_fills is None:
        table_fills = []
    if styles is None:
        styles = {
            'main_paraPr': '67', 'main_charPr': '27', 'main_style': '0',
            'main_prefix': ' ㅇ ',
            'sub_paraPr': '69', 'sub_charPr': '32', 'sub_style': '0',
            'sub_prefix': '  - ',
            'detail_paraPr': '95', 'detail_charPr': '126', 'detail_style': '0',
            'detail_prefix': '    * ',
        }
    if delete_section_markers is None:
        delete_section_markers = []

    doc = HwpxDocument(template_path)
    doc.open()

    with open(markdown_path, 'r', encoding='utf-8') as f:
        md = f.read()

    log = []

    # Step 1: Delete tables
    if delete_table_indices:
        doc.delete_tables_by_index(delete_table_indices)
        log.append(f"Deleted {len(delete_table_indices)} tables")

    # Step 2: Fill free-form content sections

    def format_line(line):
        """Detect line type, apply prefix from template, return (formatted_text, style_dict).

        Uses prefix patterns detected from template (e.g. ' ㅇ ', '  - ', '    * ')
        to format each line with the correct indentation and marker.
        """
        s = line.strip()
        if s.startswith('- ') or s.startswith('-\t'):
            # Already has dash - apply template's dash prefix
            content = s[2:].strip() if s.startswith('- ') else s[2:].strip()
            text = styles['sub_prefix'] + content
            return text, {'paraPr': styles['sub_paraPr'], 'charPr': styles['sub_charPr'], 'style': styles['sub_style']}
        elif s.startswith('* ') or s.startswith('·'):
            content = s[2:].strip() if s.startswith('* ') else s[1:].strip()
            text = styles['detail_prefix'] + content
            return text, {'paraPr': styles['detail_paraPr'], 'charPr': styles['detail_charPr'], 'style': styles['detail_style']}
        elif s.startswith('ㅇ '):
            # Already has ㅇ prefix
            content = s[2:].strip()
            text = styles['main_prefix'] + content
            return text, {'paraPr': styles['main_paraPr'], 'charPr': styles['main_charPr'], 'style': styles['main_style']}
        else:
            # Plain text - add ㅇ prefix from template
            text = styles['main_prefix'] + s
            return text, {'paraPr': styles['main_paraPr'], 'charPr': styles['main_charPr'], 'style': styles['main_style']}

    for section in sections:
        idx = doc.find_para_by_text(section['template_search'])
        if idx < 0:
            log.append(f"SKIP: '{section['template_search']}' not found")
            continue

        placeholders = doc.find_placeholder_paras(idx)
        if not placeholders:
            log.append(f"SKIP: No placeholders after '{section['template_search']}'")
            continue

        content = _extract_section(md, section['md_start'], section['md_ends'])
        clean_lines = _clean_md_lines(content)

        if not clean_lines:
            log.append(f"SKIP: No content for '{section['template_search']}'")
            continue

        children = doc.get_children()
        template_para = children[placeholders[0]]
        insert_pos = list(doc.section_root).index(template_para)

        # Remove placeholders
        for pi in placeholders:
            try:
                doc.section_root.remove(children[pi])
            except ValueError:
                pass

        # Insert with correct styles, prefix formatting, and blank lines
        # 원본 양식 패턴: 모든 단락 사이에 빈줄 삽입
        count = 0
        for i, line in enumerate(clean_lines):
            formatted_text, style = format_line(line)

            # 모든 단락 앞에 빈줄 (첫 번째 제외)
            if i > 0:
                blank = doc.clone_para_with_text(
                    template_para, '',
                    paraPrIDRef=style['paraPr'],
                    charPrIDRef=style['charPr'],
                    styleIDRef=style['style']
                )
                doc.section_root.insert(insert_pos + count, blank)
                count += 1

            new_para = doc.clone_para_with_text(
                template_para, formatted_text,
                paraPrIDRef=style['paraPr'],
                charPrIDRef=style['charPr'],
                styleIDRef=style['style']
            )
            doc.section_root.insert(insert_pos + count, new_para)
            count += 1
        log.append(f"'{section['template_search']}': {count} paragraphs")

    # Step 3: Fill structured tables
    tables = doc.get_tables()
    for tf in table_fills:
        _, tbl = doc.find_table_by_header(tf['find_by'], tables)
        if tbl is None:
            log.append(f"TABLE NOT FOUND: '{tf['find_by']}'")
            continue
        filled = 0
        for cell in tf['cells']:
            if doc.fill_cell(tbl, cell['row'], cell['col'], cell['text']):
                filled += 1
        log.append(f"Table '{tf['find_by'][:30]}': {filled}/{len(tf['cells'])} cells filled")
        # Refresh tables list after modifications
        tables = doc.get_tables()

    # Step 4: Delete sections by markers
    for start_text, end_text in delete_section_markers:
        children = doc.get_children()
        idx_start = -1
        idx_end = -1
        for i, child in enumerate(children):
            for t in child.iter(f'{HP}t'):
                if t.text and start_text in t.text:
                    idx_start = i
                if t.text and end_text in t.text and idx_start > 0:
                    idx_end = i
                    break
            if idx_end > 0:
                break
        if idx_start > 0 and idx_end > idx_start:
            to_remove = list(doc.section_root)[idx_start:idx_end]
            for elem in to_remove:
                try:
                    doc.section_root.remove(elem)
                except ValueError:
                    pass
            log.append(f"Deleted section '{start_text}' -> '{end_text}' ({len(to_remove)} elements)")

    # Step 5: Normalize fonts
    min_height = int(normalize_min_pt * 100)
    fixed = doc.normalize_fonts(
        min_height=min_height,
        target_charpr=styles['main_charPr'],
        root_only=True
    )
    if fixed:
        log.append(f"Normalized {fixed} small-font runs")

    # Step 6: Save
    size = doc.save(output_path)
    log.append(f"Saved: {output_path} ({size} bytes)")

    return {
        'success': True,
        'output_path': output_path,
        'size': size,
        'log': log,
    }


def fill_from_markdown(
    template_path: str,
    markdown_path: str,
    output_path: str,
    section_map: Optional[dict] = None,
    delete_guide_indices: Optional[list] = None,
) -> dict:
    """마크다운 파일에서 내용을 읽어 HWPX 양식에 채워넣기 (하이브리드 방식).

    마크다운의 YAML frontmatter로 표지·요약서·테이블을 채우고,
    본문 섹션(## 1-1. 등)을 양식의 해당 위치에 삽입한다.
    양식의 스타일(ㅇ주요/-하위/*세부)을 자동으로 적용한다.
    """
    if delete_guide_indices is None:
        delete_guide_indices = []

    # 1. 마크다운 파싱
    parsed = parse_markdown_file(markdown_path)
    meta = parsed['meta']
    sections = parsed['sections']
    result_log = []

    # 2. 양식 열기 + 스타일
    doc = HwpxDocument(template_path)
    doc.open()
    sm = doc.setup_styles_from_template()
    ms = sm.get('ㅇ주요', {})
    ss = sm.get('-하위', {})
    ds = sm.get('*세부', {})

    # 3. 작성요령 삭제
    if delete_guide_indices:
        doc.delete_tables_by_index(delete_guide_indices)
        result_log.append(f"작성요령 {len(delete_guide_indices)}개 삭제")

    # 4. 표지 (Table 0)
    cover = meta.get('cover', {})
    if cover:
        tables = doc.get_tables()
        if tables:
            cover_tbl = tables[0][1]
            for field, (r, c) in COVER_CELL_MAP.items():
                val = cover.get(field, '')
                if val:
                    doc.fill_cell(cover_tbl, r, c, str(val))
            result_log.append("표지 채우기 완료")

    # 5. 요약서 (가이드 텍스트 교체)
    summary = meta.get('summary', {})
    if summary:
        guide_map = {}
        # 방법1: SUMMARY_GUIDE_MAP 사용 (기존 호환)
        for field, prefix in SUMMARY_GUIDE_MAP.items():
            val = summary.get(field, '')
            if val:
                guide_map[prefix] = str(val)
        # 방법2: 키가 '*'로 시작하면 직접 가이드 prefix로 사용 (자동 매핑)
        for key, val in summary.items():
            if key.startswith('*') and val:
                guide_map[key] = str(val)
        if guide_map:
            doc.fill_summary_guide_cells(guide_map)
            result_log.append("요약서 채우기 완료")

    # 6. 데이터 테이블
    yaml_tables = meta.get('tables', {})
    if yaml_tables:
        all_tables = doc.get_tables()
        for tbl_name, rows_data in yaml_tables.items():
            header_search = TABLE_HEADER_MAP.get(tbl_name, tbl_name)
            for ti, tbl in all_tables:
                texts = [t.text for t in tbl.iter(f'{HP}t') if t.text]
                if header_search in ''.join(texts):
                    for ri, row in enumerate(rows_data):
                        if isinstance(row, list):
                            for ci, cell_val in enumerate(row):
                                doc.fill_cell(tbl, ri + 1, ci, str(cell_val))
                        elif isinstance(row, str):
                            doc.fill_cell(tbl, ri + 1, 1, row)
                    result_log.append(f"테이블 '{tbl_name}' 채우기 완료")
                    break

    # 7. 본문 섹션 삽입 (뒤→앞)
    _section_map = section_map or DEFAULT_SECTION_MAP

    # 헬퍼: 텍스트로 요소 찾기
    def find_elem(text_frag, must_be_table=False):
        for elem in doc.section_root:
            if must_be_table and elem.find(f'.//{HP}tbl') is None:
                continue
            texts = [t.text for t in elem.iter(f'{HP}t') if t.text]
            if text_frag in ''.join(texts):
                return elem
        return None

    # 헬퍼: anchor 뒤 placeholder 제거
    def remove_after(anchor, max_n=10):
        all_ch = list(doc.section_root)
        try:
            idx = all_ch.index(anchor)
        except ValueError:
            return
        to_rm = []
        for j in range(idx + 1, min(idx + 1 + max_n, len(all_ch))):
            e = all_ch[j]
            if e.find(f'.//{HP}tbl') is not None:
                break
            texts = [t.text for t in e.iter(f'{HP}t') if t.text]
            raw = ''.join(texts).strip()
            if raw in ('', 'ㅇ', '-', '*') or len(raw) <= 3:
                to_rm.append(e)
            else:
                break
        for e in to_rm:
            try:
                doc.section_root.remove(e)
            except Exception:
                pass

    # 헬퍼: 비테이블 단락 템플릿 찾기
    def get_tmpl():
        for ch in doc.section_root:
            if ch.find(f'.//{HP}tbl') is None and ch.find(f'.//{HP}pic') is None:
                return ch
        return None

    # 헬퍼: anchor 뒤에 내용 삽입
    def insert_after(anchor, paras):
        tmpl = get_tmpl()
        if tmpl is None:
            return 0
        all_ch = list(doc.section_root)
        pos = all_ch.index(anchor) + 1
        cnt = 0
        for i, (lv, text) in enumerate(paras):
            if lv == 'sub':
                sty, txt = ss, ss.get('prefix', '  - ') + text
            elif lv == 'detail':
                sty, txt = ds, ds.get('prefix', '    * ') + text
            else:
                sty, txt = ms, ms.get('prefix', ' ㅇ ') + text
            if i > 0:
                bl = doc.clone_para_with_text(tmpl, '',
                    paraPrIDRef=sty.get('paraPrIDRef', '0'),
                    charPrIDRef=sty.get('charPrIDRef', '0'),
                    styleIDRef=sty.get('styleIDRef', '0'))
                doc.section_root.insert(pos + cnt, bl)
                cnt += 1
            np = doc.clone_para_with_text(tmpl, txt,
                paraPrIDRef=sty.get('paraPrIDRef', '67'),
                charPrIDRef=sty.get('charPrIDRef', '27'),
                styleIDRef=sty.get('styleIDRef', '0'))
            doc.section_root.insert(pos + cnt, np)
            cnt += 1
        return cnt

    # 섹션 키를 역순으로 정렬하여 뒤에서부터 삽입
    sorted_keys = sorted(sections.keys(),
                         key=lambda k: list(_section_map.keys()).index(k)
                         if k in _section_map else 999,
                         reverse=True)

    for sec_key in sorted_keys:
        if sec_key not in _section_map:
            result_log.append(f"섹션 '{sec_key}' 매핑 없음 → 스킵")
            continue
        search_text = _section_map[sec_key]
        sec_data = sections[sec_key]
        lines = sec_data.get('lines', [])
        if not lines:
            continue

        # 섹션 헤더가 테이블인지 텍스트인지에 따라 분기
        anchor = find_elem(search_text, must_be_table=True)
        if anchor is None:
            anchor = find_elem(search_text)
        if anchor is None:
            result_log.append(f"섹션 '{sec_key}' 앵커 '{search_text}' 못찾음")
            continue

        remove_after(anchor)
        cnt = insert_after(anchor, lines)
        result_log.append(f"섹션 '{sec_key}' → {cnt}개 단락 삽입")

    # 8. 이미지 삽입
    images = meta.get('images', [])
    if images:
        img_ok = 0
        for img_info in images:
            if isinstance(img_info, dict):
                path = img_info.get('path', '')
                after = img_info.get('after', '')
                width = img_info.get('width', 14)
            else:
                continue
            if path and after:
                try:
                    doc.insert_image(image_path=path, insert_after_text=after, width_cm=width)
                    img_ok += 1
                except Exception as e:
                    result_log.append(f"이미지 '{path}' 삽입 실패: {e}")
        if img_ok:
            result_log.append(f"이미지 {img_ok}/{len(images)}개 삽입")

    # 9. 스타일 적용 + 저장
    doc.apply_heading_styles(body_style_id='1')
    doc.normalize_fonts(min_height=900,
                        target_charpr=ms.get('charPrIDRef', '27'),
                        root_only=True)

    size = doc.save(output_path)
    result_log.append(f"저장: {output_path} ({size // 1024}KB)")

    return {
        'output_path': output_path,
        'file_size': size,
        'sections_filled': len([l for l in result_log if '단락 삽입' in l]),
        'log': result_log,
    }


def scaffold_from_template(
    template_path: str,
    output_md_path: str,
    output_map_path: Optional[str] = None,
) -> dict:
    """HWPX 양식을 자동 분석하여 마크다운 틀과 섹션 매핑을 생성한다.

    양식의 구조(테이블, 섹션 헤더, 가이드 텍스트, 스타일)를 분석하고:
    1. 섹션 매핑 (section_map) 자동 생성
    2. 삭제할 작성요령 테이블 인덱스 자동 탐지
    3. 빈 마크다운 틀 파일 생성 (YAML frontmatter + 섹션 구조)
    4. 양식의 계층 스타일 자동 감지 (ㅇ/-/* 또는 1./1.1/가. 등)

    생성된 마크다운에 내용을 채운 뒤 fill_from_markdown으로 양식을 완성한다.
    """
    doc = HwpxDocument(template_path)
    doc.open()

    children = list(doc.section_root)
    total = len(children)

    # ── 1단계: 전체 구조 스캔 ──
    elements = []  # (index, type, text, table_rows)
    del_indices = []  # 작성요령 테이블 인덱스

    tbl_idx = 0
    for i, child in enumerate(children):
        tbl = child.find(f'.//{HP}tbl')
        texts = [t.text for t in child.iter(f'{HP}t') if t.text]
        raw = ''.join(texts).strip()

        if tbl is not None:
            rows = list(tbl.findall(f'{HP}tr'))
            row_count = len(rows)

            # 작성요령 감지
            if '작성 요령' in raw[:20] or '작성요령' in raw[:20]:
                del_indices.append(i)
                elements.append((i, 'DEL', raw[:80], row_count, tbl_idx))
            else:
                elements.append((i, 'TBL', raw[:80], row_count, tbl_idx))
            tbl_idx += 1
        elif raw:
            elements.append((i, 'TXT', raw[:200], 0, -1))
        else:
            elements.append((i, 'EMPTY', '', 0, -1))

    # ── 2단계: 섹션 헤더 감지 ──
    # 1행 테이블 중 섹션 번호 패턴이 있는 것 = 섹션 헤더
    section_headers = []
    # 패턴: "Ⅰ", "Ⅱ", "1.", "1-1.", "3-2.", "가.", etc.
    sec_pattern = re.compile(
        r'^(Ⅰ|Ⅱ|Ⅲ|Ⅳ|Ⅴ|Ⅵ|Ⅶ|'
        r'\d+[-\.]\d*[-\.]?\s*|'
        r'[가-힣]+[\.\s])'
    )

    for idx, etype, text, rows, tidx in elements:
        if etype == 'TBL' and rows <= 2:
            # 1~2행 테이블 = 섹션 헤더 후보
            clean = text.strip()
            # 숫자+점 또는 로마숫자로 시작
            m = sec_pattern.match(clean)
            if m:
                sec_id = m.group(1).strip().rstrip('.')
                sec_title = clean[m.end():].strip()
                # 평가항목 등 부가 정보 제거
                if '평가항목' in sec_title:
                    sec_title = sec_title.split('(평가항목')[0].strip()
                    sec_title = sec_title.split('（평가항목')[0].strip()
                section_headers.append({
                    'index': idx,
                    'table_index': tidx,
                    'sec_id': sec_id,
                    'title': sec_title,
                    'full_text': clean[:60],
                })

    # 서브섹션 헤더 (텍스트 단락 중 번호 패턴)
    subsec_pattern = re.compile(
        r'^(\d+[-\.]\d+[-\.]?\s*|'
        r'[가-힣][\.\s]|'
        r'\d+\)\s*)'
    )
    subsection_headers = []
    for idx, etype, text, _, _ in elements:
        if etype == 'TXT':
            m = subsec_pattern.match(text.strip())
            if m and len(text.strip()) < 50:
                sub_id = m.group(1).strip().rstrip('.)')
                sub_title = text.strip()[m.end():].strip()
                subsection_headers.append({
                    'index': idx,
                    'sec_id': sub_id,
                    'title': sub_title,
                    'search_text': text.strip()[:30],
                })

    # ── 3단계: 스타일 감지 ──
    sm = doc.setup_styles_from_template()
    style_info = {}
    for key in ['ㅇ주요', '-하위', '*세부']:
        if key in sm:
            s = sm[key]
            style_info[key] = {
                'prefix': s.get('prefix', ''),
                'styleIDRef': s.get('styleIDRef', ''),
                'charPrIDRef': s.get('charPrIDRef', ''),
                'paraPrIDRef': s.get('paraPrIDRef', ''),
            }

    # 가이드 텍스트 (요약서 등) 감지
    guide_texts = []
    for idx, etype, text, _, _ in elements:
        if etype == 'TXT' and text.strip().startswith('*') and len(text.strip()) > 10:
            guide_texts.append({
                'index': idx,
                'prefix': text.strip()[:40],
            })

    # 표지 테이블 감지 (첫 번째 큰 테이블)
    cover_table = None
    for idx, etype, text, rows, tidx in elements:
        if etype == 'TBL' and rows >= 10:
            cover_table = {'index': idx, 'table_index': tidx, 'rows': rows}
            break

    # 데이터 테이블 감지 (3행 이상, 작성요령/섹션헤더가 아닌 테이블)
    data_tables = []
    del_set = set(del_indices)
    sec_idx_set = {sh['index'] for sh in section_headers}
    for idx, etype, text, rows, tidx in elements:
        if etype == 'TBL' and rows >= 3 and idx not in del_set and idx not in sec_idx_set:
            if cover_table and idx == cover_table['index']:
                continue
            # 헤더 행 텍스트 추출
            data_tables.append({
                'index': idx,
                'table_index': tidx,
                'rows': rows,
                'header_text': text[:60],
            })

    # ── 4단계: 섹션 매핑 생성 ──
    section_map_result = {}
    for sh in section_headers:
        key = sh['sec_id'].replace(' ', '')
        search = sh['full_text'][:25]
        section_map_result[key] = search

    for ssh in subsection_headers:
        key = ssh['sec_id'].replace(' ', '')
        search = ssh['search_text']
        section_map_result[key] = search

    # ── 5단계: 마크다운 틀 생성 ──
    md_lines = ['---']

    # cover
    md_lines.append('cover:')
    md_lines.append('  title: ""')
    md_lines.append('  org_name: ""')
    md_lines.append('  org_reg: ""')
    md_lines.append('  org_addr: ""')
    md_lines.append('  pm_name: ""')
    md_lines.append('  pm_title: ""')
    md_lines.append('')

    # summary (가이드 텍스트 기반)
    if guide_texts:
        md_lines.append('summary:')
        for i, gt in enumerate(guide_texts):
            field_name = f'field_{i+1}'
            md_lines.append(f'  {field_name}: ""  # {gt["prefix"]}')
        md_lines.append('')

    # tables
    if data_tables:
        md_lines.append('tables:')
        for dt in data_tables[:10]:
            tbl_name = dt['header_text'][:20].strip().replace(' ', '_')
            md_lines.append(f'  {tbl_name}:')
            md_lines.append(f'    - ["", ""]  # {dt["header_text"][:40]}')
        md_lines.append('')

    # images
    md_lines.append('images: []')
    md_lines.append('  # - path: "images/그림1.png"')
    md_lines.append('  #   after: "삽입위치 텍스트"')
    md_lines.append('  #   width: 14')
    md_lines.append('')

    md_lines.append('---')
    md_lines.append('')

    # 본문 섹션
    # 대섹션 (로마숫자)
    for sh in section_headers:
        sid = sh['sec_id']
        title = sh['title'] or sh['full_text'][:30]
        md_lines.append(f'## {sid}. {title}')
        md_lines.append('')

        # 하위 스타일에 맞는 플레이스홀더
        if style_info.get('ㅇ주요'):
            prefix = style_info['ㅇ주요'].get('prefix', ' ㅇ ').strip()
            md_lines.append(f' {prefix} (여기에 주요 항목 제목)')
            md_lines.append(f'  - (여기에 하위 설명)')
            md_lines.append(f'    * (여기에 세부 데이터)')
        else:
            md_lines.append(' (여기에 내용 작성)')
        md_lines.append('')

    # 서브섹션
    for ssh in subsection_headers:
        sid = ssh['sec_id']
        title = ssh['title']
        md_lines.append(f'## {sid}. {title}')
        md_lines.append('')
        if style_info.get('ㅇ주요'):
            prefix = style_info['ㅇ주요'].get('prefix', ' ㅇ ').strip()
            md_lines.append(f' {prefix} (여기에 주요 항목 제목)')
            md_lines.append(f'  - (여기에 하위 설명)')
        else:
            md_lines.append(' (여기에 내용 작성)')
        md_lines.append('')

    # 마크다운 파일 저장
    md_content = '\n'.join(md_lines)
    with open(output_md_path, 'w', encoding='utf-8') as f:
        f.write(md_content)

    # ── 6단계: 결과 JSON ──
    result = {
        'template_path': template_path,
        'total_children': total,
        'analysis': {
            'section_headers': len(section_headers),
            'subsection_headers': len(subsection_headers),
            'del_tables (작성요령)': len(del_indices),
            'data_tables': len(data_tables),
            'guide_texts (요약서)': len(guide_texts),
            'cover_table': cover_table is not None,
        },
        'styles_detected': style_info,
        'section_map': section_map_result,
        'del_indices': sorted(del_indices),
        'guide_text_prefixes': [gt['prefix'] for gt in guide_texts],
        'data_tables': [{'name': dt['header_text'][:30], 'rows': dt['rows']}
                        for dt in data_tables[:10]],
        'output_md': output_md_path,
        'usage': (
            f'1. {output_md_path} 에 내용 작성\n'
            f'2. fill_from_markdown 호출:\n'
            f'   template_path: {template_path}\n'
            f'   markdown_path: {output_md_path}\n'
            f'   delete_guide_indices: {sorted(del_indices)}\n'
            f'   section_map: (자동 생성된 매핑 사용)'
        ),
    }

    # 매핑 JSON 저장 (선택)
    if output_map_path:
        with open(output_map_path, 'w', encoding='utf-8') as f:
            import json as json_mod
            json_mod.dump({
                'section_map': section_map_result,
                'del_indices': sorted(del_indices),
                'styles': style_info,
            }, f, ensure_ascii=False, indent=2)
        result['output_map'] = output_map_path

    return result
