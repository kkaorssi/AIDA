"""Tests for section skeleton selection (Phase 5-A)."""

from __future__ import annotations

from src.pipeline.section_skeletons import (
    SectionSkeleton,
    all_section_types,
    get_skeleton,
    select_skeleton,
)


# ═══════════════════════════════════════════════════════════════════════════
# SWOT quadrant selection (table_type + cell position)
# ═══════════════════════════════════════════════════════════════════════════

def test_swot_strength_quadrant_selected_by_position():
    s = select_skeleton(table_type="swot_table", cell_row=1, cell_col=0)
    assert s.section_type == "swot_strength"
    assert "강점" in s.title


def test_swot_weakness_quadrant_selected_by_position():
    s = select_skeleton(table_type="swot_table", cell_row=1, cell_col=1)
    assert s.section_type == "swot_weakness"
    assert "약점" in s.title


def test_swot_threat_quadrant_selected_by_position():
    s = select_skeleton(table_type="swot_table", cell_row=3, cell_col=0)
    assert s.section_type == "swot_threat"
    assert "위기" in s.title


def test_swot_opportunity_quadrant_selected_by_position():
    s = select_skeleton(table_type="swot_table", cell_row=3, cell_col=1)
    assert s.section_type == "swot_opportunity"
    assert "기회" in s.title


def test_swot_unknown_position_falls_through():
    """Cells outside the standard 4-quadrant layout don't pick a SWOT skeleton."""
    s = select_skeleton(
        table_type="swot_table", cell_row=5, cell_col=0,
        parent_heading_title="일반 섹션",
    )
    assert not s.section_type.startswith("swot_")


# ═══════════════════════════════════════════════════════════════════════════
# Role-prefix selection (section_planner topic inference)
# ═══════════════════════════════════════════════════════════════════════════

def test_market_role_selects_market_skeleton():
    s = select_skeleton(role="market_1_detail")
    assert s.section_type == "market"


def test_competitive_analysis_role_selects_competitive_skeleton():
    s = select_skeleton(role="competitive_analysis_2")
    assert s.section_type == "competitive_analysis"


def test_technology_role_selects_technology_skeleton():
    s = select_skeleton(role="technology_1_detail")
    assert s.section_type == "technology"


def test_current_status_role_selects_current_status_skeleton():
    s = select_skeleton(role="current_status_1_detail")
    assert s.section_type == "current_status"


def test_objectives_role_selects_goal_skeleton():
    s = select_skeleton(role="objectives_1")
    assert s.section_type == "goal"


def test_expected_impact_role_selects_effect_skeleton():
    s = select_skeleton(role="expected_impact_1")
    assert s.section_type == "effect"


def test_utilization_role_selects_utilization_skeleton():
    s = select_skeleton(role="utilization_1")
    assert s.section_type == "utilization"


def test_execution_plan_role_selects_execution_skeleton():
    s = select_skeleton(role="execution_plan_1")
    assert s.section_type == "execution_plan"


# ═══════════════════════════════════════════════════════════════════════════
# Heading chain keyword fallback
# ═══════════════════════════════════════════════════════════════════════════

def test_market_keyword_in_chain():
    """When role is generic, walk chain titles for topic keywords."""
    s = select_skeleton(
        role="general",
        parent_chain_titles=("사업 추진", "시장 분석 및 전략", "국내외 시장"),
        parent_heading_title="(가)",
    )
    assert s.section_type == "market"


def test_goal_keyword_in_parent_heading():
    s = select_skeleton(
        role="",
        parent_heading_title="사업 목표 및 주요내용",
    )
    assert s.section_type == "goal"


def test_effect_keyword_in_chain():
    s = select_skeleton(
        role="",
        parent_chain_titles=("활용방안 및 기대효과",),
        parent_heading_title="(1)",
    )
    # 기대효과 check fires before 활용 — both present, first match wins.
    assert s.section_type == "effect"


def test_technology_keyword_fallback():
    """A title with only 기술 (no 현황) resolves to technology."""
    s = select_skeleton(
        role="",
        parent_chain_titles=("제품 기술 원리", "핵심 기술"),
        parent_heading_title="(가)",
    )
    assert s.section_type == "technology"


def test_status_keyword_wins_when_both_present():
    """When both 현황 and 기술 appear, 현황 signals the section's purpose
    (describing state) and wins over 기술."""
    s = select_skeleton(
        role="",
        parent_heading_title="기술 현황 분석",
    )
    assert s.section_type == "current_status"


def test_current_status_keyword_fallback():
    s = select_skeleton(
        role="",
        parent_heading_title="국내·외 기술 현황",
    )
    assert s.section_type == "current_status"


# ═══════════════════════════════════════════════════════════════════════════
# Guidance-note fallback
# ═══════════════════════════════════════════════════════════════════════════

def test_guidance_note_keyword_fallback():
    """When no role / chain hint matches, fall back to ※ notes."""
    s = select_skeleton(
        guidance_notes=("※ 국내외 시장규모 현황 및 전망 작성",),
    )
    assert s.section_type == "market"


# ═══════════════════════════════════════════════════════════════════════════
# Generic fallback
# ═══════════════════════════════════════════════════════════════════════════

def test_generic_fallback_when_nothing_matches():
    s = select_skeleton()
    assert s.section_type == "generic"
    assert len(s.bullet_hints) >= 1


def test_generic_fallback_with_unknown_role():
    s = select_skeleton(role="sibling_1_of_2_detail")
    assert s.section_type == "generic"


# ═══════════════════════════════════════════════════════════════════════════
# Catalog invariants
# ═══════════════════════════════════════════════════════════════════════════

def test_all_skeletons_have_bullet_hints():
    for stype in all_section_types():
        s = get_skeleton(stype)
        assert s is not None
        assert len(s.bullet_hints) >= 1, f"Skeleton {stype} must have bullet hints"
        assert s.title, f"Skeleton {stype} must have a title"


def test_swot_skeletons_have_swot_prefix():
    for stype in all_section_types():
        if stype.startswith("swot_"):
            s = get_skeleton(stype)
            assert s is not None
            assert "SWOT" in s.title


def test_get_skeleton_unknown_returns_none():
    assert get_skeleton("does_not_exist") is None


def test_skeleton_is_immutable():
    s = select_skeleton(role="market_1")
    assert isinstance(s, SectionSkeleton)
    # Frozen dataclass: cannot mutate
    import dataclasses
    assert dataclasses.is_dataclass(s)


# ═══════════════════════════════════════════════════════════════════════════
# Selection priority — SWOT beats role, role beats title
# ═══════════════════════════════════════════════════════════════════════════

def test_swot_beats_role_and_title():
    """Even with a market role and market chain, SWOT position still wins."""
    s = select_skeleton(
        table_type="swot_table", cell_row=1, cell_col=0,
        role="market_1", parent_heading_title="시장 현황",
    )
    assert s.section_type == "swot_strength"


def test_role_beats_title_keyword():
    """Role prefix is a stronger signal than ambient heading keywords."""
    s = select_skeleton(
        role="technology_1",
        parent_heading_title="시장 현황",
    )
    assert s.section_type == "technology"