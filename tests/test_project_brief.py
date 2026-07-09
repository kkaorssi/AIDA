"""Tests for Project Canonical Brief extraction and Context Assembly (Stage B + B.5)."""

from __future__ import annotations

from src.pipeline.project_brief import ProjectBrief, extract_project_brief
from src.pipeline.context_assembly import (
    assemble_slot_context,
    build_context_assets,
)


# ═══════════════════════════════════════════════════════════════════════════
# ProjectBrief extraction — identity
# ═══════════════════════════════════════════════════════════════════════════

def test_extract_org_주식회사():
    brief = extract_project_brief("주식회사 AIDA솔루션은 AI 기반 문서 편집 시스템을 개발합니다.")
    assert "AIDA솔루션" in brief.organization_name


def test_extract_org_괄호_주():
    brief = extract_project_brief("(주)테크밸리가 본 사업을 추진합니다.")
    assert "테크밸리" in brief.organization_name


def test_extract_org_후위_주():
    brief = extract_project_brief("테크밸리(주)는 AI 분야 기업입니다.")
    assert "테크밸리" in brief.organization_name


# ═══════════════════════════════════════════════════════════════════════════
# Organization — "당사는 X으로" fallback pattern (validation-driven fix)
# ═══════════════════════════════════════════════════════════════════════════

def test_extract_org_당사는_X으로():
    brief = extract_project_brief("당사는 지앤티솔루션으로, AI 기반 도구를 개발합니다.")
    assert brief.organization_name == "지앤티솔루션"


def test_extract_org_당사_X는():
    brief = extract_project_brief("당사 테크솔루션은 AI 전문 기업입니다.")
    assert brief.organization_name == "테크솔루션"


def test_extract_org_당사_does_not_override_주식회사():
    """When (주) pattern matches, 당사 fallback should not override."""
    brief = extract_project_brief("(주)AIDA솔루션은 AI 기업입니다. 당사는 AIDA솔루션으로 사업을 진행합니다.")
    assert "(주)" in brief.organization_name


# ═══════════════════════════════════════════════════════════════════════════
# Product/service — "X(Y)의 상용화" pattern (validation-driven fix)
# ═══════════════════════════════════════════════════════════════════════════

def test_extract_product_도구인_AIDA():
    brief = extract_project_brief("AI 기반 문서 작성 도구인 AIDA(AI powered Document Assistant)의 상용화를 제안합니다.")
    assert brief.product_or_service_name == "AIDA"


def test_extract_product_X의_상용화():
    brief = extract_project_brief("SmartDoc의 상용화를 추진합니다.")
    assert brief.product_or_service_name == "SmartDoc"


def test_extract_product_X의_개발():
    brief = extract_project_brief("DocHelper의 개발을 목표로 합니다.")
    assert brief.product_or_service_name == "DocHelper"


# ═══════════════════════════════════════════════════════════════════════════
# Full AIDA background text — end-to-end extraction
# ═══════════════════════════════════════════════════════════════════════════

_AIDA_BACKGROUND = (
    "당사는 지앤티솔루션으로, AI 기반 문서 작성 도구인 "
    "AIDA(AI powered Document Assistant)의 상용화를 제안하고자 합니다. "
    "AIDA는 AI의 활용에 익숙하지 않은 사용자를 대상으로, 웹 기반으로 "
    "쉽게 설치할 필요 없이 사용 가능한 도구로, 단일 버튼 클릭으로 "
    "초안 생성과 편리한 편집 UI를 제공합니다."
)


def test_aida_background_org():
    brief = extract_project_brief(_AIDA_BACKGROUND)
    assert brief.organization_name == "지앤티솔루션"


def test_aida_background_product():
    brief = extract_project_brief(_AIDA_BACKGROUND)
    assert brief.product_or_service_name == "AIDA"


def test_extract_representative():
    brief = extract_project_brief("대표이사 홍길동이 사업을 총괄합니다.")
    assert brief.representative_name == "홍길동"


def test_extract_representative_ceo():
    brief = extract_project_brief("CEO 김영희가 프로젝트를 이끕니다.")
    assert brief.representative_name == "김영희"


def test_extract_project_lead_사업책임자():
    brief = extract_project_brief("사업책임자: 박철수")
    assert brief.project_lead == "박철수"
    assert brief.representative_name == ""


