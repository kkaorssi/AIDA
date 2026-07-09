"""Tests for Writing Spec and template_fill (Stage H)."""

from __future__ import annotations

from src.pipeline.context_assembly import assemble_slot_context, build_context_assets
from src.pipeline.project_brief import ProjectBrief
from src.pipeline.template_scaffold import extract_template_scaffold
from src.pipeline.writing_spec import (
    AUTHOR_MANUAL,
    DIRECT_FILL,
    LLM_GENERATE,
    SKIP,
    TEMPLATE_FILL,
    build_writing_spec,
)


def _brief(**kw):
    return ProjectBrief(**kw)


def _assets(brief=None, bg=""):
    return build_context_assets(brief or ProjectBrief(), "", bg, {"units": []})


def _ctx(unit, brief=None, bg=""):
    return assemble_slot_context(unit, _assets(brief, bg))


# ═══════════════════════════════════════════════════════════════════════════
# template_fill for summary table product name
# ═══════════════════════════════════════════════════════════════════════════

def _summary_table_scaffold():
    """Build a scaffold with a summary table containing label + instruction cells."""
    ir = {
        "source_file": "test.hwpx",
        "units": [
            {
                "$type": "table", "id": "t_1", "position": 0,
                "slot_class": "non_fill_target",
                "cells": [
                    {"$type": "table_cell", "id": "tc_1_0_0", "table_id": "t_1",
                     "row": 0, "col": 0, "text": "신청사업명",
                     "slot_class": "non_fill_target"},
                    {"$type": "table_cell", "id": "tc_1_0_1", "table_id": "t_1",
                     "row": 0, "col": 1, "text": "",
                     "slot_class": "short_value_field",
                     "slot_label_subtype": "short_label"},
                    {"$type": "table_cell", "id": "tc_1_1_0", "table_id": "t_1",
                     "row": 1, "col": 0, "text": "상용화 대상 제품·서비스명",
                     "slot_class": "non_fill_target"},
                    {"$type": "table_cell", "id": "tc_1_1_1", "table_id": "t_1",
                     "row": 1, "col": 1,
                     "text": "○ 상용화 대상 제품·서비스 명칭 작성",
                     "slot_class": "instruction_or_example"},
                    {"$type": "table_cell", "id": "tc_1_2_0", "table_id": "t_1",
                     "row": 2, "col": 0, "text": "상용화 대상 제품·서비스 개요",
                     "slot_class": "non_fill_target"},
                    {"$type": "table_cell", "id": "tc_1_2_1", "table_id": "t_1",
                     "row": 2, "col": 1,
                     "text": "○ 상용화 대상 제품 특성 요약 작성",
                     "slot_class": "instruction_or_example"},
                ],
            },
        ],
    }
    return extract_template_scaffold(ir), ir


def test_template_fill_for_product_name_instruction():
    """Instruction cell labeled '상용화 대상 제품·서비스명' with brief product
    must use template_fill, not skip."""
    scaffold, ir = _summary_table_scaffold()
    brief = _brief(product_or_service_name="SmartDoc")
    cell = ir["units"][0]["cells"][3]  # tc_1_1_1, instruction cell
    ctx = _ctx(cell, brief)
    spec = build_writing_spec(cell, ctx, scaffold, brief)
    assert spec.fill_mode == TEMPLATE_FILL
    assert spec.direct_value == "SmartDoc"
    assert spec.template_source == "summary_table_label"


def test_template_fill_not_used_without_brief_value():
    """When brief has no product name, instruction cell should skip."""
    scaffold, ir = _summary_table_scaffold()
    brief = _brief()
    cell = ir["units"][0]["cells"][3]
    ctx = _ctx(cell, brief)
    spec = build_writing_spec(cell, ctx, scaffold, brief)
    assert spec.fill_mode != TEMPLATE_FILL


def test_narrative_summary_cell_uses_llm_generate():
    """Instruction cell labeled '상용화 대상 제품·서비스 개요' should use
    llm_generate, not skip."""
    scaffold, ir = _summary_table_scaffold()
    brief = _brief()
    cell = ir["units"][0]["cells"][5]  # tc_1_2_1, narrative cell
    ctx = _ctx(cell, brief)
    spec = build_writing_spec(cell, ctx, scaffold, brief)
    assert spec.fill_mode == LLM_GENERATE
    assert spec.template_source == "summary_narrative"


# ═══════════════════════════════════════════════════════════════════════════
# Short value fields → direct_fill (unchanged from Stage C)
# ═══════════════════════════════════════════════════════════════════════════

def test_short_value_still_uses_direct_fill():
    brief = _brief(organization_name="(주)테스트")
    unit = {"$type": "table_cell", "id": "tc_x", "table_id": "t_x",
            "text": "", "slot_class": "short_value_field",
            "slot_label_subtype": "organization"}
    ctx = _ctx(unit, brief)
    spec = build_writing_spec(unit, ctx, None, brief)
    assert spec.fill_mode == DIRECT_FILL
    assert spec.direct_value == "(주)테스트"


def test_short_value_skip_when_missing():
    brief = _brief()
    unit = {"$type": "table_cell", "id": "tc_x", "table_id": "t_x",
            "text": "", "slot_class": "short_value_field",
            "slot_label_subtype": "person"}
    ctx = _ctx(unit, brief)
    spec = build_writing_spec(unit, ctx, None, brief)
    assert spec.fill_mode == SKIP


# ═══════════════════════════════════════════════════════════════════════════
# Heading / detail → llm_generate (unchanged)
# ═══════════════════════════════════════════════════════════════════════════

def test_heading_still_llm_generate():
    unit = {"$type": "heading", "id": "h_0", "title": "", "slot_class": "heading_field"}
    ctx = _ctx(unit)
    spec = build_writing_spec(unit, ctx, None, ProjectBrief())
    assert spec.fill_mode == LLM_GENERATE


def test_detail_slot_without_guidance_routes_to_author_manual():
    """Beta scope cut: unguided detail slots are surfaced for manual authoring,
    not fed to the LLM."""
    unit = {"$type": "paragraph", "id": "p_0", "text": "", "slot_class": "detail_slot"}
    ctx = _ctx(unit)
    spec = build_writing_spec(unit, ctx, None, ProjectBrief())
    assert spec.fill_mode == AUTHOR_MANUAL


def test_detail_slot_with_guidance_stays_on_llm_generate():
    """Detail slots that have scaffold guidance stay on the LLM path."""
    from src.pipeline.template_scaffold import extract_template_scaffold
    ir = {
        "source_file": "t.hwpx",
        "units": [
            {"$type": "heading", "id": "h_1", "depth": 1, "position": 0,
             "numbering": "1.", "title": "본문", "slot_class": "non_fill_target"},
            {"$type": "paragraph", "id": "p_g", "position": 1,
             "text": "※ 대상기술의 이름과 기능을 설명", "slot_class": "non_fill_target"},
            {"$type": "paragraph", "id": "p_0", "position": 2, "text": "",
             "slot_class": "detail_slot"},
        ],
    }
    scaffold = extract_template_scaffold(ir)
    unit = ir["units"][2]
    ctx = _ctx(unit)
    spec = build_writing_spec(unit, ctx, scaffold, ProjectBrief(), heading_id="h_1")
    assert spec.fill_mode == LLM_GENERATE
    assert len(spec.guidance_notes) >= 1


