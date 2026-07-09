"""Stage 8 review baseline — regression guard.

This file is the **single authoritative contract** for Stage 8 (the
post-generation review layer: ``validate_semantic`` in
``src/pipeline/validator.py`` plus ``review_draft_output`` and its
check helpers in ``src/pipeline/draft_review.py``).  Every behavior
documented in ``docs/STAGE8_REVIEW_BASELINE.md`` is pinned here so a
future agent can regression-check by running::

    pytest tests/test_stage8_review_baseline.py -v

Before moving to Stage 9+ debugging these tests must be green.  If a
test here fails, the regression lives at Stage 8 (or its upstream
baselines).  Do not infer reconstruction problems from a broken
Stage-8 review.

Test names carry the invariant number (S8-I1 … S8-I10) matching the
doc.  All checks are pure-Python, deterministic, side-effect-free,
and never call the LLM.
"""

from __future__ import annotations

from pathlib import Path

from src.pipeline.draft_review import (
    HEADING_MAX_CHARS,
    SIBLING_SIMILARITY_THRESHOLD,
    check_bullet_entry_shape,
    check_heading_contract,
    check_instruction_contamination,
    check_sibling_repetition,
    check_slot_shape,
    review_draft_output,
)
from src.pipeline.validator import validate_semantic


# ═══════════════════════════════════════════════════════════════════════════
# Helpers
# ═══════════════════════════════════════════════════════════════════════════

def _heading_unit(numbering: str = "(가)", title: str = "") -> dict:
    """Build a minimal heading unit dict for review tests."""
    return {
        "$type": "heading",
        "id": "h_test",
        "numbering": numbering,
        "title": title,
        "slot_class": "heading_field",
        "preserved": {},
        "constraints": {"required": True},
    }


def _paragraph_unit(prefix: str = "- ", text: str = "") -> dict:
    """Build a minimal detail-slot paragraph unit dict for review tests."""
    return {
        "$type": "paragraph",
        "id": "p_test",
        "text": text,
        "slot_class": "detail_slot",
        "preserved": {"prefix": prefix},
        "constraints": {"required": True},
    }


def _cell_unit(text: str = "") -> dict:
    """Build a minimal table_cell unit dict for review tests."""
    return {
        "$type": "table_cell",
        "id": "tc_test",
        "table_id": "t_test",
        "row": 0,
        "col": 1,
        "text": text,
        "slot_class": "instruction_or_example",
        "preserved": {},
        "constraints": {"required": True},
    }


# ═══════════════════════════════════════════════════════════════════════════
# S8-I1 — Valid normal outputs pass review
# ═══════════════════════════════════════════════════════════════════════════

def test_S8_I1_valid_heading_passes():
    """Short title-shaped heading content passes the heading contract +
    overall review."""
    value = "사업 개요"
    unit = _heading_unit("(가)")
    ok, err = check_heading_contract(value)
    assert ok, err
    ok, err = review_draft_output(value, unit)
    assert ok, err


def test_S8_I1_valid_body_bullet_passes():
    """Single-sentence body bullet under 200 chars with no marker leak
    passes review."""
    value = (
        "AIDA는 AI의 활용에 익숙하지 않은 사용자를 대상으로 웹 기반 "
        "문서 작성 도구를 제공하는 사업이다."
    )
    unit = _paragraph_unit("- ")
    ok, err = review_draft_output(value, unit)
    assert ok, err


def test_S8_I1_valid_summary_cell_passes():
    """Summary-table narrative cell with content (no preserved.prefix,
    no marker contract) passes review."""
    value = (
        "AIDA는 LLM, MLOps, RAG, IR 기술을 결합하여 한국 정부 양식 "
        "문서의 작성을 자동화한다."
    )
    unit = _cell_unit()
    ok, err = review_draft_output(value, unit)
    assert ok, err


def test_S8_I1_validate_semantic_accepts_normal_value():
    """``validate_semantic`` accepts non-empty, non-noop, length-bounded
    content."""
    unit = _paragraph_unit("- ", text="기존 텍스트")
    ok, err = validate_semantic("새로운 텍스트입니다", unit, None)
    assert ok, err