# ═══════════════════════════════════════════════════════════════════════════
# ProjectBrief extraction — offering
# ═══════════════════════════════════════════════════════════════════════════

def test_extract_product_name():
    brief = extract_project_brief("제품명: AI문서편집기를 개발합니다.")
    assert "AI문서편집기" in brief.product_or_service_name


def test_extract_service_name():
    brief = extract_project_brief("서비스명: 스마트문서작성 플랫폼")
    assert "스마트문서작성" in brief.product_or_service_name


def test_extract_one_line_summary():
    text = "본 사업은 인공지능 기반의 한국어 문서 자동 편집 시스템을 개발하는 것을 목표로 합니다."
    brief = extract_project_brief(text)
    assert len(brief.one_line_summary) > 10
    assert "인공지능" in brief.one_line_summary or "문서" in brief.one_line_summary


# ═══════════════════════════════════════════════════════════════════════════
# ProjectBrief extraction — technology
# ═══════════════════════════════════════════════════════════════════════════

def test_extract_technologies():
    text = "핵심기술: 자연어처리, 딥러닝, 문서자동화, 클라우드 배포"
    brief = extract_project_brief(text)
    assert len(brief.key_technologies) >= 3
    assert any("자연어처리" in t for t in brief.key_technologies)


def test_extract_technologies_주요기술():
    text = "주요 기술: LLM, RAG, 벡터검색"
    brief = extract_project_brief(text)
    assert len(brief.key_technologies) >= 2


# ═══════════════════════════════════════════════════════════════════════════
# ProjectBrief extraction — keywords
# ═══════════════════════════════════════════════════════════════════════════

def test_extract_english_keywords():
    text = "We use NLP, Deep Learning, and Transformer architecture for AI document editing."
    brief = extract_project_brief(text)
    assert len(brief.english_keywords) >= 2
    lower_kws = [k.lower() for k in brief.english_keywords]
    assert any("nlp" in k for k in lower_kws) or any("transformer" in k for k in lower_kws)


def test_extract_korean_keywords_from_techs():
    text = "핵심기술: 자연어처리, 딥러닝, 문서분석"
    brief = extract_project_brief(text)
    assert len(brief.korean_keywords) >= 2


# ═══════════════════════════════════════════════════════════════════════════
# ProjectBrief extraction — goals
# ═══════════════════════════════════════════════════════════════════════════

def test_extract_goals():
    text = "목표: 한국어 문서 자동 편집 시스템을 개발하여 정부 제출 문서의 작성 효율을 향상시키는 것."
    brief = extract_project_brief(text)
    assert len(brief.key_goals) >= 1


# ═══════════════════════════════════════════════════════════════════════════
# ProjectBrief — missing/empty handling
# ═══════════════════════════════════════════════════════════════════════════

def test_empty_background_produces_empty_brief():
    brief = extract_project_brief("")
    assert brief.is_empty()


def test_whitespace_only_produces_empty_brief():
    brief = extract_project_brief("   \n  \t  ")
    assert brief.is_empty()


def test_no_org_stays_empty():
    brief = extract_project_brief("이 프로젝트는 AI 문서 편집을 목표로 합니다.")
    assert brief.organization_name == ""


def test_no_representative_stays_empty():
    brief = extract_project_brief("이 프로젝트는 AI 문서 편집을 목표로 합니다.")
    assert brief.representative_name == ""


def test_no_product_stays_empty():
    brief = extract_project_brief("일반적인 프로젝트 설명입니다.")
    assert brief.product_or_service_name == ""


def test_brief_never_hallucinates_identity():
    """With background that mentions no person/org, those fields must stay empty."""
    brief = extract_project_brief(
        "본 프로젝트는 자연어처리 기술을 활용하여 문서 편집을 자동화하는 연구입니다. "
        "핵심기술: NLP, 딥러닝"
    )
    assert brief.organization_name == ""
    assert brief.representative_name == ""
    assert brief.project_lead == ""


# ═══════════════════════════════════════════════════════════════════════════
# ProjectBrief — prompt block
# ═══════════════════════════════════════════════════════════════════════════

def test_prompt_block_contains_populated_fields():
    brief = ProjectBrief(
        organization_name="(주)AIDA솔루션",
        representative_name="홍길동",
        key_technologies=["NLP", "딥러닝"],
    )
    block = brief.to_prompt_block()
    assert "AIDA솔루션" in block
    assert "홍길동" in block
    assert "NLP" in block