# ═══════════════════════════════════════════════════════════════════════════
# Non-summary instruction → still skip
# ═══════════════════════════════════════════════════════════════════════════

def test_non_summary_instruction_still_skip():
    """Instruction cells outside the summary table should still skip."""
    unit = {"$type": "table_cell", "id": "tc_99_0_0", "table_id": "t_99",
            "text": "○ 시장규모 작성", "slot_class": "instruction_or_example"}
    ctx = _ctx(unit)
    spec = build_writing_spec(unit, ctx, None, ProjectBrief())
    assert spec.fill_mode == SKIP


# ═══════════════════════════════════════════════════════════════════════════
# Keyword cell template_fill (Stage H extension)
# ═══════════════════════════════════════════════════════════════════════════

def _keyword_table_scaffold():
    ir = {
        "source_file": "test.hwpx",
        "units": [{
            "$type": "table", "id": "t_kw", "position": 0,
            "slot_class": "non_fill_target",
            "cells": [
                {"$type": "table_cell", "id": "tc_kw_0_0", "table_id": "t_kw",
                 "row": 0, "col": 0, "text": "신청사업명",
                 "slot_class": "non_fill_target"},
                {"$type": "table_cell", "id": "tc_kw_0_1", "table_id": "t_kw",
                 "row": 0, "col": 1, "text": "",
                 "slot_class": "short_value_field", "slot_label_subtype": "short_label"},
                {"$type": "table_cell", "id": "tc_kw_1_0", "table_id": "t_kw",
                 "row": 1, "col": 0, "text": "핵심 키워드",
                 "slot_class": "non_fill_target"},
                {"$type": "table_cell", "id": "tc_kw_1_1", "table_id": "t_kw",
                 "row": 1, "col": 1, "text": "국문",
                 "slot_class": "non_fill_target"},
                {"$type": "table_cell", "id": "tc_kw_1_2", "table_id": "t_kw",
                 "row": 1, "col": 2,
                 "text": "동 사업과 관련한 핵심용어(국문) 5개 이내 작성하고 쉼표로 구분",
                 "slot_class": "non_fill_target"},
                {"$type": "table_cell", "id": "tc_kw_2_0", "table_id": "t_kw",
                 "row": 2, "col": 0, "text": "영문",
                 "slot_class": "non_fill_target"},
                {"$type": "table_cell", "id": "tc_kw_2_1", "table_id": "t_kw",
                 "row": 2, "col": 1,
                 "text": "동 사업과 관련한 핵심용어(영문) 5개 이내 작성하고 쉼표로 구분",
                 "slot_class": "non_fill_target"},
            ],
        }],
    }
    return extract_template_scaffold(ir), ir


def test_keyword_kr_cell_template_fill():
    """Korean keyword instruction cell with brief keywords → template_fill."""
    scaffold, ir = _keyword_table_scaffold()
    brief = _brief(korean_keywords=["NLP", "AI", "MLOps"])
    cell = ir["units"][0]["cells"][4]  # tc_kw_1_2, Korean keyword instruction
    ctx = _ctx(cell, brief)
    spec = build_writing_spec(cell, ctx, scaffold, brief)
    assert spec.fill_mode == TEMPLATE_FILL
    assert "NLP" in spec.direct_value
    assert spec.template_source == "summary_keyword_kr"


def test_keyword_en_cell_template_fill():
    """English keyword instruction cell with brief keywords → template_fill."""
    scaffold, ir = _keyword_table_scaffold()
    brief = _brief(english_keywords=["NLP", "Deep Learning", "RAG"])
    cell = ir["units"][0]["cells"][6]  # tc_kw_2_1, English keyword instruction
    ctx = _ctx(cell, brief)
    spec = build_writing_spec(cell, ctx, scaffold, brief)
    assert spec.fill_mode == TEMPLATE_FILL
    assert "NLP" in spec.direct_value
    assert spec.template_source == "summary_keyword_en"


def test_keyword_label_cell_not_template_filled():
    """Sub-label cell like '국문' must NOT be template_filled."""
    scaffold, ir = _keyword_table_scaffold()
    brief = _brief(korean_keywords=["NLP"])
    cell = ir["units"][0]["cells"][3]  # tc_kw_1_1, text="국문"
    ctx = _ctx(cell, brief)
    spec = build_writing_spec(cell, ctx, scaffold, brief)
    assert spec.fill_mode == SKIP


def test_keyword_no_brief_skips():
    """Keyword cell without brief keywords → skip."""
    scaffold, ir = _keyword_table_scaffold()
    brief = _brief()
    cell = ir["units"][0]["cells"][4]  # Korean keyword cell
    ctx = _ctx(cell, brief)
    spec = build_writing_spec(cell, ctx, scaffold, brief)
    assert spec.fill_mode == SKIP


# ═══════════════════════════════════════════════════════════════════════════
# Strong-label identity routing (Stage H extension)
# ═══════════════════════════════════════════════════════════════════════════

