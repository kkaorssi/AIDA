# AIDA v2 Requirement Spec Schema

> **Status**: design document. Proposes the JSON schema for the v2
> `RequirementSpec` artifact emitted by the future T3 Requirement
> Extraction stage. **No implementation, no code, no extractor.**
> Companion to:
> - [`ARCHITECTURE_V2_GLOBAL_PLANNING.md`](ARCHITECTURE_V2_GLOBAL_PLANNING.md) — the v2 11-stage architecture and roadmap (T3 description in §3).
> - [`V2_FIELD_FLOW_NOTES.md`](V2_FIELD_FLOW_NOTES.md) — the v1 field-flow register; defines what T3 may read from Stage 1-3.
> - [`V2_GLOBAL_PLAN_SCHEMA.md`](V2_GLOBAL_PLAN_SCHEMA.md) — the consumer of `RequirementSpec`; `BlockSpec.requirement_id` references this.
>
> Stage 1-9 v1 baselines remain authoritative for currently-shipped behavior.

---

## 1. Purpose

T3 (Requirement Extraction) reads the **form's structural and instructional content** — heading semantics, ※ guidance notes, table labels, instruction text — and emits a structured `RequirementSpec` per addressable requirement. The spec answers four questions per requirement:

1. **What does the form ask for here?** A patent count? A narrative overview? A check-list? A free-form strategy paragraph?
2. **What kind of data should fill it?** A fact from a roster? A summary grounded in evidence? Free narrative? Or operator-only manual content?
3. **What evidence qualifies?** When the requirement is roster-backed, which roster categories (patents / papers / R&D / awards / customers / certifications / external stats) are valid sources?
4. **When should we escalate to manual?** Sensitivity, missing source data, low-confidence extraction, or conflicting evidence — each maps to a specific escalation path.

T3 is the **planning input** that lets T4 RAG fetch the right evidence, lets T5 Strategy build a grounded narrative, and lets T6 Global Plan allocate per-block categories without guessing. Without `RequirementSpec`, the planner would have to re-derive these answers from raw form text on every run.

`RequirementSpec` is **not a generation artifact**. It does not decide final wording, does not own prompt construction, and does not emit `EditPatch` content. It owns the *what*; later stages own the *how*.

## 2. Position in v2 Pipeline

```
T1 Template Parsing               (HWPX → IR)              [unchanged from L1]
   │
   ▼
T2 Structure Modeling             (IR → scaffold)          [evolved from L2 + L3]
   │   produces: TemplateScaffold
   │   reads:    IR
   ▼
   ┌──────────────────────────────────────────────────────────────────┐
   │ T3 Requirement Extraction       (this schema's output)           │
   │     INPUT:  IR + TemplateScaffold                                │
   │     OUTPUT: RequirementIndex = dict[requirement_id,              │
   │                                     RequirementSpec]             │
   │     Sidecar: does NOT mutate IR / scaffold.                      │
   │     LLM-assisted: structured-output only (per                    │
   │                   ARCHITECTURE_V2_GLOBAL_PLANNING.md §3).        │
   └──────────────────────────────────────────────────────────────────┘
   │
   ▼
T4 Knowledge Retrieval / RAG       (rosters + prior docs    [NEW]
   │                                 + external) → EvidencePool
   │   reads:  RequirementIndex (decides what to fetch)
   │   produces: EvidencePool keyed by requirement_id
   ▼
T5 Proposal Strategy               (LLM-assisted, RAG-     [NEW]
   │                                 grounded)
   │   reads:  RequirementIndex + EvidencePool
   ▼
T6 Global Content Plan             (form-wide allocation)   [NEW]
   │   reads:  RequirementIndex + EvidencePool + Strategy
   │   produces: ContentPlan (V2_GLOBAL_PLAN_SCHEMA.md)
   ▼
T7-T11 (allocation → generation → normalize → review → reconstruct)
```

The flow is **forward-only**. T3 runs once per `(template, applicant)` pair; downstream stages consume the resulting index read-only.

## 3. Design Constraints

These constraints are non-negotiable for this schema:

1. **Sidecar only.** `RequirementSpec` is emitted into a `RequirementIndex` keyed by `requirement_id`. It is not stored on the IR (Stage 1 invariant — `STAGE1_IR_BASELINE.md` baseline I1-I7), not stored on the `TemplateScaffold` (Stage 3 invariant — `STAGE3_SCAFFOLD_BASELINE.md` S3-I1-I8), and not threaded into `WritingSpec` directly today. v2-evolved stages (T7) consume the index as an additional optional input.
2. **Must not mutate IR.** T3 reads `IRDocument`, `IRParagraph`, `IRHeading`, `IRTableCell` (incl. `blocks`), `IRTable.meta`. It never writes to them, never adds keys, never reorders.
3. **Must not mutate `TemplateScaffold`.** T3 reads `ZoneSpec`, `SectionSpec`, `GuidanceNote`, `TableSpec`, `TableFieldSpec`. It never adds zones, never modifies field roles, never reclassifies tables.
4. **Must not decide final wording.** A `RequirementSpec` describes what the form expects; it does not produce sentences, headings, or any text that lands in the document. Wording is owned by T8 (block-level generation) under Stage 5/6 baseline rules.
5. **Must classify required data BEFORE generation.** The schema's `data_classification` field is the single source of truth for "is this slot a fact, a summary, free narrative, or manual?". This classification flows to T6 (where it becomes `BlockSpec.category`) and then to T7 (where it informs fill-mode routing). Deciding it at T3 — before any LLM call — is what prevents fact fabrication: an `evidence_fill` requirement with no available evidence collapses to `author_manual` *before* T8 generation runs.

## 4. RequirementSpec Schema

```jsonc
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "$id": "https://aida.local/schema/requirement_spec_v0.json",
  "title": "RequirementSpec",
  "type": "object",
  "additionalProperties": false,

  "required": [
    "requirement_id",
    "template_anchor",
    "requirement_type",
    "data_classification",
    "expected_content",
    "confidence"
  ],

  "properties": {
    "requirement_id": {
      "type": "string",
      "description": "Stable identifier within a single template. Format: 'req:<section_id>' for section-level narrative requirements; 'req:<unit_id>' for paragraph/heading requirements; 'req:<unit_id>:b<block_index>' for cell-block requirements. The colon-form is INTERNAL to the requirement index — like ContentPlan.block_id, it is NEVER routed through Patch.target.unit_id."
    },

    "template_anchor": {
      "$ref": "#/$defs/TemplateAnchor",
      "description": "Where in the form this requirement applies. See §8."
    },

    "requirement_type": {
      "type": "string",
      "enum": [
        "fact",                 // single roster row → direct_fill
        "evidence_summary",     // multiple roster rows → evidence_fill
        "narrative",            // strategy/overview → llm_generate
        "checklist",            // ☐/✓ marker — non-draftable
        "manual_only",          // sensitive/unsupported → author_manual
        "non_fill_target"       // labels, ※ guidance, decorative — skip
      ],
      "description": "What kind of input the form expects at this anchor. Maps to the v2 four-category data_classification, with 'checklist' and 'non_fill_target' as routes that produce no requirement-driven output (they are skipped at T6 allocation)."
    },

    "data_classification": {
      "type": "string",
      "enum": ["direct_fill", "evidence_fill", "llm_generate", "author_manual"],
      "description": "The four-category v2 model (V2_GLOBAL_PLAN_SCHEMA.md §4). Derived from requirement_type at T3 emission time but pinned in the spec so T6 / T7 do not re-derive it. See §5."
    },

    "expected_content": {
      "$ref": "#/$defs/ExpectedContent",
      "description": "Structured description of the form's expectation. Free text drawn from heading + ※ guidance + nearby instruction text, plus any structured hints T3 could extract."
    },

    "evidence_policy": {
      "$ref": "#/$defs/EvidencePolicy",
      "description": "Required when data_classification == 'evidence_fill'. Forbidden for 'direct_fill' / 'llm_generate'. Optional for 'author_manual' (gathered evidence to surface to the operator). See §6."
    },

    "author_policy": {
      "$ref": "#/$defs/AuthorPolicy",
      "description": "Required when data_classification == 'author_manual'. Optional for any requirement with low confidence or sensitivity flags (escalation triggers). See §7."
    },

    "constraints": {
      "$ref": "#/$defs/RequirementConstraints",
      "description": "Length, format, language, structural constraints inherited from IR + scaffold + form text."
    },

    "confidence": {
      "type": "number",
      "minimum": 0.0,
      "maximum": 1.0,
      "description": "T3 extractor confidence. NOT used by T6/T7 to reject; threshold-based escalation to author_manual may apply (see author_policy)."
    },

    "extraction_notes": {
      "type": "string",
      "description": "Audit trail. Records which form-text fragments T3 read to derive this spec (e.g. '※ note at h_42; instruction text in tc_52_0_0; heading title 추진 계획'). Optional but recommended for debugging."
    }
  },

  "$defs": {
    "ExpectedContent": {
      "type": "object",
      "required": ["summary"],
      "additionalProperties": false,
      "properties": {
        "summary":      { "type": "string", "description": "One-line operator-readable description: '국내·외 기술 현황 narrative — 3년 이내 동향 중심'." },
        "topic_keywords": {
          "type": "array",
          "items": { "type": "string" },
          "default": [],
          "description": "Topic markers extracted from heading titles + ※ guidance. Helpful for T5 strategy alignment and T6 sibling differentiation."
        },
        "structural_hint": {
          "type": "string",
          "enum": ["single_value", "single_paragraph", "multi_paragraph", "bullet_list", "table_row", "checklist"],
          "description": "Structural shape the form expects. 'multi_paragraph' covers cells like tc_2_7_1 with ○-header / − bullet alternation."
        },
        "expected_length": {
          "type": "object",
          "properties": {
            "min_chars": { "type": "integer", "minimum": 0 },
            "max_chars": { "type": "integer", "minimum": 0 },
            "policy":    { "type": "string", "enum": ["strict", "soft", "auto"], "default": "auto" }
          },
          "description": "When the form text says '500자 내외', T3 captures it here. Independent of Stage 8's FIELD_TYPE_MAX_CHARS — the latter is a global cap, this is a per-requirement target."
        }
      }
    }
  }
}
```

