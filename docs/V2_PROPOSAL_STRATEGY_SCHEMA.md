# AIDA v2 Proposal Strategy Schema

> **Status**: design document. Proposes the JSON schema for the v2
> `ProposalStrategy` artifact emitted by the future T5 Proposal Strategy
> stage. **No implementation, no code, no LLM call shape.** Companion to:
> - [`ARCHITECTURE_V2_GLOBAL_PLANNING.md`](ARCHITECTURE_V2_GLOBAL_PLANNING.md) — the v2 11-stage architecture (T5 description in §3).
> - [`V2_REQUIREMENT_SPEC_SCHEMA.md`](V2_REQUIREMENT_SPEC_SCHEMA.md) — the upstream requirement index T5 reads.
> - [`V2_EVIDENCE_POOL_SCHEMA.md`](V2_EVIDENCE_POOL_SCHEMA.md) — the upstream evidence pool T5 is grounded in.
> - [`V2_GLOBAL_PLAN_SCHEMA.md`](V2_GLOBAL_PLAN_SCHEMA.md) — the downstream consumer; `ContentPlan.strategy_summary` references this.
> - [`V2_ROSTER_SCHEMA.md`](V2_ROSTER_SCHEMA.md) — the applicant-owned structured facts that underpin grounded strategy.
>
> Stage 1-9 v1 baselines remain authoritative for currently-shipped behavior.

---

## 1. Purpose

T5 (Proposal Strategy) is the **strategic direction layer** in the v2
planning core. It sits between T4 (Knowledge Retrieval / RAG) and T6
(Global Content Plan), converting the structured `RequirementSpec` (T3
output) and the grounded `EvidencePool` (T4 output) into a structured
`ProposalStrategy`: a positioning framework, narrative spine, and
per-section strategy guide that T6 consumes when allocating topics across
the entire form.

`ProposalStrategy` is **not final prose**. It does not write sentences that
land in the document. It answers the upstream question "what strategic
direction should this proposal take, given what the applicant has
demonstrably done?" and passes the answer to T6 as a structured artifact.
T6 then uses the strategy to resolve duplication, allocate requirements to
sections, and produce per-block `LlmDirective` entries that govern T8
generation.

The strategy exists because the v1 slot-first pipeline has no pre-generation
view across the form. Without T5, T6 would have to derive positioning and
narrative direction independently per slot — producing incoherent or
repetitive output across sections. T5 makes that decision once, centrally,
grounded in real evidence.

`ProposalStrategy` is **not a generation artifact in the v1 sense**. It does
not produce `Patch.value` content, does not call `build_draft_prompt`, and
does not interact with the Stage 1-9 pipeline stack in any direct way.

---

## 2. Position in v2 Pipeline

```
T1 Template Parsing               (HWPX → IR)              [unchanged from L1]
   │
   ▼
T2 Structure Modeling             (IR → scaffold)          [evolved from L2 + L3]
   │
   ▼
T3 Requirement Extraction         (form → RequirementSpec) [NEW]
   │   produces: RequirementIndex = dict[req_id, RequirementSpec]
   │
   ▼
T4 Knowledge Retrieval / RAG      (rosters + prior docs    [NEW]
   │                                + external) → EvidencePool
   │   produces: EvidencePool keyed by requirement_id
   │
   ▼
   ┌──────────────────────────────────────────────────────────────────┐
   │ T5 Proposal Strategy           (this schema's output)            │
   │     INPUT:  RequirementIndex + EvidencePool                      │
   │     OUTPUT: ProposalStrategy                                     │
   │     Sidecar: does NOT mutate IR / scaffold / RequirementIndex /  │
   │              EvidencePool.                                        │
   │     LLM-assisted: structured-output only.                        │
   │     RAG-grounded: no factual claims may be invented.             │
   └──────────────────────────────────────────────────────────────────┘
   │
   ▼
T6 Global Content Plan            (form-wide allocation)   [NEW]
   │   reads: RequirementIndex + EvidencePool + ProposalStrategy
   │   produces: ContentPlan (V2_GLOBAL_PLAN_SCHEMA.md)
   ▼
T7 Content Allocation              (per-block fill mode)   [evolved from L4]
   ▼
T8 Block-Level Generation         (per-block prompt)        [evolved from L5+L6]
   ▼
T9 Normalization                  (per block)               [unchanged from L7]
   ▼
T10 Review                         (per block + cross-block)[evolved from L8]
   ▼
T11 Reconstruction                 (per accepted patch)     [evolved from L9]
```

The flow is **forward-only**. T5 runs once per `(template_id, applicant_id,
evidence_pool)` triple. Downstream stages consume the strategy read-only.

---

## 3. Design Constraints

These constraints are non-negotiable for this schema:

1. **Sidecar only.** `ProposalStrategy` is emitted into a planner-side
   artifact (in-memory or persisted). It is **never** stored on the IR
   (Stage 1 invariant — `STAGE1_IR_BASELINE.md` I1-I7), the
   `TemplateScaffold` (Stage 3 invariant — `STAGE3_SCAFFOLD_BASELINE.md`
   S3-I1-I8), the `RequirementIndex` (T3 invariant), or the `EvidencePool`
   (T4 invariant). It is only referenced by `ContentPlan.strategy_summary`.

2. **No IR mutation.** T5 reads zero fields from the IR. It reads from
   `RequirementIndex` and `EvidencePool`. IR contract is preserved.

3. **No Stage 1-9 changes.** v1 baselines (`tests/test_stage{1..9}_*_baseline.py`)
   remain green when no strategy is supplied. Every integration point is
   optional.