def _identity_table_scaffold():
    """Summary table with person, org, project identity rows."""
    ir = {
        "source_file": "test.hwpx",
        "units": [{
            "$type": "table", "id": "t_id", "position": 0,
            "slot_class": "non_fill_target",
            "cells": [
                # Row 0: 신청사업명 (label) + blank project name cell
                {"$type": "table_cell", "id": "tc_id_0_0", "table_id": "t_id",
                 "row": 0, "col": 0, "text": "신청사업명",
                 "slot_class": "non_fill_target"},
                {"$type": "table_cell", "id": "tc_id_0_1", "table_id": "t_id",
                 "row": 0, "col": 1, "text": "",
                 "slot_class": "short_value_field",
                 "slot_label_subtype": "short_label"},
                # Row 1: 주관기관 (label) + blank org cell
                {"$type": "table_cell", "id": "tc_id_1_0", "table_id": "t_id",
                 "row": 1, "col": 0, "text": "주관기관",
                 "slot_class": "non_fill_target"},
                {"$type": "table_cell", "id": "tc_id_1_1", "table_id": "t_id",
                 "row": 1, "col": 1, "text": "",
                 "slot_class": "short_value_field",
                 "slot_label_subtype": "organization"},
                # Row 2: 대표이사 (label) + blank person cell
                {"$type": "table_cell", "id": "tc_id_2_0", "table_id": "t_id",
                 "row": 2, "col": 0, "text": "대표이사",
                 "slot_class": "non_fill_target"},
                {"$type": "table_cell", "id": "tc_id_2_1", "table_id": "t_id",
                 "row": 2, "col": 1, "text": "",
                 "slot_class": "short_value_field",
                 "slot_label_subtype": "person"},
                # Row 3: 사업책임자 (label) + blank cell (detail_slot — label not matched at classification)
                {"$type": "table_cell", "id": "tc_id_3_0", "table_id": "t_id",
                 "row": 3, "col": 0, "text": "사업책임자",
                 "slot_class": "non_fill_target"},
                {"$type": "table_cell", "id": "tc_id_3_1", "table_id": "t_id",
                 "row": 3, "col": 1, "text": "",
                 "slot_class": "detail_slot"},
                # Row 4: 상용화 대상 제품·서비스 개요 (narrative label) + instruction cell
                {"$type": "table_cell", "id": "tc_id_4_0", "table_id": "t_id",
                 "row": 4, "col": 0, "text": "상용화 대상 제품·서비스 개요",
                 "slot_class": "non_fill_target"},
                {"$type": "table_cell", "id": "tc_id_4_1", "table_id": "t_id",
                 "row": 4, "col": 1,
                 "text": "○ 상용화 대상 제품 특성 요약 작성",
                 "slot_class": "instruction_or_example"},
                # Row 5: 기관명 (label) + blank cell (detail_slot — no subtype)
                {"$type": "table_cell", "id": "tc_id_5_0", "table_id": "t_id",
                 "row": 5, "col": 0, "text": "기관명",
                 "slot_class": "non_fill_target"},
                {"$type": "table_cell", "id": "tc_id_5_1", "table_id": "t_id",
                 "row": 5, "col": 1, "text": "",
                 "slot_class": "detail_slot"},
            ],
        }],
    }
    return extract_template_scaffold(ir), ir


def test_identity_org_direct_fill_via_row_label():
    """Blank org cell in summary table with scaffold row_label → direct_fill."""
    scaffold, ir = _identity_table_scaffold()
    brief = _brief(organization_name="(주)테스트기업")
    cell = ir["units"][0]["cells"][3]  # tc_id_1_1, org cell
    ctx = _ctx(cell, brief)
    spec = build_writing_spec(cell, ctx, scaffold, brief)
    assert spec.fill_mode == DIRECT_FILL
    assert spec.direct_value == "(주)테스트기업"
    assert spec.field_family == "organization_identity"


def test_identity_person_direct_fill_via_row_label():
    """Blank person cell (대표이사) → direct_fill when brief has representative."""
    scaffold, ir = _identity_table_scaffold()
    brief = _brief(representative_name="홍길동")
    cell = ir["units"][0]["cells"][5]  # tc_id_2_1, person cell
    ctx = _ctx(cell, brief)
    spec = build_writing_spec(cell, ctx, scaffold, brief)
    assert spec.fill_mode == DIRECT_FILL
    assert spec.direct_value == "홍길동"
    assert spec.field_family == "person_identity"


def test_identity_person_skip_when_no_brief():
    """Person identity cell with no brief value → conservative skip, not llm_generate."""
    scaffold, ir = _identity_table_scaffold()
    brief = _brief()
    cell = ir["units"][0]["cells"][5]  # tc_id_2_1, person cell
    ctx = _ctx(cell, brief)
    spec = build_writing_spec(cell, ctx, scaffold, brief)
    assert spec.fill_mode == SKIP
    assert "no brief value" in spec.skip_reason


def test_detail_slot_identity_override():
    """detail_slot cell in summary table with identity label → direct_fill, not llm_generate."""
    scaffold, ir = _identity_table_scaffold()
    brief = _brief(project_lead="김철수")
    cell = ir["units"][0]["cells"][7]  # tc_id_3_1, detail_slot for 사업책임자
    ctx = _ctx(cell, brief)
    spec = build_writing_spec(cell, ctx, scaffold, brief)
    assert spec.fill_mode == DIRECT_FILL
    assert spec.direct_value == "김철수"
    assert spec.field_family == "person_identity"


def test_detail_slot_identity_skip_when_no_brief():
    """detail_slot with identity label but no brief → skip, not llm_generate."""
    scaffold, ir = _identity_table_scaffold()
    brief = _brief()
    cell = ir["units"][0]["cells"][7]  # tc_id_3_1, detail_slot for 사업책임자
    ctx = _ctx(cell, brief)
    spec = build_writing_spec(cell, ctx, scaffold, brief)
    assert spec.fill_mode == SKIP
    assert "사업책임자" in spec.skip_reason


def test_detail_slot_org_identity_override():
    """detail_slot cell labeled 기관명 → direct_fill from org name."""
    scaffold, ir = _identity_table_scaffold()
    brief = _brief(organization_name="지앤티솔루션")
    cell = ir["units"][0]["cells"][11]  # tc_id_5_1, detail_slot for 기관명
    ctx = _ctx(cell, brief)
    spec = build_writing_spec(cell, ctx, scaffold, brief)
    assert spec.fill_mode == DIRECT_FILL
    assert spec.direct_value == "지앤티솔루션"
    assert spec.field_family == "organization_identity"


def test_narrative_label_not_identity_overridden():
    """Narrative cell (상용화 대상 제품·서비스 개요) must stay llm_generate, not identity-routed."""
    scaffold, ir = _identity_table_scaffold()
    brief = _brief(product_or_service_name="AIDA")
    cell = ir["units"][0]["cells"][9]  # tc_id_4_1, narrative instruction
    ctx = _ctx(cell, brief)
    spec = build_writing_spec(cell, ctx, scaffold, brief)
    assert spec.fill_mode == LLM_GENERATE
    assert spec.template_source == "summary_narrative"


def test_instruction_identity_skip_when_no_brief():
    """Instruction cell with identity label but no brief value → conservative skip."""
    scaffold, ir = _identity_table_scaffold()
    brief = _brief()
    # Create an instruction cell variant for the 주관기관 row
    instr_cell = {
        "$type": "table_cell", "id": "tc_instr_org", "table_id": "t_id",
        "row": 1, "col": 1,
        "text": "○ 주관기관명 작성",
        "slot_class": "instruction_or_example",
    }
    ctx = _ctx(instr_cell, brief)
    spec = build_writing_spec(instr_cell, ctx, scaffold, brief)
    assert spec.fill_mode == SKIP
    assert spec.field_family == "organization_identity"


def test_field_family_set_on_template_fill():
    """template_fill specs for identity labels carry field_family."""
    scaffold, ir = _identity_table_scaffold()
    brief = _brief(product_or_service_name="SmartDoc")
    cell = ir["units"][0]["cells"][1]  # tc_id_0_1, project name cell
    ctx = _ctx(cell, brief)
    spec = build_writing_spec(cell, ctx, scaffold, brief)
    assert spec.fill_mode == DIRECT_FILL
    assert spec.field_family == "project_identity"


