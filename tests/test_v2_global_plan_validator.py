"""
Focused tests for src/planning/global_plan.validate_content_plan.

Covers all eight cases required by the task brief plus a few edge cases.
No Stage 1-9 code is imported or exercised.
"""

from src.planning.global_plan import validate_content_plan


# ── helpers ────────────────────────────────────────────────────────────────

def _anchor(unit_id: str = "p_1", kind: str = "paragraph", **kwargs) -> dict:
    a = {"unit_id": unit_id, "kind": kind}
    a.update(kwargs)
    return a


def _llm_block(block_id: str = "b1", unit_id: str = "p_1") -> dict:
    return {
        "block_id": block_id,
        "template_anchor": _anchor(unit_id),
        "requirement_id": "req:p_1",
        "category": "llm_generate",
        "llm_directive": {"topic": "product overview"},
    }


def _minimal_plan(*blocks) -> dict:
    return {
        "plan_id": "plan:tpl1:app1",
        "template_id": "abc123",
        "blocks": list(blocks),
    }


# ── 1. Valid minimal llm_generate plan ────────────────────────────────────

def test_valid_minimal_llm_generate():
    plan = _minimal_plan(_llm_block())
    assert validate_content_plan(plan) == []


def test_valid_empty_blocks():
    plan = _minimal_plan()
    assert validate_content_plan(plan) == []


def test_valid_multiple_blocks():
    plan = _minimal_plan(
        _llm_block("b1", "p_1"),
        _llm_block("b2", "p_2"),
    )
    assert validate_content_plan(plan) == []


# ── 2. direct_fill missing source/key fails ───────────────────────────────

def test_direct_fill_missing_source():
    block = {
        "block_id": "b1",
        "template_anchor": _anchor(),
        "requirement_id": "req:p_1",
        "category": "direct_fill",
        "direct_fill": {"source": "", "key": "legal_name"},
    }
    errors = validate_content_plan(_minimal_plan(block))
    assert any("direct_fill.source" in e for e in errors), errors


def test_direct_fill_missing_key():
    block = {
        "block_id": "b1",
        "template_anchor": _anchor(),
        "requirement_id": "req:p_1",
        "category": "direct_fill",
        "direct_fill": {"source": "roster.company", "key": ""},
    }
    errors = validate_content_plan(_minimal_plan(block))
    assert any("direct_fill.key" in e for e in errors), errors


def test_direct_fill_missing_object():
    block = {
        "block_id": "b1",
        "template_anchor": _anchor(),
        "requirement_id": "req:p_1",
        "category": "direct_fill",
    }
    errors = validate_content_plan(_minimal_plan(block))
    assert any("direct_fill" in e for e in errors), errors


def test_direct_fill_valid():
    block = {
        "block_id": "b1",
        "template_anchor": _anchor(),
        "requirement_id": "req:p_1",
        "category": "direct_fill",
        "direct_fill": {"source": "roster.company", "key": "legal_name"},
    }
    assert validate_content_plan(_minimal_plan(block)) == []


# ── 3. evidence_fill with empty evidence_refs fails ───────────────────────

def test_evidence_fill_empty_refs():
    block = {
        "block_id": "b1",
        "template_anchor": _anchor("tc_2_7_1", "table_cell", table_id="t_2", row=2, col=1),
        "requirement_id": "req:tc_2_7_1",
        "category": "evidence_fill",
        "evidence_refs": [],
    }
    errors = validate_content_plan(_minimal_plan(block))
    assert any("evidence_refs" in e for e in errors), errors


def test_evidence_fill_missing_refs():
    block = {
        "block_id": "b1",
        "template_anchor": _anchor("tc_2_7_1", "table_cell"),
        "requirement_id": "req:tc_2_7_1",
        "category": "evidence_fill",
    }
    errors = validate_content_plan(_minimal_plan(block))
    assert any("evidence_refs" in e for e in errors), errors


def test_evidence_fill_valid():
    block = {
        "block_id": "b1",
        "template_anchor": _anchor("tc_2_7_1", "table_cell", table_id="t_2", row=2, col=1),
        "requirement_id": "req:tc_2_7_1",
        "category": "evidence_fill",
        "evidence_refs": [{"evidence_id": "ev:src1:row1", "source_kind": "roster_row"}],
    }
    assert validate_content_plan(_minimal_plan(block)) == []


# ── 4. llm_generate with evidence_refs fails ─────────────────────────────

def test_llm_generate_with_evidence_refs():
    block = {
        "block_id": "b1",
        "template_anchor": _anchor(),
        "requirement_id": "req:p_1",
        "category": "llm_generate",
        "llm_directive": {"topic": "overview"},
        "evidence_refs": [{"evidence_id": "ev:src1:row1", "source_kind": "roster_row"}],
    }
    errors = validate_content_plan(_minimal_plan(block))
    assert any("evidence_refs" in e for e in errors), errors


def test_llm_generate_without_directive_fails():
    block = {
        "block_id": "b1",
        "template_anchor": _anchor(),
        "requirement_id": "req:p_1",
        "category": "llm_generate",
    }
    errors = validate_content_plan(_minimal_plan(block))
    assert any("llm_directive" in e for e in errors), errors


# ── 5. author_manual without reason fails ────────────────────────────────

def test_author_manual_without_reason():
    block = {
        "block_id": "b1",
        "template_anchor": _anchor(),
        "requirement_id": "req:p_1",
        "category": "author_manual",
        "author_stub": {},
    }
    errors = validate_content_plan(_minimal_plan(block))
    assert any("author_stub.reason" in e for e in errors), errors


