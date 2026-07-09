#!/usr/bin/env python
"""Full-document validation script for the AIDA draft pipeline.

Runs the complete validation protocol against the fixed business-plan
template and background text.  Produces a structured acceptance report.

Usage:
    # Pre-generation audit only (no LLM needed):
    python scripts/validate_draft.py --pre-only

    # Full validation with LLM generation:
    VLLM_BASE_URL=http://localhost:18081/v1 \
    VLLM_MODEL_NAME=/home/a100gnt/models/Qwen2.5-7B-Instruct \
    python scripts/validate_draft.py

    # Full with specific unit limit:
    python scripts/validate_draft.py --max-units 30
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections import Counter
from dataclasses import dataclass, field
from difflib import SequenceMatcher

# Add project root to path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from src.ir.converter import HwpxToIR
from src.pipeline.context_assembly import assemble_slot_context, build_context_assets
from src.pipeline.draft_review import (
    check_heading_contract,
    check_instruction_contamination,
)
from src.pipeline.editor import _collect_draft_units
from src.pipeline.invariants import InvariantExtractor
from src.pipeline.project_brief import extract_project_brief
from src.pipeline.section_planner import build_section_storyboard
from src.pipeline.slot_planner import DIRECT_FILL, plan_slot

TEMPLATE = "uploads/사업계획서_양식.hwpx"
BACKGROUND = (
    "당사는 지앤티솔루션으로, AI 기반 문서 작성 도구인 "
    "AIDA(AI powered Document Assistant)의 상용화를 제안하고자 합니다. "
    "AIDA는 AI의 활용에 익숙하지 않은 사용자를 대상으로, 웹 기반으로 "
    "쉽게 설치할 필요 없이 사용 가능한 도구로, 단일 버튼 클릭으로 "
    "초안 생성과 편리한 편집 UI를 제공합니다. "
    "핵심 기술은 LLM을 빠르고 효율적으로 운영하는 MLOps 운영 노하우와 "
    "문서의 구조를 파괴하지 않는 RAG, IR 기술을 보유하고 있으며, "
    "이 기술들은 문서 내 구조 및 내용 분석, 외부 정보 추출, 문서 작성, "
    "구조 및 내용 검증 등의 과정을 순차적으로 수행합니다. "
    "현재, 당사는 AI 서버를 통해 이러한 기술을 구동하고 있으며, "
    "이를 통해 보다 원활한 서비스 운영을 목표로 합니다."
)

# Known project facts that should appear in certain outputs
EXPECTED_FACTS = {
    "org": "지앤티솔루션",
    "product": "AIDA",
    "tech_terms": ["LLM", "MLOps", "RAG", "IR"],
}

_INSTRUCTION_RE = re.compile(
    r"작성하시오|기재하시오|입력하시오|서술하시오"
    r"|요약\s*작성|구체적으로\s*(?:기술|서술|작성)"
    r"|\d+개\s*이내\s*(?:작성|기재)"
    r"|쉼표로\s*구분"
)


# ─── Acceptance criteria ─────────────────────────────────────────────────

@dataclass
class CheckResult:
    name: str
    passed: bool
    detail: str = ""
    stage: str = ""


@dataclass
class AcceptanceReport:
    checks: list[CheckResult] = field(default_factory=list)
    failures: list[dict] = field(default_factory=list)

    def add(self, name: str, passed: bool, detail: str = "", stage: str = ""):
        self.checks.append(CheckResult(name, passed, detail, stage))

    def add_failure(self, stage: str, slot_id: str, symptom: str,
                    expected: str = "", got: str = ""):
        self.failures.append({
            "stage": stage, "slot_id": slot_id, "symptom": symptom,
            "expected": expected, "got": got,
        })

    def print_report(self):
        passed = sum(1 for c in self.checks if c.passed)
        total = len(self.checks)
        print(f"\n{'=' * 60}")
        print(f"ACCEPTANCE SCORECARD: {passed}/{total} checks passed")
        print(f"{'=' * 60}\n")
        for c in self.checks:
            mark = "PASS" if c.passed else "FAIL"
            stage_tag = f" [{c.stage}]" if c.stage else ""
            print(f"  [{mark}]{stage_tag} {c.name}")
            if c.detail and not c.passed:
                print(f"         {c.detail}")
        if self.failures:
            print(f"\n{'─' * 60}")
            print(f"DETAILED FAILURES ({len(self.failures)}):\n")
            for f in self.failures[:20]:
                print(f"  [{f['stage']}] {f['slot_id']}: {f['symptom']}")
                if f.get("expected"):
                    print(f"    Expected: {f['expected']}")
                if f.get("got"):
                    print(f"    Got:      {f['got'][:80]}")
            if len(self.failures) > 20:
                print(f"  ... +{len(self.failures) - 20} more")
        print()


# ─── Pre-generation checks ───────────────────────────────────────────────

def run_pre_generation(report: AcceptanceReport):
    """Step 1: Classification, brief extraction, slot planning — no LLM needed."""
    ir = HwpxToIR().convert(TEMPLATE)
    InvariantExtractor.extract(ir, "val")
    brief = extract_project_brief(BACKGROUND)
    assets = build_context_assets(brief, "", BACKGROUND, ir)
    draft_units = _collect_draft_units(ir["units"])

    # Brief extraction
    report.add(
        "Brief: organization extracted",
        brief.organization_name == EXPECTED_FACTS["org"],
        f"got '{brief.organization_name}'", "L2",
    )
    report.add(
        "Brief: product extracted",
        brief.product_or_service_name == EXPECTED_FACTS["product"],
        f"got '{brief.product_or_service_name}'", "L2",
    )

    # Slot classification distribution
    sc = Counter(u.get("slot_class", "?") for u in draft_units)
    report.add(
        "Classification: heading_field count > 0",
        sc.get("heading_field", 0) > 0,
        f"heading_field={sc.get('heading_field', 0)}", "L1",
    )
    report.add(
        "Classification: detail_slot count > 0",
        sc.get("detail_slot", 0) > 0,
        f"detail_slot={sc.get('detail_slot', 0)}", "L1",
    )
    report.add(
        "Classification: short_value_field count >= 4",
        sc.get("short_value_field", 0) >= 4,
        f"short_value_field={sc.get('short_value_field', 0)}", "L1",
    )

    # Slot planning
    fill_modes = Counter()
    direct_fills = []
    for u in draft_units:
        ctx = assemble_slot_context(u, assets)
        plan = plan_slot(u, ctx)
        fill_modes[plan.fill_mode] += 1
        if plan.fill_mode == DIRECT_FILL:
            direct_fills.append((u.get("id"), plan.direct_value, plan.brief_bucket))

    report.add(
        "Planning: direct_fill count >= 2",
        fill_modes.get(DIRECT_FILL, 0) >= 2,
        f"direct_fill={fill_modes.get(DIRECT_FILL, 0)}", "L4",
    )
    for uid, val, bucket in direct_fills:
        if bucket == "organization_name":
            report.add(
                f"Direct fill: {uid} = org name",
                EXPECTED_FACTS["org"] in val,
                f"got '{val}'", "L4",
            )
        elif bucket == "product_or_service_name":
            report.add(
                f"Direct fill: {uid} = product name",
                EXPECTED_FACTS["product"] in val,
                f"got '{val}'", "L4",
            )

    # Section storyboard
    storyboard = build_section_storyboard(draft_units, ir)
    sibling_groups = Counter()
    for role in storyboard.values():
        if role.sibling_count > 1:
            sibling_groups[role.group_id] += 1
    report.add(
        "Storyboard: sibling groups differentiated",
        len(sibling_groups) > 0,
        f"{len(sibling_groups)} groups with >1 sibling", "L5",
    )

    return ir, brief, assets, draft_units, storyboard


# ─── Generation checks ───────────────────────────────────────────────────

def run_generation(
    report: AcceptanceReport,
    ir: dict,
    brief,
    assets,
    draft_units: list,
    storyboard: dict,
    max_units: int = 0,
):
    """Step 2: Run LLM draft, collect results, validate."""
    from src.pipeline.editor import DocumentEditor
    from src.llm.factory import build_router
    from src.retrieval.store import IRVectorStore

    store = IRVectorStore(chroma_path="/tmp/aida_validation_store")
    router = build_router()
    editor = DocumentEditor(router=router, vector_store=store)
    col = editor.load_document(TEMPLATE)

    results: list[dict] = []
    for evt in editor.stream_draft(col, BACKGROUND):
        et = evt.get("event", "data")
        if et == "unit_done":
            d = json.loads(evt["data"])
            results.append(d)
            if max_units and len(results) >= max_units:
                break
        elif et == "all_done":
            break

    # Counts
    ok_count = sum(1 for r in results if r.get("valid"))
    skip_count = sum(1 for r in results if r.get("skipped"))
    fail_count = sum(1 for r in results if not r.get("valid") and not r.get("skipped"))
    total = len(results)
    parse_fails = sum(
        1 for r in results
        if r.get("error") and "parse" in r.get("error", "").lower()
    )

    report.add(
        f"Generation: {total} units processed",
        total > 0, f"ok={ok_count} skip={skip_count} fail={fail_count}",
    )
    report.add(
        "Generation: no parse failures",
        parse_fails == 0, f"{parse_fails} parse failures", "L6",
    )

    # Collect accepted values for deeper checks
    accepted = []
    for r in results:
        if r.get("valid") and r.get("patch"):
            patch = r["patch"]
            accepted.append({
                "uid": patch.get("unit_id", ""),
                "value": patch.get("value", ""),
                "reasoning": patch.get("reasoning", ""),
            })

    # Heading contract
    heading_violations = 0
    for a in accepted:
        uid = a["uid"]
        if uid.startswith("h_"):
            ok, err = check_heading_contract(a["value"])
            if not ok:
                heading_violations += 1
                report.add_failure("L6", uid, f"Heading contract: {err}",
                                   "short title", a["value"][:40])
    report.add(
        "Heading contract: all accepted headings valid",
        heading_violations == 0,
        f"{heading_violations} violations", "L6",
    )

    # Instruction contamination
    contam_count = 0
    for a in accepted:
        ok, err = check_instruction_contamination(a["value"])
        if not ok:
            contam_count += 1
            report.add_failure("L8", a["uid"], f"Instruction contamination: {err}",
                               "clean content", a["value"][:60])
    report.add(
        "Instruction contamination: none in accepted patches",
        contam_count == 0,
        f"{contam_count} contaminated", "L8",
    )

    # Sibling repetition (pairwise among accepted values)
    repetition_count = 0
    values_by_key = {}
    for a in accepted:
        values_by_key[a["uid"]] = a["value"]
    seen_pairs: set[tuple[str, str]] = set()
    for uid1, v1 in values_by_key.items():
        norm1 = re.sub(r"\s+", " ", v1.lower().strip())
        if len(norm1) < 15:
            continue
        for uid2, v2 in values_by_key.items():
            if uid1 >= uid2:
                continue
            pair = (uid1, uid2)
            if pair in seen_pairs:
                continue
            seen_pairs.add(pair)
            norm2 = re.sub(r"\s+", " ", v2.lower().strip())
            if len(norm2) < 15:
                continue
            ratio = SequenceMatcher(None, norm1, norm2).ratio()
            if ratio >= 0.65:
                repetition_count += 1
                if repetition_count <= 3:
                    report.add_failure(
                        "L5", f"{uid1}+{uid2}",
                        f"Sibling repetition ({ratio:.0%})",
                        "distinct content",
                        f"'{v1[:30]}...' vs '{v2[:30]}...'",
                    )
    report.add(
        "Sibling repetition: no near-duplicates in accepted",
        repetition_count == 0,
        f"{repetition_count} pairs above 65% similarity", "L5",
    )

    # Domain fact coverage — do accepted values mention project-specific terms?
    all_text = " ".join(a["value"] for a in accepted)
    for term in EXPECTED_FACTS["tech_terms"]:
        found = term.lower() in all_text.lower()
        report.add(
            f"Fact coverage: '{term}' appears in outputs",
            found, "not found in any accepted value", "L6",
        )

    report.add(
        f"Fact coverage: org name '{EXPECTED_FACTS['org']}' in outputs",
        EXPECTED_FACTS["org"] in all_text,
        "not found", "L6",
    )
    report.add(
        f"Fact coverage: product '{EXPECTED_FACTS['product']}' in outputs",
        EXPECTED_FACTS["product"] in all_text,
        "not found", "L6",
    )

    return results


# ─── Main ─────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(description="AIDA full-document validation")
    parser.add_argument("--pre-only", action="store_true",
                        help="Run pre-generation audit only (no LLM)")
    parser.add_argument("--max-units", type=int, default=0,
                        help="Limit generation to N units (0 = full document)")
    args = parser.parse_args()

    report = AcceptanceReport()

    print("Step 1: Pre-generation audit...")
    ir, brief, assets, draft_units, storyboard = run_pre_generation(report)
    print(f"  {len(draft_units)} draftable units, brief: org='{brief.organization_name}' product='{brief.product_or_service_name}'")

    if not args.pre_only:
        print(f"\nStep 2: LLM generation (max_units={'all' if not args.max_units else args.max_units})...")
        results = run_generation(report, ir, brief, assets, draft_units, storyboard,
                                 max_units=args.max_units)
        print(f"  {len(results)} unit events collected")

    report.print_report()

    # Exit code: 0 if all pass, 1 if any fail
    all_pass = all(c.passed for c in report.checks)
    sys.exit(0 if all_pass else 1)


if __name__ == "__main__":
    main()
