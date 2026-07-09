"""Post-generation draft review — validate outputs before patch acceptance (Stage F).

Deterministic checks run after LLM generation and content normalization,
but before a patch is accepted into the draft result set.

Checks:
1. **Instruction contamination** — output still contains guide/template phrases
2. **Heading contract** — heading values must be short, title-like, non-sentence
3. **Sibling repetition** — near-duplicate content across sibling patches
4. **Slot shape** — malformed markers, improperly nested entries

Each check returns ``(valid, error_message)``.  The top-level
``review_draft_output()`` runs all applicable checks and returns the first
failure, or ``(True, "")`` if everything passes.
"""

from __future__ import annotations

import re
from difflib import SequenceMatcher

# ---------------------------------------------------------------------------
# Instruction contamination patterns
# ---------------------------------------------------------------------------

_INSTRUCTION_CONTAMINATION_RE = re.compile(
    # Imperative-form verbs that belong to form instructions, not content.
    r"작성하시오|기재하시오|입력하시오|서술하시오"
    r"|요약\s*작성|구체적으로\s*(?:기술|서술|작성)"
    r"|\d+개\s*이내\s*(?:작성|기재)"
    r"|쉼표로\s*구분"
    r"|해당\s*사항.*(?:체크|✓|선택|표시)"
    r"|해당란에|아래\s*(?:표|항목)에\s*(?:작성|기재)"
    # ※-guidance / template meta-text echoes.  "※" is form-only and never
    # legit in generated content.  "작성 요령" / "유의사항" are form meta.
    # "예시" and "가이드" are narrowed to form-marker contexts so that
    # common compounds like "가이드라인" and "예시적인" still pass.
    r"|※"
    r"|작성\s*요령"
    r"|유의\s*사항"
    r"|(?:^|[\s　])예시\s*[:：]"
    r"|가이드(?!라인|북)"
)

# ---------------------------------------------------------------------------
# Heading contract constants
# ---------------------------------------------------------------------------

HEADING_MAX_CHARS = 20
_SENTENCE_ENDING_RE = re.compile(
    r"(?:합니다|입니다|됩니다|있습니다|하였다|한다|했다|이다)[.]?$"
)
_SENTENCE_PARTICLES_RE = re.compile(
    r"\s+(?:것이다|합니다|입니다|됩니다|있습니다|하였다|하는|위한|대한)\s*[.]*$"
)

# ---------------------------------------------------------------------------
# Duplicate marker pattern
# ---------------------------------------------------------------------------

_DUPLICATE_MARKER_RE = re.compile(r"^([-○●·])\s*\1")

# ---------------------------------------------------------------------------
# Similarity threshold for sibling repetition
# ---------------------------------------------------------------------------

SIBLING_SIMILARITY_THRESHOLD = 0.65
CROSS_SECTION_SIMILARITY_THRESHOLD = 0.70


# ---------------------------------------------------------------------------
# Individual check functions
# ---------------------------------------------------------------------------

def check_instruction_contamination(value: str) -> tuple[bool, str]:
    """Reject output that contains leftover instruction/guide phrases."""
    m = _INSTRUCTION_CONTAMINATION_RE.search(value)
    if m:
        return False, f"Output contains instruction text: '{m.group()}'"
    return True, ""


def check_heading_contract(value: str) -> tuple[bool, str]:
    """Reject heading output that is too long or sentence-like."""
    if len(value) > HEADING_MAX_CHARS:
        return False, (
            f"Heading value too long ({len(value)} chars, max {HEADING_MAX_CHARS})"
        )
    if _SENTENCE_ENDING_RE.search(value.rstrip()):
        return False, "Heading value looks like a sentence, not a title"
    if _SENTENCE_PARTICLES_RE.search(value):
        return False, "Heading value contains sentence-ending particles"
    return True, ""


def check_slot_shape(value: str, slot_class: str) -> tuple[bool, str]:
    """Detect malformed marker structures in the output."""
    if _DUPLICATE_MARKER_RE.search(value):
        return False, "Output contains duplicate structural markers"
    return True, ""


# ---------------------------------------------------------------------------
# Bullet-entry contract for prefixed detail slots
# ---------------------------------------------------------------------------

# Applies only to units with a preserved marker prefix (e.g. "- (빈 단락)"
# or "○ (빈 단락)").  Such slots represent a single bullet entry; the LLM
# output must stay short and single-paragraph or reconstruction produces
# multi-paragraph bullets that break the visual contract.

BULLET_ENTRY_MAX_CHARS = 200
_MARKER_LINE_START_RE = re.compile(r"(?:^|\n)\s*[-○●·]")