def test_author_manual_missing_stub():
    block = {
        "block_id": "b1",
        "template_anchor": _anchor(),
        "requirement_id": "req:p_1",
        "category": "author_manual",
    }
    errors = validate_content_plan(_minimal_plan(block))
    assert any("author_stub.reason" in e for e in errors), errors


def test_author_manual_valid():
    block = {
        "block_id": "b1",
        "template_anchor": _anchor(),
        "requirement_id": "req:p_1",
        "category": "author_manual",
        "author_stub": {"reason": "sensitive"},
    }
    assert validate_content_plan(_minimal_plan(block)) == []


# ── 6. unit_id with '#' fails ────────────────────────────────────────────

def test_unit_id_with_hash_suffix_fails():
    block = {
        "block_id": "b1",
        "template_anchor": _anchor("tc_2_7_1#0", "table_cell"),
        "requirement_id": "req:tc_2_7_1",
        "category": "llm_generate",
        "llm_directive": {"topic": "overview"},
    }
    errors = validate_content_plan(_minimal_plan(block))
    assert any("#" in e for e in errors), errors


def test_unit_id_with_colon_fails():
    block = {
        "block_id": "b1",
        "template_anchor": _anchor("tc_2_7_1:b0", "table_cell"),
        "requirement_id": "req:tc_2_7_1",
        "category": "llm_generate",
        "llm_directive": {"topic": "overview"},
    }
    errors = validate_content_plan(_minimal_plan(block))
    assert any(":" in e and "unit_id" in e for e in errors), errors


def test_unit_id_valid_table_cell_with_block_index():
    block = {
        "block_id": "tc_2_7_1:b0",
        "template_anchor": {
            "unit_id": "tc_2_7_1",
            "kind": "table_cell",
            "table_id": "t_2",
            "row": 2,
            "col": 1,
            "block_index": 0,
        },
        "requirement_id": "req:tc_2_7_1:b0",
        "category": "llm_generate",
        "llm_directive": {"topic": "year-1 milestone"},
    }
    assert validate_content_plan(_minimal_plan(block)) == []


# ── 7. duplicate block_id fails ──────────────────────────────────────────

def test_duplicate_block_id():
    plan = _minimal_plan(
        _llm_block("b1", "p_1"),
        _llm_block("b1", "p_2"),
    )
    errors = validate_content_plan(plan)
    assert any("duplicate block_id" in e for e in errors), errors


def test_unique_block_ids_valid():
    plan = _minimal_plan(
        _llm_block("b1", "p_1"),
        _llm_block("b2", "p_2"),
    )
    assert validate_content_plan(plan) == []


# ── 8. depends_on unknown block_id fails ─────────────────────────────────

def test_depends_on_unknown_block_id():
    block = {
        **_llm_block("b1", "p_1"),
        "depends_on": ["b_nonexistent"],
    }
    errors = validate_content_plan(_minimal_plan(block))
    assert any("depends_on" in e and "b_nonexistent" in e for e in errors), errors


def test_depends_on_valid_reference():
    b1 = _llm_block("b1", "p_1")
    b2 = {**_llm_block("b2", "p_2"), "depends_on": ["b1"]}
    assert validate_content_plan(_minimal_plan(b1, b2)) == []


def test_depends_on_self_reference_fails():
    block = {**_llm_block("b1", "p_1"), "depends_on": ["b1"]}
    # self-reference is technically a valid block_id but implies a cycle;
    # the validator catches it as valid (cycle detection is out of scope for
    # the minimal validator described in the task brief — only unknown refs
    # are rejected). This test documents that the validator does NOT reject
    # self-references at this level.
    errors = validate_content_plan(_minimal_plan(block))
    assert not any("b1" in e and "unknown" in e for e in errors)


# ── top-level field checks ────────────────────────────────────────────────

def test_missing_plan_id():
    plan = {"template_id": "abc", "blocks": []}
    errors = validate_content_plan(plan)
    assert any("plan_id" in e for e in errors), errors


def test_missing_template_id():
    plan = {"plan_id": "p1", "blocks": []}
    errors = validate_content_plan(plan)
    assert any("template_id" in e for e in errors), errors


def test_missing_blocks():
    plan = {"plan_id": "p1", "template_id": "abc"}
    errors = validate_content_plan(plan)
    assert any("blocks" in e for e in errors), errors


def test_blocks_not_a_list():
    plan = {"plan_id": "p1", "template_id": "abc", "blocks": "not-a-list"}
    errors = validate_content_plan(plan)
    assert any("blocks" in e for e in errors), errors


def test_invalid_category():
    block = {
        "block_id": "b1",
        "template_anchor": _anchor(),
        "requirement_id": "req:p_1",
        "category": "super_fill",
    }
    errors = validate_content_plan(_minimal_plan(block))
    assert any("category" in e for e in errors), errors


def test_invalid_anchor_kind():
    block = {
        "block_id": "b1",
        "template_anchor": {"unit_id": "p_1", "kind": "image"},
        "requirement_id": "req:p_1",
        "category": "llm_generate",
        "llm_directive": {"topic": "x"},
    }
    errors = validate_content_plan(_minimal_plan(block))
    assert any("kind" in e for e in errors), errors


def test_evidence_fill_with_llm_directive_rejected():
    block = {
        "block_id": "b1",
        "template_anchor": _anchor("tc_1_0_0", "table_cell"),
        "requirement_id": "req:tc_1_0_0",
        "category": "evidence_fill",
        "evidence_refs": [{"evidence_id": "ev:s1:r1", "source_kind": "roster_row"}],
        "llm_directive": {"topic": "patents"},
    }
    errors = validate_content_plan(_minimal_plan(block))
    assert any("llm_directive" in e for e in errors), errors
