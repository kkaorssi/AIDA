"""Tests for Section Storyboard / sibling differentiation (Stage D)."""

from __future__ import annotations

from src.pipeline.section_planner import (
    SectionRole,
    build_section_storyboard,
    format_section_role_block,
)


# ═══════════════════════════════════════════════════════════════════════════
# Helper — build minimal IR structures for testing
# ═══════════════════════════════════════════════════════════════════════════

def _ir(units):
    return {"units": units}


def _heading(idx, depth, numbering, title=""):
    return {
        "$type": "heading", "id": f"h_{idx}", "position": idx,
        "depth": depth, "numbering": numbering, "title": title,
        "slot_class": "heading_field" if not title or title == numbering else "non_fill_target",
    }


def _paragraph(idx, text=""):
    return {
        "$type": "paragraph", "id": f"p_{idx}", "position": idx,
        "text": text,
        "slot_class": "detail_slot" if not text else "non_fill_target",
    }


# ═══════════════════════════════════════════════════════════════════════════
# (가) and (나) siblings — differentiated roles
# ═══════════════════════════════════════════════════════════════════════════

def test_ga_na_siblings_get_different_roles():
    """Adjacent (가) and (나) headings under the same parent must have
    different role assignments."""
    parent = _heading(0, 1, "1.", "사업 개요")
    parent["slot_class"] = "non_fill_target"
    ga = _heading(1, 2, "(가)")
    na = _heading(2, 2, "(나)")

    ir = _ir([parent, ga, na])
    storyboard = build_section_storyboard([ga, na], ir)

    role_ga = storyboard["h_1"]
    role_na = storyboard["h_2"]
    assert role_ga.role != role_na.role, (
        f"(가) and (나) must get different roles: {role_ga.role} vs {role_na.role}"
    )
    assert role_ga.sibling_index == 0
    assert role_na.sibling_index == 1
    assert role_ga.sibling_count == 2
    assert role_na.sibling_count == 2


def test_ga_na_siblings_have_anti_repetition():
    """Sibling headings must carry anti-repetition guidance."""
    parent = _heading(0, 1, "1.", "기술 현황")
    parent["slot_class"] = "non_fill_target"
    ga = _heading(1, 2, "(가)")
    na = _heading(2, 2, "(나)")

    storyboard = build_section_storyboard([ga, na], _ir([parent, ga, na]))
    assert storyboard["h_1"].anti_repetition != ""
    assert storyboard["h_2"].anti_repetition != ""


# ═══════════════════════════════════════════════════════════════════════════
# Year-section differentiation — 1차년도 vs 2차년도
# ═══════════════════════════════════════════════════════════════════════════

def test_year_sections_get_year_scoped_roles():
    """1차년도 and 2차년도 headings must get year-specific scopes."""
    parent = _heading(0, 1, "3.", "추진 일정")
    parent["slot_class"] = "non_fill_target"
    y1 = _heading(1, 2, "(1)", "1차년도")
    y2 = _heading(2, 2, "(2)", "2차년도")

    storyboard = build_section_storyboard([y1, y2], _ir([parent, y1, y2]))

    role_y1 = storyboard["h_1"]
    role_y2 = storyboard["h_2"]
    assert "year_1" in role_y1.role
    assert "year_2" in role_y2.role


def test_year_1_focus_is_early_stage():
    parent = _heading(0, 1, "3.", "추진 계획")
    parent["slot_class"] = "non_fill_target"
    y1 = _heading(1, 2, "(1)", "1차년도")

    storyboard = build_section_storyboard([y1], _ir([parent, y1]))
    role = storyboard["h_1"]
    assert any(k in role.focus_hint.lower() for k in ("foundation", "initial", "prototype", "launch"))


def test_year_2_focus_is_expansion():
    parent = _heading(0, 1, "3.", "추진 계획")
    parent["slot_class"] = "non_fill_target"
    y2 = _heading(1, 2, "(2)", "2차년도")

    storyboard = build_section_storyboard([y2], _ir([parent, y2]))
    role = storyboard["h_1"]
    assert any(k in role.focus_hint.lower() for k in ("expansion", "scaling", "growth", "advanced"))


def test_year_sections_anti_repetition():
    """Year sections must have anti-repetition against other years."""
    parent = _heading(0, 1, "3.", "추진 계획")
    parent["slot_class"] = "non_fill_target"
    y1 = _heading(1, 2, "(1)", "1차년도")
    y2 = _heading(2, 2, "(2)", "2차년도")

    storyboard = build_section_storyboard([y1, y2], _ir([parent, y1, y2]))
    assert "year" in storyboard["h_1"].anti_repetition.lower()
    assert "year" in storyboard["h_2"].anti_repetition.lower()


# ═══════════════════════════════════════════════════════════════════════════
# Sibling detail slots under the same parent
# ═══════════════════════════════════════════════════════════════════════════

