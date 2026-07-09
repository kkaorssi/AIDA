"""Project Canonical Brief — structured project fact extraction (Stage B).

Extracts document-independent project facts from the user-provided
background text into a typed ``ProjectBrief`` dataclass.  Run once per
draft session, before the per-slot generation loop.

Extraction is rule-based (regex + heuristic) in this stage.  An LLM-based
extraction upgrade is reserved for a future stage.

Missing fields stay ``""`` / ``[]`` — the brief never hallucinates.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field


# ---------------------------------------------------------------------------
# Extraction patterns
# ---------------------------------------------------------------------------

# Organization patterns: "(주)Name", "주식회사 Name", "Name(주)", etc.
# Full-match (group 0) is the org name for these patterns.
_ORG_PATTERNS: list[re.Pattern[str]] = [
    # Post-fix: "테크밸리(주)" — must try before prefix pattern
    re.compile(r"([가-힣A-Za-z][\w가-힣]+)\s*\(주\)"),
    # Prefix: "(주)AIDA솔루션" — stop at particles/punctuation
    re.compile(r"\(주\)\s*([가-힣A-Za-z][\w가-힣]*)"),
    re.compile(r"주식회사\s+([가-힣A-Za-z][\w가-힣]*)"),
    re.compile(r"(재\)[\w가-힣]+(?:\s+[\w가-힣]+)*)"),
    re.compile(r"(사\)[\w가-힣]+(?:\s+[\w가-힣]+)*)"),
]

# Fallback: "당사는 X으로", "당사 X는" — informal self-reference.
# Capture group 1 is the org name (not full match, because "당사는" is noise).
_DANGSA_ORG_RE = re.compile(
    r"당사(?:는|인|)\s+([가-힣A-Za-z][\w가-힣]*(?:\s*[\w가-힣]+)*?)"
    r"(?:으로|는|은|이|가|에서)"
)

# Representative: "대표이사 홍길동", "CEO 김영희"
_REPRESENTATIVE_RE = re.compile(
    r"(?:대표(?:이사|자(?:명)?)?|CEO)"
    r"[\s:：]*"
    r"([가-힣]{2,4}?)"
    r"(?=[이가은는을를의에서\s,.\)）]|$)",
    re.IGNORECASE,
)

# Project lead: "사업책임자: 김철수", "연구책임자 박영수"
_PROJECT_LEAD_RE = re.compile(
    r"(?:사업\s*책임자|연구\s*책임자|총괄\s*책임자)"
    r"[\s:：]*"
    r"([가-힣]{2,4}?)"
    r"(?=[이가은는을를의에서\s,.\)）]|$)",
    re.IGNORECASE,
)

# Product/service name: explicit label patterns
_PRODUCT_PATTERNS: list[re.Pattern[str]] = [
    re.compile(
        r"(?:제품|서비스|솔루션|플랫폼|시스템)\s*(?:명|이름)?\s*[:：]\s*"
        r"['\"]?([^'\"\n,]{2,40})['\"]?"
    ),
    re.compile(
        r"['\u2018\u2019\u201C\u201D]([\w가-힣]{2,30}(?:\s+[\w가-힣]+){0,4})"
        r"['\u2018\u2019\u201C\u201D]\s*"
        r"(?:을|를|은|는|이|가)?\s*(?:개발|출시|제공|운영)"
    ),
    # "도구인 AIDA(AI powered ...)의 상용화" — product name before parenthesized description
    re.compile(
        r"(?:도구인|서비스인|제품인|솔루션인|플랫폼인|시스템인)\s+"
        r"([A-Za-z][\w가-힣]*(?:\s+[\w가-힣]+){0,3})"
        r"\s*\([^)]+\)"
    ),
    # "X의 상용화/개발/출시" — short name before commercialization verb
    re.compile(
        r"([A-Za-z][\w가-힣]{0,20})\s*(?:\([^)]*\)\s*)?의\s*(?:상용화|개발|출시|사업화)"
    ),
]

# Technology keywords: extract from "핵심기술:", bullet lists, or comma lists
_TECH_LABEL_RE = re.compile(
    r"(?:핵심\s*(?:기술|역량)|주요\s*기술|기술\s*(?:분야|스택|키워드))"
    r"[\s:：]*(.+)",
    re.IGNORECASE,
)

# Korean keyword list: comma or middle-dot separated terms
_KEYWORD_SPLIT_RE = re.compile(r"[,，·、/]\s*")

# English keyword extraction: ASCII-only word sequences on a single line
_ENGLISH_KW_RE = re.compile(
    r"(?<![A-Za-z0-9_])"
    r"[A-Za-z][A-Za-z0-9._-]*"
    r"(?:[ \t]+[A-Za-z][A-Za-z0-9._-]*){0,3}"
    r"(?![A-Za-z0-9_])"
)

# Explicit Korean keyword label: "핵심 키워드: X, Y, Z"
_KR_KEYWORD_LABEL_RE = re.compile(
    r"(?:핵심\s*(?:키워드|용어)|키워드|주요\s*용어)"
    r"[\s:：]+(.+)",
)

# Explicit English keyword label: "English keywords: NLP, Deep Learning"
_EN_KEYWORD_LABEL_RE = re.compile(
    r"(?:[Ee]nglish\s+[Kk]eywords?|영문\s*(?:키워드|용어))"
    r"[\s:：]+(.+)",
)

# Fragment indicators: Korean verb/connective endings that signal prose, not keywords
_FRAGMENT_INDICATOR_RE = re.compile(
    r"(?:있으며|됩니다|합니다|입니다|습니다|이며|으며|는데|하고|해서|것을|지만|에요)"
)

# Goal / plan patterns
_GOAL_PATTERNS: list[re.Pattern[str]] = [
    re.compile(
        r"(?:목표|목적|비전|추진\s*방향)[\s:：]*(.{10,120}?)(?:\.|$)",
        re.MULTILINE,
    ),
]


# ---------------------------------------------------------------------------
# ProjectBrief dataclass
# ---------------------------------------------------------------------------

@dataclass
class ProjectBrief:
    """Structured project facts extracted from background text.

    All string fields default to ``""`` (absent/uncertain).
    All list fields default to ``[]``.
    """

    # Identity
    organization_name: str = ""
    representative_name: str = ""
    project_lead: str = ""

    # Offering
    product_or_service_name: str = ""
    one_line_summary: str = ""

    # Technology
    key_technologies: list[str] = field(default_factory=list)
    differentiators: list[str] = field(default_factory=list)

    # Execution
    key_goals: list[str] = field(default_factory=list)

    # Keywords
    korean_keywords: list[str] = field(default_factory=list)
    english_keywords: list[str] = field(default_factory=list)

    def is_empty(self) -> bool:
        """Return True if no fields were populated."""
        return (
            not self.organization_name
            and not self.representative_name
            and not self.project_lead
            and not self.product_or_service_name
            and not self.one_line_summary
            and not self.key_technologies
            and not self.key_goals
            and not self.korean_keywords
            and not self.english_keywords
        )

    def to_prompt_block(self) -> str:
        """Render the brief as a prompt-ready text block.

        Only populated fields are included.  Returns ``""`` if empty.
        """
        if self.is_empty():
            return ""
        lines: list[str] = ["## Project Brief (extracted facts)"]
        if self.organization_name:
            lines.append(f"- Organization: {self.organization_name}")
        if self.representative_name:
            lines.append(f"- Representative: {self.representative_name}")
        if self.project_lead:
            lines.append(f"- Project lead: {self.project_lead}")
        if self.product_or_service_name:
            lines.append(f"- Product/Service: {self.product_or_service_name}")
        if self.one_line_summary:
            lines.append(f"- Summary: {self.one_line_summary}")
        if self.key_technologies:
            lines.append(f"- Key technologies: {', '.join(self.key_technologies)}")
        if self.key_goals:
            lines.append(f"- Goals: {'; '.join(self.key_goals)}")
        if self.korean_keywords:
            lines.append(f"- Keywords (KR): {', '.join(self.korean_keywords)}")
        if self.english_keywords:
            lines.append(f"- Keywords (EN): {', '.join(self.english_keywords)}")
        return "\n".join(lines)


# ---------------------------------------------------------------------------
# Extraction functions
# ---------------------------------------------------------------------------

def _extract_org(text: str) -> str:
    for pat in _ORG_PATTERNS:
        m = pat.search(text)
        if m:
            full = m.group(0).strip()
            full = re.sub(r"[은는이가을를의에서]$", "", full).strip()
            if len(full) >= 2:
                return full
    # Fallback: "당사는 X으로" / "당사 X는" self-reference patterns.
    # Tried last because they are weaker signals than (주)/주식회사.
    m = _DANGSA_ORG_RE.search(text)
    if m:
        name = m.group(1).strip()
        name = re.sub(r"[은는이가을를의에서]$", "", name).strip()
        if len(name) >= 2:
            return name
    return ""


def _extract_representative(text: str) -> str:
    m = _REPRESENTATIVE_RE.search(text)
    if m:
        return m.group(1).strip()
    return ""


def _extract_project_lead(text: str) -> str:
    m = _PROJECT_LEAD_RE.search(text)
    if m:
        return m.group(1).strip()
    return ""


def _extract_product(text: str) -> str:
    for pat in _PRODUCT_PATTERNS:
        m = pat.search(text)
        if m:
            return m.group(1).strip()
    return ""


def _is_keyword_like(term: str) -> bool:
    """Return True if *term* looks like a keyword, not a sentence fragment."""
    if len(term) > 20:
        return False
    if _FRAGMENT_INDICATOR_RE.search(term):
        return False
    return True


def _extract_technologies(text: str) -> list[str]:
    m = _TECH_LABEL_RE.search(text)
    if m:
        raw = m.group(1).strip()
        parts = _KEYWORD_SPLIT_RE.split(raw)
        techs = [
            p.strip() for p in parts
            if 2 <= len(p.strip()) <= 40 and _is_keyword_like(p.strip())
        ]
        if techs:
            return techs[:10]
    return []


def _extract_goals(text: str) -> list[str]:
    goals: list[str] = []
    for pat in _GOAL_PATTERNS:
        for m in pat.finditer(text):
            goal = m.group(1).strip()
            if len(goal) >= 10:
                goals.append(goal)
    return goals[:5]


def _extract_korean_keywords(text: str, techs: list[str]) -> list[str]:
    kws: list[str] = []
    seen: set[str] = set()

    def _add(term: str) -> None:
        clean = term.strip()
        if clean and clean not in seen and _is_keyword_like(clean) and len(clean) >= 2:
            seen.add(clean)
            kws.append(clean)

    # 1. Explicit keyword labels take priority
    for line in text.split("\n"):
        m = _KR_KEYWORD_LABEL_RE.search(line)
        if m:
            parts = _KEYWORD_SPLIT_RE.split(m.group(1).strip())
            for p in parts:
                _add(p)

    # 2. Technology terms as seeds
    for t in techs:
        _add(t)

    return kws[:10]


def _contains_korean(s: str) -> bool:
    return any("\uAC00" <= c <= "\uD7A3" or "\u3131" <= c <= "\u318E" for c in s)


_EN_STOPWORDS: frozenset[str] = frozenset({
    "the", "a", "an", "is", "are", "was", "were", "be", "been",
    "have", "has", "had", "do", "does", "did", "will", "would",
    "could", "should", "may", "might", "can", "shall", "and", "or",
    "but", "if", "then", "else", "when", "where", "how", "what",
    "which", "who", "whom", "this", "that", "these", "those",
    "not", "no", "nor", "for", "with", "from", "by", "to", "of",
    "in", "on", "at", "as", "so", "than", "it", "its",
    "we", "our", "us", "you", "your", "they", "their", "he", "she",
    "use", "used", "using", "based",
    "keyword", "keywords", "english",
})


def _clean_en_candidate(c: str) -> str:
    """Strip leading/trailing stopwords and punctuation from a candidate."""
    c = c.strip().rstrip(".,;:!?)")
    words = c.split()
    while words and words[0].lower() in _EN_STOPWORDS:
        words.pop(0)
    while words and words[-1].lower() in _EN_STOPWORDS:
        words.pop()
    return " ".join(words)


def _extract_english_keywords(text: str) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []

    def _add_candidate(c: str) -> None:
        c = _clean_en_candidate(c)
        lower = c.lower()
        if lower in seen or len(c) < 2 or _contains_korean(c):
            return
        words = lower.split()
        if all(w in _EN_STOPWORDS for w in words):
            return
        seen.add(lower)
        result.append(c)

    # 1. Explicit English keyword labels
    for line in text.split("\n"):
        m = _EN_KEYWORD_LABEL_RE.search(line)
        if m:
            parts = _KEYWORD_SPLIT_RE.split(m.group(1).strip())
            for p in parts:
                _add_candidate(p)

    # 2. General Latin-word extraction (filtered)
    candidates = _ENGLISH_KW_RE.findall(text)
    for c in candidates:
        if _contains_korean(c):
            continue
        _add_candidate(c)

    return result[:10]


def _extract_one_line_summary(text: str) -> str:
    """Extract a one-line project summary from the first substantial sentence."""
    lines = text.strip().split("\n")
    for line in lines:
        line = line.strip()
        # Skip very short lines, labels, and bullets
        if len(line) < 20:
            continue
        if line.startswith(("※", "#", "-", "○", "●", "·")):
            continue
        # Take first sentence-like segment
        sentence = re.split(r"[.。]\s", line)[0].strip()
        if len(sentence) >= 15:
            return sentence[:200]
    return ""


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def extract_project_brief(background_text: str) -> ProjectBrief:
    """Extract a ProjectBrief from raw background text.

    Rule-based extraction.  Missing fields stay empty.
    """
    if not background_text or not background_text.strip():
        return ProjectBrief()

    text = background_text.strip()
    org = _extract_org(text)
    rep = _extract_representative(text)
    lead = _extract_project_lead(text)
    product = _extract_product(text)
    techs = _extract_technologies(text)
    goals = _extract_goals(text)
    kr_kw = _extract_korean_keywords(text, techs)
    en_kw = _extract_english_keywords(text)
    summary = _extract_one_line_summary(text)

    return ProjectBrief(
        organization_name=org,
        representative_name=rep,
        project_lead=lead,
        product_or_service_name=product,
        one_line_summary=summary,
        key_technologies=techs,
        differentiators=[],
        key_goals=goals,
        korean_keywords=kr_kw,
        english_keywords=en_kw,
    )