4. **Strategy before global plan.** `ProposalStrategy` must be complete
   before T6 starts. T6 reads the strategy as a stable, fully-formed input.
   There is no mid-plan re-strategy.

5. **No factual data generation.** The LLM may assist in drafting strategy
   fields — thesis sentences, positioning axes, risk mitigations — but it
   may not invent factual claims. Every factual reference in the strategy
   must trace back to a concrete `EvidenceItem.evidence_id` in the pool.
   If no evidence supports a proposed factual claim, the claim is omitted
   or flagged `requires_evidence`.

6. **LLM may assist strategy drafting but cannot invent facts.** The
   permitted LLM role at T5 is: given a structured set of evidence items
   and requirement summaries, synthesise a positioning thesis, narrative
   spine, and per-section emphasis — expressed as structured fields, not
   free prose. The LLM must decline (or flag) any claim not grounded in
   the pool.

7. **Strategy is not final prose.** `ProposalStrategy` fields are structured
   strategic signals — a thesis sentence, a list of positioning axes, a
   spine of narrative beats. They are not document text. Final wording is
   owned by T8 (block-level generation) under Stage 5/6 baseline rules.

---

## 4. ProposalStrategy Schema

```jsonc
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "$id": "https://aida.local/schema/proposal_strategy_v0.json",
  "title": "ProposalStrategy",
  "type": "object",
  "additionalProperties": false,

  "required": [
    "strategy_id",
    "template_id",
    "applicant_id",
    "schema_version",
    "created_at",
    "strategy_goal",
    "positioning",
    "narrative_spine"
  ],

  "properties": {
    "strategy_id": {
      "type": "string",
      "description": "Stable identifier for this strategy instance. Format suggestion: 'strat:<template_id>:<applicant_id>:<run_id>'. Referenced by ContentPlan.strategy_summary.strategy_id."
    },

    "template_id": {
      "type": "string",
      "description": "Hash (e.g. SHA-256) of the original HWPX bytes. Ties this strategy to a specific form revision. Mirrors EvidencePool.template_id and ContentPlan.template_id."
    },

    "applicant_id": {
      "type": "string",
      "description": "Identity of the applicant. Mirrors EvidencePool.applicant_id. Required: strategy is applicant-specific and cannot be shared across applicants."
    },

    "schema_version": {
      "type": "string",
      "description": "ProposalStrategy schema version. Format: 'v<major>.<minor>' (e.g. 'v0.1'). Required so consumers can apply compat shims when the schema evolves."
    },

    "created_at": {
      "type": "string",
      "format": "date-time",
      "description": "ISO-8601 timestamp of strategy emission. T6 / UI may use this to detect stale strategies (e.g. evidence updated after strategy was built)."
    },

    "strategy_goal": {
      "$ref": "#/$defs/StrategyGoal",
      "description": "Top-level strategic objective for this proposal. See §5."
    },

    "positioning": {
      "$ref": "#/$defs/Positioning",
      "description": "How this proposal positions the applicant relative to the evaluation context, competitors, and market. See §6."
    },

    "evidence_priorities": {
      "type": "array",
      "items": { "$ref": "#/$defs/EvidencePriority" },
      "default": [],
      "description": "Ordered priority list for evidence use across the proposal. T6 uses this to select which evidence items to surface in which blocks. See §7."
    },

    "narrative_spine": {
      "$ref": "#/$defs/NarrativeSpine",
      "description": "The structural arc the proposal should follow from opening to closing. T6 maps these beats to sections. See §8."
    },

    "section_strategies": {
      "type": "array",
      "items": { "$ref": "#/$defs/SectionStrategy" },
      "default": [],
      "description": "Per-section strategic guidance. One entry per major section or zone where emphasis or de-emphasis decisions are required. See §9."
    },

    "risk_strategy": {
      "$ref": "#/$defs/RiskStrategy",
      "description": "Known risks, mitigation approaches, evidence gaps, and escalation triggers. See §10."
    },

    "differentiation_strategy": {
      "$ref": "#/$defs/DifferentiationStrategy",
      "description": "What makes this applicant distinctively qualified and what claims to avoid. See §11."
    },

    "review_flags": {
      "type": "array",
      "items": {
        "type": "object",
        "required": ["flag_type", "message"],
        "additionalProperties": false,
        "properties": {
          "flag_type": {
            "type": "string",
            "enum": ["missing_evidence", "low_confidence_claim", "sensitive_content", "requires_author_review", "conflicting_evidence", "unsupported_positioning_axis"]
          },
          "message": { "type": "string" },
          "related_requirement_id": { "type": "string" },
          "related_evidence_id":    { "type": "string" }
        }
      },
      "default": [],
      "description": "Flags emitted by T5 for T6 / operator review. Risk flags propagate into ContentPlan.blocks[*].requires_author_review. Validation rule: every flag with related_evidence_id must resolve to an EvidenceItem in the pool."
    }
  }
}
```

(`StrategyGoal`, `Positioning`, `EvidencePriority`, `NarrativeSpine`,
`SectionStrategy`, `RiskStrategy`, `DifferentiationStrategy` are defined in
§5-§11.)

---

## 5. Strategy Goal

`StrategyGoal` captures the top-level intent of the proposal — what winning
looks like, who the evaluators are, and by what criteria success is measured.

