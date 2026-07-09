"""
Focused tests for src/planning/content_plan.build_content_plan.

No Stage 1-9 code is imported or exercised.
"""

import pytest
from src.planning.content_plan import build_content_plan
from src.planning.global_plan import validate_content_plan


# ── fixtures ───────────────────────────────────────────────────────────────

def _anchor(unit_id: str = "p_1", kind: str = "paragraph", **kwargs) -> dict:
    a = {"unit_id": unit_id, "kind": kind}
    a.update(kwargs)
    return a


def _llm_req(
    requirement_id: str = "req:p_1",
    unit_id: str = "p_1",
    summary: str = "Product overview narrative",
) -> dict:
    return {
        "requirement_id": requirement_id,
        "template_anchor": _anchor(unit_id),
        "data_classification": "llm_generate",
        "expected_content": {"summary": summary},
    }


def _direct_req(
    requirement_id: str = "req:p_2",
    unit_id: str = "p_2",
    source: str = "roster.company",
    key: str = "legal_name",
) -> dict:
    return {
        "requirement_id": requirement_id,
        "template_anchor": _anchor(unit_id),
        "data_classification": "direct_fill",
        "source": source,
        "key": key,
    }


def _evidence_req(
    requirement_id: str = "req:tc_1_0_0",
    unit_id: str = "tc_1_0_0",
) -> dict:
    return {
        "requirement_id": requirement_id,
        "template_anchor": _anchor(unit_id, "table_cell", table_id="t_1", row=1, col=0),
        "data_classification": "evidence_fill",
    }


def _pool_with_item(requirement_id: str, evidence_id: str = "ev:src1:row1") -> dict:
    return {
        "pool_id": "pool:tpl1:app1:run1",
        "template_id": "abc123",
        "applicant_id": "app1",
        "schema_version": "v0.1",
        "created_at": "2026-04-30T00:00:00Z",
        "items": [
            {
                "evidence_id": evidence_id,
                "requirement_id": requirement_id,
                "source_kind": "roster_row",
                "source_id": "src1",
                "source_table": "patents",
                "row_id": "row1",
                "snippet": "Patent KR10-2024-0123456",
                "usable_for_generation": True,
                "provenance": {
                    "source_kind": "roster_row",
                    "extraction_method": "structured_query",
                    "extracted_at": "2026-04-30T00:00:00Z",
                },
            }
        ],
    }


# ── 1. builds valid llm_generate plan ────────────────────────────────────

def test_builds_valid_llm_generate_plan():
    plan = build_content_plan(
        plan_id="plan:tpl1:app1",
        template_id="abc123",
        requirements=[_llm_req()],
    )
    assert plan["plan_id"] == "plan:tpl1:app1"
    assert plan["template_id"] == "abc123"
    assert len(plan["blocks"]) == 1
    block = plan["blocks"][0]
    assert block["category"] == "llm_generate"
    assert "llm_directive" in block
    assert block["llm_directive"]["topic"] == "Product overview narrative"


def test_llm_generate_topic_falls_back_to_requirement_id():
    req = {
        "requirement_id": "req:p_5",
        "template_anchor": _anchor("p_5"),
        "data_classification": "llm_generate",
    }
    plan = build_content_plan(
        plan_id="p1", template_id="t1", requirements=[req]
    )
    assert plan["blocks"][0]["llm_directive"]["topic"] == "req:p_5"


# ── 2. builds valid direct_fill plan ─────────────────────────────────────

def test_builds_valid_direct_fill_plan():
    plan = build_content_plan(
        plan_id="plan:tpl1:app1",
        template_id="abc123",
        requirements=[_direct_req()],
    )
    block = plan["blocks"][0]
    assert block["category"] == "direct_fill"
    assert block["direct_fill"]["source"] == "roster.company"
    assert block["direct_fill"]["key"] == "legal_name"


def test_direct_fill_with_explicit_subdict():
    req = {
        "requirement_id": "req:p_3",
        "template_anchor": _anchor("p_3"),
        "data_classification": "direct_fill",
        "direct_fill": {"source": "brief.project", "key": "project_name"},
    }
    plan = build_content_plan(plan_id="p1", template_id="t1", requirements=[req])
    assert plan["blocks"][0]["direct_fill"]["key"] == "project_name"