(`TemplateAnchor`, `EvidencePolicy`, `AuthorPolicy`, `RequirementConstraints` are defined in §8, §6, §7 respectively, plus a small companion at the end of this section.)

```jsonc
{
  "RequirementConstraints": {
    "type": "object",
    "additionalProperties": false,
    "properties": {
      "language":       { "type": "string", "default": "ko", "description": "Output language. Defaults to Korean for the MVP fixture's domain." },
      "tone":           { "type": "string", "description": "E.g. '정중한 사업계획서 어조' — derived from form domain when present." },
      "must_include":   { "type": "array", "items": { "type": "string" }, "default": [], "description": "Explicit content the form requires (e.g. specific KPIs from a 추진 계획 ※ note)." },
      "forbidden":      { "type": "array", "items": { "type": "string" }, "default": [], "description": "Content the form explicitly rules out (e.g. '※ note that says 영문 표기 금지')." }
    }
  }
}
```

## 5. Data Classification

`data_classification` mirrors the four-category model defined in [`V2_GLOBAL_PLAN_SCHEMA.md`](V2_GLOBAL_PLAN_SCHEMA.md) §4. T3 picks one per requirement; T6 reuses it as `BlockSpec.category` without re-deriving. This is the single classification surface of v2.

### `direct_fill`

The requirement names a specific structured-source field (identity / single-value).

- **What the form asks for**: organisation name, representative, registration number, founding date, project name, total budget.
- **Source**: `ProjectBrief` (Stage L2) or applicant roster row identified by a structured key.
- **No LLM call.** When the source key resolves to empty, T7 falls through to `author_manual` if `author_policy.fallback_to_manual = true`.

### `evidence_fill`

The requirement asks for a narrative summary over **multiple roster rows or document chunks**. The LLM is invoked at T8 but only with the supplied evidence; it must refuse (return skip) when evidence is insufficient.

- **What the form asks for**: 보유 특허 목록 정리, 최근 R&D 실적, 주요 논문, 수상 이력, 주요 고객·사용처, 인증 현황, 산업 통계 인용.
- **Source**: T4 EvidencePool (roster table + structured row IDs, optionally augmented by document chunks for context).
- **Hard rule**: requires `evidence_policy` (see §6). An `evidence_fill` requirement with no resolvable evidence sources is invalid; T3 must escalate it to `author_manual` with `author_policy.reason = "missing_evidence"` before emission, OR mark it `evidence_fill` with `confidence < threshold` and let T6 collapse it later.

### `llm_generate`

The requirement asks for **strategy, narrative, or expected-effect content** that has creative latitude over framing but must not assert factual claims outside the strategy.

- **What the form asks for**: 사업 개요, 추진 전략, 기대 효과, 사업화 계획, 위기 대응 방안, 시장 진입 전략.
- **Source**: T5 ProposalStrategy + section's own `requirement_id`.
- **Soft rule**: T10 `check_plan_coverage` (a future check) verifies the output addresses the requirement's `expected_content.topic_keywords`.
- **Hard rule**: an `llm_generate` requirement MUST NOT carry `evidence_policy` (forbidden by schema). Factual claims belong to `evidence_fill`.

