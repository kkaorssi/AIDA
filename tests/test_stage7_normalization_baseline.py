"""Stage 7 normalization baseline — regression guard.

This file is the **single authoritative contract** for Stage 7
(``normalize_draft_value`` and its helpers in
``src/pipeline/content_normalizer.py``).  Every behavior documented in
``docs/STAGE7_NORMALIZATION_BASELINE.md`` is pinned here so a future
agent can regression-check by running::

    pytest tests/test_stage7_normalization_baseline.py -v

Before moving to Stage 8+ (review, reject decisions, reconstruction)
these tests must be green.  If a test here fails, the regression lives
at Stage 7 (or its upstream baselines).  Do not infer review or
reconstruction problems from a broken Stage-7 normalization.

Test names carry the invariant number (S7-I1 … S7-I9) matching the
doc.  Stage 7 is pure-Python, deterministic, side-effect-free, and
does not call any LLM — these tests run instantly with no fixtures.
"""

from __future__ import annotations

import pytest

from src.pipeline.content_normalizer import normalize_draft_value


# ═══════════════════════════════════════════════════════════════════════════
# S7-I1 — Return type is plain string
# ═══════════════════════════════════════════════════════════════════════════

@pytest.mark.parametrize(
    "value,unit",
    [
        ("정상 내용", {"$type": "paragraph", "preserved": {"prefix": ""}}),
        ("- 첫 번째", {"$type": "paragraph", "preserved": {"prefix": "- "}}),
        ("(가) 사업 개요", {"$type": "heading", "numbering": "(가)", "preserved": {}}),
        ("○ 항목", {"$type": "table_cell", "preserved": {}}),
        ("", {"$type": "paragraph", "preserved": {}}),
        ("   ", {"$type": "paragraph", "preserved": {}}),
        ("- 첫째\n- 둘째", {"$type": "paragraph", "preserved": {"prefix": "- "}}),
        ("- 항목1\n- 항목2", {"$type": "table_cell", "preserved": {}}),
    ],
)
def test_S7_I1_returns_plain_string(value, unit):
    """``normalize_draft_value`` always returns a ``str`` — never a list,
    dict, tuple, or None.  Stage 7 is a string-in / string-out contract."""
    out = normalize_draft_value(value, unit)
    assert isinstance(out, str), (
        f"expected str, got {type(out).__name__}: {out!r}"
    )


# ═══════════════════════════════════════════════════════════════════════════
# S7-I2 — Heading numbering is stripped when the value starts with it
# ═══════════════════════════════════════════════════════════════════════════

def test_S7_I2_heading_numbering_stripped():
    """Heading whose value begins with the matching ``numbering`` token has
    that token (plus following whitespace) removed."""
    unit = {"$type": "heading", "numbering": "(가)", "preserved": {}}
    assert normalize_draft_value("(가) 사업 개요", unit) == "사업 개요"


@pytest.mark.parametrize(
    "raw,numbering,expected",
    [
        ("1. 사업 개요", "1.", "사업 개요"),
        ("(나) 핵심 기능", "(나)", "핵심 기능"),
        ("(다) 기대효과", "(다)", "기대효과"),
        ("가. 추진 체계", "가.", "추진 체계"),
    ],
)
def test_S7_I2_heading_numbering_variants_stripped(raw, numbering, expected):
    """Numbering match is exact-prefix; multiple Korean numbering shapes
    are pinned to the same strip behavior."""
    unit = {"$type": "heading", "numbering": numbering, "preserved": {}}
    assert normalize_draft_value(raw, unit) == expected


def test_S7_I2_heading_numbering_miss_unchanged():
    """When the value does NOT start with the numbering token, the
    numbering strip is a no-op.  Only exact-prefix match fires."""
    unit = {"$type": "heading", "numbering": "(가)", "preserved": {}}
    # Value starts with "1." not "(가)" → numbering strip skipped.
    assert normalize_draft_value("1. 사업 개요", unit) == "1. 사업 개요"