def check_bullet_entry_shape(value: str) -> tuple[bool, str]:
    """Enforce the bullet-entry shape contract for prefixed detail slots.

    Rules (all conservative — target is 1-sentence Korean business text):
      1. Length must not exceed ``BULLET_ENTRY_MAX_CHARS`` chars after
         normalization.
      2. At most ONE line may start with a marker character.  Embedded or
         leading markers generally indicate the model tried to emit its
         own bullet hierarchy — the marker is added by reconstruction.
      3. After normalization, a prefixed slot should be a single logical
         entry: reject values that still contain more than two non-empty
         lines (two allows for an accidental wrap; three is prose).
    """
    stripped = value.strip()
    if not stripped:
        return True, ""
    if len(stripped) > BULLET_ENTRY_MAX_CHARS:
        return False, (
            f"Bullet entry too long ({len(stripped)} chars, "
            f"max {BULLET_ENTRY_MAX_CHARS})"
        )
    marker_line_starts = len(_MARKER_LINE_START_RE.findall(stripped))
    if marker_line_starts >= 2:
        return False, (
            f"Bullet entry contains multiple marker lines "
            f"({marker_line_starts} found) — this slot is a single entry"
        )
    non_empty_lines = [ln for ln in stripped.split("\n") if ln.strip()]
    if len(non_empty_lines) > 2:
        return False, (
            f"Bullet entry spans {len(non_empty_lines)} paragraphs — "
            f"single-entry slots must be one concise sentence"
        )
    return True, ""


def check_sibling_repetition(
    value: str,
    accepted_values: list[str],
) -> tuple[bool, str]:
    """Detect near-duplicate content among already-accepted sibling values.

    Args:
        value:           The candidate output to check.
        accepted_values: Values already accepted in the current draft run.

    Returns:
        ``(True, "")`` if no repetition detected.
        ``(False, reason)`` if the candidate is too similar to an accepted value.
    """
    if not accepted_values or not value.strip():
        return True, ""

    norm_value = _normalize_for_comparison(value)
    if len(norm_value) < 10:
        return True, ""

    for existing in accepted_values:
        norm_existing = _normalize_for_comparison(existing)
        if len(norm_existing) < 10:
            continue
        ratio = SequenceMatcher(None, norm_value, norm_existing).ratio()
        if ratio >= SIBLING_SIMILARITY_THRESHOLD:
            return False, (
                f"Output is too similar to an existing sibling "
                f"(similarity={ratio:.0%}, threshold={SIBLING_SIMILARITY_THRESHOLD:.0%})"
            )
    return True, ""


def check_cross_section_repetition(
    value: str,
    zone_values: list[str],
) -> tuple[bool, str]:
    """Detect repetition against other sections in the same zone.

    Uses a higher threshold than sibling check because cross-section
    overlap is expected to be somewhat higher than within-sibling.
    """
    if not zone_values or not value.strip():
        return True, ""

    norm_value = _normalize_for_comparison(value)
    if len(norm_value) < 20:
        return True, ""

    for existing in zone_values:
        norm_existing = _normalize_for_comparison(existing)
        if len(norm_existing) < 20:
            continue
        ratio = SequenceMatcher(None, norm_value, norm_existing).ratio()
        if ratio >= CROSS_SECTION_SIMILARITY_THRESHOLD:
            return False, (
                f"Output repeats content from another section in this zone "
                f"(similarity={ratio:.0%}, threshold={CROSS_SECTION_SIMILARITY_THRESHOLD:.0%})"
            )
    return True, ""


def _normalize_for_comparison(text: str) -> str:
    """Normalize text for similarity comparison: lowercase, strip markers/whitespace."""
    text = text.lower().strip()
    text = re.sub(r"^[-○●·]\s*", "", text)
    text = re.sub(r"\s+", " ", text)
    return text


# ---------------------------------------------------------------------------
# v2 plan-aware validation (non-blocking warnings only)
# ---------------------------------------------------------------------------

# Direct-fill values are always short identity strings; flag if the output
# is suspiciously long, suggesting the LLM wrote prose instead.
_V2_DIRECT_FILL_MAX_CHARS = 60

# Valid block_id shapes: plain unit_id OR "unit_id:block:N"
_V2_BLOCK_INDEX_PART_RE = re.compile(r"^:block:\d+$")