### `author_manual`

The requirement asks for content the operator must write manually.

- **What the form asks for**: specific revenue figures (sensitive), specific contract values, customer names where confidentiality applies, content for which no roster exists (unsupported), SWOT body cells (current beta cut), forms the operator opted out of.
- **Source**: operator. Optional `evidence_policy.gathered_evidence` may surface RAG hits to help the operator without filling for them.
- **Hard rule**: requires `author_policy` (see §7).

## 6. Evidence Policy

`EvidencePolicy` defines, per requirement, which evidence categories qualify and how to handle insufficient evidence.

```jsonc
{
  "EvidencePolicy": {
    "type": "object",
    "additionalProperties": false,
    "required": ["acceptable_kinds"],

    "properties": {
      "acceptable_kinds": {
        "type": "array",
        "items": {
          "type": "string",
          "enum": [
            "patents", "papers", "rd_projects", "awards",
            "certifications", "customers", "personnel",
            "financial_records", "performance_metrics",
            "industry_stats", "regulations", "prior_documents"
          ]
        },
        "minItems": 1,
        "description": "Roster / source categories that qualify as evidence for this requirement. Each entry maps to a roster table or a document collection at T4."
      },

      "minimum_rows": {
        "type": "integer",
        "minimum": 0,
        "default": 1,
        "description": "Minimum evidence rows required before T8 generation. Below this, T6 must collapse to author_manual with reason='missing_evidence'."
      },

      "preferred_recency_years": {
        "type": "integer",
        "minimum": 0,
        "description": "If set, T4 prefers rows from the last N years. Soft preference; not a filter."
      },

      "anonymisation": {
        "type": "string",
        "enum": ["none", "redact_names", "redact_numbers", "aggregate_only"],
        "default": "none",
        "description": "How customer / sensitive data must be transformed before reaching the prompt. 'redact_names' replaces specific names with '주요 고객'-style aggregates."
      },

      "gathered_evidence": {
        "type": "array",
        "items": { "$ref": "https://aida.local/schema/content_plan_v0.json#/$defs/EvidenceRef" },
        "default": [],
        "description": "Used in author_manual requirements to pre-load the operator with relevant rows. Empty for evidence_fill (T4 populates evidence at allocation time, not at extraction time)."
      },

      "fallback_on_insufficient": {
        "type": "string",
        "enum": ["author_manual", "skip"],
        "default": "author_manual",
        "description": "What to do when T4 returns fewer than minimum_rows. Default escalates; 'skip' means leave the slot empty without an authoring stub."
      }
    }
  }
}
```

### Required-evidence categories — defaults

T3 should default these requirement labels to the listed `acceptable_kinds`:

| Form-text signal | Default `acceptable_kinds` | Notes |
|---|---|---|
| 보유 특허, 특허 목록, 특허권, IP 보유 현황 | `patents` | Optionally `rd_projects` if the form asks for "관련 R&D 결과 포함". |
| 학술 논문, 논문 발표, 학술지 게재 | `papers` | |
| 수상 이력, 인증 수상, 표창 | `awards`, `certifications` | |
| R&D 실적, 연구개발 이력, 과제 수행 실적 | `rd_projects`, `awards` | Awards adjacent because R&D awards often appear as a row in the same roster. |
| 매출, 영업이익, 재무 실적, 성과 지표 | `financial_records`, `performance_metrics` | Routes to `evidence_fill` only when the operator approves auto-summarisation. Sensitive — see §7. |
| 인증 현황, 인증 보유, 품질·환경 인증 | `certifications` | |
| 주요 고객, 사용처, 납품 사례 | `customers` | Anonymisation policy required (`redact_names` or `aggregate_only`). |
| 산업 통계, 시장 규모, 시장 동향 | `industry_stats`, `regulations` | External; T4 may need a separate retrieval source. |
| 인력 현황, 핵심 인력, 연구원 | `personnel` | Identity-sensitive. |
| 기존 사업계획서 인용, 전년도 결과보고서 | `prior_documents` | Document-chunk retrieval, not roster. |

These defaults are starting points, not rules. T3 may override them when ※ guidance text is explicit (e.g. "※ 최근 3년 이내 출원 특허만 포함" → `patents` with `preferred_recency_years = 3`).

## 7. Author Policy

`AuthorPolicy` is required when `data_classification == "author_manual"`, optional otherwise (acts as an escalation hint).

