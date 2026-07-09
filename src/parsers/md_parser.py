"""마크다운+YAML 파서: 제안서 내용을 구조화된 데이터로 변환.

마크다운 규약:
  ---
  cover:
    title: "과제명"
    org_name: "기관명"
    ...
  summary:
    purpose: "사업목적"
    ...
  tables:
    성과지표:
      - ["지표1", "정의", "목표치"]
    ...
  ---
  ## 1-1. 국내외 현황
   ㅇ 주요 항목
    - 하위 항목
      * 세부 항목
"""
import re
from typing import Optional

try:
    import yaml
except ImportError:
    yaml = None

# hwpx_engine의 한국 공문서 계층 판별 함수
try:
    from .hwpx_engine import detect_korean_doc_level
except ImportError:
    try:
        from hwpx_engine import detect_korean_doc_level
    except ImportError:
        detect_korean_doc_level = None


def _parse_frontmatter(text: str) -> dict:
    """YAML frontmatter 파싱."""
    if yaml is None:
        raise ImportError("pyyaml이 필요합니다: pip install pyyaml")
    try:
        return yaml.safe_load(text) or {}
    except yaml.YAMLError as e:
        print(f"  WARNING: YAML 파싱 오류: {e}")
        return {}


# 섹션 헤딩 패턴: ## 1-1. 제목 또는 ## 3-4 제목
_HEADING_RE = re.compile(r'^##\s+(.+?)(?:\.\s*|\s+)(.*)$')
# 섹션 키 추출: "1-1" "3-4" "2" "성과목표" etc.
_SECTION_KEY_RE = re.compile(r'^(\d+(?:-\d+)?|[가-힣]+)')


def _classify_line(line: str, prev_level: str = 'main') -> Optional[tuple]:
    """한 줄의 계층 레벨 판별.

    Returns: (level, clean_text) or None (빈줄/스킵)
    """
    stripped = line.strip()
    if not stripped:
        return None

    # 명시적 접두어 패턴
    # ㅇ 로 시작
    if stripped.startswith('ㅇ ') or stripped.startswith('ㅇ\t'):
        return ('main', stripped[2:].strip())

    # - 로 시작 (들여쓰기 포함)
    raw_lstripped = line.lstrip()
    if raw_lstripped.startswith('- '):
        return ('sub', raw_lstripped[2:].strip())

    # * 로 시작 (들여쓰기 포함)
    if raw_lstripped.startswith('* '):
        return ('detail', raw_lstripped[2:].strip())

    # · 로 시작
    if stripped.startswith('·'):
        return ('detail', stripped[1:].strip())

    # 한국 공문서 번호체계 감지
    if detect_korean_doc_level:
        level, clean = detect_korean_doc_level(stripped, prev_level)
        return (level, clean)

    # 기본: 이전 레벨 유지 (continuation)
    return (prev_level, stripped)


def _parse_sections(body: str) -> dict:
    """마크다운 본문을 섹션별로 파싱.

    Returns: { "1-1": {"title": "...", "lines": [("main","text"), ...]} }
    """
    sections = {}
    current_key = None
    current_title = ''
    current_lines = []
    prev_level = 'main'

    for line in body.split('\n'):
        # 섹션 헤딩 감지
        if line.startswith('## '):
            # 이전 섹션 저장
            if current_key:
                sections[current_key] = {
                    'title': current_title,
                    'lines': current_lines,
                }

            # 새 섹션 파싱
            heading_text = line[3:].strip()
            m = _SECTION_KEY_RE.match(heading_text)
            if m:
                current_key = m.group(1)
                current_title = heading_text[m.end():].strip().lstrip('. ')
            else:
                current_key = heading_text.split('.')[0].strip()
                current_title = heading_text
            current_lines = []
            prev_level = 'main'
            continue

        # 섹션 내 내용
        if current_key is None:
            continue

        result = _classify_line(line, prev_level)
        if result:
            level, text = result
            current_lines.append((level, text))
            prev_level = level

    # 마지막 섹션 저장
    if current_key:
        sections[current_key] = {
            'title': current_title,
            'lines': current_lines,
        }

    return sections


def parse_markdown(md_text: str) -> dict:
    """마크다운 텍스트를 파싱하여 구조화된 데이터 반환.

    Returns:
        {
            "meta": {"cover": {...}, "summary": {...}, "tables": {...}},
            "sections": {"1-1": {"title": "...", "lines": [...]}, ...}
        }
    """
    meta = {}
    body = md_text

    # YAML frontmatter 추출 (첫 번째 ---...--- 블록)
    if md_text.startswith('---'):
        parts = md_text.split('---', 2)
        if len(parts) >= 3:
            meta = _parse_frontmatter(parts[1])
            body = parts[2]

    sections = _parse_sections(body)

    return {
        'meta': {
            'cover': meta.get('cover', {}),
            'summary': meta.get('summary', {}),
            'images': meta.get('images', []),
            'tables': meta.get('tables', {}),
        },
        'sections': sections,
    }


def parse_markdown_file(filepath: str) -> dict:
    """마크다운 파일을 읽어서 파싱."""
    with open(filepath, 'r', encoding='utf-8') as f:
        text = f.read()
    return parse_markdown(text)