```jsonc
{
  "StrategyGoal": {
    "type": "object",
    "additionalProperties": false,
    "required": ["primary_goal"],

    "properties": {
      "primary_goal": {
        "type": "string",
        "maxLength": 300,
        "description": "One or two sentences: what this proposal is fundamentally trying to demonstrate or achieve. E.g. 'Demonstrate that the applicant's AI-assisted diagnostic platform is technically superior and commercially ready for public hospital deployment.' Must not contain invented factual claims."
      },

      "secondary_goals": {
        "type": "array",
        "items": { "type": "string", "maxLength": 200 },
        "default": [],
        "description": "Additional strategic goals ranked by importance. E.g. 'Establish credibility via patent portfolio', 'Differentiate on team clinical experience', 'Show clear year-1 / year-2 milestone progression'."
      },

      "evaluation_context": {
        "type": "string",
        "maxLength": 500,
        "description": "Operator-facing summary of the evaluation rubric, scoring priorities, or programme requirements that shape strategy. Drawn from form instructions, ※ guidance, and operator-supplied brief. Not invented."
      },

      "success_criteria": {
        "type": "array",
        "items": { "type": "string", "maxLength": 200 },
        "default": [],
        "description": "Specific measurable or verifiable criteria by which the proposal succeeds. Maps to RequirementSpec entries where the form explicitly states criteria (e.g. '기대 효과 달성도', 'KPI 달성 가능성'). T6 uses these to ensure at least one section addresses each criterion."
      },

      "audience": {
        "type": "string",
        "maxLength": 300,
        "description": "Who will evaluate this proposal and what they likely care about most. Derived from form metadata, programme description, and operator-supplied brief. Influences tone guidance in SectionStrategy.emphasis. Not invented."
      }
    }
  }
}
```

---

## 6. Positioning Schema

`Positioning` defines how the applicant is framed relative to the form's
evaluation context. It covers the core thesis and the axes along which
the proposal will differentiate.

```jsonc
{
  "Positioning": {
    "type": "object",
    "additionalProperties": false,
    "required": ["core_thesis"],

    "properties": {
      "core_thesis": {
        "type": "string",
        "maxLength": 200,
        "description": "One sentence that anchors the entire proposal. E.g. 'This applicant's proven R&D track record and existing patent portfolio make it uniquely positioned to deliver a scalable AI-diagnostic platform within the programme's two-year window.' Grounded in EvidencePool; must not assert facts without evidence."
      },

      "positioning_axes": {
        "type": "array",
        "items": {
          "type": "object",
          "additionalProperties": false,
          "required": ["axis_label", "claim", "evidence_ids"],
          "properties": {
            "axis_label":   { "type": "string", "description": "Short label for this positioning axis. E.g. 'Technical readiness', 'Team experience', 'Market validation'." },
            "claim":        { "type": "string", "maxLength": 200, "description": "The positioning claim on this axis. Must be grounded in evidence_ids." },
            "evidence_ids": {
              "type": "array",
              "items": { "type": "string" },
              "minItems": 1,
              "description": "FK to EvidencePool.items[*].evidence_id. Every claim on a positioning axis must trace to at least one evidence item. A claim with no evidence_ids is invalid and must be removed or flagged as requires_evidence in review_flags."
            }
          }
        },
        "default": [],
        "description": "Discrete axes on which the applicant differentiates. Each axis is one evidence-grounded claim. T6 maps axes to sections via SectionStrategy."
      },

      "competitive_advantages": {
        "type": "array",
        "items": { "type": "string", "maxLength": 200 },
        "default": [],
        "description": "Summary of what the applicant has that others likely do not, expressed as short competitive claims. Each must be grounded in an evidence item — see positioning_axes for the detailed evidence-linked form."
      },

      "market_angle": {
        "type": "string",
        "maxLength": 300,
        "description": "The market or deployment context framing: size, growth, unmet need, regulation, or adoption trend most relevant to this proposal. When sourced from EvidencePool items with source_kind=='external_reference', the evidence_id should appear in the citing SectionStrategy."
      },

      "technology_angle": {
        "type": "string",
        "maxLength": 300,
        "description": "The technology differentiation claim. Grounded in patent / R&D evidence where available. Must not assert technical superiority without evidence."
      },

      "execution_angle": {
        "type": "string",
        "maxLength": 300,
        "description": "The execution credibility claim: milestones already achieved, team depth, infrastructure in place. Grounded in rd_projects / personnel / certifications evidence."
      },

      "public_value_angle": {
        "type": "string",
        "maxLength": 300,
        "description": "The social / public benefit framing most relevant to the programme's goals. Derived from strategy_goal.evaluation_context and form ※ guidance. Not invented."
      }
    }
  }
}
```

---

## 7. Evidence Priorities

`EvidencePriority` entries rank how the strategy wants evidence distributed
across the proposal. T6 consults this list when choosing which evidence items
to assign to which blocks and in what order.