```jsonc
{
  "AuthorPolicy": {
    "type": "object",
    "additionalProperties": false,
    "required": ["reason"],

    "properties": {
      "reason": {
        "type": "string",
        "enum": [
          "missing_source_data",
          "sensitive_data",
          "unsupported_claim",
          "conflicting_evidence",
          "low_confidence_extraction",
          "operator_opt_out"
        ],
        "description": "Why this requirement escalates to manual authoring. See escalation triggers below."
      },

      "operator_instruction": {
        "type": "string",
        "description": "Concrete instruction shown in the UI for this requirement. Maps directly to AuthorStub.operator_instruction at T6 emission."
      },

      "fallback_from": {
        "type": "string",
        "enum": ["direct_fill", "evidence_fill", "llm_generate"],
        "description": "When set, the requirement was originally classified differently but downgraded to author_manual. Audit trail for T6 / T10."
      },

      "fallback_to_manual": {
        "type": "boolean",
        "default": true,
        "description": "For non-author_manual requirements, whether to escalate to manual on resolution failure. False means 'skip silently'."
      }
    }
  }
}
```

### Escalation triggers (which `reason` to use)

| Situation at T3 / T4 / T6 | Resulting `reason` | Originating classification |
|---|---|---|
| Form requires a roster category with no available source | `missing_source_data` | `evidence_fill` → `author_manual` |
| `evidence_policy.minimum_rows` not met after T4 retrieval | `missing_source_data` | `evidence_fill` → `author_manual` |
| Form requires a fact (revenue, contract value) flagged as sensitive | `sensitive_data` | `direct_fill` or `evidence_fill` → `author_manual` |
| Form requires a claim the LLM would have to invent (no evidence, no roster, no strategy) | `unsupported_claim` | `llm_generate` → `author_manual` |
| Two roster rows contradict each other (e.g. two patents with same number, different dates) | `conflicting_evidence` | `evidence_fill` → `author_manual` |
| T3 confidence below threshold (e.g. < 0.3) and no clear default | `low_confidence_extraction` | any → `author_manual` |
| Operator policy: "do not auto-fill SWOT" / "do not auto-fill 매출" | `operator_opt_out` | any → `author_manual` |

The `fallback_from` field is the audit trail: T10 review can check that the escalation chain is consistent.

## 8. Template Anchor

`TemplateAnchor` mirrors the shape defined in [`V2_GLOBAL_PLAN_SCHEMA.md`](V2_GLOBAL_PLAN_SCHEMA.md) §7. T3 emits the same anchor; T6 propagates it into `BlockSpec`. Both schemas point to the same Stage-1 IR address.

```jsonc
{
  "TemplateAnchor": {
    "type": "object",
    "additionalProperties": false,
    "required": ["unit_id", "kind"],

    "properties": {
      "unit_id": {
        "type": "string",
        "description": "Stage-1 IR id, verbatim (e.g. 'p_21', 'h_20', 'tc_2_7_1'). MUST NOT carry a '#' or ':' suffix; v1 PatchTarget parsing would break (V2_FIELD_FLOW_NOTES.md §6)."
      },
      "kind": {
        "type": "string",
        "enum": ["paragraph", "heading", "table_cell", "table", "section"],
        "description": "Includes 'section' and 'table' kinds in addition to the v1 patch kinds. Section-level requirements anchor on a heading_id without addressing a specific writable element; T6 expands them into per-block requirements at allocation time."
      },
      "table_id":   { "type": "string", "description": "For kind in {'table_cell', 'table'}." },
      "row":        { "type": "integer", "minimum": 0, "description": "For kind=='table_cell' only." },
      "col":        { "type": "integer", "minimum": 0, "description": "For kind=='table_cell' only." },
      "block_index": {
        "type": "integer",
        "minimum": 0,
        "description": "Index into IRTableCell.blocks (Stage-1 0-based document-order index). For kind=='table_cell' only and only when the requirement targets a specific paragraph inside the cell. Absent ⇒ requirement applies to the whole cell; T6 expands into per-block requirements if appropriate."
      },
      "section_id": {
        "type": "string",
        "description": "Stage-3 SectionSpec.heading_id ancestor. ALWAYS set: every requirement lives within some section (or the prologue zone)."
      },
      "zone_id": {
        "type": "string",
        "description": "Stage-3 ZoneSpec.zone_id ancestor. ALWAYS set."
      }
    }
  }
}
```