def test_prompt_block_empty_when_brief_empty():
    brief = ProjectBrief()
    assert brief.to_prompt_block() == ""


def test_prompt_block_omits_empty_fields():
    brief = ProjectBrief(organization_name="(주)테스트")
    block = brief.to_prompt_block()
    assert "Organization" in block
    assert "Representative" not in block


# ═══════════════════════════════════════════════════════════════════════════
# ContextAssets — built once per draft run
# ═══════════════════════════════════════════════════════════════════════════

def test_build_context_assets_basic():
    brief = ProjectBrief(organization_name="(주)테스트")
    ir = {
        "units": [
            {"$type": "heading", "id": "h_0", "depth": 1,
             "numbering": "1.", "title": "개요"},
            {"$type": "heading", "id": "h_1", "depth": 2,
             "numbering": "가.", "title": "기술"},
        ],
    }
    assets = build_context_assets(brief, "문서요약", "배경텍스트", ir)
    assert assets.brief is brief
    assert assets.doc_summary == "문서요약"
    assert "1. 개요" in assets.document_heading_outline
    assert "가. 기술" in assets.document_heading_outline


def test_build_context_assets_empty_ir():
    brief = ProjectBrief()
    assets = build_context_assets(brief, "", "배경", {"units": []})
    assert assets.document_heading_outline == ""


def test_brief_value_for_subtype_person():
    brief = ProjectBrief(representative_name="홍길동")
    assets = build_context_assets(brief, "", "", {"units": []})
    assert assets.brief_value_for_subtype("person") == "홍길동"


def test_brief_value_for_subtype_organization():
    brief = ProjectBrief(organization_name="(주)AIDA")
    assets = build_context_assets(brief, "", "", {"units": []})
    assert assets.brief_value_for_subtype("organization") == "(주)AIDA"


def test_brief_value_for_subtype_unknown():
    brief = ProjectBrief()
    assets = build_context_assets(brief, "", "", {"units": []})
    assert assets.brief_value_for_subtype("unknown") == ""


# ═══════════════════════════════════════════════════════════════════════════
# SlotContext — per-slot assembly
# ═══════════════════════════════════════════════════════════════════════════

def test_assemble_slot_context_detail():
    brief = ProjectBrief()
    assets = build_context_assets(brief, "요약", "배경", {"units": []})
    unit = {"$type": "paragraph", "text": "", "slot_class": "detail_slot"}
    ctx = assemble_slot_context(unit, assets, parent_heading_title="기술 현황")
    assert ctx.slot_class == "detail_slot"
    assert ctx.field_type == "general_content"
    assert ctx.parent_heading_title == "기술 현황"
    assert ctx.direct_fill_value == ""


def test_assemble_slot_context_short_value_with_brief():
    brief = ProjectBrief(organization_name="(주)AIDA")
    assets = build_context_assets(brief, "", "", {"units": []})
    unit = {
        "$type": "table_cell", "text": "",
        "slot_class": "short_value_field",
        "slot_label_subtype": "organization",
    }
    ctx = assemble_slot_context(unit, assets)
    assert ctx.slot_class == "short_value_field"
    assert ctx.field_type == "organization_name"
    assert ctx.direct_fill_value == "(주)AIDA"


def test_assemble_slot_context_short_value_no_brief():
    brief = ProjectBrief()
    assets = build_context_assets(brief, "", "", {"units": []})
    unit = {
        "$type": "table_cell", "text": "",
        "slot_class": "short_value_field",
        "slot_label_subtype": "person",
    }
    ctx = assemble_slot_context(unit, assets)
    assert ctx.direct_fill_value == ""


def test_assemble_slot_context_heading():
    brief = ProjectBrief()
    assets = build_context_assets(brief, "", "", {"units": []})
    unit = {"$type": "heading", "title": "", "slot_class": "heading_field"}
    ctx = assemble_slot_context(unit, assets)
    assert ctx.field_type == "heading_title"
    assert "SHORT" in ctx.hard_constraint or "title" in ctx.hard_constraint.lower()