```jsonc
{
  "EvidencePriority": {
    "type": "object",
    "additionalProperties": false,
    "required": ["evidence_id", "requirement_id", "priority"],

    "properties": {
      "evidence_id": {
        "type": "string",
        "description": "FK to EvidencePool.items[*].evidence_id. Must resolve to an existing, usable_for_generation==true item. A dangling reference is a T5 bug."
      },

      "requirement_id": {
        "type": "string",
        "description": "FK to RequirementIndex (T3 output). The requirement this evidence is prioritised for. One EvidencePriority per (evidence_id, requirement_id) pair."
      },

      "priority": {
        "type": "integer",
        "minimum": 1,
        "description": "Relative priority within this requirement's evidence set. Lower number = higher priority. T6 uses this to order EvidenceRef lists in BlockSpec."
      },

      "intended_use": {
        "type": "string",
        "enum": ["primary_support", "supplementary", "context_only", "operator_display_only"],
        "description": "How this evidence is expected to function: 'primary_support' means T6 should assign it to an evidence_fill block; 'supplementary' means it can appear alongside primary evidence; 'context_only' means it informs the strategy but should not reach the prompt; 'operator_display_only' means it surfaces in author_stub.gathered_evidence only."
      },

      "must_use": {
        "type": "boolean",
        "default": false,
        "description": "When true, T6 must include this evidence in at least one BlockSpec.evidence_refs[*]. If T6 cannot find a valid block, it must emit a review_flag of type 'missing_evidence'."
      },

      "avoid_overclaiming": {
        "type": "boolean",
        "default": false,
        "description": "When true, T8 prompt must instruct the model to present this evidence conservatively — summarise only the stated facts, do not extrapolate performance claims."
      },

      "reviewer_note": {
        "type": "string",
        "description": "Optional strategy-side note for the operator (surfaced in the UI alongside this evidence item). E.g. 'Patent KR10-2024-0123456 has not yet been granted — present as pending application only.'"
      }
    }
  }
}
```

**Validation**: every `evidence_id` in an `EvidencePriority` entry MUST
exist in the `EvidencePool` referenced at strategy build time. T5 must not
emit priority entries for evidence items that are not in the pool or that
have `usable_for_generation == false` (unless `intended_use ==
"operator_display_only"`).

---

## 8. Narrative Spine

`NarrativeSpine` defines the structural arc of the proposal — a sequence of
narrative beats from opening framing to closing impact statement. T6 maps
these beats to sections and zones when building the `ContentPlan`.

The spine is **not** section text. Each field is a strategy-level signal
that T8 later renders into prose; the words here do not appear in the
document verbatim.

```jsonc
{
  "NarrativeSpine": {
    "type": "object",
    "additionalProperties": false,
    "required": ["problem_statement", "solution_logic"],

    "properties": {
      "opening_frame": {
        "type": "string",
        "maxLength": 400,
        "description": "The opening strategic context: what problem, opportunity, or policy moment this proposal responds to. T6 maps this to the proposal's first major section or executive summary zone. Not invented; must reflect form evaluation context and available evidence."
      },

      "problem_statement": {
        "type": "string",
        "maxLength": 400,
        "description": "The specific problem or unmet need this proposal addresses, stated in strategy terms. Becomes the basis for 기술적/사회적 필요성 sections. Grounded in external_reference evidence where available."
      },

      "solution_logic": {
        "type": "string",
        "maxLength": 400,
        "description": "Why this applicant's approach is the right solution. Links the problem to the applicant's positioning_axes. The conceptual bridge from need to capability."
      },

      "proof_points": {
        "type": "array",
        "items": { "type": "string", "maxLength": 200 },
        "default": [],
        "description": "Ordered list of evidence-backed claims that support solution_logic. Each should be traceable to a positioning_axis or an EvidencePriority entry. T6 distributes these across evidence_fill blocks."
      },

      "implementation_path": {
        "type": "string",
        "maxLength": 400,
        "description": "The execution narrative: how the applicant will deliver, phased by year or milestone. Becomes the basis for 추진 계획 and year-scoped sections. Grounded in rd_projects evidence and ContentPlan year-boundary decisions."
      },

      "expected_impact": {
        "type": "string",
        "maxLength": 400,
        "description": "The anticipated outcome and its significance — economic, social, or technical. Becomes the basis for 기대 효과 sections. Not a fabricated metric; must be framed as achievable given the evidence."
      },

      "closing_frame": {
        "type": "string",
        "maxLength": 300,
        "description": "The closing strategic statement: why this proposal deserves selection, grounded in the applicant's track record and the programme's goals. T6 maps this to the proposal's final section or summary zone."
      }
    }
  }
}
```

The `NarrativeSpine` is **not** a section-to-slot map. T6 owns the mapping
from spine beats to specific sections and blocks. T5 defines the arc; T6
decides where each beat lands in the form structure.

---

## 9. Section Strategy

`SectionStrategy` provides per-section strategic guidance for T6 allocation.
One entry per major section or zone where the strategy has a specific opinion
on emphasis, de-emphasis, evidence use, or claim avoidance.

Not every section requires a `SectionStrategy` entry. Sections with no entry
are allocated by T6 using only the `RequirementSpec` and `EvidencePool`.