# ── 3. evidence_fill attaches matching evidence_refs ─────────────────────

def test_evidence_fill_attaches_matching_refs():
    req = _evidence_req("req:tc_1_0_0", "tc_1_0_0")
    pool = _pool_with_item("req:tc_1_0_0", "ev:src1:row1")
    plan = build_content_plan(
        plan_id="p1", template_id="t1",
        requirements=[req],
        evidence_pool=pool,
    )
    block = plan["blocks"][0]
    assert block["category"] == "evidence_fill"
    assert len(block["evidence_refs"]) == 1
    assert block["evidence_refs"][0]["evidence_id"] == "ev:src1:row1"
    assert block["evidence_refs"][0]["source_kind"] == "roster_row"


def test_evidence_fill_excludes_unusable_items():
    req = _evidence_req("req:tc_1_0_0")
    pool = {
        "pool_id": "pool:x",
        "template_id": "t1",
        "applicant_id": "a1",
        "schema_version": "v0.1",
        "created_at": "2026-04-30T00:00:00Z",
        "items": [
            {
                "evidence_id": "ev:bad",
                "requirement_id": "req:tc_1_0_0",
                "source_kind": "roster_row",
                "source_id": "s1",
                "usable_for_generation": False,
                "provenance": {
                    "source_kind": "roster_row",
                    "extraction_method": "structured_query",
                    "extracted_at": "2026-04-30T00:00:00Z",
                },
            }
        ],
    }
    plan = build_content_plan(plan_id="p1", template_id="t1",
                               requirements=[req], evidence_pool=pool)
    # unusable item → downgrade to author_manual
    assert plan["blocks"][0]["category"] == "author_manual"
    assert plan["blocks"][0]["author_stub"]["reason"] == "missing_evidence"


# ── 4. evidence_fill without evidence becomes author_manual ───────────────

def test_evidence_fill_without_evidence_becomes_author_manual():
    req = _evidence_req()
    plan = build_content_plan(
        plan_id="p1", template_id="t1",
        requirements=[req],
        evidence_pool=None,
    )
    block = plan["blocks"][0]
    assert block["category"] == "author_manual"
    assert block["author_stub"]["reason"] == "missing_evidence"


def test_evidence_fill_empty_pool_becomes_author_manual():
    req = _evidence_req()
    empty_pool = {
        "pool_id": "pool:x", "template_id": "t1", "applicant_id": "a1",
        "schema_version": "v0.1", "created_at": "2026-04-30T00:00:00Z",
        "items": [],
    }
    plan = build_content_plan(plan_id="p1", template_id="t1",
                               requirements=[req], evidence_pool=empty_pool)
    assert plan["blocks"][0]["category"] == "author_manual"


# ── 5. block_id uses separate block_index without mutating unit_id ────────

def test_block_id_uses_block_index_field():
    req = {
        "requirement_id": "req:tc_2_7_1:b0",
        "template_anchor": {
            "unit_id": "tc_2_7_1",
            "kind": "table_cell",
            "table_id": "t_2",
            "row": 2,
            "col": 1,
            "block_index": 0,
        },
        "data_classification": "llm_generate",
        "expected_content": {"summary": "Year-1 milestone"},
    }
    plan = build_content_plan(plan_id="p1", template_id="t1", requirements=[req])
    block = plan["blocks"][0]
    # block_id encodes block_index in a separate segment
    assert block["block_id"] == "tc_2_7_1:block:0"
    # unit_id in anchor is untouched — no '#' or embedded ':'
    assert block["template_anchor"]["unit_id"] == "tc_2_7_1"


def test_block_id_without_block_index_is_unit_id():
    plan = build_content_plan(plan_id="p1", template_id="t1",
                               requirements=[_llm_req("req:p_9", "p_9")])
    assert plan["blocks"][0]["block_id"] == "p_9"


# ── 6. output passes validate_content_plan ───────────────────────────────

def test_output_passes_validator_llm():
    plan = build_content_plan(
        plan_id="plan:tpl1:app1",
        template_id="abc123",
        requirements=[_llm_req(), _direct_req()],
    )
    assert validate_content_plan(plan) == []