def validate_v2_review(
    output_text: str,
    *,
    v2_category: str | None = None,
    v2_evidence_refs: tuple | None = None,
    v2_block_id: str | None = None,
    v2_requirement_id: str | None = None,
) -> list[str]:
    """Collect non-blocking v2 ContentPlan consistency warnings.

    Returns a (possibly empty) list of warning codes.  Callers MUST NOT
    use the return value as a pass/fail gate — these are passive annotations
    only.  Stage 8 blocking logic lives in ``review_draft_output`` and
    ``validate_semantic`` and is never modified here.

    This function never raises, never calls the LLM, never reads files,
    and never imports from reconstruction / normalizer / hwpx_engine.

    Checks (all non-blocking):
      1. evidence_fill without evidence refs → ``"missing_evidence_refs"``
      2. llm_generate with unexpected evidence refs → ``"unexpected_evidence_refs_for_llm_generate"``
      3. author_manual category but non-empty output detected → ``"manual_required_but_generated"``
      4. direct_fill category but output is suspiciously long → ``"direct_fill_output_appears_long"``
      5. v2_block_id present but malformed (bad ``:block:`` suffix) → ``"malformed_v2_block_id"``

    Args:
        output_text:       The Stage-7-normalized output string.
        v2_category:       ContentPlan block category (``llm_generate``,
                           ``evidence_fill``, ``direct_fill``, ``author_manual``).
        v2_evidence_refs:  Tuple of evidence-ref dicts from the ContentPlan block.
        v2_block_id:       ContentPlan block identifier string.
        v2_requirement_id: RequirementSpec identifier (currently unused but
                           accepted for forward compatibility).

    Returns:
        List of warning code strings, empty when no issues detected.
    """
    warnings: list[str] = []

    # 1. evidence_fill must have usable evidence refs
    if v2_category == "evidence_fill":
        if not v2_evidence_refs:
            warnings.append("missing_evidence_refs")

    # 2. llm_generate should not have evidence refs attached
    elif v2_category == "llm_generate":
        if v2_evidence_refs:
            warnings.append("unexpected_evidence_refs_for_llm_generate")

    # 3. author_manual blocks should produce no generated output
    elif v2_category == "author_manual":
        if output_text.strip():
            warnings.append("manual_required_but_generated")

    # 4. direct_fill values must be short identity strings
    elif v2_category == "direct_fill":
        if len(output_text.strip()) > _V2_DIRECT_FILL_MAX_CHARS:
            warnings.append("direct_fill_output_appears_long")

    # 5. v2_block_id format check (plain unit_id or unit_id:block:N)
    if v2_block_id:
        block_marker = ":block:"
        if block_marker in v2_block_id:
            suffix = v2_block_id[v2_block_id.index(block_marker):]
            if not _V2_BLOCK_INDEX_PART_RE.match(suffix):
                warnings.append("malformed_v2_block_id")

    return warnings


# ---------------------------------------------------------------------------
# Top-level review entry point
# ---------------------------------------------------------------------------

def review_draft_output(
    value: str,
    unit: dict,
    *,
    accepted_sibling_values: list[str] | None = None,
    accepted_zone_values: list[str] | None = None,
) -> tuple[bool, str]:
    """Run all post-generation checks on a draft output.

    Args:
        value:                    The normalized LLM output to review.
        unit:                     The IR unit dict being filled.
        accepted_sibling_values:  Values already accepted for sibling units
                                  under the same parent heading.
        accepted_zone_values:     Values already accepted for other sections
                                  in the same zone (cross-section check).

    Returns:
        ``(True, "")`` if the output passes all checks.
        ``(False, error_message)`` on the first failed check.
    """
    slot_class = unit.get("slot_class", "")

    # 1. Instruction contamination
    ok, err = check_instruction_contamination(value)
    if not ok:
        return False, err

    # 2. Heading contract (only for heading units)
    if slot_class == "heading_field" or unit.get("$type") == "heading":
        ok, err = check_heading_contract(value)
        if not ok:
            return False, err

    # 3. Slot shape
    ok, err = check_slot_shape(value, slot_class)
    if not ok:
        return False, err

    # 3b. Bullet-entry contract (single-entry slots only)
    preserved_prefix = ((unit.get("preserved") or {}).get("prefix") or "").strip()
    if preserved_prefix and slot_class in ("detail_slot", "heading_field"):
        ok, err = check_bullet_entry_shape(value)
        if not ok:
            return False, err

    # 4. Sibling repetition (same parent heading)
    if accepted_sibling_values:
        ok, err = check_sibling_repetition(value, accepted_sibling_values)
        if not ok:
            return False, err

    # 5. Cross-section repetition (same zone, different heading)
    if accepted_zone_values:
        ok, err = check_cross_section_repetition(value, accepted_zone_values)
        if not ok:
            return False, err

    return True, ""
