# AIDA v2 Global Plan Schema

> **Status**: design document. Proposes the JSON schema for the v2
> `ContentPlan` artifact emitted by the future T6 Global Content Plan
> stage. **No implementation, no code, no schema validator.** Companion
> to:
> - [`ARCHITECTURE_V2_GLOBAL_PLANNING.md`](ARCHITECTURE_V2_GLOBAL_PLANNING.md) — the v2 11-stage architecture and roadmap.
> - [`V2_FIELD_FLOW_NOTES.md`](V2_FIELD_FLOW_NOTES.md) — the v1 field-flow register (verified field survival across Stages 1-9).
>
> Stage 1-9 v1 baselines remain authoritative for currently-shipped behavior.

---

## 1. Purpose

The v2 Global Content Plan exists because the v1 slot-first design has documented architectural ceilings that cannot be lifted at any single Stage 1-9 layer:

1. **Planning before generation**. v1 has no per-form plan up front — sibling differentiation is local (Section Storyboard at Stage 5) and reactive (`accepted_sibling_values` history at Stage 8). The four sibling-repetition rejections on the MVP fixture are true positives that no Stage 8 threshold tweak can prevent ([`STAGE8_REVIEW_BASELINE.md`](STAGE8_REVIEW_BASELINE.md), "Confirmed finding" section). A pre-generation plan that allocates topics across the entire form is the only structural fix.
2. **Preventing factual hallucination**. v1's `direct_fill` covers identity facts only (organization name, product name). Patents, papers, R&D records, awards, revenue, customer lists currently land in either `llm_generate` (fabrication risk) or `author_manual` (manual bottleneck). A plan-time decision per requirement — backed by a structured roster or evidence pool — is the only way to route facts away from the LLM.
3. **Preserving structure**. v1's `Patch.value` carries `text` or `lines` only — no per-block `paraPrIDRef`/`styleIDRef` channel ([`V2_FIELD_FLOW_NOTES.md`](V2_FIELD_FLOW_NOTES.md) §3, §4; pinned by S9-I5/S9-I6). A plan that reasons per-block at allocation time is the prerequisite for a future block-level patch contract.
4. **Coordinating sections globally**. v1's storyboard has no view of zones beyond the current parent. Cross-section duplication that the model cannot resolve from local context (e.g. "year-1 child" vs "year-2 child" producing identical prompts — S5-I10) requires a top-down topic allocation.

The plan is therefore **a pre-generation artifact**, akin to the Stage-3 scaffold and the Stage-2 brief — built once, then consumed by every later stage that needs allocation context.

## 2. Position in v2 Pipeline

```
T1 Template Parsing               (HWPX → IR)              [unchanged from L1]
   │
   ▼
T2 Structure Modeling             (IR → scaffold)          [evolved from L2 + L3]
   │
   ▼
T3 Requirement Extraction         (form → RequirementSpec)  [NEW, sidecar]
   │
   ▼
T4 Knowledge Retrieval / RAG      (rosters + prior docs    [NEW]
   │                                + external) → EvidencePool
   ▼
T5 Proposal Strategy              (LLM-assisted, RAG-     [NEW]
   │                                grounded structured spec)
   ▼
   ┌──────────────────────────────────────────────────────────────┐
   │ T6 Global Content Plan         (this schema's output)       │
   │     INPUT:  IR + scaffold + brief + requirement_index +     │
   │             evidence_pool + proposal_strategy               │
   │     OUTPUT: ContentPlan = list[BlockSpec]                   │
   │     Sidecar: does NOT mutate IR / scaffold / brief.         │
   └──────────────────────────────────────────────────────────────┘
   │
   ▼
T7 Content Allocation              (per-block fill mode)    [evolved from L4]
   │   ContentPlan + WritingSpec → augmented WritingSpec
   ▼
T8 Block-Level Generation          (per-block prompt)        [evolved from L5+L6]
   │   ContentPlan.blocks[i].llm_directive → prompt blocks
   ▼
T9 Normalization                  (per block)               [unchanged from L7]
   ▼
T10 Review                         (per block + cross-block) [evolved from L8]
   │   adds plan-coverage + evidence-grounding checks
   ▼
T11 Reconstruction                 (per accepted patch)      [evolved from L9]
       Patch with optional block_index → write per-block paraPr faithfully
```

The plan flows **forward only**: T6 produces it; T7-T11 consume read-only views. The plan does not loop back; mid-stream re-plans are explicitly out of scope for this schema.

## 3. Design Constraints

These constraints are non-negotiable for this schema:

1. **Stage 1-9 v1 baselines remain locked.** Per-stage tests (`tests/test_stage{1..9}_*_baseline.py`) must continue to pass when no plan is supplied. A `ContentPlan` is *optional* input to v2-evolved stages.
2. **`ContentPlan` is sidecar data.** It does not mutate the IR (Stage 1 invariant), the `TemplateScaffold` (Stage 3 invariant), the `ProjectBrief`, or the existing `WritingSpec` shape beyond additive optional fields.
3. **Stage 6 remains pure transport.** The plan never reaches `_llm.stream`. It influences the messages built by Stage 5 only via additive prompt blocks. Stage 6 baseline S6-I7 (messages reaching `_llm.stream` byte-equal to Stage 5 output) is preserved.
4. **No factual data is generated by the LLM.** Roster-backed facts (patents, R&D records, papers, awards, revenue, customer lists, certifications) flow exclusively through `direct_fill` (one row, one value) or `evidence_fill` (LLM summarises only the supplied evidence rows; refuses if evidence is insufficient). `llm_generate` may not produce factual claims that are not already in the strategy or supplied evidence.
5. **Structure mappings must round-trip to reconstruction.** Every `BlockSpec` must carry a `template_anchor` resolvable to an exact IR address (`unit_id` + optional `block_index` for cell paragraphs). T11 must be able to write the patch using only the anchor.
6. **No `tc_<...>#<n>` suffix in `unit_id`.** v1's `_child_index_from_id` (`src/doc_engine/hwpx_adapter.py:103-110`) and `_apply_cell` (`src/doc_engine/hwpx_adapter.py:189-200`) split `unit_id` on `_` and call `int(parts[N])`. A `#` suffix would land on `parts[3]` for cells (`tc_2_7_1#0` → `parts[3] = "1#0"`) and raise `ValueError`. **Block-level addressing must therefore live in a separate field** (`TemplateAnchor.block_index`), not in the `unit_id` string. This is the single most important contract constraint.

## 4. Field Classification Model

The plan emits exactly **four content categories** per block. `skip` is not a category — the absence of a `BlockSpec` for a given anchor is the skip signal.

### 4.1 `direct_fill`

A specific structured-source field maps to this slot. **No LLM call.**

- **Can do**: read from `ProjectBrief` (Stage L2 brief) or from an applicant roster row identified by a structured key (e.g. `roster.company.legal_name`).
- **Cannot do**: invoke the LLM, fall back to free-text, or invent a value when the source key is absent. When the source resolves to empty, the plan must fall back to `author_manual` if `fallback_to_author_manual=true`, otherwise the block resolves to no patch (the slot stays at its original template content).

### 4.2 `evidence_fill`

Roster-backed narrative summary. **LLM is called, but only with the supplied evidence rows.**

- **Can do**: ask the LLM to summarise the supplied `evidence_refs` rows — and only those rows — in Korean prose suitable for the section.
- **Cannot do**: produce factual claims that are not present in `evidence_refs`. The prompt MUST instruct the model to refuse (return a `skip` response) when evidence is insufficient. T10 review enforces grounding via `check_evidence_grounding` (a future check); claims not resolving to a row trigger rejection.
- **Hard rule**: an `evidence_fill` block with empty `evidence_refs` is invalid. T7 must downgrade such blocks to `author_manual` at allocation time.

### 4.3 `llm_generate`

Strategy/narrative content with creative latitude. **LLM is called.**

- **Can do**: produce overview, expected effects, narrative framing, transitions, year-N milestones, risk mitigations — grounded in the `ProposalStrategy` (T5 output) and the section's `requirement_id`.
- **Cannot do**: assert factual data that is not in the strategy or evidence. The prompt may reference `LlmDirective.must_include` topics, but those topics must not be roster-backed factual claims (those route through `evidence_fill`).
- **Soft rule**: T10's `check_plan_coverage` (a future check) verifies the output addresses the `LlmDirective.topic`; outputs that drift to unrelated content are flagged.

### 4.4 `author_manual`

The operator writes content manually. **No LLM call. No data assumed.**

- **Can do**: emit an authoring stub (`AuthorStub`) that surfaces the form's expectation, gathered evidence (so the operator does not have to re-search), and the section's role.
- **Cannot do**: produce a draft. The block becomes a UI prompt, not a patch.
- **Use cases**: sensitive data (specific revenue, contract values, customer names where confidentiality applies); unsupported data (form requires a fact for which no roster exists); out-of-scope data (form requires content the operator has explicitly opted out of automating).

## 5. Top-Level Schema