# ═══════════════════════════════════════════════════════════════════════════
# Non-summary-table identity routing (Stage H-4 extension)
# ═══════════════════════════════════════════════════════════════════════════

def _data_table_row_label_scaffold():
    """data_table with identity row labels (e.g., participant info table)."""
    ir = {
        "source_file": "test.hwpx",
        "units": [{
            "$type": "table", "id": "t_dt", "position": 10,
            "slot_class": "non_fill_target",
            "cells": [
                # Row 0: header row (no 신청사업명 → not summary_table)
                {"$type": "table_cell", "id": "tc_dt_0_0", "table_id": "t_dt",
                 "row": 0, "col": 0, "text": "참여인력 현황",
                 "slot_class": "non_fill_target"},
                {"$type": "table_cell", "id": "tc_dt_0_1", "table_id": "t_dt",
                 "row": 0, "col": 1, "text": "",
                 "slot_class": "non_fill_target"},
                # Row 1: 기관명 (label) + blank cell
                {"$type": "table_cell", "id": "tc_dt_1_0", "table_id": "t_dt",
                 "row": 1, "col": 0, "text": "기관명",
                 "slot_class": "non_fill_target"},
                {"$type": "table_cell", "id": "tc_dt_1_1", "table_id": "t_dt",
                 "row": 1, "col": 1, "text": "",
                 "slot_class": "detail_slot"},
                # Row 2: 대표자 (label) + blank cell
                {"$type": "table_cell", "id": "tc_dt_2_0", "table_id": "t_dt",
                 "row": 2, "col": 0, "text": "대표자",
                 "slot_class": "non_fill_target"},
                {"$type": "table_cell", "id": "tc_dt_2_1", "table_id": "t_dt",
                 "row": 2, "col": 1, "text": "",
                 "slot_class": "detail_slot"},
                # Row 3: narrative label + blank cell (not identity)
                {"$type": "table_cell", "id": "tc_dt_3_0", "table_id": "t_dt",
                 "row": 3, "col": 0, "text": "주요업무",
                 "slot_class": "non_fill_target"},
                {"$type": "table_cell", "id": "tc_dt_3_1", "table_id": "t_dt",
                 "row": 3, "col": 1, "text": "",
                 "slot_class": "detail_slot"},
            ],
        }],
    }
    return extract_template_scaffold(ir), ir


def _data_table_col_header_scaffold():
    """data_table with column header identity labels (participant list)."""
    ir = {
        "source_file": "test.hwpx",
        "units": [{
            "$type": "table", "id": "t_col", "position": 15,
            "slot_class": "non_fill_target",
            "cells": [
                # Row 0: column headers
                {"$type": "table_cell", "id": "tc_col_0_0", "table_id": "t_col",
                 "row": 0, "col": 0, "text": "성명",
                 "slot_class": "non_fill_target"},
                {"$type": "table_cell", "id": "tc_col_0_1", "table_id": "t_col",
                 "row": 0, "col": 1, "text": "소속기관",
                 "slot_class": "non_fill_target"},
                {"$type": "table_cell", "id": "tc_col_0_2", "table_id": "t_col",
                 "row": 0, "col": 2, "text": "역할",
                 "slot_class": "non_fill_target"},
                # Row 1: data row
                {"$type": "table_cell", "id": "tc_col_1_0", "table_id": "t_col",
                 "row": 1, "col": 0, "text": "",
                 "slot_class": "detail_slot"},
                {"$type": "table_cell", "id": "tc_col_1_1", "table_id": "t_col",
                 "row": 1, "col": 1, "text": "",
                 "slot_class": "detail_slot"},
                {"$type": "table_cell", "id": "tc_col_1_2", "table_id": "t_col",
                 "row": 1, "col": 2, "text": "",
                 "slot_class": "detail_slot"},
            ],
        }],
    }
    return extract_template_scaffold(ir), ir


def test_data_table_row_label_org_direct_fill():
    """data_table cell with '기관명' row label → direct_fill (not llm_generate)."""
    scaffold, ir = _data_table_row_label_scaffold()
    brief = _brief(organization_name="(주)테스트")
    cell = ir["units"][0]["cells"][3]  # tc_dt_1_1, blank cell for 기관명
    ctx = _ctx(cell, brief)
    spec = build_writing_spec(cell, ctx, scaffold, brief)
    assert spec.fill_mode == DIRECT_FILL
    assert spec.direct_value == "(주)테스트"
    assert spec.field_family == "organization_identity"
    assert spec.table_type == "data_table"


def test_data_table_row_label_person_direct_fill():
    """data_table cell with '대표자' row label → direct_fill."""
    scaffold, ir = _data_table_row_label_scaffold()
    brief = _brief(representative_name="홍길동")
    cell = ir["units"][0]["cells"][5]  # tc_dt_2_1, blank cell for 대표자
    ctx = _ctx(cell, brief)
    spec = build_writing_spec(cell, ctx, scaffold, brief)
    assert spec.fill_mode == DIRECT_FILL
    assert spec.direct_value == "홍길동"
    assert spec.field_family == "person_identity"


def test_data_table_row_label_person_skip_no_brief():
    """data_table cell with '대표자' but no brief → conservative skip."""
    scaffold, ir = _data_table_row_label_scaffold()
    brief = _brief()
    cell = ir["units"][0]["cells"][5]  # tc_dt_2_1
    ctx = _ctx(cell, brief)
    spec = build_writing_spec(cell, ctx, scaffold, brief)
    assert spec.fill_mode == SKIP
    assert "대표자" in spec.skip_reason


def test_data_table_non_identity_label_routes_to_author_manual():
    """data_table cell with non-identity label and no guidance → author_manual
    (beta scope cut: unguided narrative is not auto-generated)."""
    scaffold, ir = _data_table_row_label_scaffold()
    brief = _brief(organization_name="(주)테스트")
    cell = ir["units"][0]["cells"][7]  # tc_dt_3_1, narrative cell
    ctx = _ctx(cell, brief)
    spec = build_writing_spec(cell, ctx, scaffold, brief)
    assert spec.fill_mode == AUTHOR_MANUAL


def test_col_header_person_direct_fill():
    """Column header '성명' in data_table → direct_fill for data row cell."""
    scaffold, ir = _data_table_col_header_scaffold()
    brief = _brief(representative_name="김철수")
    cell = ir["units"][0]["cells"][3]  # tc_col_1_0, under 성명 header
    ctx = _ctx(cell, brief)
    spec = build_writing_spec(cell, ctx, scaffold, brief)
    assert spec.fill_mode == DIRECT_FILL
    assert spec.direct_value == "김철수"
    assert spec.field_family == "person_identity"