# ═══════════════════════════════════════════════════════════════════════════
# S8-I2 — JSON-parse failure is NOT Stage 8's responsibility
# ═══════════════════════════════════════════════════════════════════════════

def test_S8_I2_review_treats_input_as_plain_string():
    """Stage 8 receives a parsed Python ``str``, never raw JSON.  Pass a
    JSON-shaped string and verify Stage 8 does NOT try to parse it — it
    treats the bytes as content and routes them through normal checks
    (which will reject because it contains the literal ``"value"`` and
    looks nothing like a real LLM completion)."""
    json_shaped = '{"value": "x", "reasoning": "y"}'
    unit = _paragraph_unit("- ", text="prev")
    # validate_semantic must not raise — Stage 8 is shape-agnostic.
    ok, err = validate_semantic(json_shaped, unit, None)
    # Whether it passes or fails is not the point — it must not raise.
    assert isinstance(ok, bool)
    assert isinstance(err, str)


def test_S8_I2_review_handles_arbitrary_garbage_string():
    """Malformed bytes (the Qwen Korean→Chinese drift artifact, here
    simulated) reach Stage 8 only when ``json.loads`` succeeded
    upstream.  When upstream parsing fails, Stage 8 is bypassed
    entirely (editor.py:986 → ``parse_failed``).  This test pins that
    Stage 8 itself does not implement JSON parsing — it must accept any
    string without raising."""
    weird = "}{\n\"value\": "
    unit = _paragraph_unit("- ", text="prev")
    ok, err = validate_semantic(weird, unit, None)
    assert isinstance(ok, bool)
    # Same for the heading contract.
    ok2, err2 = check_heading_contract(weird)
    assert isinstance(ok2, bool)


def test_S8_I2_review_modules_do_not_implement_json_parsing():
    """Stage 8 modules must not import ``json`` or expose any parse
    function.  Parsing is Stage 6/7's seam."""
    review_src = Path("src/pipeline/draft_review.py").read_text()
    validator_src = Path("src/pipeline/validator.py").read_text()
    # Stage 8 must not parse JSON itself — that responsibility lives at
    # editor.py:892 (json.loads(full_text)).
    assert "json.loads" not in review_src
    assert "json.loads" not in validator_src
    # Defensive: also no JSONDecodeError handling at this layer.
    assert "JSONDecodeError" not in review_src
    assert "JSONDecodeError" not in validator_src


# ═══════════════════════════════════════════════════════════════════════════
# S8-I3 — Heading contract rejects sentence-like or overly long headings
# ═══════════════════════════════════════════════════════════════════════════

def test_S8_I3_heading_too_long_rejected():
    """``check_heading_contract`` rejects values longer than
    ``HEADING_MAX_CHARS`` (20)."""
    too_long = "이것은 매우 매우 길고 길게 작성된 섹션 제목입니다 안되는 길이"
    assert len(too_long) > HEADING_MAX_CHARS
    ok, err = check_heading_contract(too_long)
    assert ok is False
    assert "too long" in err.lower()


def test_S8_I3_heading_with_sentence_ending_rejected():
    """Headings ending with `합니다 / 입니다 / 한다 / 이다` are flagged
    as sentences, not titles."""
    for ending in ["입니다", "합니다", "한다", "이다"]:
        v = f"이것은 한 문장{ending}"
        ok, err = check_heading_contract(v)
        assert ok is False, f"{v!r} should reject"


def test_S8_I3_heading_with_sentence_particles_rejected():
    """Headings ending with sentence-particle phrases (` 위한$`,
    ` 대한$`) are flagged."""
    for phrase in ["사업 발전을 위한", "기술 개발에 대한"]:
        ok, err = check_heading_contract(phrase)
        assert ok is False, f"{phrase!r} should reject"


def test_S8_I3_heading_short_title_passes():
    """Short, title-shaped values pass."""
    for v in ["사업 개요", "핵심 기능", "기대효과", "AIDA"]:
        ok, err = check_heading_contract(v)
        assert ok is True, f"{v!r} should pass: {err}"


# ═══════════════════════════════════════════════════════════════════════════
# S8-I4 — Bullet-entry shape rejects multi-line / overlong body
# ═══════════════════════════════════════════════════════════════════════════