```jsonc
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "$id": "https://aida.local/schema/content_plan_v0.json",
  "title": "ContentPlan",
  "type": "object",
  "additionalProperties": false,
  "required": ["plan_id", "template_id", "blocks"],

  "properties": {
    "plan_id": {
      "type": "string",
      "description": "Stable across re-runs of T6 on the same (template, applicant, strategy) tuple. Used by T11 audit and T10 plan-coverage checks."
    },
    "template_id": {
      "type": "string",
      "description": "Hash (e.g. SHA-256) of the original HWPX bytes. Ties the plan to a specific form revision; re-uploading a modified template invalidates older plans."
    },
    "applicant_id": {
      "type": "string",
      "description": "Identity of the applicant roster set + brief used. Optional — absent when the plan is built from brief alone with no roster."
    },

    "strategy_summary": {
      "$ref": "#/$defs/StrategySummary",
      "description": "Compact reference to the ProposalStrategy emitted by T5. Full strategy lives elsewhere; this is a stable handle plus denormalised top-level fields T7/T8 may need."
    },

    "requirements": {
      "type": "array",
      "items": { "$ref": "#/$defs/RequirementRef" },
      "description": "Read-only view of the RequirementSpec entries (T3 output) referenced by this plan. Allows the plan to be self-contained for audit without re-reading the requirement-extraction sidecar."
    },

    "evidence_pool_refs": {
      "type": "array",
      "items": { "type": "string" },
      "description": "List of `evidence_id`s from the EvidencePool (T4 output) consumed by this plan. Used by T10 grounding checks to scope the universe of acceptable citations.",
      "default": []
    },

    "blocks": {
      "type": "array",
      "items": { "$ref": "#/$defs/BlockSpec" },
      "description": "Per-output-element plan. One BlockSpec per atomic writable unit. Order is informational; T8 generation order may differ if `BlockSpec.depends_on` defines a topo order."
    }
  },

  "$defs": {
    "StrategySummary": {
      "type": "object",
      "required": ["strategy_id"],
      "properties": {
        "strategy_id":  { "type": "string" },
        "core_thesis":  { "type": "string", "maxLength": 200 },
        "milestones":   { "type": "array", "items": { "type": "string" } }
      }
    },
    "RequirementRef": {
      "type": "object",
      "required": ["requirement_id"],
      "properties": {
        "requirement_id": { "type": "string" },
        "section_id":     { "type": "string", "description": "Stage-3 SectionSpec.heading_id ancestor." },
        "kind":           { "type": "string", "enum": ["fact", "narrative", "evidence_summary", "checklist", "manual_only"] },
        "expected_evidence_kinds": { "type": "array", "items": { "type": "string" } }
      }
    }
  }
}
```

(`BlockSpec`, `TemplateAnchor`, `EvidenceRef`, `LlmDirective`, `AuthorStub`, `DirectFillSource` are defined in §6-§10.)

## 6. BlockSpec Schema

```jsonc
{
  "BlockSpec": {
    "type": "object",
    "additionalProperties": false,
    "required": ["block_id", "template_anchor", "requirement_id", "category"],

    "properties": {
      "block_id": {
        "type": "string",
        "description": "Stable address. Format: '<unit_id>' for paragraphs/headings, '<cell_unit_id>:b<block_index>' for cell sub-blocks (e.g. 'tc_2_7_1:b0'). The colon-form is INTERNAL to the plan — it is NOT routed through Patch.target.unit_id (see §3 constraint and §12)."
      },

      "template_anchor": {
        "$ref": "#/$defs/TemplateAnchor",
        "description": "Maps the block back to its Stage-1 IR / Stage-3 scaffold position. T11 reads this to find the target XML element."
      },

      "requirement_id": {
        "type": "string",
        "description": "FK to a RequirementSpec emitted by T3."
      },

      "category": {
        "type": "string",
        "enum": ["direct_fill", "evidence_fill", "llm_generate", "author_manual"],
        "description": "T7 content-category. SKIP is not a category — it's the absence of a BlockSpec for an anchor."
      },

      "direct_fill":   { "$ref": "#/$defs/DirectFillSource",
                         "description": "Required when category == 'direct_fill'. Forbidden otherwise." },

      "evidence_refs": {
        "type": "array",
        "items": { "$ref": "#/$defs/EvidenceRef" },
        "description": "Required (and non-empty) when category == 'evidence_fill'. Forbidden for direct_fill / llm_generate. Optional for author_manual (gathered evidence shown to the operator).",
        "default": []
      },

      "llm_directive": { "$ref": "#/$defs/LlmDirective",
                         "description": "Required when category == 'llm_generate'. Forbidden otherwise." },

      "author_stub":   { "$ref": "#/$defs/AuthorStub",
                         "description": "Required when category == 'author_manual'. Forbidden otherwise." },

      "requires_author_review": {
        "type": "boolean",
        "default": false,
        "description": "Set by the planner when the block is risky even if not strictly author_manual. T11 may write the patch but flag it visually in the preview."
      },

      "confidence": {
        "type": "number",
        "minimum": 0.0,
        "maximum": 1.0,
        "description": "Planner-side confidence. NOT used by T10 to reject; threshold-based escalation to author_review may apply."
      },

      "depends_on": {
        "type": "array",
        "items": {
          "type": "string",
          "description": "block_id of another block this one references. Lets T8 schedule generation in topo order so siblings see prior-accepted plans, not just prior-accepted text."
        },
        "default": []
      }
    },

    "allOf": [
      { "if": { "properties": { "category": { "const": "direct_fill" } } },
        "then": { "required": ["direct_fill"],
                  "not": { "anyOf": [ { "required": ["llm_directive"] },
                                       { "required": ["author_stub"] } ] } } },

      { "if": { "properties": { "category": { "const": "evidence_fill" } } },
        "then": { "required": ["evidence_refs"],
                  "minProperties_evidence_refs": 1,
                  "not": { "anyOf": [ { "required": ["direct_fill"] },
                                       { "required": ["llm_directive"] },
                                       { "required": ["author_stub"] } ] } } },

      { "if": { "properties": { "category": { "const": "llm_generate" } } },
        "then": { "required": ["llm_directive"],
                  "not": { "anyOf": [ { "required": ["direct_fill"] },
                                       { "required": ["author_stub"] } ] } } },

      { "if": { "properties": { "category": { "const": "author_manual" } } },
        "then": { "required": ["author_stub"],
                  "not": { "anyOf": [ { "required": ["direct_fill"] },
                                       { "required": ["llm_directive"] } ] } } }
    ]
  }
}
```