def test_col_header_org_direct_fill():
    """Column header '소속기관' in data_table → direct_fill for org."""
    scaffold, ir = _data_table_col_header_scaffold()
    brief = _brief(organization_name="지앤티솔루션")
    cell = ir["units"][0]["cells"][4]  # tc_col_1_1, under 소속기관 header
    ctx = _ctx(cell, brief)
    spec = build_writing_spec(cell, ctx, scaffold, brief)
    assert spec.fill_mode == DIRECT_FILL
    assert spec.direct_value == "지앤티솔루션"
    assert spec.field_family == "organization_identity"


def test_col_header_non_identity_routes_to_author_manual():
    """Column header '역할' (not identity, no scaffold guidance) → author_manual
    under the beta scope cut."""
    scaffold, ir = _data_table_col_header_scaffold()
    brief = _brief(representative_name="김철수")
    cell = ir["units"][0]["cells"][5]  # tc_col_1_2, under 역할 header
    ctx = _ctx(cell, brief)
    spec = build_writing_spec(cell, ctx, scaffold, brief)
    assert spec.fill_mode == AUTHOR_MANUAL


def test_col_header_person_skip_no_brief():
    """Column header '성명' but no brief → conservative skip."""
    scaffold, ir = _data_table_col_header_scaffold()
    brief = _brief()
    cell = ir["units"][0]["cells"][3]  # tc_col_1_0, under 성명 header
    ctx = _ctx(cell, brief)
    spec = build_writing_spec(cell, ctx, scaffold, brief)
    assert spec.fill_mode == SKIP
    assert "성명" in spec.skip_reason


# ═══════════════════════════════════════════════════════════════════════════
# Stage J: Guidance-aware generation
# ═══════════════════════════════════════════════════════════════════════════

def _guidance_scaffold():
    """Scaffold with headings, paragraphs, and ※ guidance notes."""
    ir = {
        "source_file": "test.hwpx",
        "units": [
            {"$type": "heading", "id": "h_1", "depth": 1, "position": 0,
             "numbering": "1.", "title": "사업 개요", "slot_class": "non_fill_target"},
            {"$type": "heading", "id": "h_1_1", "depth": 2, "position": 1,
             "numbering": "(1)", "title": "제품 설명", "slot_class": "heading_field"},
            {"$type": "paragraph", "id": "p_g1", "position": 2,
             "text": "※ 대상기술의 이름과 기능을 설명", "slot_class": "non_fill_target"},
            {"$type": "paragraph", "id": "p_g2", "position": 3,
             "text": "※ 제품의 주요 구성 및 용도 등을 설명", "slot_class": "non_fill_target"},
            {"$type": "paragraph", "id": "p_1", "position": 4,
             "text": "", "slot_class": "detail_slot"},
            {"$type": "heading", "id": "h_1_2", "depth": 2, "position": 5,
             "numbering": "(2)", "title": "시장 현황", "slot_class": "heading_field"},
            {"$type": "paragraph", "id": "p_g3", "position": 6,
             "text": "※ 국내외 시장규모 현황 및 전망 작성", "slot_class": "non_fill_target"},
            {"$type": "paragraph", "id": "p_2", "position": 7,
             "text": "", "slot_class": "detail_slot"},
        ],
    }
    return extract_template_scaffold(ir), ir


def test_guidance_attached_to_narrative_slot():
    """llm_generate detail slot under a heading with guidance → notes populated."""
    scaffold, ir = _guidance_scaffold()
    brief = _brief()
    unit = ir["units"][4]  # p_1, detail slot under h_1_1
    ctx = _ctx(unit, brief)
    spec = build_writing_spec(unit, ctx, scaffold, brief, heading_id="h_1_1")
    assert spec.fill_mode == LLM_GENERATE
    assert len(spec.guidance_notes) >= 1
    assert any("기능" in n for n in spec.guidance_notes)


def test_guidance_section_specific():
    """Guidance notes are section-specific, not cross-section."""
    scaffold, ir = _guidance_scaffold()
    brief = _brief()
    # p_2 is under h_1_2 (시장 현황) — should get h_1_2 guidance, not h_1_1
    unit = ir["units"][7]  # p_2
    ctx = _ctx(unit, brief)
    spec = build_writing_spec(unit, ctx, scaffold, brief, heading_id="h_1_2")
    assert spec.fill_mode == LLM_GENERATE
    assert len(spec.guidance_notes) >= 1
    assert any("시장" in n for n in spec.guidance_notes)
    assert not any("기능" in n for n in spec.guidance_notes)


def test_blank_check_cell_in_checklist_table_routes_to_skip():
    """Blank cell in a data_table whose row 0 declares a checklist must SKIP.

    Real-fixture motivation: t_85 (AI-technology table) with header
    '세부분야 (해당 기술에 ✓체크)'.  After guidance propagation, its blank
    cells would otherwise inherit a ※ note from the parent section and
    route to llm_generate — which is wrong.  The check-only gate must
    fire before both identity routing and guidance-aware routing.
    """
    ir = {
        "source_file": "t.hwpx",
        "units": [
            {"$type": "heading", "id": "h_0", "depth": 3, "position": 0,
             "numbering": "(3)", "title": "AI 활용 역량",
             "slot_class": "non_fill_target"},
            # Ancestor guidance that would otherwise rescue detail_slot body.
            {"$type": "paragraph", "id": "p_g", "position": 1,
             "text": "※ AI 기술 활용 현황 설명",
             "slot_class": "non_fill_target"},
            {"$type": "table", "id": "t_85", "position": 2,
             "slot_class": "non_fill_target",
             "cells": [
                 {"$type": "table_cell", "id": "tc_85_0_0", "table_id": "t_85",
                  "row": 0, "col": 0, "text": "구분",
                  "slot_class": "non_fill_target"},
                 {"$type": "table_cell", "id": "tc_85_0_1", "table_id": "t_85",
                  "row": 0, "col": 1,
                  "text": "세부분야 (해당 기술에 ✓체크)",
                  "slot_class": "non_fill_target"},
                 # Row 1 — tech labels + blank check targets + one already-checked.
                 {"$type": "table_cell", "id": "tc_85_1_0", "table_id": "t_85",
                  "row": 1, "col": 0, "text": "핵심",
                  "slot_class": "non_fill_target"},
                 {"$type": "table_cell", "id": "tc_85_1_1", "table_id": "t_85",
                  "row": 1, "col": 1, "text": "기계학습",
                  "slot_class": "non_fill_target"},
                 {"$type": "table_cell", "id": "tc_85_1_2", "table_id": "t_85",
                  "row": 1, "col": 2, "text": "",
                  "slot_class": "detail_slot"},
                 {"$type": "table_cell", "id": "tc_85_1_3", "table_id": "t_85",
                  "row": 1, "col": 3, "text": "딥러닝",
                  "slot_class": "non_fill_target"},
                 {"$type": "table_cell", "id": "tc_85_1_4", "table_id": "t_85",
                  "row": 1, "col": 4, "text": "✓",
                  "slot_class": "non_fill_target"},
             ]},
        ],
    }
    scaffold = extract_template_scaffold(ir)
    brief = _brief()

    # tc_85_1_2: blank, near-left tc_85_1_1="기계학습" → check-only → SKIP.
    cell_check = ir["units"][2]["cells"][4]
    ctx = _ctx(cell_check, brief)
    spec = build_writing_spec(cell_check, ctx, scaffold, brief, heading_id="h_0")
    assert spec.fill_mode == SKIP, (
        f"check-only blank cell must SKIP, got {spec.fill_mode}"
    )
    assert "check-only" in (spec.skip_reason or "").lower()
    # Already-checked '✓' cell is non-blank → not a target of this gate and
    # its existing non_fill_target classification stands (no draft, no SKIP
    # spec emitted from this gate).
    cell_done = ir["units"][2]["cells"][6]
    ctx_done = _ctx(cell_done, brief)
    spec_done = build_writing_spec(cell_done, ctx_done, scaffold, brief,
                                   heading_id="h_0")
    # '✓' cell has text → non_fill_target path applies (SKIP too, but via a
    # different branch).  We only need to verify we did NOT produce a
    # check-only skip_reason for it.
    assert "check-only" not in (spec_done.skip_reason or "").lower()