def test_sibling_detail_slots_different_roles():
    """Two blank paragraphs under the same heading must get distinct roles."""
    parent = _heading(0, 1, "1.", "사업 개요")
    parent["slot_class"] = "non_fill_target"
    p1 = _paragraph(1)
    p2 = _paragraph(2)

    storyboard = build_section_storyboard([p1, p2], _ir([parent, p1, p2]))
    role_1 = storyboard["p_1"]
    role_2 = storyboard["p_2"]
    assert role_1.role != role_2.role
    assert role_1.sibling_index == 0
    assert role_2.sibling_index == 1


def test_single_child_no_anti_repetition():
    """A single child under a heading should have no sibling anti-repetition."""
    parent = _heading(0, 1, "1.", "기술 현황")
    parent["slot_class"] = "non_fill_target"
    p = _paragraph(1)

    storyboard = build_section_storyboard([p], _ir([parent, p]))
    role = storyboard["p_1"]
    assert role.sibling_count == 1
    assert role.anti_repetition == ""


# ═══════════════════════════════════════════════════════════════════════════
# Topic keyword inference
# ═══════════════════════════════════════════════════════════════════════════

def test_topic_inferred_from_parent_title():
    """When parent heading has a recognizable topic keyword, role should reflect it."""
    parent = _heading(0, 1, "1.", "기술 현황")
    parent["slot_class"] = "non_fill_target"
    p = _paragraph(1)

    storyboard = build_section_storyboard([p], _ir([parent, p]))
    role = storyboard["p_1"]
    assert "technology" in role.role or "current_status" in role.role


# ═══════════════════════════════════════════════════════════════════════════
# format_section_role_block
# ═══════════════════════════════════════════════════════════════════════════

def test_format_role_block_with_guidance():
    role = SectionRole(
        group_id="h_0",
        parent_heading_title="기술 현황",
        sibling_index=0,
        sibling_count=2,
        role="technology_1",
        focus_hint="technology: primary aspect / main definition",
        anti_repetition="Do NOT repeat content from sibling.",
    )
    block = format_section_role_block(role)
    assert "Section guidance" in block
    assert "technology" in block
    assert "repeat" in block.lower()


def test_format_role_block_none():
    assert format_section_role_block(None) == ""


def test_format_role_block_empty_hints():
    role = SectionRole(
        group_id="h_0",
        parent_heading_title="",
        sibling_index=0,
        sibling_count=1,
        role="general",
        focus_hint="",
        anti_repetition="",
    )
    assert format_section_role_block(role) == ""


# ═══════════════════════════════════════════════════════════════════════════
# Assembled context includes storyboard guidance
# ═══════════════════════════════════════════════════════════════════════════

def test_slot_context_carries_section_role():
    """assemble_slot_context must store the SectionRole on SlotContext."""
    from src.pipeline.context_assembly import assemble_slot_context, build_context_assets
    from src.pipeline.project_brief import ProjectBrief

    brief = ProjectBrief()
    assets = build_context_assets(brief, "", "", {"units": []})

    role = SectionRole(
        group_id="h_0", parent_heading_title="기술",
        sibling_index=0, sibling_count=1,
        role="technology", focus_hint="Cover tech", anti_repetition="",
    )
    unit = {"$type": "paragraph", "text": "", "slot_class": "detail_slot"}
    ctx = assemble_slot_context(unit, assets, section_role=role)
    assert ctx.section_role is role
    assert ctx.section_role.role == "technology"


def test_slot_context_none_role_by_default():
    from src.pipeline.context_assembly import assemble_slot_context, build_context_assets
    from src.pipeline.project_brief import ProjectBrief

    brief = ProjectBrief()
    assets = build_context_assets(brief, "", "", {"units": []})
    unit = {"$type": "paragraph", "text": "", "slot_class": "detail_slot"}
    ctx = assemble_slot_context(unit, assets)
    assert ctx.section_role is None


# ═══════════════════════════════════════════════════════════════════════════
# Prompt includes section role block
# ═══════════════════════════════════════════════════════════════════════════

def test_build_draft_prompt_includes_section_role_block():
    """When section_role_block is provided, it must appear in the user message."""
    from src.pipeline.prompt_builder import build_draft_prompt

    unit = {
        "$type": "paragraph", "id": "p_99", "text": "",
        "embedding_text": "", "constraints": {},
        "preserved": {}, "writable_fields": ["text"],
    }
    role_block = "## Section guidance\nSection role: technology overview\n"
    msgs = build_draft_prompt(
        unit, [], "", "배경정보",
        section_role_block=role_block,
    )
    user_content = msgs[1]["content"]
    assert "Section guidance" in user_content
    assert "technology overview" in user_content


def test_build_draft_prompt_no_role_block_by_default():
    """When section_role_block is empty, no guidance appears."""
    from src.pipeline.prompt_builder import build_draft_prompt

    unit = {
        "$type": "paragraph", "id": "p_99", "text": "",
        "embedding_text": "", "constraints": {},
        "preserved": {}, "writable_fields": ["text"],
    }
    msgs = build_draft_prompt(unit, [], "", "배경정보")
    user_content = msgs[1]["content"]
    assert "Section guidance" not in user_content
