"""
v2 ContentPlan builder (LLM-free, deterministic).

Converts a list of RequirementSpec-shaped dicts and an optional EvidencePool
into a validated ContentPlan dict (docs/V2_GLOBAL_PLAN_SCHEMA.md).

No Stage 1-9 code is imported or modified.
"""

from __future__ import annotations

from typing import Any

from src.planning.global_plan import validate_content_plan

_VALID_CLASSIFICATIONS = frozenset(
    {"direct_fill", "evidence_fill", "llm_generate", "author_manual"}
)


def build_content_plan(
    *,
    plan_id: str,
    template_id: str,
    requirements: list[dict[str, Any]],
    evidence_pool: dict[str, Any] | None = None,
    strategy: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Return a validated ContentPlan dict.

    Raises ValueError (with joined validation errors) if the produced plan
    fails validate_content_plan().

    Args:
        plan_id:       Stable plan identifier.
        template_id:   SHA-256 (or any stable hash) of the HWPX template.
        requirements:  List of RequirementSpec-shaped dicts.  Each must have
                       at minimum: requirement_id, template_anchor,
                       data_classification.
        evidence_pool: Optional EvidencePool dict
                       (docs/V2_EVIDENCE_POOL_SCHEMA.md).  When present its
                       ``items`` list is searched for matching evidence_refs.
        strategy:      Optional ProposalStrategy dict
                       (docs/V2_PROPOSAL_STRATEGY_SCHEMA.md).  When present
                       its strategy_id and core_thesis are embedded in the
                       plan's strategy_summary.
    """
    # Index evidence items by requirement_id for fast lookup
    evidence_index: dict[str, list[dict[str, Any]]] = {}
    if evidence_pool:
        for item in evidence_pool.get("items", []):
            rid = item.get("requirement_id", "")
            if rid:
                evidence_index.setdefault(rid, []).append(item)

    # Optional strategy_summary
    strategy_summary: dict[str, Any] | None = None
    if strategy:
        strategy_summary = {"strategy_id": strategy.get("strategy_id", "")}
        thesis = (strategy.get("positioning") or {}).get("core_thesis")
        if thesis:
            strategy_summary["core_thesis"] = thesis

    blocks: list[dict[str, Any]] = []
    seen_block_ids: set[str] = set()

    for req in requirements:
        block = _build_block(req, evidence_index)
        bid = block["block_id"]
        if bid in seen_block_ids:
            raise ValueError(
                f"build_content_plan produced duplicate block_id '{bid}'; "
                "ensure each requirement has a unique template_anchor."
            )
        seen_block_ids.add(bid)
        blocks.append(block)

    plan: dict[str, Any] = {
        "plan_id": plan_id,
        "template_id": template_id,
        "blocks": blocks,
    }
    if strategy_summary is not None:
        plan["strategy_summary"] = strategy_summary

    errors = validate_content_plan(plan)
    if errors:
        raise ValueError("ContentPlan validation failed:\n" + "\n".join(errors))

    return plan


# ── internal helpers ───────────────────────────────────────────────────────


def _derive_block_id(anchor: dict[str, Any]) -> str:
    """Derive a deterministic block_id from a template anchor.

    Rule (from docs/V2_GLOBAL_PLAN_SCHEMA.md §6):
      - When block_index is present: "{unit_id}:block:{block_index}"
      - Otherwise: "{unit_id}"

    unit_id is never mutated.
    """
    unit_id = anchor["unit_id"]
    block_index = anchor.get("block_index")
    if block_index is not None:
        return f"{unit_id}:block:{block_index}"
    return unit_id


def _build_block(
    req: dict[str, Any],
    evidence_index: dict[str, list[dict[str, Any]]],
) -> dict[str, Any]:
    requirement_id: str = req["requirement_id"]
    anchor: dict[str, Any] = req["template_anchor"]
    classification: str = req.get("data_classification", "llm_generate")

    block_id = _derive_block_id(anchor)

    block: dict[str, Any] = {
        "block_id": block_id,
        "template_anchor": anchor,
        "requirement_id": requirement_id,
        "category": classification,
    }

    if classification == "direct_fill":
        block["direct_fill"] = _resolve_direct_fill(req)

    elif classification == "evidence_fill":
        refs = _resolve_evidence_refs(requirement_id, evidence_index)
        if refs:
            block["evidence_refs"] = refs
        else:
            # Downgrade to author_manual when no usable evidence is available
            block["category"] = "author_manual"
            block["author_stub"] = {"reason": "missing_evidence"}

    elif classification == "llm_generate":
        block["llm_directive"] = _resolve_llm_directive(req)

    elif classification == "author_manual":
        block["author_stub"] = _resolve_author_stub(req)

    else:
        # Unknown classification — default to author_manual so the plan stays valid
        block["category"] = "author_manual"
        block["author_stub"] = {"reason": "missing_evidence"}

    return block


def _resolve_direct_fill(req: dict[str, Any]) -> dict[str, Any]:
    # Prefer an explicit "direct_fill" sub-dict on the requirement
    explicit = req.get("direct_fill")
    if isinstance(explicit, dict):
        return explicit

    # Fall back to top-level "source" key (convenience shorthand)
    source = req.get("source", "")
    key = req.get("key", "")
    return {"source": source, "key": key}


def _resolve_evidence_refs(
    requirement_id: str,
    evidence_index: dict[str, list[dict[str, Any]]],
) -> list[dict[str, Any]]:
    items = evidence_index.get(requirement_id, [])
    refs: list[dict[str, Any]] = []
    for item in items:
        if not item.get("usable_for_generation", True):
            continue
        ref: dict[str, Any] = {
            "evidence_id": item["evidence_id"],
            "source_kind": item.get("source_kind", "roster_row"),
        }
        source_table = item.get("source_table")
        if source_table:
            ref["source_table"] = source_table
        row_id = item.get("row_id")
        if row_id:
            ref["row_id"] = row_id
        snippet = item.get("snippet")
        if snippet:
            ref["snippet"] = snippet
        relevance = item.get("relevance")
        if relevance is not None:
            ref["relevance"] = relevance
        refs.append(ref)
    return refs


def _resolve_llm_directive(req: dict[str, Any]) -> dict[str, Any]:
    # Pull topic from expected_content if available
    expected = req.get("expected_content") or {}
    topic = expected.get("summary") or req.get("requirement_id", "")
    directive: dict[str, Any] = {"topic": topic}

    keywords = expected.get("topic_keywords")
    if keywords:
        directive["must_include"] = keywords

    return directive


def _resolve_author_stub(req: dict[str, Any]) -> dict[str, Any]:
    policy = req.get("author_policy") or {}
    reason = policy.get("reason") or "missing_evidence"
    stub: dict[str, Any] = {"reason": reason}

    instruction = policy.get("operator_instruction")
    if instruction:
        stub["operator_instruction"] = instruction

    expected = req.get("expected_content") or {}
    form_exp = expected.get("summary")
    if form_exp:
        stub["form_expectation"] = form_exp

    return stub