def test_check_gate_does_not_override_summary_identity_routing():
    """Summary tables with a stray '□' character must keep identity routing.

    Regression guard: the 지원유형 cell in t_2 contains '□ 타입1 □ 타입2',
    which matches the checklist character class.  Because summary_table is
    excluded at scaffold level, neighbouring blank identity cells (신청사업명
    etc.) must continue to route to direct_fill — not SKIP.
    """
    ir = {
        "source_file": "t.hwpx",
        "units": [{
            "$type": "table", "id": "t_2", "position": 0,
            "slot_class": "non_fill_target",
            "cells": [
                {"$type": "table_cell", "id": "tc_2_0_0", "table_id": "t_2",
                 "row": 0, "col": 0, "text": "지원사업명",
                 "slot_class": "non_fill_target"},
                {"$type": "table_cell", "id": "tc_2_0_1", "table_id": "t_2",
                 "row": 0, "col": 1, "text": "AI Program",
                 "slot_class": "non_fill_target"},
                {"$type": "table_cell", "id": "tc_2_0_2", "table_id": "t_2",
                 "row": 0, "col": 2, "text": "지원유형",
                 "slot_class": "non_fill_target"},
                {"$type": "table_cell", "id": "tc_2_0_3", "table_id": "t_2",
                 "row": 0, "col": 3, "text": "□ 타입1 □ 타입2",
                 "slot_class": "non_fill_target"},
                {"$type": "table_cell", "id": "tc_2_1_0", "table_id": "t_2",
                 "row": 1, "col": 0, "text": "주관기관",
                 "slot_class": "non_fill_target"},
                {"$type": "table_cell", "id": "tc_2_1_1", "table_id": "t_2",
                 "row": 1, "col": 1, "text": "",
                 "slot_class": "short_value_field"},
            ],
        }],
    }
    scaffold = extract_template_scaffold(ir)
    brief = _brief(organization_name="(주)테스트기업")
    cell = ir["units"][0]["cells"][5]  # tc_2_1_1 (주관기관 value)
    ctx = _ctx(cell, brief)
    spec = build_writing_spec(cell, ctx, scaffold, brief)
    assert spec.fill_mode == DIRECT_FILL
    assert spec.direct_value == "(주)테스트기업"


def test_guidance_walks_up_to_ancestor_heading():
    """Body detail slot under a depth-4 ``(가)`` stub must inherit the
    depth-3 parent's ※ notes.  This is the confirmed root cause of the
    "body barely modified" symptom — without ancestor propagation, the
    stub carries zero guidance and the slot falls to author_manual.
    """
    ir = {
        "source_file": "t.hwpx",
        "units": [
            # depth-1
            {"$type": "heading", "id": "h_top", "depth": 1, "position": 0,
             "numbering": "1.", "title": "개요", "slot_class": "non_fill_target"},
            # depth-3 with guidance
            {"$type": "heading", "id": "h_sec", "depth": 3, "position": 1,
             "numbering": "(1)", "title": "제품 설명",
             "slot_class": "non_fill_target"},
            {"$type": "paragraph", "id": "p_guide", "position": 2,
             "text": "※ 대상기술의 이름과 기능을 설명",
             "slot_class": "non_fill_target"},
            # depth-4 stub under the depth-3 section
            {"$type": "heading", "id": "h_stub", "depth": 4, "position": 3,
             "numbering": "(가)", "title": "(가)", "slot_class": "heading_field"},
            # body detail slot under the stub
            {"$type": "paragraph", "id": "p_body", "position": 4,
             "text": "", "preserved": {"prefix": "-"},
             "slot_class": "detail_slot"},
        ],
    }
    scaffold = extract_template_scaffold(ir)
    brief = _brief()
    unit = ir["units"][4]  # p_body under h_stub
    ctx = _ctx(unit, brief)
    spec = build_writing_spec(unit, ctx, scaffold, brief, heading_id="h_stub")

    # Guidance must propagate from the depth-3 ancestor → fill_mode must be
    # LLM_GENERATE (not author_manual).
    assert spec.fill_mode == LLM_GENERATE, (
        f"expected llm_generate with inherited guidance, got {spec.fill_mode}"
    )
    assert len(spec.guidance_notes) >= 1
    assert any("기능" in n for n in spec.guidance_notes)


def test_guidance_ancestor_walk_stops_at_first_populated_level():
    """The walk must NOT aggregate notes from every ancestor: it stops at
    the first ancestor that has guidance, so notes from siblings or further
    ancestors are not over-collected."""
    ir = {
        "source_file": "t.hwpx",
        "units": [
            # Two different depth-1 sections with guidance at different levels.
            {"$type": "heading", "id": "h_a", "depth": 1, "position": 0,
             "numbering": "1.", "title": "A", "slot_class": "non_fill_target"},
            {"$type": "paragraph", "id": "p_a_g", "position": 1,
             "text": "※ A-level guidance", "slot_class": "non_fill_target"},
            {"$type": "heading", "id": "h_a_sub", "depth": 2, "position": 2,
             "numbering": "가.", "title": "A-sub",
             "slot_class": "non_fill_target"},
            {"$type": "paragraph", "id": "p_a_sub_g", "position": 3,
             "text": "※ A-sub-level guidance", "slot_class": "non_fill_target"},
            # depth-3 child with no guidance of its own
            {"$type": "heading", "id": "h_target", "depth": 3, "position": 4,
             "numbering": "(1)", "title": "target",
             "slot_class": "heading_field"},
            {"$type": "paragraph", "id": "p_body", "position": 5,
             "text": "", "slot_class": "detail_slot"},
        ],
    }
    scaffold = extract_template_scaffold(ir)
    brief = _brief()
    unit = ir["units"][5]
    ctx = _ctx(unit, brief)
    spec = build_writing_spec(unit, ctx, scaffold, brief, heading_id="h_target")
    # Closest ancestor with notes is h_a_sub — its single note must be
    # collected; h_a's note must NOT also appear.
    texts = list(spec.guidance_notes)
    assert any("A-sub-level" in n for n in texts)
    assert not any("A-level guidance" == n for n in texts)