def test_assemble_slot_context_keyword_with_brief():
    brief = ProjectBrief(korean_keywords=["NLP", "딥러닝", "AI"])
    assets = build_context_assets(brief, "", "", {"units": []})
    unit = {"$type": "table_cell", "text": "○ 핵심용어", "slot_class": "keyword_slot"}
    ctx = assemble_slot_context(unit, assets)
    assert ctx.field_type == "keyword_field"
    assert "NLP" in ctx.direct_fill_value


def test_assemble_slot_context_hard_constraint():
    brief = ProjectBrief()
    assets = build_context_assets(brief, "", "", {"units": []})
    unit = {"$type": "table_cell", "text": "", "slot_class": "short_value_field"}
    ctx = assemble_slot_context(unit, assets)
    assert "SHORT" in ctx.hard_constraint


# ═══════════════════════════════════════════════════════════════════════════
# Integration — brief computed once, not per slot
# ═══════════════════════════════════════════════════════════════════════════

def test_brief_is_reused_across_slots():
    """Build assets once, assemble for multiple slots — brief is the same object."""
    brief = ProjectBrief(organization_name="(주)X")
    assets = build_context_assets(brief, "", "", {"units": []})
    u1 = {"$type": "paragraph", "text": "", "slot_class": "detail_slot"}
    u2 = {"$type": "heading", "title": "", "slot_class": "heading_field"}
    ctx1 = assemble_slot_context(u1, assets)
    ctx2 = assemble_slot_context(u2, assets)
    assert ctx1.brief is ctx2.brief
    assert ctx1.brief is brief


def test_context_assets_built_once_per_draft():
    """ContextAssets is a single object reused across all slot contexts."""
    brief = ProjectBrief()
    assets = build_context_assets(brief, "요약", "배경", {"units": []})
    u1 = {"$type": "paragraph", "text": "", "slot_class": "detail_slot"}
    u2 = {"$type": "paragraph", "text": "", "slot_class": "detail_slot"}
    ctx1 = assemble_slot_context(u1, assets)
    ctx2 = assemble_slot_context(u2, assets)
    assert ctx1.doc_summary is ctx2.doc_summary
    assert ctx1.brief_prompt_block is ctx2.brief_prompt_block


# ═══════════════════════════════════════════════════════════════════════════
# Integration — existing behavior preserved when no brief data
# ═══════════════════════════════════════════════════════════════════════════

def test_empty_brief_preserves_existing_behavior():
    """When brief is empty, SlotContext still carries correct field_type
    and the brief prompt block is empty (no hallucinated data injected)."""
    brief = extract_project_brief("")
    assets = build_context_assets(brief, "문서요약", "배경", {"units": []})
    unit = {"$type": "paragraph", "text": "", "slot_class": "detail_slot"}
    ctx = assemble_slot_context(unit, assets)
    assert ctx.field_type == "general_content"
    assert ctx.brief_prompt_block == ""
    assert ctx.direct_fill_value == ""
    assert ctx.doc_summary == "문서요약"


def test_combined_extraction_scenario():
    """Full scenario: background with org, person, tech → all extracted correctly."""
    text = (
        "(주)AIDA솔루션은 대표이사 김민수가 이끄는 AI 전문 기업입니다. "
        "서비스명: 스마트문서편집기를 개발하고 있습니다. "
        "핵심기술: NLP, 딥러닝, 문서자동화 "
        "목표: 정부 제출 문서의 자동 작성 시스템을 구축하여 행정 효율을 높이는 것."
    )
    brief = extract_project_brief(text)
    assert "AIDA" in brief.organization_name
    assert brief.representative_name == "김민수"
    assert "스마트문서편집기" in brief.product_or_service_name
    assert len(brief.key_technologies) >= 2
    assert len(brief.key_goals) >= 1

    assets = build_context_assets(brief, "요약", text, {"units": []})
    assert "AIDA" in assets.brief_prompt_block
    assert "김민수" in assets.brief_prompt_block

    unit = {
        "$type": "table_cell", "text": "",
        "slot_class": "short_value_field",
        "slot_label_subtype": "organization",
    }
    ctx = assemble_slot_context(unit, assets)
    assert "AIDA" in ctx.direct_fill_value


# ═══════════════════════════════════════════════════════════════════════════
# Stage I: Improved extraction quality
# ═══════════════════════════════════════════════════════════════════════════