def test_S8_I4_bullet_entry_too_long_rejected():
    """Body bullet exceeding 200 chars is a paragraph, not a single
    bullet entry."""
    too_long = "AIDA " * 60  # ~300 chars
    assert len(too_long) > 200
    ok, err = check_bullet_entry_shape(too_long)
    assert ok is False
    assert "too long" in err.lower()


def test_S8_I4_bullet_entry_multiple_marker_lines_rejected():
    """A single bullet slot must not carry two or more marker-prefixed
    lines — that would render as two bullets after reconstruction."""
    multi_marker = "- 첫째 항목\n- 둘째 항목"
    ok, err = check_bullet_entry_shape(multi_marker)
    assert ok is False
    assert "marker" in err.lower()


def test_S8_I4_bullet_entry_too_many_paragraphs_rejected():
    """More than two non-empty lines → prose, not a single entry."""
    multi_para = "첫째 줄\n둘째 줄\n셋째 줄"
    ok, err = check_bullet_entry_shape(multi_para)
    assert ok is False
    assert "paragraph" in err.lower() or "single-entry" in err.lower()


def test_S8_I4_bullet_entry_single_line_passes():
    """A clean single-sentence body bullet passes."""
    ok, err = check_bullet_entry_shape("AIDA는 웹 기반으로 쉽게 사용할 수 있다.")
    assert ok is True, err


def test_S8_I4_bullet_entry_empty_passes():
    """An empty/whitespace value passes the shape check (length and
    emptiness are the validator's domain, not the bullet contract)."""
    ok, err = check_bullet_entry_shape("")
    assert ok is True
    ok, err = check_bullet_entry_shape("   ")
    assert ok is True


# ═══════════════════════════════════════════════════════════════════════════
# S8-I5 — Sibling repetition rejects IDENTICAL sibling values
# ═══════════════════════════════════════════════════════════════════════════

def test_S8_I5_identical_short_heading_rejected():
    """Mirrors the production observation for h_114 / h_143: when the
    LLM emits a heading title byte-identical to a previously accepted
    sibling, the second occurrence is rejected at 100 % similarity."""
    accepted = ["서비스 개발 및 성능 평가"]
    candidate = "서비스 개발 및 성능 평가"
    ok, err = check_sibling_repetition(candidate, accepted)
    assert ok is False
    assert "similar" in err.lower()
    # Must report 100 % similarity in the error.
    assert "100%" in err or "1.00" in err


def test_S8_I5_identical_short_heading_with_other_siblings():
    """Identical match against ANY prior accepted sibling — not just the
    most recent — must still reject (mirrors h_143's "matches an
    earlier sibling, not just the immediate predecessor" pattern)."""
    accepted = ["웹 기반", "다른 항목 내용", "웹 기반 서비스 확장", "또 다른 내용"]
    # ↑ short "웹 기반" (<10 chars normalized) is skipped by the gate;
    # the long "웹 기반 서비스 확장" at index 2 is the actual target.
    candidate = "웹 기반 서비스 확장"
    ok, err = check_sibling_repetition(candidate, accepted)
    assert ok is False


# ═══════════════════════════════════════════════════════════════════════════
# S8-I6 — Sibling repetition rejects HIGHLY SIMILAR paragraph values
# ═══════════════════════════════════════════════════════════════════════════

def test_S8_I6_paragraph_paraphrase_rejected():
    """Mirrors p_45 / p_152: paragraph bodies that share most of their
    structure with a prior sibling (~84-90 % similarity) are rejected
    at the 0.65 threshold."""
    prior = (
        "AIDA는 웹 기반으로 쉽게 사용 가능하며, 단일 버튼 클릭으로 "
        "초안 생성과 편리한 편집 UI를 제공합니다."
    )
    candidate = (
        "AIDA는 웹 기반으로 쉽게 설치할 필요 없이 사용 가능하며, 단일 "
        "버튼 클릭으로 초안 생성과 편리한 편집 UI를 제공한다."
    )
    ok, err = check_sibling_repetition(candidate, [prior])
    assert ok is False
    assert "similar" in err.lower()


