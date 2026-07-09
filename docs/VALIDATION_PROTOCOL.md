# Real-Document Validation Protocol

## Purpose

Unit tests verify code correctness.
This protocol verifies **user-visible document quality** by running the actual
draft pipeline on the real business-plan template and judging output by
document-acceptance criteria, not just pass/fail counts.

---

## Fixed Validation Target

| Item | Value |
|---|---|
| **Template** | `uploads/사업계획서_양식.hwpx` (72KB, 2 sections, 171 children, 156 IR units) |
| **Draftable units** | ~122 (62 detail, 50 heading, 6 instruction, 4 short-value) |
| **13 document zones** | Summary table, product overview, tech principle, tech/market status, strategy/SWOT, implementation plan (year 1+2), expected impact, social contribution |
| **Expected project facts** | org=`지앤티솔루션`, product=`AIDA`, tech terms=`LLM, MLOps, RAG, IR` |

### Fixed background text

```
당사는 지앤티솔루션으로, AI 기반 문서 작성 도구인 AIDA(AI powered Document Assistant)의
상용화를 제안하고자 합니다. AIDA는 AI의 활용에 익숙하지 않은 사용자를 대상으로, 웹 기반으로
쉽게 설치할 필요 없이 사용 가능한 도구로, 단일 버튼 클릭으로 초안 생성과 편리한 편집 UI를
제공합니다. 핵심 기술은 LLM을 빠르고 효율적으로 운영하는 MLOps 운영 노하우와 문서의 구조를
파괴하지 않는 RAG, IR 기술을 보유하고 있으며, 이 기술들은 문서 내 구조 및 내용 분석, 외부
정보 추출, 문서 작성, 구조 및 내용 검증 등의 과정을 순차적으로 수행합니다. 현재, 당사는
AI 서버를 통해 이러한 기술을 구동하고 있으며, 이를 통해 보다 원활한 서비스 운영을 목표로
합니다.
```

---

## Running Validation

### Pre-generation only (no LLM, <2s)

```bash
python scripts/validate_draft.py --pre-only
```

Checks: brief extraction, slot classification, slot planning, storyboard.

### Full document (requires vLLM, ~3–10 min)

```bash
VLLM_BASE_URL=http://localhost:18081/v1 \
VLLM_MODEL_NAME=/home/a100gnt/models/Qwen2.5-7B-Instruct \
python scripts/validate_draft.py
```

### Scoped run (N units)

```bash
python scripts/validate_draft.py --max-units 30
```

---

## Acceptance Scorecard

The validation script checks all of these and reports pass/fail with root-cause stage:

### Pre-generation checks (L1–L5, deterministic)

| # | Check | Stage | Pass criterion |
|---|---|---|---|
| 1 | Brief extracts org name | L2 | `organization_name == "지앤티솔루션"` |
| 2 | Brief extracts product name | L2 | `product_or_service_name == "AIDA"` |
| 3 | heading_field slots exist | L1 | count > 0 |
| 4 | detail_slot slots exist | L1 | count > 0 |
| 5 | short_value_field slots ≥ 4 | L1 | count ≥ 4 |
| 6 | direct_fill count ≥ 2 | L4 | org + product cells direct-filled |
| 7 | Direct fill: org cell correct | L4 | value contains `지앤티솔루션` |
| 8 | Direct fill: product cell correct | L4 | value contains `AIDA` |
| 9 | Storyboard: sibling groups exist | L5 | at least 1 multi-sibling group |

### Generation checks (L5–L8, requires LLM)

| # | Check | Stage | Pass criterion |
|---|---|---|---|
| 10 | Units processed > 0 | — | at least 1 unit_done event |
| 11 | No parse failures | L6 | 0 "patch parse failed" errors |
| 12 | Heading contract: all accepted valid | L6 | ≤ 20 chars, not sentence-like |
| 13 | Instruction contamination: none | L8 | no 작성하시오/기재하시오/etc. in output |
| 14 | Sibling repetition: no near-duplicates | L5 | < 65% SequenceMatcher ratio |
| 15–18 | Fact coverage: LLM, MLOps, RAG, IR | L6 | each term appears in some output |
| 19 | Fact coverage: org name in outputs | L6 | `지앤티솔루션` in some output |
| 20 | Fact coverage: product in outputs | L6 | `AIDA` in some output |

---

## Root-Cause Classification

Every failure gets a pipeline-stage tag:

| Stage | Label | Fixable by code? |
|---|---|---|
| L1 | Document Understanding | Yes — slot_classifier.py |
| L2 | Project Understanding | Yes — project_brief.py |
| L3 | Context Assembly | Yes — context_assembly.py |
| L4 | Slot Assignment | Yes — slot_planner.py |
| L5 | Section Storyboard | Partially — section_planner.py + prompt injection |
| L6 | Controlled Generation | Partially — prompt_builder.py; partially model quality |
| L7 | Structural Rendering | Yes — content_normalizer.py, reconstructor.py |
| L8 | Post-generation Review | Yes — draft_review.py |
| L9 | Reconstruction | Yes — reconstructor.py, hwpx_engine.py |

---

## Reporting Contract

### Before reporting any draft-quality task as "done"

1. `pytest tests/ -m "not e2e"` — all pass
2. `ruff check src/ tests/` — all pass
3. `python scripts/validate_draft.py --pre-only` — all pass
4. If LLM-facing code changed: `python scripts/validate_draft.py --max-units 30` — report scorecard
5. List remaining failures with `[stage]` tags
6. Separate **code-fixable** vs **model-quality** vs **information-missing** vs **human-review-only**

### Claim vocabulary

| Claim | Meaning | Requires |
|---|---|---|
| "Pre-generation audit clean" | All 9 pre-gen checks pass | `--pre-only` output |
| "Generation scorecard: N/M" | N of M checks pass with LLM | `--max-units` output |
| "Code-level fix verified" | The intended structural change works | pre-gen + relevant unit tests |
| "Repetition reduction: X→Y pairs" | Before/after comparison | two validation runs |

### Forbidden claims

- "All outputs are high quality" — LLM is non-deterministic
- "No remaining issues" — always list known limitations
- "PDF verified" — no HWPX-to-PDF converter available
- "Sibling repetition solved" — without `--max-units` evidence showing improvement

---

## Scope Split

### Solvable now (code/design)

- Classification errors → `slot_classifier.py`
- Brief extraction misses → `project_brief.py`
- Fill mode errors → `slot_planner.py`
- Heading/contamination review → `draft_review.py`
- Multi-line rendering → `content_normalizer.py`, `hwpx_engine.py`

### Partially solvable (code + model interaction)

- Sibling repetition → section storyboard prompt injection (code) + model compliance (model)
- Content relevance to section topic → prompting + model quality

### Not solvable now (model/environment limits)

- LLM ignores constraints despite correct prompt
- Non-deterministic output quality
- PDF visual verification (no converter)
- Korean language quality assessment (human-only)

### Human-review-only

- Overall document coherence and readability
- Whether content is factually appropriate for a real grant application
- Visual layout and formatting in Hangul viewer