```jsonc
{
  "SectionStrategy": {
    "type": "object",
    "additionalProperties": false,
    "required": ["section_id"],

    "properties": {
      "section_id": {
        "type": "string",
        "description": "FK to Stage-3 SectionSpec.heading_id (TemplateScaffold.sections[*].heading_id). Identifies the section this strategy entry governs."
      },

      "zone_id": {
        "type": "string",
        "description": "FK to Stage-3 ZoneSpec.zone_id. Enables zone-level strategy when the section does not have a more specific heading_id mapping."
      },

      "requirement_ids": {
        "type": "array",
        "items": { "type": "string" },
        "default": [],
        "description": "The RequirementSpec requirement_ids this section is expected to address. T6 uses this to verify the section's BlockSpec list covers the listed requirements."
      },

      "role_in_document": {
        "type": "string",
        "maxLength": 200,
        "description": "How this section functions in the overall narrative spine. E.g. 'proof_points delivery', 'year-1 milestone exposition', 'technical differentiation support', 'risk mitigation statement'."
      },

      "emphasis": {
        "type": "array",
        "items": { "type": "string", "maxLength": 150 },
        "default": [],
        "description": "Topics, themes, or evidence categories this section should foreground. T6 translates these into LlmDirective.must_include entries for llm_generate blocks in this section."
      },

      "de_emphasis": {
        "type": "array",
        "items": { "type": "string", "maxLength": 150 },
        "default": [],
        "description": "Topics this section should minimise or avoid. Prevents over-concentration of a theme across sections. T6 translates these into LlmDirective.forbidden entries."
      },

      "required_evidence_refs": {
        "type": "array",
        "items": { "type": "string" },
        "default": [],
        "description": "evidence_id values from the EvidencePool that T6 must assign to at least one block in this section. Ensures strategically critical evidence is not left out. Each entry must resolve to a usable_for_generation==true EvidenceItem."
      },

      "forbidden_claims": {
        "type": "array",
        "items": { "type": "string", "maxLength": 200 },
        "default": [],
        "description": "Claims the strategy explicitly rules out for this section. E.g. 'Do not assert market leadership without customer count evidence', 'Do not cite year-3 KPIs in the year-1 section'. T6 propagates these into LlmDirective.forbidden."
      },

      "repetition_avoidance_notes": {
        "type": "array",
        "items": {
          "type": "object",
          "additionalProperties": false,
          "required": ["other_section_id", "overlap_topic"],
          "properties": {
            "other_section_id": { "type": "string", "description": "The other section_id that covers the overlapping topic." },
            "overlap_topic":    { "type": "string", "maxLength": 200, "description": "The topic to avoid repeating here because it is covered there." }
          }
        },
        "default": [],
        "description": "Cross-section repetition avoidance notes. T6 translates these into LlmDirective.global_avoid_repetition_notes for blocks in this section."
      }
    }
  }
}
```

---

## 10. Risk Strategy

`RiskStrategy` captures known risks, mitigation directions, evidence
weaknesses, and escalation triggers. T6 uses this to decide which sections
need `requires_author_review`, and T5's `review_flags` propagate from this
field.

```jsonc
{
  "RiskStrategy": {
    "type": "object",
    "additionalProperties": false,

    "properties": {
      "known_risks": {
        "type": "array",
        "items": {
          "type": "object",
          "additionalProperties": false,
          "required": ["risk_label", "severity"],
          "properties": {
            "risk_label": { "type": "string", "maxLength": 200, "description": "Short description of the risk. E.g. 'Patent portfolio is pending, not granted — cannot claim IP ownership yet'." },
            "severity":   { "type": "string", "enum": ["low", "medium", "high"], "description": "Strategy-side severity assessment." },
            "related_requirement_id": { "type": "string", "description": "If this risk affects a specific requirement, link it here." }
          }
        },
        "default": [],
        "description": "Risks identified during strategy drafting. High-severity risks propagate to ContentPlan.blocks[*].requires_author_review for the affected sections."
      },

      "mitigation_points": {
        "type": "array",
        "items": { "type": "string", "maxLength": 300 },
        "default": [],
        "description": "Concise strategy-level mitigations for known_risks. T8 uses these (via LlmDirective.must_include) in risk mitigation sections. Must be grounded in the evidence pool or strategy_goal; not invented."
      },

      "evidence_gaps": {
        "type": "array",
        "items": {
          "type": "object",
          "additionalProperties": false,
          "required": ["requirement_id", "gap_description"],
          "properties": {
            "requirement_id":  { "type": "string", "description": "The requirement for which evidence is insufficient." },
            "gap_description": { "type": "string", "maxLength": 300, "description": "What evidence is missing. E.g. 'No R&D projects from the last 3 years; only 2017-2020 records available'." },
            "fallback_action": {
              "type": "string",
              "enum": ["author_manual", "skip", "use_older_evidence_with_note"],
              "default": "author_manual",
              "description": "Strategy recommendation for how T6 should handle this gap."
            }
          }
        },
        "default": [],
        "description": "Evidence gaps identified when comparing the RequirementSpec against the EvidencePool. T6 translates these into author_manual blocks or evidence_fill blocks with requires_author_review."
      },

      "manual_review_triggers": {
        "type": "array",
        "items": {
          "type": "object",
          "additionalProperties": false,
          "required": ["trigger_condition", "affected_section_id"],
          "properties": {
            "trigger_condition":   { "type": "string", "maxLength": 300, "description": "The condition that requires operator review. E.g. 'Section cites financial metrics — must be verified against official audit report'." },
            "affected_section_id": { "type": "string", "description": "Stage-3 SectionSpec.heading_id of the affected section." }
          }
        },
        "default": [],
        "description": "Conditions under which T6 must set requires_author_review on blocks in the affected section. These are strategy-level policy decisions, not per-item flags."
      }
    }
  }
}
```

---

## 11. Differentiation Strategy

`DifferentiationStrategy` records what distinguishes this applicant from
comparable alternatives, what claims can be defended, and what must be
avoided.

