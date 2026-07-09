"""Section skeletons for manual-author slots (Phase 5-A).

When a slot is routed to ``AUTHOR_MANUAL``, the user needs to write the
content themselves.  Giving them a blank textarea is weak; giving them a
compact structured skeleton is much better.  This module selects a
``SectionSkeleton`` for a manual slot using existing metadata:

- ``SectionRole`` topic prefix (from the storyboard)
- ``table_type`` + ``(row, col)`` for SWOT quadrant lookup
- parent heading chain title keywords
- scaffold ※ guidance keywords

Skeleton selection is deterministic and uses no LLM.  It is UX metadata
only — it does not change routing, deterministic fills, or review rules.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class SectionSkeleton:
    """Compact authoring hint for a manual slot.

    ``bullet_hints`` is a small checklist of points the user should cover.
    ``writing_contract`` is an optional one-line contract (e.g. format
    expectation) that applies on top of the bullets.
    """

    section_type: str
    title: str
    bullet_hints: tuple[str, ...]
    writing_contract: str = ""


# ---------------------------------------------------------------------------
# Skeleton catalog
# ---------------------------------------------------------------------------

_MARKET = SectionSkeleton(
    section_type="market",
    title="시장 분석",
    bullet_hints=(
        "시장 규모 (현재 및 예상) — 수치와 단위 명시",
        "시장 성장률 / 주요 트렌드",
        "경쟁사 현황 및 시장 점유율",
        "타겟 고객 / 세그먼트",
    ),
    writing_contract="수치에는 기준 연도와 출처를 함께 제시하세요.",
)

_COMPETITIVE = SectionSkeleton(
    section_type="competitive_analysis",
    title="경쟁 분석",
    bullet_hints=(
        "주요 경쟁사 및 대체재",
        "경쟁 우위 요인 / 차별화 포인트",
        "시장 진입 전략",
    ),
)

_GOAL = SectionSkeleton(
    section_type="goal",
    title="사업 목표",
    bullet_hints=(
        "정성적 목표 — 달성하려는 상태",
        "정량적 지표 — 수치 · 기간",
        "달성을 위한 실행 계획",
    ),
    writing_contract="정성 목표와 정량 지표를 구분해 작성하세요.",
)

_EFFECT = SectionSkeleton(
    section_type="effect",
    title="기대 효과",
    bullet_hints=(
        "기술적 기대효과",
        "사업 · 경제적 기대효과",
        "사회 · 정책적 기대효과",
    ),
)

_UTILIZATION = SectionSkeleton(
    section_type="utilization",
    title="활용 방안",
    bullet_hints=(
        "주요 활용 분야",
        "도입 방안 · 파트너십",
        "예상 파급 효과",
    ),
)

_TECHNOLOGY = SectionSkeleton(
    section_type="technology",
    title="기술 설명",
    bullet_hints=(
        "핵심 기술의 원리",
        "기존 / 유사 기술과의 차별화 요소",
        "주요 구성 요소 또는 단계",
    ),
)

_CURRENT_STATUS = SectionSkeleton(
    section_type="current_status",
    title="현황 분석",
    bullet_hints=(
        "국내외 기술 / 시장 동향",
        "유사 기술 · 제품 검토 결과",
        "본 사업과의 차별점",
    ),
)

_EXECUTION = SectionSkeleton(
    section_type="execution_plan",
    title="추진 계획",
    bullet_hints=(
        "추진 단계 · 일정",
        "핵심 마일스톤 · 산출물",
        "필요 자원 · 역할 분담",
    ),
)

_SWOT_STRENGTH = SectionSkeleton(
    section_type="swot_strength",
    title="SWOT: 강점 (Strength)",
    bullet_hints=(
        "보유 기술 · 핵심 역량",
        "차별화 요소",
        "경쟁 우위 포인트",
    ),
)

_SWOT_WEAKNESS = SectionSkeleton(
    section_type="swot_weakness",
    title="SWOT: 약점 (Weakness)",
    bullet_hints=(
        "부족한 자원 · 역량",
        "개선이 필요한 영역",
        "현재 한계 요소",
    ),
)

_SWOT_OPPORTUNITY = SectionSkeleton(
    section_type="swot_opportunity",
    title="SWOT: 기회 (Opportunity)",
    bullet_hints=(
        "시장 성장 · 수요 확대",
        "정책 · 규제 변화 기회",
        "기술 트렌드 · 파트너십 기회",
    ),
)

_SWOT_THREAT = SectionSkeleton(
    section_type="swot_threat",
    title="SWOT: 위기 (Threat)",
    bullet_hints=(
        "경쟁 심화 · 대체재 등장",
        "규제 · 정책 리스크",
        "기술 변화 · 시장 축소 리스크",
    ),
)

_GENERIC = SectionSkeleton(
    section_type="generic",
    title="섹션 내용",
    bullet_hints=(
        "섹션의 핵심 메시지",
        "구체적 근거 또는 사례",
        "주변 섹션과 차별되는 포인트",
    ),
)

_CATALOG: dict[str, SectionSkeleton] = {
    "market": _MARKET,
    "competitive_analysis": _COMPETITIVE,
    "goal": _GOAL,
    "effect": _EFFECT,
    "utilization": _UTILIZATION,
    "technology": _TECHNOLOGY,
    "current_status": _CURRENT_STATUS,
    "execution_plan": _EXECUTION,
    "swot_strength": _SWOT_STRENGTH,
    "swot_weakness": _SWOT_WEAKNESS,
    "swot_opportunity": _SWOT_OPPORTUNITY,
    "swot_threat": _SWOT_THREAT,
    "generic": _GENERIC,
}

# SWOT quadrant by (row, col) for the standard 4-cell layout:
# headers in rows 0 and 2, content cells in rows 1 and 3.
_SWOT_QUADRANT_BY_POSITION: dict[tuple[int, int], str] = {
    (1, 0): "swot_strength",
    (1, 1): "swot_weakness",
    (3, 0): "swot_threat",
    (3, 1): "swot_opportunity",
}

# SectionRole.role prefix → skeleton type
_ROLE_PREFIX_TO_TYPE: tuple[tuple[str, str], ...] = (
    ("competitive_analysis", "competitive_analysis"),
    ("market", "market"),
    ("objectives", "goal"),
    ("commercialization", "goal"),
    ("expected_impact", "effect"),
    ("utilization", "utilization"),
    ("technology", "technology"),
    ("current_status", "current_status"),
    ("execution_plan", "execution_plan"),
)

# Title / guidance keyword → skeleton type (applied in order).
# Order matters: more specific/composite keywords come first.  Market and
# competitive analysis beat "current_status" when a section is clearly about
# market conditions; but generic "기술 현황" (tech status) resolves to
# current_status, not technology, since the section describes state rather
# than the tech itself.
_KEYWORD_TO_TYPE: tuple[tuple[str, str], ...] = (
    ("경쟁", "competitive_analysis"),
    ("시장", "market"),
    ("기대효과", "effect"),
    ("기대 효과", "effect"),
    ("활용", "utilization"),
    ("목표", "goal"),
    ("현황", "current_status"),
    ("동향", "current_status"),
    ("기술", "technology"),
    ("추진", "execution_plan"),
    ("일정", "execution_plan"),
    ("계획", "execution_plan"),
)


# ---------------------------------------------------------------------------
# Selection
# ---------------------------------------------------------------------------

def select_skeleton(
    *,
    table_type: str = "",
    cell_row: int = 0,
    cell_col: int = 0,
    role: str = "",
    parent_heading_title: str = "",
    parent_chain_titles: tuple[str, ...] = (),
    guidance_notes: tuple[str, ...] = (),
) -> SectionSkeleton:
    """Pick the best matching skeleton for a manual slot.

    Selection priority (first match wins):
      1. SWOT quadrant from ``table_type`` + ``(row, col)``
      2. ``SectionRole.role`` prefix (from storyboard topic inference)
      3. Heading chain / parent title keyword
      4. Scaffold ※ guidance keyword
      5. Generic fallback
    """
    if table_type == "swot_table":
        qtype = _SWOT_QUADRANT_BY_POSITION.get((cell_row, cell_col))
        if qtype is not None:
            return _CATALOG[qtype]

    if role:
        for prefix, stype in _ROLE_PREFIX_TO_TYPE:
            if role.startswith(prefix):
                return _CATALOG[stype]

    title_blob = " ".join(parent_chain_titles) + " " + (parent_heading_title or "")
    for kw, stype in _KEYWORD_TO_TYPE:
        if kw in title_blob:
            return _CATALOG[stype]

    if guidance_notes:
        gn_blob = " ".join(guidance_notes)
        for kw, stype in _KEYWORD_TO_TYPE:
            if kw in gn_blob:
                return _CATALOG[stype]

    return _CATALOG["generic"]


def get_skeleton(section_type: str) -> SectionSkeleton | None:
    """Return the skeleton for a given section_type, or None if unknown."""
    return _CATALOG.get(section_type)


def all_section_types() -> tuple[str, ...]:
    """Return all known skeleton section types (stable ordering)."""
    return tuple(_CATALOG.keys())