**Important constraints embedded above** (also re-stated in §13 Validation Rules):

- `block_index` is a separate field on `TemplateAnchor` (§7), **never encoded into `unit_id` with a `#` suffix**.
- `evidence_fill` requires non-empty `evidence_refs` — invalid if empty.
- `llm_generate` must not contain factual evidence (`evidence_refs` is forbidden for this category).
- `author_manual` allows missing evidence and supports sensitive/unsupported data via `AuthorStub`.

## 7. TemplateAnchor Schema

`TemplateAnchor` maps each block back to a Stage-1 IR address. It is the contract that lets T11 reconstruction find the target XML element without consulting the plan's internal `block_id` format.

```jsonc
{
  "TemplateAnchor": {
    "type": "object",
    "additionalProperties": false,
    "required": ["unit_id", "kind"],

    "properties": {
      "unit_id": {
        "type": "string",
        "description": "Stage-1 IR id, verbatim (e.g. 'p_21', 'h_20', 'tc_2_7_1'). MUST NOT carry a '#' suffix; v1 PatchTarget parsing would break."
      },

      "kind": {
        "type": "string",
        "enum": ["paragraph", "heading", "table_cell"]
      },

      "table_id": { "type": "string", "description": "For kind=='table_cell' only. Mirrors IRTableCell.table_id." },
      "row":      { "type": "integer", "minimum": 0, "description": "For kind=='table_cell' only." },
      "col":      { "type": "integer", "minimum": 0, "description": "For kind=='table_cell' only." },

      "block_index": {
        "type": "integer",
        "minimum": 0,
        "description": "Index into IRTableCell.blocks (Stage-1 0-based document-order index). For kind=='table_cell' only. Absent or 0 for single-paragraph cells. Matches IRTableCell.blocks[i]['order']."
      },

      "section_id": {
        "type": "string",
        "description": "Stage-3 SectionSpec.heading_id ancestor (the nearest enclosing section heading). Used by T10 cross-section repetition checks."
      },
      "zone_id":    {
        "type": "string",
        "description": "Stage-3 ZoneSpec.zone_id ancestor. Used by T10 zone-level repetition checks."
      }
    }
  }
}
```

### Mapping back to v1 structures

- `unit_id` matches `IRParagraph.id` / `IRHeading.id` / `IRTableCell.id` — verified at [`V2_FIELD_FLOW_NOTES.md`](V2_FIELD_FLOW_NOTES.md) §1.
- `kind` matches v1 dispatch in `HwpxEngineAdapter.apply` (`src/doc_engine/hwpx_adapter.py:55-72`).
- `table_id`, `row`, `col` mirror `IRTableCell.{table_id, row, col}` and v1 `PatchTarget.{table_id, row, col}` (`src/pipeline/patch_contract.py:42-45`).
- `block_index` is **new** — points into `IRTableCell.blocks` (built by `_cell_blocks` at `src/ir/converter.py:206-262`). Its `order` field is the same value. Today's v1 reconstruction does NOT consume this; v2 T11 (Phase 4 of the migration roadmap) introduces an additive `Patch.target.block_index` field to plumb it through.
- `section_id` matches `TemplateScaffold.sections[*].heading_id` (`src/pipeline/template_scaffold.py:63-76`).
- `zone_id` matches `TemplateScaffold.zones[*].zone_id` (`src/pipeline/template_scaffold.py:52-60`).

## 8. EvidenceRef Schema

`EvidenceRef` is a citation to one row in the EvidencePool (T4 output). Required for `evidence_fill` blocks; optional for `author_manual`'s gathered-evidence list.