def test_guidance_caps_at_three_notes():
    """Collection is bounded to prevent prompt flooding."""
    ir = {
        "source_file": "t.hwpx",
        "units": [
            {"$type": "heading", "id": "h_sec", "depth": 3, "position": 0,
             "numbering": "(1)", "title": "many notes",
             "slot_class": "non_fill_target"},
            *(
                {"$type": "paragraph", "id": f"p_g{i}", "position": i,
                 "text": f"※ note {i}", "slot_class": "non_fill_target"}
                for i in range(1, 7)
            ),
            {"$type": "heading", "id": "h_stub", "depth": 4, "position": 10,
             "numbering": "(가)", "title": "(가)",
             "slot_class": "heading_field"},
            {"$type": "paragraph", "id": "p_body", "position": 11,
             "text": "", "slot_class": "detail_slot"},
        ],
    }
    scaffold = extract_template_scaffold(ir)
    brief = _brief()
    unit = ir["units"][-1]
    ctx = _ctx(unit, brief)
    spec = build_writing_spec(unit, ctx, scaffold, brief, heading_id="h_stub")
    assert len(spec.guidance_notes) <= 3


def test_summary_table_narrative_path_unchanged_by_ancestor_walk():
    """Summary-table narrative cells already route via a dedicated branch
    (not _collect_guidance's heading fallback).  The ancestor walk must
    not change their fill_mode.
    """
    # Fixture must include a col-0 label from _SUMMARY_TABLE_LABELS
    # ({"지원사업명", "신청사업명", "주관기관", …}) so the scaffold classifies
    # the table as summary_table.  The target narrative cell sits in a
    # separate row whose row-0 col-0 label matches _SUMMARY_NARRATIVE_LABELS.
    ir = {
        "source_file": "t.hwpx",
        "units": [{
            "$type": "table", "id": "t_sum", "position": 0,
            "slot_class": "non_fill_target",
            "cells": [
                # Row 0 triggers summary_table detection AND provides the
                # narrative row_label via col 0.
                {"$type": "table_cell", "id": "tc_sum_0_0", "table_id": "t_sum",
                 "row": 0, "col": 0, "text": "신청사업명",
                 "slot_class": "non_fill_target"},
                {"$type": "table_cell", "id": "tc_sum_0_1", "table_id": "t_sum",
                 "row": 0, "col": 1, "text": "",
                 "slot_class": "short_value_field"},
                # Row 1 — the narrative cell under test.
                {"$type": "table_cell", "id": "tc_sum_1_0", "table_id": "t_sum",
                 "row": 1, "col": 0, "text": "상용화 대상 제품·서비스 개요",
                 "slot_class": "non_fill_target"},
                {"$type": "table_cell", "id": "tc_sum_1_1", "table_id": "t_sum",
                 "row": 1, "col": 1,
                 "text": "○ 상용화 대상 제품의 특성을 누구나 쉽게 이해할 수",
                 "slot_class": "instruction_or_example"},
            ],
        }],
    }
    scaffold = extract_template_scaffold(ir)
    # Sanity: scaffold must actually recognize this as a summary_table.
    assert scaffold.get_table("t_sum").table_type == "summary_table"

    brief = _brief()
    cell = ir["units"][0]["cells"][3]  # tc_sum_1_1
    ctx = _ctx(cell, brief)
    spec = build_writing_spec(cell, ctx, scaffold, brief)
    # Summary-table narrative cells must still hit the dedicated
    # llm_generate branch, regardless of ancestor-walk behavior.
    assert spec.fill_mode == LLM_GENERATE
    assert spec.template_source == "summary_narrative"


def test_no_guidance_for_direct_fill():
    """Deterministic slots (direct_fill) must not receive guidance."""
    scaffold, ir = _identity_table_scaffold()
    brief = _brief(organization_name="(주)테스트기업")
    cell = ir["units"][0]["cells"][3]  # org direct_fill cell
    ctx = _ctx(cell, brief)
    spec = build_writing_spec(cell, ctx, scaffold, brief)
    assert spec.fill_mode == DIRECT_FILL
    assert spec.guidance_notes == ()


def test_no_guidance_for_skip():
    """Skip slots must not receive guidance."""
    scaffold, ir = _identity_table_scaffold()
    brief = _brief()
    cell = ir["units"][0]["cells"][5]  # person cell, no brief → skip
    ctx = _ctx(cell, brief)
    spec = build_writing_spec(cell, ctx, scaffold, brief)
    assert spec.fill_mode == SKIP
    assert spec.guidance_notes == ()


def test_no_guidance_without_scaffold():
    """Without scaffold, detail slots route to author_manual (no guidance)."""
    brief = _brief()
    unit = {"$type": "paragraph", "id": "p_0", "text": "", "slot_class": "detail_slot"}
    ctx = _ctx(unit, brief)
    spec = build_writing_spec(unit, ctx, None, brief)
    assert spec.fill_mode == AUTHOR_MANUAL
    assert spec.guidance_notes == ()


# ═══════════════════════════════════════════════════════════════════════════
# Phase 4: author_manual routing
# ═══════════════════════════════════════════════════════════════════════════

def test_swot_body_cells_go_to_author_manual():
    """SWOT body cells (no per-cell guidance) must not auto-generate in beta."""
    ir = {
        "source_file": "t.hwpx",
        "units": [{
            "$type": "table", "id": "t_sw", "position": 0,
            "slot_class": "non_fill_target",
            "cells": [
                {"$type": "table_cell", "id": "tc_sw_0_0", "table_id": "t_sw",
                 "row": 0, "col": 0, "text": "강점(Strength)",
                 "slot_class": "non_fill_target"},
                {"$type": "table_cell", "id": "tc_sw_0_1", "table_id": "t_sw",
                 "row": 0, "col": 1, "text": "약점(Weakness)",
                 "slot_class": "non_fill_target"},
                {"$type": "table_cell", "id": "tc_sw_1_0", "table_id": "t_sw",
                 "row": 1, "col": 0, "text": "",
                 "slot_class": "detail_slot"},
                {"$type": "table_cell", "id": "tc_sw_1_1", "table_id": "t_sw",
                 "row": 1, "col": 1, "text": "",
                 "slot_class": "detail_slot"},
            ],
        }],
    }
    scaffold = extract_template_scaffold(ir)
    brief = _brief()
    cell = ir["units"][0]["cells"][2]  # tc_sw_1_0, content cell
    ctx = _ctx(cell, brief)
    spec = build_writing_spec(cell, ctx, scaffold, brief)
    assert spec.fill_mode == AUTHOR_MANUAL
    assert "SWOT" in spec.skip_reason
    assert spec.table_type == "swot_table"
    # Guidance notes may still be attached (from scaffold), but the mode
    # is still author_manual because SWOT body cells are a beta cut.