### How `TemplateAnchor` maps back to v1 structures

- `unit_id`, `kind`, `table_id`, `row`, `col` mirror the v1 IR / `PatchTarget` shape, verified at [`V2_FIELD_FLOW_NOTES.md`](V2_FIELD_FLOW_NOTES.md) §1.
- `block_index` maps to `IRTableCell.blocks[i]["order"]` (`src/ir/converter.py:206-262`) — the deterministic 0-based document-order index. **Never encoded into `unit_id` with `#`** (constraint inherited from `V2_GLOBAL_PLAN_SCHEMA.md` §3 / §7).
- `section_id` maps to `TemplateScaffold.sections[*].heading_id` (`src/pipeline/template_scaffold.py:63-76`).
- `zone_id` maps to `TemplateScaffold.zones[*].zone_id` (`src/pipeline/template_scaffold.py:52-60`).
- `kind == "section"` is a v2 addition that lets T3 emit "this whole section requires R&D evidence" without binding to a specific writable unit. T6 expands such section-level requirements into per-block requirements when allocating.

## 9. Compatibility with Stage 3 and Stage 4

### Compatibility with Stage 3 (Template Scaffold)

`RequirementSpec` is built **after** Stage 3 and reads from it. T3 consumes:

- `TemplateScaffold.sections[*]` → derive `template_anchor.section_id` and `zone_id`; default `requirement_type` from `numbering`/`title` semantics.
- `TemplateScaffold.guidance[*]` → ※ note text supplies `expected_content.summary`, `topic_keywords`, and `constraints.must_include` / `forbidden`. The `target_heading_id` becomes the requirement's section anchor.
- `TemplateScaffold.tables[*].fields[*]` → per-cell `cell_role`, `is_check_only`, `slot_class` snapshot — used to derive `requirement_type` (e.g. `is_check_only=True` → `requirement_type="checklist"`, no spec emitted at all).
- `TemplateScaffold.tables[*].meta.instruction_table_candidate` → tables with this hint contribute zero requirement-driven output (instruction-only); T3 emits `requirement_type="non_fill_target"` or no spec.

**T3 never modifies the scaffold.** Stage 3 baseline (S3-I1 through S3-I8) remains green.

### Compatibility with Stage 4 (WritingSpec)

A v2-evolved Stage 4 (T7 in v2 numbering) gains an **optional** parameter so that current behavior is preserved when no requirement index is supplied. Following the same pattern as the `ContentPlan` integration sketched in [`V2_GLOBAL_PLAN_SCHEMA.md`](V2_GLOBAL_PLAN_SCHEMA.md) §11:

```
build_writing_spec(unit, ctx, scaffold, brief, *, heading_id="",
                   content_plan: ContentPlan | None = None,
                   requirement_index: dict[str, RequirementSpec] | None = None) -> WritingSpec
```

- When both `content_plan` and `requirement_index` are `None`, behavior is byte-identical to v1. Stage 4 baseline tests (S4-I1 through S4-I9) stay green.
- When supplied, T7 uses the requirement to (a) verify or override v1's slot-class-based routing, (b) populate optional new `WritingSpec` fields (`requirement_id`, `data_classification` snapshot), and (c) feed Stage 8 review's future `check_plan_coverage` and `check_evidence_grounding`.

The closed `FILL_MODES` set (`writing_spec.py:47-49`) is **not modified** by this schema. The four `data_classification` values map to the existing five-mode set as follows:

| `data_classification` | v1 `fill_mode` (when `evidence_fill` not added to runtime) | v2 `fill_mode` (when added — operator decision) |
|---|---|---|
| `direct_fill` | `direct_fill` | `direct_fill` |
| `evidence_fill` | `llm_generate` (with extra `## Evidence` prompt block) | `evidence_fill` (sixth mode) |
| `llm_generate` | `llm_generate` | `llm_generate` |
| `author_manual` | `author_manual` | `author_manual` |

`skip` and `template_fill` remain v1-only fill_modes that have no `data_classification` counterpart; T7 keeps emitting them unchanged for cells that don't need a requirement (label cells, check-only cells, summary keyword cells).

## 10. Validation Rules

These rules are partly enforced by JSON-schema constraints and partly by T3 / T6 cross-checks.