```jsonc
{
  "EvidenceRef": {
    "type": "object",
    "additionalProperties": false,
    "required": ["evidence_id", "source_kind"],

    "properties": {
      "evidence_id": {
        "type": "string",
        "description": "Stable id within the EvidencePool. Resolves to a full EvidenceItem (text, source, raw row data) at T8 prompt-build time."
      },
      "source_kind": {
        "type": "string",
        "enum": ["roster_row", "document_chunk", "external"],
        "description": "roster_row: structured DB/CSV row (patents, papers, R&D projects). document_chunk: vector-retrieved prose from a prior applicant document. external: third-party feed (industry stats, regulation text)."
      },
      "source_table": {
        "type": "string",
        "description": "For roster_row: the table name (e.g. 'patents', 'papers', 'rd_projects'). For document_chunk: a logical document collection id. For external: the external feed id."
      },
      "row_id": {
        "type": "string",
        "description": "Primary key in source_table for roster_row. Empty for document_chunk / external."
      },
      "document_id": {
        "type": "string",
        "description": "For document_chunk: the source document id (e.g. a prior 사업계획서 hash). Empty otherwise."
      },
      "snippet": {
        "type": "string",
        "description": "Short excerpt for the prompt (≤ ~300 chars). The full row stays in the EvidencePool to avoid prompt-bloat."
      },
      "relevance": {
        "type": "number",
        "minimum": 0.0,
        "maximum": 1.0,
        "description": "Retrieval-side score (RAG similarity, structured-match score, etc.). T8 may use this to prioritise within the prompt."
      },
      "confidence": {
        "type": "number",
        "minimum": 0.0,
        "maximum": 1.0,
        "description": "Planner-side confidence the evidence actually answers the requirement. Distinct from `relevance` — relevance is structural similarity; confidence is plan-level fitness."
      }
    }
  }
}
```

## 9. LlmDirective Schema

`LlmDirective` encodes per-block generation guidance for `llm_generate` blocks. Flows into T8's prompt builder as a new optional `## Plan` block.

```jsonc
{
  "LlmDirective": {
    "type": "object",
    "additionalProperties": false,
    "required": ["topic"],

    "properties": {
      "topic": {
        "type": "string",
        "description": "The specific sub-topic this block covers, distinct from sibling blocks' topics. The planner-side resolution of 'what makes this slot different from its siblings'."
      },
      "role_in_plan": {
        "type": "string",
        "description": "How this block fits the proposal narrative spine. E.g. 'opening framing', 'year-1 milestone summary', 'risk mitigation closing', 'sub-aspect 2 of 3'."
      },
      "must_include": {
        "type": "array",
        "items": { "type": "string" },
        "default": [],
        "description": "Topics, themes, or named concepts that MUST appear in the output. Not factual data — those flow through evidence_refs."
      },
      "forbidden": {
        "type": "array",
        "items": { "type": "string" },
        "default": [],
        "description": "Tokens/phrases the model must not emit. Stage 8 already supports a `forbidden` channel via SectionPlan; this surfaces it at planning time."
      },
      "length_policy": {
        "type": "string",
        "enum": ["short", "medium", "long", "auto"],
        "default": "auto",
        "description": "Coarse hint to T8 prompt builder. Final length cap remains FIELD_TYPE_MAX_CHARS at Stage 8."
      },
      "tone": {
        "type": "string",
        "description": "E.g. '정중한 사업계획서 어조', '간결하고 객관적'. Free-form."
      },
      "sibling_strategy": {
        "type": "string",
        "enum": ["primary", "secondary", "tertiary", "supplementary", "year_1_scope", "year_2_scope", "year_3_scope", "general"],
        "description": "Mirrors v1 SectionRole naming so T7 can reuse the existing storyboard role plumbing."
      },
      "global_avoid_repetition_notes": {
        "type": "array",
        "items": {
          "type": "object",
          "required": ["block_id", "reason"],
          "properties": {
            "block_id": { "type": "string", "description": "Other block_id that already covers a related topic." },
            "reason":   { "type": "string", "description": "Short explanation, e.g. 'covers product overview — do not restate'." }
          }
        },
        "default": [],
        "description": "Explicit cross-block coordination. Replaces v1's reactive `accepted_sibling_values` history with an up-front plan."
      }
    }
  }
}
```

## 10. AuthorStub Schema

`AuthorStub` describes a slot the operator must fill manually. T11 emits the stub to the UI; no patch is produced for the underlying anchor unless the operator submits one.