```jsonc
{
  "DifferentiationStrategy": {
    "type": "object",
    "additionalProperties": false,

    "properties": {
      "differentiators": {
        "type": "array",
        "items": {
          "type": "object",
          "additionalProperties": false,
          "required": ["label", "description", "evidence_ids"],
          "properties": {
            "label":        { "type": "string", "maxLength": 100, "description": "Short differentiator label. E.g. 'Only domestically certified AI diagnostic platform in ophthalmology'." },
            "description":  { "type": "string", "maxLength": 300, "description": "Expanded differentiator. Must be grounded in evidence_ids." },
            "evidence_ids": {
              "type": "array",
              "items": { "type": "string" },
              "minItems": 1,
              "description": "FK to EvidencePool.items[*].evidence_id. A differentiator without evidence is a claim the LLM would have to invent — forbidden."
            }
          }
        },
        "default": [],
        "description": "Ordered list of defensible differentiators. T6 uses these to inform positioning_axes and to construct LlmDirective.must_include entries for key sections."
      },

      "comparison_targets": {
        "type": "array",
        "items": { "type": "string", "maxLength": 150 },
        "default": [],
        "description": "Implicit or explicit comparison targets (e.g. 'incumbent technology', 'foreign competitors', 'academic-only alternatives'). The proposal should differentiate against these without naming them unless the evidence supports it. T8 uses this for framing, not for explicit competitor claims."
      },

      "defensible_claims": {
        "type": "array",
        "items": { "type": "string", "maxLength": 200 },
        "default": [],
        "description": "Claims the strategy considers fully defensible based on the evidence pool. T6 treats these as safe to include in llm_generate blocks without per-instance evidence citation."
      },

      "claims_requiring_evidence": {
        "type": "array",
        "items": {
          "type": "object",
          "additionalProperties": false,
          "required": ["claim", "required_evidence_ids"],
          "properties": {
            "claim":                 { "type": "string", "maxLength": 200, "description": "A claim the strategy wants to make but that requires explicit evidence to be presented alongside it." },
            "required_evidence_ids": {
              "type": "array",
              "items": { "type": "string" },
              "minItems": 1,
              "description": "FK to EvidencePool.items[*].evidence_id. T6 must route the block containing this claim to evidence_fill with these evidence_ids included."
            }
          }
        },
        "default": [],
        "description": "Claims that are strategically desirable but must be accompanied by explicit evidence. T6 routes the relevant blocks to evidence_fill rather than llm_generate."
      },

      "claims_to_avoid": {
        "type": "array",
        "items": { "type": "string", "maxLength": 200 },
        "default": [],
        "description": "Claims the strategy explicitly forbids because they are unsupported, overclaimed, or risky. T6 propagates these into SectionStrategy.forbidden_claims and LlmDirective.forbidden across all blocks."
      }
    }
  }
}
```

---

## 12. Relationship to RequirementSpec

`ProposalStrategy` **consumes** the `RequirementIndex` but does not replace
it or modify it.

- T5 reads `RequirementSpec.expected_content.topic_keywords`,
  `RequirementSpec.data_classification`, and
  `RequirementSpec.evidence_policy.acceptable_kinds` to understand what
  the form demands per section.
- T5 does not emit new `RequirementSpec` entries and does not reclassify
  existing ones. If T5 determines that a requirement cannot be addressed
  (e.g. the strategy finds a fatal evidence gap), it records this in
  `risk_strategy.evidence_gaps` and `review_flags` — it does not alter
  the requirement.
- T5's `section_strategies[*].requirement_ids` references requirement IDs
  from the index; this is a read reference, not an ownership claim. T6
  remains the authority on which requirement resolves to which block.
- The flow is one-directional: T3 → T5 (read), T5 → T6 (write). T5 never
  writes back to T3.

---

## 13. Relationship to EvidencePool

`ProposalStrategy` **prioritises** evidence from the pool but does not create,
modify, or invalidate evidence items.

- Every `positioning_axes[*].evidence_ids`, `evidence_priorities[*].evidence_id`,
  `differentiators[*].evidence_ids`, and `claims_requiring_evidence[*].required_evidence_ids`
  must resolve to an `EvidenceItem` in the pool with
  `usable_for_generation == true`.
- T5 is the first consumer of the pool that assigns *strategic weight* to
  items: which evidence is most important (via `evidence_priorities[*].priority`),
  which must appear (via `must_use == true`), and which to present
  conservatively (via `avoid_overclaiming == true`).
- T5 does not insert new items into the pool, does not change
  `EvidenceItem.usable_for_generation`, and does not change
  `EvidenceItem.trust_level`. Decisions about pool content belong to T4.
- When the pool has insufficient evidence for a positioning claim, T5 must
  either drop the claim or emit it as a `review_flag` of type
  `unsupported_positioning_axis` — it may not invent evidence.

---

## 14. Relationship to GlobalPlan

`ProposalStrategy` is the primary strategic input to T6 (Global Content Plan).
T6 reads the strategy to:

1. **Allocate themes across sections.** `section_strategies[*].emphasis` and
   `de_emphasis` inform `LlmDirective.must_include` / `forbidden` per block.
   `narrative_spine` beats are mapped to sections by T6's allocation logic.

2. **Avoid repetition proactively.** `section_strategies[*].repetition_avoidance_notes`
   become `LlmDirective.global_avoid_repetition_notes` — replacing v1's
   reactive `accepted_sibling_values` history with an up-front, plan-time
   cross-section avoidance map.

3. **Coordinate evidence use.** `evidence_priorities` guide T6 in ordering
   `BlockSpec.evidence_refs[*]` and in ensuring `must_use` evidence is
   assigned to at least one block.

4. **Propagate risk flags.** `risk_strategy.known_risks` (severity == "high")
   and `risk_strategy.manual_review_triggers` cause T6 to set
   `BlockSpec.requires_author_review == true` on the affected blocks.

5. **Anchor the `ContentPlan.strategy_summary`.** T6 copies
   `strategy_id`, `positioning.core_thesis`, and key
   `narrative_spine` beats into the `StrategySummary` embedded in the
   `ContentPlan`. This gives T7-T11 a stable handle to the strategy without
   requiring them to load the full `ProposalStrategy`.