def test_project_lead_extracted_separately():
    """사업책임자 and 대표이사 both present → each goes to correct field."""
    text = "대표이사 홍길동, 사업책임자: 김철수가 사업을 수행합니다."
    brief = extract_project_brief(text)
    assert brief.representative_name == "홍길동"
    assert brief.project_lead == "김철수"


def test_project_lead_연구책임자():
    brief = extract_project_brief("연구책임자 박영수가 프로젝트를 이끕니다.")
    assert brief.project_lead == "박영수"
    assert brief.representative_name == ""


def test_no_lead_stays_empty():
    brief = extract_project_brief("(주)테스트는 AI 기업입니다.")
    assert brief.project_lead == ""


def test_tech_fragments_filtered():
    """Prose after '핵심기술:' should not produce sentence-fragment keywords."""
    text = "핵심기술: 자연어 처리 기술을 보유하고 있으며, 이 기술들은 문서 내 구조 및 내용 분석에 활용됩니다"
    brief = extract_project_brief(text)
    for t in brief.key_technologies:
        assert len(t) <= 20, f"Fragment leaked: {t!r}"
        assert "있으며" not in t
        assert "됩니다" not in t


def test_korean_keywords_from_explicit_label():
    """Explicit '핵심 키워드:' label should produce clean keywords."""
    text = "핵심 키워드: 자연어처리, 딥러닝, RAG, 문서자동화, 사업계획서"
    brief = extract_project_brief(text)
    assert len(brief.korean_keywords) >= 4
    assert "자연어처리" in brief.korean_keywords
    assert "딥러닝" in brief.korean_keywords


def test_korean_keywords_no_fragments():
    """Korean keywords must be short terms, not sentence fragments."""
    text = "핵심기술: 자연어 처리 기술을 보유하고 있으며, 이 기술들은 문서 내 구조 및 내용 분석에 활용됩니다"
    brief = extract_project_brief(text)
    for kw in brief.korean_keywords:
        assert len(kw) <= 20, f"Fragment keyword: {kw!r}"
        assert "있으며" not in kw


def test_english_keywords_no_korean_contamination():
    """English keywords must not contain Korean characters."""
    text = "(주)AI테크는 AI 기반 문서 자동화 서비스인 SmartEdit의 개발을 추진합니다."
    brief = extract_project_brief(text)
    for kw in brief.english_keywords:
        assert not any("\uAC00" <= c <= "\uD7A3" for c in kw), f"Korean in EN keyword: {kw!r}"


def test_english_keywords_from_explicit_label():
    """Explicit 'English keywords:' label should produce clean keywords."""
    text = "English keywords: NLP, Deep Learning, RAG, Document Automation"
    brief = extract_project_brief(text)
    assert len(brief.english_keywords) >= 3
    assert "NLP" in brief.english_keywords
    assert "Deep Learning" in brief.english_keywords


def test_english_keywords_no_label_noise():
    """Words like 'keyword', 'English' should not appear as keywords."""
    text = "English keywords: NLP, RAG\n핵심기술: 자연어처리"
    brief = extract_project_brief(text)
    lower_kws = [k.lower() for k in brief.english_keywords]
    assert "english" not in lower_kws
    assert "keyword" not in lower_kws
    assert "keywords" not in lower_kws


def test_full_rich_extraction():
    """End-to-end: rich background → all fields populated correctly."""
    text = (
        "(주)스마트AI는 대표이사 박지성이 이끄는 인공지능 전문 기업입니다.\n"
        "본 사업은 AI 기반 문서 자동 작성 플랫폼인 DocWriter의 상용화를 목표로 합니다.\n"
        "사업책임자: 이영희\n"
        "핵심기술: NLP, Deep Learning, RAG, 문서구조분석, OCR\n"
        "핵심 키워드: 자연어처리, 딥러닝, 문서자동화\n"
        "English keywords: NLP, Deep Learning, RAG\n"
        "목표: 정부 사업계획서 작성의 자동화 달성"
    )
    brief = extract_project_brief(text)
    assert brief.organization_name == "(주)스마트AI"
    assert brief.representative_name == "박지성"
    assert brief.project_lead == "이영희"
    assert brief.product_or_service_name == "DocWriter"
    assert len(brief.key_technologies) >= 4
    assert "자연어처리" in brief.korean_keywords
    assert "NLP" in brief.english_keywords
    assert "Deep Learning" in brief.english_keywords