```jsonc
{
  "AuthorStub": {
    "type": "object",
    "additionalProperties": false,
    "required": ["reason"],

    "properties": {
      "reason": {
        "type": "string",
        "enum": ["sensitive", "unsupported", "out_of_scope", "missing_evidence"],
        "description": "Why this block is manual:\n - sensitive: revenue, contract values, confidential customer lists\n - unsupported: form expects a fact for which no roster exists\n - out_of_scope: operator opted out of automating this section\n - missing_evidence: would have been evidence_fill, but the EvidencePool returned zero rows"
      },
      "form_expectation": {
        "type": "string",
        "description": "What the form's instruction text asks for, paraphrased into operator-facing prose. Drawn from Stage-3 GuidanceNote text and surrounding heading semantics."
      },
      "gathered_evidence": {
        "type": "array",
        "items": { "$ref": "#/$defs/EvidenceRef" },
        "default": [],
        "description": "Even when the LLM cannot fill, evidence may have been gathered. Surface it to the operator so they don't search again."
      },
      "operator_instruction": {
        "type": "string",
        "description": "Concrete instruction shown in the UI. E.g. '이 셀에 직접 매출 수치를 입력하세요. 민감 정보 정책으로 자동 작성을 건너뜁니다.'"
      }
    }
  }
}
```

## 11. Compatibility with Current Stage 4

The current Stage 4 (`src/pipeline/writing_spec.py:261-268`) signature is:

```
build_writing_spec(unit, ctx, scaffold, brief, *, heading_id="") -> WritingSpec
```

A v2-evolved Stage 4 (T7 in the v2 numbering) gains an **optional** parameter:

```
build_writing_spec(unit, ctx, scaffold, brief, *, heading_id="",
                   content_plan: ContentPlan | None = None) -> WritingSpec
```