# ═══════════════════════════════════════════════════════════════════════════
# S7-I3 — Heading leading markers are stripped (post-fix)
# ═══════════════════════════════════════════════════════════════════════════

@pytest.mark.parametrize(
    "raw,expected",
    [
        ("- 사업 개요", "사업 개요"),
        ("○ 사업 개요", "사업 개요"),
        ("● 핵심 기능", "핵심 기능"),
        ("· 사업 개요", "사업 개요"),
    ],
)
def test_S7_I3_heading_marker_stripped_no_numbering(raw, expected):
    """Heading slot with empty numbering still strips a leaked bullet
    marker.  Pre-fix, these survived because ``preserved.prefix`` was
    empty.  Post-fix, the gate also fires for ``utype == 'heading'``."""
    unit = {"$type": "heading", "numbering": "", "preserved": {}}
    assert normalize_draft_value(raw, unit) == expected


def test_S7_I3_heading_marker_then_numbering():
    """Step 1 strips the marker, step 2 strips the numbering — both fire."""
    unit = {"$type": "heading", "numbering": "(가)", "preserved": {}}
    assert normalize_draft_value("- (가) 사업 개요", unit) == "사업 개요"
    assert normalize_draft_value("○ (가) 사업 개요", unit) == "사업 개요"


def test_S7_I3_heading_chained_markers_stripped():
    """Iterative marker strip handles runs of mixed markers."""
    unit = {"$type": "heading", "numbering": "", "preserved": {}}
    assert normalize_draft_value("- ○ 사업 개요", unit) == "사업 개요"
    assert normalize_draft_value("○ ● 사업 개요", unit) == "사업 개요"


# ═══════════════════════════════════════════════════════════════════════════
# S7-I4 — Prefixed paragraphs strip leading markers
# ═══════════════════════════════════════════════════════════════════════════

def test_S7_I4_prefixed_paragraph_strips_dash():
    unit = {"$type": "paragraph", "preserved": {"prefix": "- "}}
    assert normalize_draft_value("- 첫 번째 항목", unit) == "첫 번째 항목"


def test_S7_I4_prefixed_paragraph_strips_circle():
    unit = {"$type": "paragraph", "preserved": {"prefix": "○ "}}
    assert normalize_draft_value("○ 첫 번째 항목", unit) == "첫 번째 항목"


def test_S7_I4_prefixed_paragraph_strips_chained_markers():
    """When the LLM stacks markers, all leading ones are removed (the
    body content survives intact)."""
    unit = {"$type": "paragraph", "preserved": {"prefix": "- "}}
    assert normalize_draft_value("- - 첫 번째 항목", unit) == "첫 번째 항목"
    assert normalize_draft_value("- ○ 첫 번째 항목", unit) == "첫 번째 항목"


# ═══════════════════════════════════════════════════════════════════════════
# S7-I5 — Prefixed paragraphs collapse multiline to one entry
# ═══════════════════════════════════════════════════════════════════════════

def test_S7_I5_prefixed_paragraph_collapses_multiline():
    """Single-entry slots (paragraphs with preserved.prefix) keep only
    the first non-empty post-strip line.  This is the contract that
    prevents one bullet slot from rendering multiple bullets after
    reconstruction."""
    unit = {"$type": "paragraph", "preserved": {"prefix": "- "}}
    assert normalize_draft_value("- 첫째\n- 둘째", unit) == "첫째"
    assert normalize_draft_value("- 첫째\n- 둘째\n- 셋째", unit) == "첫째"


def test_S7_I5_prefixed_paragraph_collapse_skips_blank_lines():
    """Blank-only lines are not selected as the surviving entry."""
    unit = {"$type": "paragraph", "preserved": {"prefix": "- "}}
    assert normalize_draft_value("\n- 첫째\n- 둘째", unit) == "첫째"