T6 owns the final allocation decision. When T6 disagrees with a strategy
signal (e.g. a `section_strategies` emphasis conflicts with a
`RequirementSpec.data_classification == "direct_fill"` constraint), T6
resolves the conflict in favour of the requirement classification — the
strategy is guidance, not a routing override.

---

## 15. Validation Rules

These rules are partly enforced by JSON-schema constraints (§4-§11) and
partly by T5 / T6 cross-checks.

1. **Every `evidence_id` referenced in the strategy must resolve to an
   `EvidenceItem` in the pool.** T5 cross-check: all `positioning_axes[*].evidence_ids`,
   `evidence_priorities[*].evidence_id`, `differentiators[*].evidence_ids`,
   `claims_requiring_evidence[*].required_evidence_ids`, and
   `section_strategies[*].required_evidence_refs` must match
   `EvidencePool.items[*].evidence_id` at strategy emission time. Dangling
   references are a T5 bug.

2. **Factual claims must map to evidence or be flagged `requires_evidence`.**
   T5 must not emit a `positioning_axes` entry, a `differentiators` entry,
   or a `claims_requiring_evidence` entry with an empty `evidence_ids` list.
   Claims without evidence must be downgraded to `claims_to_avoid` or
   emitted as a `review_flag` of type `low_confidence_claim`.

3. **Strategy must not contain invented metrics.** Any numeric claim in any
   strategy field (core_thesis, proof_points, mitigation_points, etc.) must
   appear verbatim in at least one cited EvidenceItem's `text` or
   `structured_fields`. T6 cross-check: if T6 detects a numeric claim in a
   strategy field with no matching evidence, it must emit a review_flag and
   route the dependent blocks to `requires_author_review`.

4. **Every `section_strategies[*].section_id` must map to a known section or
   zone.** T5 cross-check: `section_id` must resolve to
   `TemplateScaffold.sections[*].heading_id` and `zone_id` (when set) must
   resolve to `TemplateScaffold.zones[*].zone_id`. Unknown section IDs are a
   T5 bug.

5. **Risk flags must propagate to `ContentPlan` review flags.** T6 must
   translate every `risk_strategy.known_risks` entry with `severity ==
   "high"` and every `risk_strategy.manual_review_triggers` entry into
   `BlockSpec.requires_author_review == true` on the affected blocks. Failure
   to propagate means human-review-required content reaches the document
   without operator awareness.

6. **Narrative spine must not override field classification.** When a
   `narrative_spine` beat (e.g. `proof_points`) is mapped by T6 to a block
   whose `RequirementSpec.data_classification == "direct_fill"`, T6 must
   honour the classification and route to `direct_fill` — not to
   `llm_generate` for the narrative. The spine is a content priority signal,
   not a classification override.

7. **`evidence_priorities` must not reference items with
   `usable_for_generation == false` (except `operator_display_only`).**
   T5 cross-check: an `EvidencePriority` with `intended_use !=
   "operator_display_only"` whose `evidence_id` resolves to an item with
   `usable_for_generation == false` is invalid and must be removed or
   downgraded to `operator_display_only`.

8. **`strategy_id` must be unique per run and stable per
   `(template_id, applicant_id, evidence_pool)` triple.** Re-running T5 over
   the same inputs should produce the same `strategy_id`. Downstream
   `ContentPlan.strategy_summary.strategy_id` references depend on this.

---

## 16. Open Questions

These gaps are deliberate. Each requires an operator-level decision before
the corresponding implementation phase begins.

1. **Rule-based vs LLM-assisted strategy?** The architecture specifies T5 as
   "LLM-assisted, RAG-grounded" ([`ARCHITECTURE_V2_GLOBAL_PLANNING.md`](ARCHITECTURE_V2_GLOBAL_PLANNING.md) §3).
   On the MVP fixture, a rule-based prototype (keyword-match positioning,
   template-derived narrative spine, evidence-count-based differentiation)
   likely covers ~60-70 % of the strategy fields deterministically. The
   remaining ~30-40 % (core thesis drafting, nuanced positioning axes) need
   LLM synthesis. **Open**: do we ship rule-based T5 first (Phase 1) and add
   LLM synthesis as a fallback (Phase 5), or build the LLM path immediately
   with rule-based pre-filling of unambiguous fields?

2. **Where is `ProposalStrategy` cached?** Options: (a) in-memory on the
   editor, rebuilt on every draft run; (b) persisted to
   `data/<collection_name>/proposal_strategy.json` for reproducibility; (c)
   sidecar in the debug-export bundle only. Persistence implies versioning
   keyed on `(template_id, applicant_id, pool_id)`. **Open**; same question
   raised for `ContentPlan` in [`V2_GLOBAL_PLAN_SCHEMA.md`](V2_GLOBAL_PLAN_SCHEMA.md) §14 Q1.

3. **How to version strategy outputs?** When the schema evolves (e.g. a new
   `section_strategies` field is added), in-flight `ProposalStrategy` objects
   serialised under an old schema may become unreadable by a newer T6. Options:
   (a) `schema_version` header with compat shims per minor revision; (b)
   re-run T5 on every load (simpler, costs LLM calls if T5 is LLM-assisted).
   **Open**; mirrors the versioning question for `RequirementSpec` in
   [`V2_REQUIREMENT_SPEC_SCHEMA.md`](V2_REQUIREMENT_SPEC_SCHEMA.md) §11 Q3.