def test_S8_I6_distinct_paragraphs_pass():
    """Two paragraphs about different topics (distinct word stems and
    nouns) clear the 0.65 threshold."""
    prior = (
        "AIDA의 핵심 기술은 LLM, MLOps, RAG, IR을 결합하여 문서 작성의 "
        "구조 보존을 가능하게 한다."
    )
    candidate = (
        "당사는 한국 정부 기관과 협력하여 사업계획서 작성 자동화 도구를 "
        "보급할 계획이다."
    )
    ok, err = check_sibling_repetition(candidate, [prior])
    assert ok is True, err


def test_S8_I6_threshold_constant_pinned():
    """Pin the 0.65 sibling threshold so it cannot drift silently."""
    assert SIBLING_SIMILARITY_THRESHOLD == 0.65


# ═══════════════════════════════════════════════════════════════════════════
# S8-I7 — Sibling repetition does NOT run with empty prior list
# ═══════════════════════════════════════════════════════════════════════════

def test_S8_I7_empty_accepted_list_passes():
    """When no prior sibling has been accepted (sibling 1 in any
    group), the repetition check is a no-op — the first sibling can
    never be rejected for sibling-repetition."""
    ok, err = check_sibling_repetition("아무 내용", [])
    assert ok is True
    assert err == ""


def test_S8_I7_empty_value_passes():
    """An empty candidate passes the similarity check (emptiness is
    the validator's job)."""
    ok, err = check_sibling_repetition("", ["기존 내용입니다"])
    assert ok is True


def test_S8_I7_short_candidate_skipped_below_length_gate():
    """The 10-char minimum on the normalized candidate skips comparison
    for very short values.  Pinned because changing this gate would
    expose numbering-only headings (`(가)` → 0 chars normalized) to
    repetition rejection."""
    short_candidate = "짧음"  # <10 chars normalized
    accepted = ["짧음"]  # would be 100% match if compared
    ok, err = check_sibling_repetition(short_candidate, accepted)
    # Length gate skips comparison entirely → passes.
    assert ok is True


# ═══════════════════════════════════════════════════════════════════════════
# S8-I8 — Stage 8 does NOT call the LLM
# ═══════════════════════════════════════════════════════════════════════════

def test_S8_I8_review_modules_do_not_import_llm_clients():
    """Stage 8 modules must not import any LLM client or routing
    facility.  Review is structural; if a future fix wants
    LLM-based judgment, that is a *new* layer, not an extension of
    Stage 8."""
    review_src = Path("src/pipeline/draft_review.py").read_text()
    validator_src = Path("src/pipeline/validator.py").read_text()

    forbidden = [
        "from src.llm",
        "import src.llm",
        "OpenAIClient",
        "AnthropicClient",
        "VLLMClient",
        "LLMClient",
        "ModelRouter",
        "import openai",
        "import anthropic",
    ]
    for src in (review_src, validator_src):
        for f in forbidden:
            assert f not in src, (
                f"unexpected LLM-related reference at Stage 8: {f!r}"
            )


def test_S8_I8_review_does_not_make_network_calls():
    """Defensive check — Stage 8 is pure-Python.  No httpx / requests /
    urllib references in review or validator modules."""
    review_src = Path("src/pipeline/draft_review.py").read_text()
    validator_src = Path("src/pipeline/validator.py").read_text()
    for src in (review_src, validator_src):
        assert "httpx" not in src
        assert "requests" not in src
        assert "urllib" not in src


# ═══════════════════════════════════════════════════════════════════════════
# S8-I9 — Stage 8 does NOT normalize / mutate the value
# ═══════════════════════════════════════════════════════════════════════════

def test_S8_I9_review_returns_only_verdict_pair():
    """Every Stage-8 check returns ``tuple[bool, str]`` — never the
    value.  Stage 8's contract is verdict-only; no transformed value
    flows back to the editor through this layer."""
    samples = [
        check_heading_contract("사업 개요"),
        check_bullet_entry_shape("AIDA는 사용 가능하다."),
        check_slot_shape("- 항목", "detail_slot"),
        check_instruction_contamination("정상 내용"),
        check_sibling_repetition("새 내용입니다", ["다른 내용입니다"]),
    ]
    for ok, err in samples:
        assert isinstance(ok, bool)
        assert isinstance(err, str)