# ═══════════════════════════════════════════════════════════════════════════
# S7-I6 — Non-prefix table cells preserve markers and multiline
# ═══════════════════════════════════════════════════════════════════════════

def test_S7_I6_table_cell_preserves_circle_marker():
    """Summary-table narrative cells (e.g. ``tc_2_5_1``) carry empty
    ``preserved.prefix`` and rely on the ``○`` staying intact for
    visual structure.  Stage 7 must NOT strip it."""
    unit = {"$type": "table_cell", "preserved": {}}
    assert normalize_draft_value("○ 핵심 기술", unit) == "○ 핵심 기술"


def test_S7_I6_table_cell_preserves_dash_marker():
    """Same for ``-``-prefixed cells without a preserved.prefix."""
    unit = {"$type": "table_cell", "preserved": {}}
    assert normalize_draft_value("- 항목 본문", unit) == "- 항목 본문"


def test_S7_I6_table_cell_preserves_multiline():
    """Multi-line non-prefix cells keep all lines and their markers."""
    unit = {"$type": "table_cell", "preserved": {}}
    out = normalize_draft_value("- 항목1\n- 항목2", unit)
    assert "항목1" in out
    assert "항목2" in out
    assert "\n" in out
    # Markers per line preserved verbatim.
    assert out == "- 항목1\n- 항목2"


def test_S7_I6_table_cell_preserves_year_lines():
    """Year-section bullets in cells must remain separate lines —
    cross-section structure is owned by the cell, not by Stage 7."""
    unit = {"$type": "table_cell", "preserved": {}}
    out = normalize_draft_value("1차년도: 기초 개발\n2차년도: 확장 계획", unit)
    assert "1차년도" in out and "2차년도" in out and "\n" in out


# ═══════════════════════════════════════════════════════════════════════════
# S7-I7 — Stage 7 does NOT restore the preserved prefix
# ═══════════════════════════════════════════════════════════════════════════

def test_S7_I7_paragraph_value_does_not_carry_prefix():
    """For a paragraph with ``preserved.prefix='- '``, Stage 7's output is
    the bare body — re-prepending the marker is Stage 9's job
    (``HwpxEngineAdapter._apply_paragraph``).  If Stage 7 added the
    prefix back, Stage 9 would double-prepend."""
    unit = {"$type": "paragraph", "preserved": {"prefix": "- "}}
    out = normalize_draft_value("- 첫 번째 항목", unit)
    # Body content only — no leading "- " or "-".
    assert not out.startswith("-")
    assert not out.startswith("- ")
    assert out == "첫 번째 항목"


def test_S7_I7_paragraph_circle_prefix_not_restored():
    """Same for ``○ ``-prefixed paragraphs."""
    unit = {"$type": "paragraph", "preserved": {"prefix": "○ "}}
    out = normalize_draft_value("○ 첫 번째 항목", unit)
    assert not out.startswith("○")
    assert out == "첫 번째 항목"


def test_S7_I7_heading_value_does_not_carry_numbering():
    """Symmetric guarantee for headings: numbering is stripped, never
    restored.  Stage 9 prepends ``numbering`` from the IR."""
    unit = {"$type": "heading", "numbering": "(가)", "preserved": {}}
    out = normalize_draft_value("(가) 사업 개요", unit)
    assert not out.startswith("(가)")
    assert out == "사업 개요"


# ═══════════════════════════════════════════════════════════════════════════
# S7-I8 — Stage 7 does NOT perform review / validation
# ═══════════════════════════════════════════════════════════════════════════

def test_S7_I8_long_value_passes_through_unchanged():
    """Stage 7 does not enforce length.  Even a 5000-char string is
    returned (after normalization) without rejection.  Length policy
    lives in Stage 8 (``validate_semantic`` / ``check_heading_contract``)."""
    long_text = "AIDA의 핵심 기능 " * 500  # >4000 chars
    unit = {"$type": "paragraph", "preserved": {}}
    out = normalize_draft_value(long_text, unit)
    assert isinstance(out, str)
    assert len(out) > 4000