4. **How much operator control is needed over strategy?** Three options: (a)
   strategy is fully automatic — operator reviews the plan, not the strategy;
   (b) operator can approve / reject individual `positioning_axes` and
   `differentiators` before T6 runs; (c) operator edits strategy fields
   directly via a UI before T6 runs. Option (c) requires a strategy editing
   surface and a re-run of T6 on every strategy edit. **Open.**

5. **Can multiple strategies be compared?** A single applicant submitting
   to two different programmes could produce two strategies from the same
   evidence pool (different `strategy_goal.evaluation_context`). Alternatively,
   two T5 runs with different LLM temperature / prompt variants could produce
   candidate strategies for operator selection. Both scenarios require a
   multi-strategy UI and a T6 that accepts a chosen strategy by `strategy_id`.
   **Open.**

6. **How to evaluate strategy quality?** The strategy is not validated by T10
   (which reviews generated values, not strategy fields). Options: (a) a
   dedicated T5 self-evaluation prompt (the LLM scores its own strategy against
   the requirements and evidence); (b) operator acceptance rate as a proxy
   quality signal; (c) downstream T10 review pass-rate as an indirect measure
   (better strategy → fewer T10 rejections). **Open.**

---

## 17. Non-Goals

Explicit statements of what this document does **not** introduce:

- **No implementation.** No Python module, no strategy builder function, no
  test file, no CLI tool.

- **No final prose generation.** `ProposalStrategy` fields are structured
  strategy signals; they do not contain sentences that land in the document.
  Final wording is owned by T8 under Stage 5/6 baseline rules.

- **No Stage 4 changes.** `src/pipeline/writing_spec.py` is untouched. The
  closed `FILL_MODES` frozenset is unmodified. Stage 4 baseline tests
  (S4-I1 through S4-I9) stay green.

- **No Stage 5 prompt changes.** `src/pipeline/prompt_builder.py` is
  untouched. Stage 5 baseline (S5-I1 through S5-I10) is preserved. The
  `ProposalStrategy` reaches T8 only via `ContentPlan.strategy_summary` —
  an additive prompt block that is a T8 evolution, not a Stage 5 change.

- **No Stage 6 transport changes.** The transport contract pinned by
  [`STAGE6_LLM_BASELINE.md`](STAGE6_LLM_BASELINE.md) S6-I1 through S6-I8 is
  untouched. T5 never calls `_llm.stream` directly; any LLM assistance at T5
  is a separate pre-pipeline call.

- **No Stage 9 reconstruction changes.** `PatchTarget`, `PatchValue`, and
  `EditPatch` are unchanged. `ProposalStrategy` does not produce patches.

- **No GPU required.** The rule-based prototype path (whichever Phase
  introduces it) is CPU-only. LLM-assisted T5 uses an external or local
  LLM client at strategy build time — before the Stage 1-9 pipeline runs.

- **No tests added.** Schema validation and round-trip tests are deferred to
  a later task that may add `tests/test_proposal_strategy_schema.py` if the
  operator approves.

- **No CLAUDE.md guardrails added.** Like the other v2 schema documents, this
  is a draft schema, not a frozen baseline. A "Stage T5 baseline" rule is
  premature.

The full v2 implementation roadmap (Phases 1-5) lives in
[`ARCHITECTURE_V2_GLOBAL_PLANNING.md`](ARCHITECTURE_V2_GLOBAL_PLANNING.md) §9.
This document describes the contract that T5 emits; it does not describe how
to build T5.

---

## Cross-references

- [`ARCHITECTURE.md`](ARCHITECTURE.md) — current Stage 1-9 architecture (canonical for shipped behavior).
- [`ARCHITECTURE_V2_GLOBAL_PLANNING.md`](ARCHITECTURE_V2_GLOBAL_PLANNING.md) — v2 11-stage architecture; T5 is described in §3 + §4.
- [`V2_FIELD_FLOW_NOTES.md`](V2_FIELD_FLOW_NOTES.md) — verified field flow across Stages 1-9; defines what T5 may NOT modify.
- [`V2_REQUIREMENT_SPEC_SCHEMA.md`](V2_REQUIREMENT_SPEC_SCHEMA.md) — upstream T3 output; T5 reads `RequirementSpec.expected_content`, `data_classification`, and `evidence_policy`.
- [`V2_EVIDENCE_POOL_SCHEMA.md`](V2_EVIDENCE_POOL_SCHEMA.md) — upstream T4 output; T5 reads `EvidenceItem`s and is grounded in the pool.
- [`V2_GLOBAL_PLAN_SCHEMA.md`](V2_GLOBAL_PLAN_SCHEMA.md) — downstream T6 consumer; `ContentPlan.strategy_summary` references this schema's `strategy_id` and `core_thesis`.
- [`V2_ROSTER_SCHEMA.md`](V2_ROSTER_SCHEMA.md) — applicant-owned source of truth that backs the EvidencePool items T5 uses.
- [`STAGE4_WRITING_SPEC_BASELINE.md`](STAGE4_WRITING_SPEC_BASELINE.md) — fill-mode taxonomy and routing-rule order that T7 evolves from; T5 must not change it.
- [`STAGE5_PROMPT_BASELINE.md`](STAGE5_PROMPT_BASELINE.md) — prompt block composition that T8 extends additively; T5 does not touch Stage 5.
- [`STAGE9_RECONSTRUCTION_BASELINE.md`](STAGE9_RECONSTRUCTION_BASELINE.md) — patch contract limitations; T5 produces no patches.