def test_headings_still_use_llm_generate():
    """Headings always keep the LLM path (heading contract enforces shape)."""
    unit = {"$type": "heading", "id": "h_0", "title": "", "slot_class": "heading_field"}
    ctx = _ctx(unit)
    spec = build_writing_spec(unit, ctx, None, ProjectBrief())
    assert spec.fill_mode == LLM_GENERATE


def test_summary_narrative_stays_on_llm_generate():
    """Summary narrative cells (개요, 최종목표…) keep LLM with explicit contract."""
    scaffold, ir = _summary_table_scaffold()
    brief = _brief()
    cell = ir["units"][0]["cells"][5]  # tc_1_2_1, 개요 instruction cell
    ctx = _ctx(cell, brief)
    spec = build_writing_spec(cell, ctx, scaffold, brief)
    assert spec.fill_mode == LLM_GENERATE
    assert spec.template_source == "summary_narrative"


def test_direct_fill_still_works_under_beta_cut():
    """Beta cut must not affect deterministic direct_fill."""
    brief = _brief(organization_name="(주)테스트")
    unit = {"$type": "table_cell", "id": "tc_x", "table_id": "t_x",
            "text": "", "slot_class": "short_value_field",
            "slot_label_subtype": "organization"}
    ctx = _ctx(unit, brief)
    spec = build_writing_spec(unit, ctx, None, brief)
    assert spec.fill_mode == DIRECT_FILL


def test_template_fill_still_works_under_beta_cut():
    """Beta cut must not affect deterministic template_fill."""
    scaffold, ir = _summary_table_scaffold()
    brief = _brief(product_or_service_name="AIDA")
    cell = ir["units"][0]["cells"][3]  # tc_1_1_1, product instruction cell
    ctx = _ctx(cell, brief)
    spec = build_writing_spec(cell, ctx, scaffold, brief)
    assert spec.fill_mode == TEMPLATE_FILL


def test_author_manual_carries_reason():
    """author_manual specs carry an explanatory skip_reason."""
    brief = _brief()
    unit = {"$type": "paragraph", "id": "p_0", "text": "", "slot_class": "detail_slot"}
    ctx = _ctx(unit, brief)
    spec = build_writing_spec(unit, ctx, None, brief)
    assert spec.fill_mode == AUTHOR_MANUAL
    assert "author" in spec.skip_reason.lower() or "Beta" in spec.skip_reason


def test_guidance_block_formatting():
    """format_guidance_block produces a clean prompt section."""
    from src.pipeline.prompt_builder import format_guidance_block
    notes = ("※ 대상기술의 이름과 기능을 설명", "※ 주요 구성 및 용도 등을 설명")
    block = format_guidance_block(notes)
    assert "## Form guidance" in block
    assert "대상기술" in block
    assert "구성 및 용도" in block


def test_guidance_block_empty_when_no_notes():
    """format_guidance_block returns empty string for empty notes."""
    from src.pipeline.prompt_builder import format_guidance_block
    assert format_guidance_block(()) == ""
    assert format_guidance_block([]) == ""


def test_guidance_in_draft_prompt():
    """build_draft_prompt includes guidance block when provided."""
    from src.pipeline.prompt_builder import build_draft_prompt, format_guidance_block
    unit = {"$type": "paragraph", "id": "p_test", "text": ""}
    notes = ("※ 기술적 기대효과를 구체적으로 작성",)
    block = format_guidance_block(notes)
    messages = build_draft_prompt(
        unit, [], "", "배경텍스트",
        guidance_block=block,
    )
    user_msg = messages[1]["content"]
    assert "기술적 기대효과" in user_msg
    assert "## Form guidance" in user_msg


def test_no_guidance_in_prompt_when_empty():
    """build_draft_prompt excludes guidance section when block is empty."""
    from src.pipeline.prompt_builder import build_draft_prompt
    unit = {"$type": "paragraph", "id": "p_test", "text": ""}
    messages = build_draft_prompt(unit, [], "", "배경텍스트")
    user_msg = messages[1]["content"]
    assert "## Form guidance" not in user_msg


# ═══════════════════════════════════════════════════════════════════════════
# WritingSpec carries scaffold metadata
# ═══════════════════════════════════════════════════════════════════════════

def test_writing_spec_carries_zone_and_table_info():
    scaffold, ir = _summary_table_scaffold()
    brief = _brief(product_or_service_name="AIDA")
    cell = ir["units"][0]["cells"][3]
    ctx = _ctx(cell, brief)
    spec = build_writing_spec(cell, ctx, scaffold, brief)
    assert spec.table_type == "summary_table"
    assert spec.row_label == "상용화 대상 제품·서비스명"
    assert spec.cell_role == "instruction"


# ═══════════════════════════════════════════════════════════════════════════
# Real document: template_fill + narrative upgrades
# ═══════════════════════════════════════════════════════════════════════════

def test_real_document_template_fill():
    """On the real business plan, at least 1 summary table cell
    should use template_fill when brief has product name."""
    from pathlib import Path
    import pytest
    if not Path("uploads/사업계획서_양식.hwpx").exists():
        pytest.skip("Real template not available")

    from src.ir.converter import HwpxToIR
    from src.pipeline.invariants import InvariantExtractor
    from src.pipeline.editor import _collect_draft_units
    from src.pipeline.project_brief import extract_project_brief

    BG = "당사는 지앤티솔루션으로, AI 기반 문서 작성 도구인 AIDA(AI powered Document Assistant)의 상용화를 제안합니다."

    ir = HwpxToIR().convert("uploads/사업계획서_양식.hwpx")
    InvariantExtractor.extract(ir, "val")
    scaffold = extract_template_scaffold(ir)
    brief = extract_project_brief(BG)
    assets = build_context_assets(brief, "", BG, ir)
    draft_units = _collect_draft_units(ir["units"])

    template_fills = []
    narrative_upgrades = []
    for u in draft_units:
        ctx = assemble_slot_context(u, assets)
        spec = build_writing_spec(u, ctx, scaffold, brief)
        if spec.fill_mode == TEMPLATE_FILL:
            template_fills.append(spec)
        elif spec.fill_mode == LLM_GENERATE and spec.template_source == "summary_narrative":
            narrative_upgrades.append(spec)

    assert len(template_fills) >= 1, "At least 1 template_fill expected for product name"
    assert template_fills[0].direct_value == "AIDA"

    assert len(narrative_upgrades) >= 4, "Summary narrative cells should use llm_generate"