def test_S7_I8_does_not_reject_repeated_text():
    """Repetition / sibling similarity is Stage 8's domain
    (``check_sibling_repetition``).  Stage 7 returns the value verbatim."""
    unit = {"$type": "paragraph", "preserved": {}}
    repeated = "동일한 내용입니다. " * 20
    assert normalize_draft_value(repeated, unit) == repeated.strip()


def test_S7_I8_does_not_reject_instruction_contamination():
    """Instruction-text leakage (``작성 요령``, ``※``, ``가이드`` …) is
    Stage 8's ``check_instruction_contamination``.  Stage 7 must not
    inspect or reject for it."""
    unit = {"$type": "paragraph", "preserved": {}}
    contaminated = "※ 작성 요령: 본 사업의 목적은 …"
    out = normalize_draft_value(contaminated, unit)
    # Verbatim pass-through (modulo final .strip()).
    assert out == contaminated


def test_S7_I8_does_not_reject_heading_that_looks_like_a_sentence():
    """Sentence-ending particles (``합니다 / 입니다 / 한다``) are flagged
    by Stage 8 ``check_heading_contract``.  Stage 7 lets them through."""
    unit = {"$type": "heading", "numbering": "(가)", "preserved": {}}
    sentence = "(가) 본 사업의 목적은 AIDA를 상용화하는 것입니다."
    out = normalize_draft_value(sentence, unit)
    assert out == "본 사업의 목적은 AIDA를 상용화하는 것입니다."


def test_S7_I8_no_exception_on_low_quality_input():
    """Stage 7 must never raise on any string input.  Whatever the LLM
    produced, normalize returns *something* — Stage 8 decides quality."""
    unit = {"$type": "paragraph", "preserved": {"prefix": "- "}}
    assert normalize_draft_value("", unit) == ""
    assert normalize_draft_value("   ", unit) == ""
    assert normalize_draft_value("- ", unit) == ""
    assert normalize_draft_value("\n\n", unit) == ""


# ═══════════════════════════════════════════════════════════════════════════
# S7-I9 — Known non-features pinned (do not silently expand)
# ═══════════════════════════════════════════════════════════════════════════

def test_S7_I9_paragraph_numbering_not_stripped_when_no_marker_strip():
    """A paragraph without ``preserved.prefix`` keeps a leading ``1. ``
    or ``(가) ``.  Numbering removal is a heading-only step.  Pinned to
    prevent silent broadening."""
    unit = {"$type": "paragraph", "preserved": {"prefix": ""}}
    assert normalize_draft_value("1. 본문 내용", unit) == "1. 본문 내용"
    assert normalize_draft_value("(가) 본문 내용", unit) == "(가) 본문 내용"
    assert normalize_draft_value("1) 본문 내용", unit) == "1) 본문 내용"


def test_S7_I9_paragraph_numbering_stripped_only_when_marker_strip_exposes():
    """If the prefix-driven marker strip exposes a leading numbering, it
    survives — Stage 7 does NOT then run a second numbering pass for
    paragraphs.  This pins the asymmetry with headings (which DO get a
    numbering pass at step 2)."""
    unit = {"$type": "paragraph", "preserved": {"prefix": "- "}}
    # "- 1. 본문" → step 1 strips "-" → "1. 본문" → no further numbering pass.
    assert normalize_draft_value("- 1. 본문", unit) == "1. 본문"
    # "- (가) 본문" → step 1 strips "-" → "(가) 본문" → unchanged.
    assert normalize_draft_value("- (가) 본문", unit) == "(가) 본문"