def test_S8_I9_validate_semantic_returns_only_verdict_pair():
    unit = _paragraph_unit("- ", text="이전 내용")
    ok, err = validate_semantic("새로운 내용입니다", unit, None)
    assert isinstance(ok, bool)
    assert isinstance(err, str)


def test_S8_I9_review_does_not_strip_leading_marker_from_value():
    """``check_bullet_entry_shape`` measures the value as-is; it must
    not strip leading markers.  If a leading marker leaked through
    Stage 7 (a Stage-7 regression), Stage 8 must report it via the
    multi-marker / shape rule, not silently rewrite it."""
    leaked = "- - 본문 내용"  # two leading markers (Stage 7 should have caught)
    ok, err = check_bullet_entry_shape(leaked)
    # The shape check itself does not mutate; verdict is returned
    # without normalization.  (Whether ok is True or False here
    # depends on the paragraph count, not on stripping.)
    assert isinstance(ok, bool)
    assert isinstance(err, str)


def test_S8_I9_review_modules_do_not_import_normalizer():
    """Stage 8 must not import ``content_normalizer``.  The two layers
    are deliberately separated: Stage 7 cleans markers, Stage 8 only
    judges.  Combining them would couple the verdict to a structural
    transform."""
    review_src = Path("src/pipeline/draft_review.py").read_text()
    validator_src = Path("src/pipeline/validator.py").read_text()
    for src in (review_src, validator_src):
        assert "content_normalizer" not in src
        assert "normalize_draft_value" not in src


# ═══════════════════════════════════════════════════════════════════════════
# S8-I10 — Stage 8 does NOT reconstruct HWPX
# ═══════════════════════════════════════════════════════════════════════════

def test_S8_I10_review_modules_do_not_import_reconstruction():
    """Stage 8 must not import any reconstruction or document-engine
    module.  Patch application is Stage 9's seam, gated by Stage 8's
    accept/reject verdict."""
    review_src = Path("src/pipeline/draft_review.py").read_text()
    validator_src = Path("src/pipeline/validator.py").read_text()

    forbidden = [
        "from src.reconstruction",
        "import src.reconstruction",
        "from src.doc_engine",
        "import src.doc_engine",
        "from src.hwpx_engine",
        "import src.hwpx_engine",
        "HwpxReconstructor",
        "HwpxEngineAdapter",
        "apply_patch",
    ]
    for src in (review_src, validator_src):
        for f in forbidden:
            assert f not in src, (
                f"unexpected reconstruction reference at Stage 8: {f!r}"
            )


def test_S8_I10_review_does_not_touch_filesystem():
    """Stage 8 must not write or read HWPX / debug / output files.
    Pure verdict layer."""
    review_src = Path("src/pipeline/draft_review.py").read_text()
    validator_src = Path("src/pipeline/validator.py").read_text()
    for src in (review_src, validator_src):
        # No I/O primitives at this layer.
        assert "open(" not in src
        assert "Path(" not in src
        assert "write_text" not in src
        assert "read_text" not in src
        assert "shutil" not in src
        assert "zipfile" not in src


# ═══════════════════════════════════════════════════════════════════════════
# Stage-8 baseline self-check
# ═══════════════════════════════════════════════════════════════════════════

def test_S8_baseline_summary():
    """Aggregate check — failing this means at least one S8-I* invariant
    regressed.  Use the individual numbered tests to localise."""
    # S8-I1
    assert check_heading_contract("사업 개요")[0] is True
    # S8-I3
    assert check_heading_contract("이 사업의 의미를 한다")[0] is False
    assert check_heading_contract("길이 " * 30)[0] is False
    # S8-I4
    assert check_bullet_entry_shape("AIDA는 사용 가능하다.")[0] is True
    assert check_bullet_entry_shape("- 첫째\n- 둘째")[0] is False
    # S8-I5
    assert check_sibling_repetition(
        "서비스 개발 및 성능 평가", ["서비스 개발 및 성능 평가"]
    )[0] is False
    # S8-I7
    assert check_sibling_repetition("아무 내용", [])[0] is True
    # S8-I9
    assert isinstance(check_heading_contract("x"), tuple)
    assert len(check_heading_contract("x")) == 2