1. **Every requirement has a template anchor.** `template_anchor` is required (§4). The anchor's `unit_id` must resolve to a unit in the IR; for `kind == "table_cell"` with `block_index` set, the index must be within `len(IRTableCell.blocks)`.
2. **`evidence_fill` requires an `evidence_policy`.** Schema-level: when `data_classification == "evidence_fill"`, `evidence_policy` is required and `evidence_policy.acceptable_kinds` must be non-empty.
3. **`direct_fill` requires a source key.** Encoded in `expected_content.summary` referencing a brief field or roster key. Planner-side cross-check: every `direct_fill` requirement that T7 consumes must produce a non-empty `BlockSpec.direct_fill.{source, key}` pair.
4. **`llm_generate` must not request factual tables.** Schema-level: `llm_generate` requirements MUST NOT carry `evidence_policy` (forbidden). Cross-check: a requirement whose `expected_content.summary` mentions roster categories (patents, papers, R&D, awards, customers, certifications) and is classified `llm_generate` is a T3 bug — the requirement should be `evidence_fill`.
5. **`author_manual` must carry an `author_policy`.** Schema-level: when `data_classification == "author_manual"`, `author_policy` is required and `author_policy.reason` must be one of the seven enum values.
6. **`requirement_id` must be stable.** T3 must produce the same `requirement_id` across re-runs over the same `(template_id, applicant_id)` pair. Format suggestions in §4 (`req:<unit_id>`, `req:<unit_id>:b<block_index>`) deterministically derive from anchor; alternative schemes are allowed as long as stability holds.
7. **`requirement_id` is unique within an index.** No two `RequirementSpec` entries share the same `requirement_id`.
8. **`anchor.unit_id` must not contain `#` or `:`.** Same constraint as `BlockSpec.template_anchor.unit_id` ([`V2_GLOBAL_PLAN_SCHEMA.md`](V2_GLOBAL_PLAN_SCHEMA.md) §3 / §13). Block-level addressing lives in `block_index`, not in the id.
9. **`acceptable_kinds` is non-empty for evidence policies.** A degenerate `evidence_policy.acceptable_kinds == []` is invalid; T3 should omit the policy entirely instead.
10. **`fallback_from` is consistent with `data_classification`.** When set, it must differ from the current `data_classification` (you can't fall back to yourself). Audit trail invariant.
11. **`confidence ∈ [0, 1]`.** Schema-level. Below the operator's escalation threshold (suggested default `0.3`) automatically triggers `author_policy.reason = "low_confidence_extraction"`; T3 emits this proactively.
12. **`section_id` and `zone_id` always set.** Every requirement, including paragraph- and cell-level ones, must resolve to its section and zone for T10 cross-section repetition checks.

## 11. Open Questions

These gaps are deliberate. Each requires an operator-level decision before the corresponding implementation phase begins.

1. **Rule-based vs LLM-assisted extraction?** The v2 doc says T3 is "LLM-assisted; produces a structured spec" ([`ARCHITECTURE_V2_GLOBAL_PLANNING.md`](ARCHITECTURE_V2_GLOBAL_PLANNING.md) §3). On the MVP fixture, a rule-based prototype (heading-keyword matching + ※ note classification + table-type heuristics) likely covers ~80 % of requirements deterministically. The remaining ~20 % (ambiguous narrative cells, mixed-purpose tables) need LLM judgement. **Open**: do we ship the rule-based path first (Phase 1 of the v2 roadmap) and add the LLM path as a fallback (Phase 5), or build the LLM path immediately with rule-based pre-filtering?
2. **Where is the requirement index cached?** Same question as `ContentPlan` caching ([`V2_GLOBAL_PLAN_SCHEMA.md`](V2_GLOBAL_PLAN_SCHEMA.md) §14 Q1): in-memory on the editor, persisted to `data/<collection_name>/requirement_index.json`, or sidecar in the debug bundle only. Versioning implication: requirement-index lifetime depends on `(template_id)` only (it's brief-independent and applicant-independent), so caching can outlive a single draft run.
3. **How to version requirement schemas?** When the schema in this doc evolves (e.g. adds `acceptable_kinds` values), in-flight requirement indices serialised under an old schema may become unreadable. Options: (a) include `schema_version: "v0"` at the top level of every emitted index, with a compat-shim per minor revision; (b) re-extract on every load (simpler, costs LLM calls if T3 is LLM-assisted). **Open.**
4. **How much table semantics should T3 infer?** `TableSpec.table_type ∈ {summary_table, swot_table, data_table, small_table}` (Stage 3 baseline) is coarse. A 5×10 `data_table` could be 매출 추이, 인력 현황, 특허 목록 — each has very different requirement semantics. T3 either reads cell labels heuristically (rule-based) or asks the LLM to classify the table's purpose (more accurate, costs a call). **Open**: how deep into the table content should T3 read?
5. **How to handle ambiguous cells?** The MVP fixture has cells like `tc_2_7_1` (6 instructional blocks alternating ○/− ) that are simultaneously a narrative requirement (1차/2차연도 목표) and a multi-block layout. Should T3 emit one section-level requirement and let T6 decompose, or six per-block requirements directly? Trade-off: section-level keeps the index small but forces T6 to do the layout reasoning; per-block makes T3 expensive but pre-decomposes for T6. **Open.**
6. **Should `requirement_type` and `data_classification` be merged?** They are tightly coupled today (the table in §5 maps each requirement_type to exactly one data_classification). The redundancy is intentional — `requirement_type` describes what the form *expects*, `data_classification` describes *how we'll fulfil it*. They diverge only when escalation kicks in (an `evidence_summary` requirement falling back to `author_manual`). **Open**: keep both, or collapse to one?
7. **Operator overrides at extraction time?** Should the operator be able to mark a requirement as "always manual" (e.g. all 매출 cells) at T3 emission time, separate from per-run ContentPlan overrides? Affects how the index integrates with operator-policy state.
8. **Confidence calibration?** `confidence ∈ [0, 1]` is a number with no defined meaning today. Do we calibrate against extractor self-evaluation, downstream T10 success rate, operator acceptance rate, or some combination? **Open.**

## 12. Non-Goals

Explicit statements of what this document does **not** introduce:

- **No implementation.** No Python module, no extractor function, no test file, no CLI tool.
- **No Stage 3 changes.** `src/pipeline/template_scaffold.py` is untouched. `TemplateScaffold`, `ZoneSpec`, `SectionSpec`, `GuidanceNote`, `TableSpec`, `TableFieldSpec` shapes are unchanged. Stage 3 baseline (S3-I1 through S3-I8) stays green.
- **No Stage 4 changes.** `src/pipeline/writing_spec.py` is untouched. The closed `FILL_MODES` frozenset is unmodified. Stage 4 baseline (S4-I1 through S4-I9) stays green.
- **No prompt changes.** `src/pipeline/prompt_builder.py` is untouched. Stage 5 baseline (S5-I1 through S5-I10) is preserved.
- **No LLM generation.** This document describes T3 as LLM-assisted but does not commit to an LLM call shape, prompt template, or backend. The rule-based vs LLM-assisted decision (§11 Q1) is deferred.
- **No GPU required.** The rule-based prototype path (whichever Phase introduces it) is CPU-only.
- **No tests added.** Schema validation, requirement-emission tests, and round-trip tests are deferred to a later task that may add `tests/test_requirement_spec_schema.py` if the operator approves.
- **No CLAUDE.md guardrails added.** Like `V2_GLOBAL_PLAN_SCHEMA.md`, this is a draft schema, not a frozen baseline. A "Stage T3 baseline" rule is premature.

The full v2 implementation roadmap (Phases 1-5) lives in [`ARCHITECTURE_V2_GLOBAL_PLANNING.md`](ARCHITECTURE_V2_GLOBAL_PLANNING.md) §9. This document describes the contract that T3 emits; it does not describe how to build T3.

---

## Cross-references

- [`ARCHITECTURE.md`](ARCHITECTURE.md) — current Stage 1-9 architecture (canonical for shipped behavior).
- [`ARCHITECTURE_V2_GLOBAL_PLANNING.md`](ARCHITECTURE_V2_GLOBAL_PLANNING.md) — v2 11-stage architecture; T3 is described in §3.
- [`V2_FIELD_FLOW_NOTES.md`](V2_FIELD_FLOW_NOTES.md) — verified field flow across Stages 1-9; defines what T3 may read from Stage 1-3 without mutating.
- [`V2_GLOBAL_PLAN_SCHEMA.md`](V2_GLOBAL_PLAN_SCHEMA.md) — the consumer; `BlockSpec.requirement_id` references this schema's `requirement_id`.
- [`STAGE3_SCAFFOLD_BASELINE.md`](STAGE3_SCAFFOLD_BASELINE.md) — `TemplateScaffold` shape T3 reads from; pinned invariants T3 must not break.
- [`STAGE4_WRITING_SPEC_BASELINE.md`](STAGE4_WRITING_SPEC_BASELINE.md) — `WritingSpec` shape and `FILL_MODES` taxonomy; T3 → T7 evolution must preserve baselines.