- When `content_plan is None`, behavior is byte-identical to v1. Stage 4 baseline tests (S4-I1 through S4-I9, 40 tests) stay green unchanged.
- When `content_plan is not None`, T7 looks up `content_plan.blocks[i]` matching the unit (`block_id` derived from `unit.id`). The matched `BlockSpec.category` overrides the v1 routing decision **only** when:
  - `category == "evidence_fill"` (a new category not in v1's closed set; requires an explicit operator-level decision to expand `FILL_MODES`); or
  - the v1 routing would have produced `llm_generate` and the plan steers toward a more specific category.
- The output `WritingSpec` gains optional fields populated from the plan:
  - `block_id: str` (from `BlockSpec.block_id`)
  - `requirement_id: str` (from `BlockSpec.requirement_id`)
  - `evidence_refs: tuple[str, ...]` (from `BlockSpec.evidence_refs[*].evidence_id`)
  - `plan_topic: str` (from `BlockSpec.llm_directive.topic` if present)

Adding fields with default values keeps the dataclass backwards-compatible; pinned histograms in S4-I2 stay valid because the *count* of writing specs and the *distribution* of the v1 five-mode set are preserved when the plan does not promote any block to `evidence_fill`.

The closed `FILL_MODES` set ([`STAGE4_WRITING_SPEC_BASELINE.md`](STAGE4_WRITING_SPEC_BASELINE.md), "Fill modes (5 values — closed taxonomy)") is **not** modified by this schema. Adding `evidence_fill` to the runtime `FILL_MODES` is a separate operator-level decision (Phase 3 of the v2 roadmap), not implied by this design document.

## 12. Reconstruction Implications

Today's v1 patch contract (`src/pipeline/patch_contract.py:48-53`):

```python
@dataclass(frozen=True)
class PatchValue:
    text: str = ""
    lines: tuple[str, ...] = ()
```

There is no `blocks` channel, no per-block `paraPrIDRef` override, no `block_index` on `PatchTarget`. Verified at [`V2_FIELD_FLOW_NOTES.md`](V2_FIELD_FLOW_NOTES.md) §3, §4, §6 and pinned by Stage 9 baseline S9-I5/S9-I6.

### What this schema prepares for (but does not implement)

The plan emits per-block payloads (`BlockSpec` per `<hp:p>` in a multi-paragraph cell). For T11 to consume them faithfully, the v1 patch contract must grow **two additive fields** in a future (Phase 4) change:

```python
class PatchTarget:
    # existing:
    unit_id: str
    kind: str
    table_id: str
    row: int
    col: int
    # NEW (additive, default -1):
    block_index: int = -1   # -1 ⇒ "whole cell, legacy behavior"

class PatchValue:
    # existing:
    text: str
    lines: tuple[str, ...]
    # NEW (additive, default empty tuple):
    blocks: tuple[BlockValue, ...] = ()   # () ⇒ "fall back to text/lines, legacy behavior"
```

`BlockValue` would carry per-block content + optional style overrides. Adding it is a deliberate operator-level decision; this schema document does not specify the `BlockValue` shape (it belongs in a future Patch contract revision doc).

### Why this schema is forward-compatible without forcing the change

- `TemplateAnchor.block_index` is the source-of-truth in the plan.
- v1 T11 (today's `_apply_cell`) ignores `block_index` and writes positionally. For multi-paragraph cells, the plan emits one `BlockSpec` per cell-block; T7 collapses them into a single `lines: tuple[str, ...]` (in `block_index` order) for the v1-shaped `Patch`. Cell layout is preserved by today's `set_cell_text_blocks` logic (Stage 9 baseline S9-I3/S9-I4).
- A future v2 T11 reads `BlockSpec` per anchor and emits the additive `Patch.target.block_index` + `Patch.value.blocks` fields. Legacy paths stay unchanged.

The schema therefore **does not** require Stage 9 to change today. It aligns the data shape so the change can land without re-designing the plan.

## 13. Validation Rules

These rules are enforced by JSON-schema constraints (§5, §6) and supplemented by planner-side invariants. They define what makes a `ContentPlan` well-formed.

1. **Category-required fields** (enforced by `allOf` in §6):
   - `direct_fill` → requires `direct_fill`; forbids `llm_directive`, `author_stub`.
   - `evidence_fill` → requires `evidence_refs`; forbids `direct_fill`, `llm_directive`, `author_stub`.
   - `llm_generate` → requires `llm_directive`; forbids `direct_fill`, `author_stub`.
   - `author_manual` → requires `author_stub`; forbids `direct_fill`, `llm_directive`.

2. **`evidence_fill` cannot have empty `evidence_refs`.** Planner-side check: `len(block.evidence_refs) >= 1`. T7 must downgrade empty-evidence blocks to `author_manual` with `reason="missing_evidence"` before emission.

3. **`direct_fill` must resolve to `source` + `key`.** A `DirectFillSource` with empty `source` or empty `key` is invalid. Planner-side check.

4. **`llm_generate` must not own factual table data.** Planner-side rule: a `BlockSpec` whose `requirement_id` resolves to a `RequirementRef` with `kind == "fact"` or `kind == "evidence_summary"` MUST NOT have `category == "llm_generate"`. T7 must raise an allocation error if this combination appears.

5. **`author_manual` is allowed for sensitive / missing data.** No structural restriction on `requirement_id.kind` for this category.

6. **Every `BlockSpec` must map to a valid `TemplateAnchor`.** Planner-side check: `template_anchor.unit_id` must match a unit in the IR; for `kind=="table_cell"`, `table_id`/`row`/`col` must match the cell's IR fields and `block_index` (when present) must be `0 <= block_index < len(IRTableCell.blocks)`.

7. **`unit_id` must not contain `#` or `:`.** Planner-side check: prevents accidental drift toward suffix-encoded block addresses, which would break v1 PatchTarget parsing (§3 constraint).

8. **`block_id` is unique within the plan.** Planner-side check: no two `BlockSpec` entries share the same `block_id`.

9. **`depends_on` is a DAG.** Planner-side check: no cycles. T8 generation order respects topological order over `depends_on` edges.

10. **`global_avoid_repetition_notes[*].block_id` references resolve.** Every cross-reference must point to another `BlockSpec` in the same plan. Dangling references are a planner bug.

11. **`evidence_pool_refs` is the union of all referenced evidence.** Planner-side check: every `evidence_id` cited by a `BlockSpec.evidence_refs[*]` must appear in the top-level `ContentPlan.evidence_pool_refs` list. Allows T10 to resolve all citations from a single field.

12. **`requires_author_review` does not affect category routing.** A flagged `evidence_fill` block still flows through T8 generation; the flag only changes T11 / preview rendering.

## 14. Open Questions

These are deliberate gaps the schema does not yet resolve. Each requires an operator-level decision before the corresponding implementation phase begins.

1. **Where is `ContentPlan` cached?** Options: (a) attached to the upload's `collection_name` like `IR` and `TemplateScaffold` are today (in-memory dict on `DocumentEditor`); (b) persisted to disk under `data/<collection_name>/content_plan.json` for reproducibility; (c) sidecar in the debug-export bundle only. Persistence implies versioning (template_id + applicant_id + strategy_id triple).

2. **Does the schema live in `docs/` or under `schemas/`?** Today `schemas/` does not exist. If the schema is consumed by a runtime validator, a sibling `schemas/content_plan_v0.json` is the natural home and lets tests pin schema-format compliance via `jsonschema`. If the schema is informational only (this document is the spec), keeping it under `docs/` suffices. Decision deferred until Phase 1 of the v2 roadmap.

3. **How is the applicant roster represented?** No format exists today. Phase 3 of the v2 roadmap mentions "a sidecar `roster.json` next to the HWPX upload" but does not commit to a schema. This document's `EvidenceRef.source_table` + `row_id` shape implies a tabular roster, but the table set (which categories: patents, papers, R&D, customers, …) is undefined. **Out of scope for this schema.**

4. **Does `evidence_fill` become a new `fill_mode` value at runtime, or stay a pre-resolved allocation category?** Two paths:
   - (a) Add `evidence_fill` as the sixth `fill_mode` value at runtime. Forces switch updates at Stage 5 prompt builder (new `## Evidence` block), Stage 7 normalize (probably no change), Stage 8 review (new `check_evidence_grounding`), Stage 9 reconstruction (probably no change). Stage 4 baseline S4-I2 distribution changes.
   - (b) Keep the runtime `FILL_MODES` closed at five values; `evidence_fill` is a planner-only category that T7 collapses into `llm_generate` with the prompt carrying an additional `## Evidence` block. Less invasive; preserves Stage 4 baseline. Costs: T8 prompt and T10 review must distinguish "evidence-grounded llm_generate" from "free llm_generate" via `BlockSpec.category` rather than `fill_mode`.

   This document does not pick. Path (b) is the lower-risk default until live evidence shows it insufficient.

5. **How does T10 review validate evidence grounding?** Sketch: for each accepted `evidence_fill` value, T10 verifies that every factual claim in the value resolves to at least one `evidence_id` in `BlockSpec.evidence_refs`. The implementation question is *what counts as a claim* — exact substring match against `EvidenceItem.text`? Embedding cosine over claim sentences? LLM-judge call (which would require Stage 10 to call the LLM and break the current Stage 8-style verdict-only contract)? **Open.**

6. **Stage 5 storyboard role vs `LlmDirective.sibling_strategy` — which wins when both are present?** v1 storyboard runs at Stage 5 (`section_planner.py`) and produces `SectionRole`. v2 plan supplies `LlmDirective.sibling_strategy`. T7 must decide whether the plan overrides the storyboard or augments it. **Open.**

7. **Does `BlockSpec.depends_on` change generation ORDER, or only generation INPUTS?** If T8 generates in topo order, the storyboard's `sibling_index` may diverge from the actual generation order. If T8 generates in document order but uses dependency edges only to inform "what other blocks will be / were generated", the dependency is informational. **Open.**

8. **Is `ContentPlan` immutable across one draft run, or can T8 amend it?** E.g., if an `evidence_fill` block fails grounding, can T8 escalate it to `author_manual` mid-stream? Today's Stage 8 baseline says reject-and-skip; v2 may want a softer fallback. **Open.**

## 15. Non-Goals

Explicit statements of what this document **does not** introduce:

- **No implementation.** No Python module, no validator, no test file, no CLI tool.
- **No Stage 4 changes.** `src/pipeline/writing_spec.py` is untouched. The `FILL_MODES` frozenset is unmodified. Stage 4 baseline tests stay green.
- **No Stage 5 prompt changes.** `src/pipeline/prompt_builder.py` is untouched. The user-message block order pinned by [`STAGE5_PROMPT_BASELINE.md`](STAGE5_PROMPT_BASELINE.md) S5-I6 / S5-I7 is preserved.
- **No Stage 6 changes.** The transport contract pinned by [`STAGE6_LLM_BASELINE.md`](STAGE6_LLM_BASELINE.md) S6-I1 through S6-I8 is untouched. `_llm.stream(messages)` receives the exact byte-equal output of `build_draft_prompt`.
- **No Stage 9 changes.** The patch contract (`PatchTarget`, `PatchValue`, `EditPatch`) is unchanged in this document. The future additive fields described in §12 are explicitly **proposed for a separate Patch-contract-revision document**, not implied by this schema.
- **No GPU required.** The plan is built without LLM calls in the rule-based prototype phase (Phase 1 of the v2 roadmap). LLM-assisted T3 (Requirement Extraction) and T5 (Proposal Strategy) are out of scope for this schema.
- **No tests added.** Schema validation is deferred to a later task that may add `tests/test_content_plan_schema.py` if the operator approves.
- **No CLAUDE.md guardrails added.** This is a draft schema, not a frozen baseline. Adding a CLAUDE.md "Stage T6 baseline" rule would be premature.

The full v2 implementation roadmap (Phases 1-5) lives in [`ARCHITECTURE_V2_GLOBAL_PLANNING.md`](ARCHITECTURE_V2_GLOBAL_PLANNING.md) §9. This document describes the contract that Phase 1 produces, not the migration path itself.

---

## Cross-references

- [`ARCHITECTURE.md`](ARCHITECTURE.md) — current Stage 1-9 architecture (canonical for shipped behavior).
- [`ARCHITECTURE_V2_GLOBAL_PLANNING.md`](ARCHITECTURE_V2_GLOBAL_PLANNING.md) — v2 11-stage architecture, four data categories, migration roadmap.
- [`V2_FIELD_FLOW_NOTES.md`](V2_FIELD_FLOW_NOTES.md) — verified field flow across Stages 1-9 with `path:line` citations.
- [`STAGE4_WRITING_SPEC_BASELINE.md`](STAGE4_WRITING_SPEC_BASELINE.md) — fill-mode taxonomy and routing-rule order that T7 evolves from.
- [`STAGE5_PROMPT_BASELINE.md`](STAGE5_PROMPT_BASELINE.md) — prompt block composition that T8 extends additively.
- [`STAGE9_RECONSTRUCTION_BASELINE.md`](STAGE9_RECONSTRUCTION_BASELINE.md) — patch contract limitations (S9-I5, S9-I6) that motivate the future block-level additions in §12.