def test_output_passes_validator_evidence_fill():
    req = _evidence_req("req:tc_1_0_0")
    pool = _pool_with_item("req:tc_1_0_0")
    plan = build_content_plan(plan_id="p1", template_id="t1",
                               requirements=[req], evidence_pool=pool)
    assert validate_content_plan(plan) == []


def test_output_passes_validator_author_manual():
    req = {
        "requirement_id": "req:p_99",
        "template_anchor": _anchor("p_99"),
        "data_classification": "author_manual",
        "author_policy": {
            "reason": "sensitive_data",
            "operator_instruction": "Enter revenue figures manually.",
        },
        "expected_content": {"summary": "Annual revenue"},
    }
    plan = build_content_plan(plan_id="p1", template_id="t1", requirements=[req])
    assert validate_content_plan(plan) == []
    block = plan["blocks"][0]
    assert block["author_stub"]["reason"] == "sensitive_data"
    assert block["author_stub"]["operator_instruction"] == "Enter revenue figures manually."
    assert block["author_stub"]["form_expectation"] == "Annual revenue"


# ── 7. duplicate generated block IDs raise ValueError ────────────────────

def test_duplicate_block_ids_raise_value_error():
    req1 = _llm_req("req:p_1", "p_1")
    req2 = _llm_req("req:p_1b", "p_1")  # same unit_id → same block_id
    with pytest.raises(ValueError, match="duplicate block_id"):
        build_content_plan(plan_id="p1", template_id="t1",
                           requirements=[req1, req2])


def test_duplicate_block_ids_with_block_index_still_unique():
    r1 = {
        "requirement_id": "req:tc_2_7_1:b0",
        "template_anchor": _anchor("tc_2_7_1", "table_cell", block_index=0),
        "data_classification": "llm_generate",
    }
    r2 = {
        "requirement_id": "req:tc_2_7_1:b1",
        "template_anchor": _anchor("tc_2_7_1", "table_cell", block_index=1),
        "data_classification": "llm_generate",
    }
    plan = build_content_plan(plan_id="p1", template_id="t1", requirements=[r1, r2])
    ids = [b["block_id"] for b in plan["blocks"]]
    assert ids == ["tc_2_7_1:block:0", "tc_2_7_1:block:1"]


# ── 8. strategy_summary embedded when strategy provided ──────────────────

def test_strategy_summary_embedded():
    strategy = {
        "strategy_id": "strat:tpl1:app1:run1",
        "positioning": {"core_thesis": "Leading AI diagnostic platform."},
    }
    plan = build_content_plan(
        plan_id="p1", template_id="t1",
        requirements=[_llm_req()],
        strategy=strategy,
    )
    assert "strategy_summary" in plan
    assert plan["strategy_summary"]["strategy_id"] == "strat:tpl1:app1:run1"
    assert plan["strategy_summary"]["core_thesis"] == "Leading AI diagnostic platform."


def test_no_strategy_summary_when_strategy_absent():
    plan = build_content_plan(plan_id="p1", template_id="t1",
                               requirements=[_llm_req()])
    assert "strategy_summary" not in plan


# ── 9. llm_directive carries topic_keywords as must_include ──────────────

def test_llm_directive_keywords_become_must_include():
    req = {
        "requirement_id": "req:p_10",
        "template_anchor": _anchor("p_10"),
        "data_classification": "llm_generate",
        "expected_content": {
            "summary": "Technology overview",
            "topic_keywords": ["AI", "diagnostics", "clinical validation"],
        },
    }
    plan = build_content_plan(plan_id="p1", template_id="t1", requirements=[req])
    directive = plan["blocks"][0]["llm_directive"]
    assert directive["topic"] == "Technology overview"
    assert directive["must_include"] == ["AI", "diagnostics", "clinical validation"]


# ── 10. empty requirements produces valid empty plan ─────────────────────

def test_empty_requirements():
    plan = build_content_plan(plan_id="p1", template_id="t1", requirements=[])
    assert plan["blocks"] == []
    assert validate_content_plan(plan) == []