def test_S7_I9_markdown_headers_not_stripped():
    """Markdown leakage like ``## 제목`` is NOT cleaned by Stage 7.
    The marker alphabet is intentionally narrow — ``#`` is not a Korean
    business-document marker.  If Markdown handling is wanted, that is
    a Stage 5 prompt change or a separate Stage 7 design decision."""
    unit_h = {"$type": "heading", "numbering": "(가)", "preserved": {}}
    assert normalize_draft_value("## 제목", unit_h) == "## 제목"
    assert normalize_draft_value("**굵은 제목**", unit_h) == "**굵은 제목**"

    unit_p = {"$type": "paragraph", "preserved": {"prefix": "- "}}
    assert normalize_draft_value("# 본문", unit_p) == "# 본문"


def test_S7_I9_unicode_bullet_not_stripped():
    """``•`` (U+2022, BULLET) and ``▪`` (U+25AA) and Markdown ``* `` /
    ``+ `` bullets are NOT in ``_MARKER_CHARS`` and are preserved
    verbatim.  Pinned to prevent silent expansion of the alphabet."""
    unit_p = {"$type": "paragraph", "preserved": {"prefix": "- "}}
    assert normalize_draft_value("• 첫 항목", unit_p) == "• 첫 항목"
    assert normalize_draft_value("▪ 첫 항목", unit_p) == "▪ 첫 항목"
    assert normalize_draft_value("* 첫 항목", unit_p) == "* 첫 항목"
    assert normalize_draft_value("+ 첫 항목", unit_p) == "+ 첫 항목"


def test_S7_I9_mixed_marker_runs_not_collapsed():
    """``_DUPLICATE_MARKER_RE`` requires identical chars.  A run like
    ``- ○ 항목`` for a non-prefix unit is left as-is.  Pinned because a
    future agent might "fix" this and break summary-table cell shapes."""
    unit = {"$type": "paragraph", "preserved": {"prefix": ""}}
    # No marker strip path fires (no prefix, not heading), and the
    # duplicate-marker collapse only handles same-char pairs.
    assert normalize_draft_value("- ○ 항목", unit) == "- ○ 항목"


# ═══════════════════════════════════════════════════════════════════════════
# Stage-7 baseline self-check
# ═══════════════════════════════════════════════════════════════════════════

def test_S7_baseline_summary():
    """Aggregate check — failing this means at least one S7-I* invariant
    regressed.  Use the individual numbered tests to localise."""
    # S7-I1
    assert isinstance(normalize_draft_value("정상", {"$type": "paragraph"}), str)
    # S7-I2 / S7-I3 (heading)
    h = {"$type": "heading", "numbering": "(가)", "preserved": {}}
    assert normalize_draft_value("(가) 사업 개요", h) == "사업 개요"
    assert normalize_draft_value("- 사업 개요", h) == "사업 개요"
    assert normalize_draft_value("- (가) 사업 개요", h) == "사업 개요"
    # S7-I4 / S7-I5 (paragraph w/ prefix)
    p = {"$type": "paragraph", "preserved": {"prefix": "- "}}
    assert normalize_draft_value("- 첫 번째", p) == "첫 번째"
    assert normalize_draft_value("- 첫째\n- 둘째", p) == "첫째"
    # S7-I6 (table cell)
    c = {"$type": "table_cell", "preserved": {}}
    assert normalize_draft_value("○ 핵심 기술", c) == "○ 핵심 기술"
    assert "\n" in normalize_draft_value("- 항목1\n- 항목2", c)
    # S7-I7 (no prefix restoration)
    assert not normalize_draft_value("- 첫 번째", p).startswith("-")
    # S7-I8 (no rejection)
    assert normalize_draft_value("a" * 5000, p) == ("a" * 5000)
    # S7-I9 (deferred non-features)
    assert normalize_draft_value("1. 본문",
        {"$type": "paragraph", "preserved": {"prefix": ""}}) == "1. 본문"
    assert normalize_draft_value("• 첫 항목", p) == "• 첫 항목"
    assert normalize_draft_value("## 제목", h) == "## 제목"
