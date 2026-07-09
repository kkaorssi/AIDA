# AIDA v2 EvidencePool Schema

> **Status**: design document. Proposes the JSON schema for the v2
> `EvidencePool` artifact emitted by the future T4 Knowledge Retrieval
> / RAG stage. **No implementation, no code, no retrieval engine, no
> vector store.** Companion to:
> - [`ARCHITECTURE_V2_GLOBAL_PLANNING.md`](ARCHITECTURE_V2_GLOBAL_PLANNING.md) — the v2 11-stage architecture (T4 description in §3, §4).
> - [`V2_REQUIREMENT_SPEC_SCHEMA.md`](V2_REQUIREMENT_SPEC_SCHEMA.md) — the upstream producer; `RequirementSpec.evidence_policy` drives what T4 must retrieve.
> - [`V2_GLOBAL_PLAN_SCHEMA.md`](V2_GLOBAL_PLAN_SCHEMA.md) — the downstream consumer; `BlockSpec.evidence_refs[*].evidence_id` resolves into this pool.
>
> Stage 1-9 v1 baselines remain authoritative for currently-shipped behavior.

---

## 1. Purpose

T4 (Knowledge Retrieval / RAG) is the bridge between *what the form asks for* and *what the applicant actually has*. Given a `RequirementIndex` (T3 output) and the applicant's accumulated assets — structured rosters, prior documents, operator-uploaded files, external knowledge feeds — T4 retrieves relevant data and emits an `EvidencePool`: a structured, citation-bearing collection of `EvidenceItem` rows keyed by `requirement_id`.

The pool exists for four reasons:

1. **Resolve `RequirementSpec.evidence_policy` into actual evidence rows.** A requirement that says "patents from the last three years" becomes a list of concrete patent rows with publication dates, claim summaries, and stable IDs. Downstream stages stop guessing what data is available.
2. **Pre-decide whether `evidence_fill` is feasible.** When `evidence_policy.minimum_rows` is not met, T6 must collapse the requirement to `author_manual` *before* generation. Without an EvidencePool, this decision happens too late or not at all.
3. **Anchor every factual claim to a citable source.** Each `EvidenceItem` carries provenance (which roster row, which document, which chunk, when retrieved, how trusted). T10 review's `check_evidence_grounding` verifies that LLM output references real `evidence_id`s — eliminating fabricated facts.
4. **Decouple retrieval from generation.** The EvidencePool is built once per `(template, applicant, plan)` lifecycle. T8 generation reads pre-fetched evidence rather than triggering retrieval per-prompt; this keeps Stage 6 transport contracts intact and keeps RAG out of the per-block loop.

The pool does **not** contain LLM-generated content. Every item is either a structured row, a document chunk, an external reference, or an operator-supplied note. The LLM may *summarise* what is in the pool (at T8); it may not invent items.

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
   ┌──────────────────────────────────────────────────────────────────┐
   │ T4 Knowledge Retrieval / RAG    (this schema's output)           │
   │     INPUT:  RequirementIndex + Applicant Assets                  │
   │             - structured rosters (patents, papers, R&D, …)       │
   │             - prior documents (vector store)                     │
   │             - operator uploads                                   │
   │             - external knowledge feeds                           │
   │     OUTPUT: EvidencePool                                         │
   │              = { pool_id, items: list[EvidenceItem],             │
   │                  sources: list[Source], retrieval_summary: ... } │
   │     Sidecar: does NOT mutate IR / scaffold / RequirementIndex.   │
   └──────────────────────────────────────────────────────────────────┘
   │
   ▼
T5 Proposal Strategy               (LLM-assisted, RAG-     [NEW]
   │                                 grounded structured spec)
   │   reads: RequirementIndex + EvidencePool
   ▼
T6 Global Content Plan             (form-wide allocation)   [NEW]
   │   reads: RequirementIndex + EvidencePool + Strategy
   │   produces: ContentPlan with BlockSpec.evidence_refs[*]
   │             pointing into this pool
   ▼
T7-T11 (allocation → generation → normalize → review → reconstruct)
       T8 reads: BlockSpec + EvidencePool subset for evidence_fill blocks
       T10 reads: EvidencePool for grounding checks
```

Flow is **forward-only**. T4 runs once per `(template_id, applicant_id, retrieval_run)` tuple. Downstream stages consume the pool read-only.

## 3. Design Constraints

These constraints are non-negotiable for this schema:

1. **Sidecar only.** `EvidencePool` is emitted into a planner-side artifact (in-memory or persisted), never stored on the IR (Stage 1 invariant), the `TemplateScaffold` (Stage 3 invariant), the `RequirementIndex` (T3 invariant), or the `ContentPlan` (T6 invariant — `BlockSpec.evidence_refs[*]` carries only references into the pool, not the pool itself).
2. **No IR mutation.** T4 reads zero fields from the IR (the IR describes the form, not the applicant). T4 reads from `RequirementIndex.evidence_policy` and from external applicant-side stores. This is the cleanest sidecar separation in v2.
3. **No Stage 1-9 changes.** v1 baselines (`tests/test_stage{1..9}_*_baseline.py`) remain green when no EvidencePool is supplied. T8 prompt construction adds an *optional* `## Evidence` block; absence collapses cleanly to today's behavior.
4. **Evidence before generation.** Every retrieval call happens at T4 — pre-generation. T8 never triggers a retrieval call mid-prompt. This keeps Stage 6 transport (`STAGE6_LLM_BASELINE.md` S6-I7 / S6-I8) intact: the LLM receives a static prompt with pre-resolved evidence, never a "fetch more" round-trip.
5. **LLM must not fabricate evidence.** No `EvidenceItem` may originate from an LLM call. T4 may call the LLM for *retrieval-side* tasks (query rewriting, semantic ranking, structured-row matching) but every emitted item must trace back to a non-LLM source: a roster row, a document chunk, an external feed, an operator upload, or an operator note. T4's LLM use is auxiliary; the LLM is not an evidence source.
6. **Every `BlockSpec.evidence_refs[*].evidence_id` must resolve to an `EvidenceItem.evidence_id` in the pool.** This is the contract that makes T10's `check_evidence_grounding` possible. Validation at T6 emission time: every cited `evidence_id` exists in the pool referenced by `ContentPlan.evidence_pool_refs`.

## 4. EvidencePool Schema

```jsonc
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "$id": "https://aida.local/schema/evidence_pool_v0.json",
  "title": "EvidencePool",
  "type": "object",
  "additionalProperties": false,

  "required": [
    "pool_id",
    "template_id",
    "applicant_id",
    "schema_version",
    "created_at",
    "items"
  ],

  "properties": {
    "pool_id": {
      "type": "string",
      "description": "Stable identifier for this EvidencePool instance. Format suggestion: 'pool:<template_id>:<applicant_id>:<retrieval_run_id>'. Distinct from `applicant_id` because the same applicant may produce multiple pools (re-retrieval after roster update, scoped retrieval for a specific plan revision)."
    },

    "template_id": {
      "type": "string",
      "description": "Hash (e.g. SHA-256) of the original HWPX bytes. Mirrors ContentPlan.template_id and ties the pool to a specific form revision. The same applicant retrieving evidence for two different templates produces two different pools."
    },

    "applicant_id": {
      "type": "string",
      "description": "Identity of the applicant whose assets were retrieved. Mirrors ContentPlan.applicant_id. Required (T4 needs an addressable owner for the structured rosters)."
    },

    "schema_version": {
      "type": "string",
      "description": "EvidencePool schema version. Format: 'v<major>.<minor>' (e.g. 'v0.1'). Required so consumers can apply compat shims when the schema evolves."
    },

    "created_at": {
      "type": "string",
      "format": "date-time",
      "description": "ISO-8601 timestamp of pool emission. T10 + UI may use this to detect stale evidence (e.g. roster updated after pool was built)."
    },

    "requirement_ids": {
      "type": "array",
      "items": { "type": "string" },
      "default": [],
      "description": "List of requirement_ids that drove retrieval. Provides a fast 'did T4 fetch evidence for this requirement?' check for T6 / T10 without scanning items."
    },

    "sources": {
      "type": "array",
      "items": { "$ref": "#/$defs/Source" },
      "default": [],
      "description": "Catalog of sources T4 consulted. One entry per distinct roster table / document collection / external feed. Each item references one of these via Source.source_id."
    },

    "items": {
      "type": "array",
      "items": { "$ref": "#/$defs/EvidenceItem" },
      "description": "The retrieved evidence rows. The core payload of the pool. Order is informational; consumers should look up by `evidence_id`."
    },

    "retrieval_summary": {
      "$ref": "#/$defs/RetrievalSummary",
      "description": "Per-requirement retrieval results: how many items per requirement, which kinds satisfied (vs missed), which `evidence_policy.minimum_rows` thresholds were met. Used by T6 to short-circuit fallback decisions."
    }
  },

  "$defs": {
    "Source": {
      "type": "object",
      "additionalProperties": false,
      "required": ["source_id", "source_kind"],

      "properties": {
        "source_id":   { "type": "string", "description": "Stable id within the pool. Items reference this via EvidenceItem.source_id." },
        "source_kind": {
          "type": "string",
          "enum": ["roster_row", "document_chunk", "external_reference", "manual_upload", "operator_note"]
        },
        "source_label": { "type": "string", "description": "Human-readable name (e.g. 'Patents Roster v2026Q1', '2025 사업계획서 prior submission')." },
        "source_uri":   { "type": "string", "description": "URI / path / DSN where the source lives. Local DB DSN, file path, or external URL. Optional for operator_note." },
        "source_table": { "type": "string", "description": "For roster_row: the logical table name (e.g. 'patents', 'papers', 'rd_projects'). Empty otherwise." },
        "trust_level":  { "type": "string", "enum": ["authoritative", "verified", "external", "operator_supplied", "uncertain"], "default": "verified" },
        "last_updated": { "type": "string", "format": "date-time", "description": "When the source itself was last updated (not when the pool was built). Surfaces staleness." }
      }
    },

    "RetrievalSummary": {
      "type": "object",
      "additionalProperties": false,
      "properties": {
        "per_requirement": {
          "type": "array",
          "items": {
            "type": "object",
            "required": ["requirement_id", "matched_count"],
            "properties": {
              "requirement_id": { "type": "string" },
              "matched_count":  { "type": "integer", "minimum": 0 },
              "kinds_used":     { "type": "array", "items": { "type": "string" }, "default": [] },
              "kinds_missing":  { "type": "array", "items": { "type": "string" }, "default": [], "description": "evidence_policy.acceptable_kinds the retrieval could not satisfy." },
              "minimum_rows_met": { "type": "boolean" },
              "notes":          { "type": "string", "description": "Free-text retrieval-side audit (e.g. '2 patents found within recency window; 1 dropped due to anonymisation policy')." }
            }
          }
        },
        "total_items":               { "type": "integer", "minimum": 0 },
        "requirements_fully_satisfied": { "type": "integer", "minimum": 0 },
        "requirements_partial":      { "type": "integer", "minimum": 0 },
        "requirements_missing":      { "type": "integer", "minimum": 0, "description": "Drives T6 fallback to author_manual." }
      }
    }
  }
}
```

(`EvidenceItem` is defined in §5.)

## 5. EvidenceItem Schema

```jsonc
{
  "EvidenceItem": {
    "type": "object",
    "additionalProperties": false,

    "required": [
      "evidence_id",
      "source_kind",
      "source_id",
      "provenance",
      "usable_for_generation"
    ],

    "properties": {
      "evidence_id": {
        "type": "string",
        "description": "Stable id within the pool. Format suggestion: 'ev:<source_id>:<row_or_chunk_id>'. Referenced by ContentPlan.BlockSpec.evidence_refs[*].evidence_id and by T10 grounding checks. Must be unique within the pool."
      },

      "requirement_id": {
        "type": "string",
        "description": "FK to RequirementIndex (T3 output). The requirement this evidence was retrieved for. Multiple items may share a requirement_id; one item may also satisfy multiple requirements (in which case T4 emits one item per requirement_id with the same row_id, distinct evidence_id)."
      },

      "source_kind": {
        "type": "string",
        "enum": ["roster_row", "document_chunk", "external_reference", "manual_upload", "operator_note"],
        "description": "Type of source. See §6."
      },

      "source_id": {
        "type": "string",
        "description": "FK to EvidencePool.sources[*].source_id. Lets consumers look up the full source record (URI, trust level, last_updated) without duplicating it on every item."
      },

      "source_table": {
        "type": "string",
        "description": "For source_kind=='roster_row': the logical table name (mirrors Source.source_table, denormalised for query convenience). Empty otherwise."
      },

      "row_id": {
        "type": "string",
        "description": "Primary key in the roster table for source_kind=='roster_row'. Empty for non-roster items."
      },

      "document_id": {
        "type": "string",
        "description": "For source_kind=='document_chunk' or 'manual_upload': the source document identifier (e.g. a prior 사업계획서 hash). Empty otherwise."
      },

      "chunk_id": {
        "type": "string",
        "description": "For source_kind=='document_chunk': the chunk id within the document (e.g. paragraph offset). Empty otherwise."
      },

      "title": {
        "type": "string",
        "description": "Short human-readable label. For roster_row, often the canonical title field (patent title, paper title, project name, award name)."
      },

      "text": {
        "type": "string",
        "description": "Full text of the evidence (for document_chunk: the full chunk; for roster_row: the canonical narrative field; for external_reference: an excerpt). May be long; prompt builders should prefer `snippet`."
      },

      "structured_fields": {
        "type": "object",
        "description": "For roster_row: typed columns from the row (e.g. {patent_number, application_date, inventors, claim_count}). Free-form object; the keys depend on source_table.",
        "additionalProperties": true
      },

      "snippet": {
        "type": "string",
        "description": "Compact form for prompt insertion (≤ ~300 chars). T8 prompt builder uses this in the ## Evidence block to keep prompts within context budget. Falls back to a truncated `text` if missing."
      },

      "relevance": {
        "type": "number",
        "minimum": 0.0,
        "maximum": 1.0,
        "description": "Retrieval-side score. RAG cosine similarity for document_chunk; structured-match score (e.g. recency-weighted relevance) for roster_row; external-feed similarity for external_reference. Drives ordering within the prompt."
      },

      "confidence": {
        "type": "number",
        "minimum": 0.0,
        "maximum": 1.0,
        "description": "Planner-side confidence that this evidence actually answers the requirement. Distinct from `relevance` (structural similarity); confidence is plan-level fitness. Below-threshold items may still appear in the pool with `usable_for_generation: false` for operator review."
      },

      "provenance": {
        "$ref": "#/$defs/Provenance",
        "description": "Required. Citation trail for this item — where it came from, how it was extracted, when, by what method, with what trust level. See §7."
      },

      "sensitivity": {
        "type": "string",
        "enum": ["public", "internal", "confidential", "restricted"],
        "default": "internal",
        "description": "Sensitivity classification of the evidence. Drives anonymisation requirements at prompt-build time (T8) and review escalation at T10."
      },

      "anonymisation_required": {
        "type": "string",
        "enum": ["none", "redact_names", "redact_numbers", "aggregate_only"],
        "default": "none",
        "description": "Mirrors EvidencePolicy.anonymisation. T8 must apply this transform before the evidence reaches the prompt."
      },

      "usable_for_generation": {
        "type": "boolean",
        "description": "Required. False for items below confidence threshold, items in conflict, or items flagged by the operator. False items still appear in the pool (for audit and operator review) but T6 must not include them in BlockSpec.evidence_refs[*]."
      }
    }
  }
}
```

## 6. Evidence Source Types

`source_kind` is a closed five-value enum. Each kind has different retrieval mechanics, different provenance fields, and different trust expectations.

| `source_kind` | Description | Provenance shape | Default trust |
|---|---|---|---|
| **`roster_row`** | A row in a structured roster (patents, papers, R&D projects, awards, customers, certifications, personnel, financial_records, performance_metrics). | `source_table` + `row_id` mandatory. Optional `extraction_query` if the row was matched via a structured query (e.g. "patents where year ≥ 2023"). | `authoritative` (the applicant's own canonical record) |
| **`document_chunk`** | A chunk extracted from a prior applicant document (previous 사업계획서, 결과보고서, technical reports). | `document_id` + `chunk_id` mandatory. `extraction_method = "vector_retrieval"`. Optional `embedding_model` reference. | `verified` (operator-uploaded; correct content but may be context-shifted) |
| **`external_reference`** | A row or fragment from an external knowledge source (industry stats, regulation text, market reports, academic abstracts). | `source_uri` mandatory. `extraction_method = "external_fetch"`. Optional `fetch_timestamp`. | `external` (third-party; trust depends on Source.trust_level) |
| **`manual_upload`** | A document or row uploaded by the operator at retrieval time, outside the standard roster workflow (e.g. a one-off PDF specific to this submission). | `document_id` mandatory. `extraction_method = "operator_upload"`. | `operator_supplied` |
| **`operator_note`** | Free-form text the operator entered directly to satisfy a requirement (e.g. "We held 3 KIPRIS patents in 2024 — list TBD"). | `extraction_method = "operator_note"`. `source_uri` empty. | `operator_supplied` (lowest trust unless explicitly upgraded) |

The five kinds map to retrieval engines — a structured query layer for `roster_row`, a vector store for `document_chunk`, an external HTTP / API client for `external_reference`, a per-pool upload bucket for `manual_upload`, and a per-pool note buffer for `operator_note`. T4 implementations may wire any subset of these; the schema accommodates all five.

## 7. Provenance and Citation Model

Every `EvidenceItem` MUST carry a `provenance` object. This is the single field that makes T10 grounding checks possible: when an LLM-generated `evidence_fill` value is reviewed, every factual claim must resolve to a citable provenance trail.

```jsonc
{
  "Provenance": {
    "type": "object",
    "additionalProperties": false,
    "required": ["source_kind", "extraction_method", "extracted_at"],

    "properties": {
      "source_kind": {
        "type": "string",
        "enum": ["roster_row", "document_chunk", "external_reference", "manual_upload", "operator_note"],
        "description": "Mirrors EvidenceItem.source_kind. Denormalised so provenance is self-contained for audit even if the parent item record is lost."
      },

      "source_uri": {
        "type": "string",
        "description": "URI / path / DSN of the original source. For roster_row: the table name + row PK. For document_chunk: the document path + chunk offset. For external_reference: the URL fetched."
      },

      "source_table": { "type": "string", "description": "For roster_row only." },
      "row_id":       { "type": "string", "description": "For roster_row only." },
      "document_id":  { "type": "string", "description": "For document_chunk / manual_upload." },
      "chunk_id":     { "type": "string", "description": "For document_chunk only." },

      "extraction_method": {
        "type": "string",
        "enum": [
          "structured_query",       // SQL / DataFrame query on a roster
          "vector_retrieval",       // RAG cosine similarity over embeddings
          "keyword_match",          // simple keyword / regex on a document
          "external_fetch",         // HTTP / API call to an external source
          "operator_upload",        // operator-uploaded file at retrieval time
          "operator_note",          // free-form operator entry
          "llm_query_rewrite"       // LLM-rewritten query that drove vector_retrieval; always paired with the underlying retrieval method
        ]
      },

      "extracted_at": {
        "type": "string",
        "format": "date-time",
        "description": "When this specific evidence row was retrieved by T4. Distinct from EvidencePool.created_at (the whole pool's timestamp) — items may be reused across pool revisions."
      },

      "trust_level": {
        "type": "string",
        "enum": ["authoritative", "verified", "external", "operator_supplied", "uncertain"],
        "description": "Trust classification at extraction time. May be downgraded later (e.g. to 'uncertain') if T6 detects conflicting evidence."
      },

      "retrieval_score": {
        "type": "number",
        "minimum": 0.0,
        "maximum": 1.0,
        "description": "Raw retrieval engine score (cosine similarity, BM25, structured-match weight). Distinct from EvidenceItem.relevance which may be normalised."
      },

      "extractor_version": {
        "type": "string",
        "description": "Version tag of the retrieval engine / extractor. Lets the operator detect items extracted by an old retrieval logic when the engine is upgraded."
      },

      "citation_text": {
        "type": "string",
        "description": "Operator-facing citation string. E.g. '특허 KR10-2024-0123456 — 2024-03-15 출원'. Used by the UI to render the source under the generated content."
      }
    }
  }
}
```

### Required citation fidelity

The provenance contract is asymmetric — at minimum every item must answer:

- **Where?** `source_uri` (or `source_table` + `row_id` for rosters) so any reader can find the original.
- **How?** `extraction_method` so the retrieval logic is auditable.
- **When?** `extracted_at` so staleness is detectable.
- **Trust?** `trust_level` so T6 / T10 can apply trust-based escalation.

`citation_text` is operator-facing; the structured fields above are machine-facing. Both are required for a well-formed item.

## 8. Relationship to RequirementSpec

T4 retrieval is **driven entirely** by `RequirementIndex` (T3 output). The flow per requirement:

```
RequirementSpec (T3 output)
   │
   │   .data_classification == "evidence_fill"  (or "author_manual" with gathered_evidence)
   │   .evidence_policy.acceptable_kinds = ["patents", ...]
   │   .evidence_policy.minimum_rows = 3
   │   .evidence_policy.preferred_recency_years = 3
   │   .evidence_policy.anonymisation = "redact_names"
   │
   ▼
T4 retrieval per (requirement_id, acceptable_kind):
   │   - For "patents" → query the patents roster for rows ≤ 3 years old
   │   - For "papers"  → vector search over the papers BibTeX
   │   - For "industry_stats" → external feed query
   │
   ▼
Each retrieved row → EvidenceItem:
   │   - evidence_id = "ev:<source_id>:<row_id>"
   │   - requirement_id = (the requirement that drove retrieval)
   │   - source_kind = matches the source's kind
   │   - text / structured_fields / snippet from the source
   │   - provenance.extraction_method = "structured_query" / "vector_retrieval" / ...
   │   - provenance.extracted_at = now
   │   - sensitivity / anonymisation_required derived from EvidencePolicy
   │   - usable_for_generation = (relevance ≥ threshold AND trust ≥ minimum)
   │
   ▼
Aggregate per-requirement summary:
   │   - matched_count = len(items for requirement_id)
   │   - minimum_rows_met = matched_count ≥ EvidencePolicy.minimum_rows
   │   - kinds_missing = acceptable_kinds with zero matches
```

### Escalation when retrieval fails

When `RetrievalSummary.per_requirement[i].minimum_rows_met == false`, T6 must escalate the requirement at allocation time:

| Retrieval outcome | T6 action | `BlockSpec.category` |
|---|---|---|
| `matched_count >= minimum_rows` and quality is high | accept | `evidence_fill` |
| `matched_count >= minimum_rows` but `kinds_missing` includes critical kinds | flag for operator review | `evidence_fill` with `requires_author_review = true` |
| `matched_count < minimum_rows` | escalate to manual | `author_manual` with `author_stub.reason = "missing_evidence"`, `author_stub.gathered_evidence = <whatever T4 found>` |
| `matched_count == 0` and the requirement is `evidence_fill` | hard escalate | `author_manual` with `gathered_evidence = []` |

This is the **single mechanism** that prevents fact fabrication: when the LLM has no evidence to summarise, it is never asked to summarise.

## 9. Relationship to GlobalPlan

`BlockSpec.evidence_refs[*].evidence_id` resolves into `EvidencePool.items[*].evidence_id`. The contract:

- Every `evidence_id` cited in a `BlockSpec` MUST appear as an `EvidenceItem` in the pool referenced by `ContentPlan.evidence_pool_refs`.
- The cited item MUST have `usable_for_generation = true`.
- The cited item's `requirement_id` MUST equal the citing `BlockSpec.requirement_id` (one block, one requirement; evidence is requirement-scoped).
- Anonymisation: `EvidenceItem.anonymisation_required` overrides the `EvidencePolicy.anonymisation` default at T8 prompt-build time. T8 applies the transform before the evidence reaches the prompt.

T8 prompt construction pseudocode (informational, not a contract):

```
for block in content_plan.blocks:
    if block.category == "evidence_fill":
        evidence_items = [
            evidence_pool.items[ref.evidence_id]
            for ref in block.evidence_refs
            if evidence_pool.items[ref.evidence_id].usable_for_generation
        ]
        evidence_block_text = format_evidence_block(
            evidence_items,
            anonymisation_per_item=True,
        )
        prompt = build_draft_prompt(
            ...,
            evidence_block=evidence_block_text,  # NEW additive prompt block
        )
```

T10 review pseudocode (informational):

```
for accepted in accepted_evidence_fill_blocks:
    cited_ids = {ref.evidence_id for ref in accepted.spec.evidence_refs}
    for claim in extract_claims(accepted.value):
        if not any(claim_grounded_in(claim, evidence_pool[cid]) for cid in cited_ids):
            reject(accepted, reason="evidence_grounding_failed")
```

Stage 8 baseline (`STAGE8_REVIEW_BASELINE.md`) is preserved — these are *additional* checks layered on top of the existing six (instruction contamination, heading contract, slot shape, bullet entry, sibling repetition, cross-section repetition), not replacements.

## 10. Validation Rules

These rules are partly enforced by JSON-schema constraints (§4, §5, §7) and partly by T4 / T6 / T10 cross-checks.

1. **`evidence_id` is unique within a pool.** Schema-level: T4 must guarantee uniqueness at emission time. Suggested format `ev:<source_id>:<row_or_chunk_id>` makes collisions structurally unlikely.
2. **`evidence_fill` cannot reference missing evidence.** T6 cross-check: every `BlockSpec.evidence_refs[*].evidence_id` resolves to an `EvidenceItem` in the pool with `usable_for_generation = true`. Dangling references are a planner bug.
3. **Each `EvidenceItem` must have a complete `provenance`.** Schema-level: `provenance.{source_kind, extraction_method, extracted_at}` are required. Items missing provenance are invalid and must not be emitted.
4. **Sensitive evidence requires author review.** T6 cross-check: when `EvidenceItem.sensitivity ∈ {"confidential", "restricted"}`, the citing `BlockSpec.requires_author_review` MUST be `true`. T10 may still accept the patch but the operator review path is mandatory.
5. **Low-confidence evidence cannot be used without review.** T4 emission: items with `confidence < threshold` (operator-configurable, suggested default `0.4`) MUST have `usable_for_generation = false`. Operator may upgrade them via UI; until then T6 cannot include them in `BlockSpec.evidence_refs[*]`.
6. **Generated text may summarise evidence but not invent facts.** T10 enforcement: every factual claim in an accepted `evidence_fill` value must trace to at least one cited `EvidenceItem`. The grounding check rejects values whose claims do not resolve. This is the contract that makes the four-category model meaningful.
7. **`requirement_id` consistency.** Each `EvidenceItem.requirement_id` MUST exist in `EvidencePool.requirement_ids` AND MUST exist in the upstream `RequirementIndex`. Orphan items (with no requirement) are valid only if `requirement_id` is empty AND the item is operator-uploaded for general reference.
8. **Source registry consistency.** Every `EvidenceItem.source_id` MUST resolve to a `Source` in `EvidencePool.sources`. T4 emission must populate the registry before items are added.
9. **Anonymisation must propagate.** When `EvidenceItem.anonymisation_required != "none"`, T8 prompt builder MUST apply the corresponding transform. Failure to do so is a Stage 8 review escalation (sensitive content reaching the prompt without anonymisation triggers `requires_author_review`).
10. **Schema version pinning.** `EvidencePool.schema_version` MUST be a string matching `r"^v\d+\.\d+$"`. Consumers fail closed when reading a future-major schema they do not support.
11. **Stale pool detection.** When `Source.last_updated > EvidencePool.created_at` for any cited source, T6 / UI MAY flag the pool as stale and trigger a re-retrieval prompt. Not enforced at the schema level but documented as the operator-side workflow.
12. **External references carry trust level.** `Source.trust_level` MUST be set for `source_kind == "external_reference"`; defaults to `"external"`. Items deriving from low-trust external sources should not be `usable_for_generation` without explicit operator approval.

## 11. Open Questions

These gaps are deliberate. Each requires an operator-level decision before the corresponding implementation phase begins.

1. **Roster format.** No concrete schema for the structured rosters (patents, papers, R&D, awards, customers, etc.). Should each be a separate `roster.<table>.json` sidecar, a single `roster.json` with sub-collections, or a tiny embedded SQLite DB? Same question raised in [`V2_GLOBAL_PLAN_SCHEMA.md`](V2_GLOBAL_PLAN_SCHEMA.md) §14 Q3 and [`V2_REQUIREMENT_SPEC_SCHEMA.md`](V2_REQUIREMENT_SPEC_SCHEMA.md) §11 — still unresolved. Likely deserves its own `V2_ROSTER_SCHEMA.md` design doc.
2. **Embedding / vector store strategy.** For `document_chunk` retrieval, what embedding model? What chunk size? Where are the embeddings cached? The existing `src/retrieval/store.py` (ChromaDB) is the v1 vector store but it indexes the form's IR units, not applicant documents. v2 may reuse it, run a parallel ChromaDB collection, or migrate to a different store entirely. **Open.**
3. **External source trust policy.** Industry stats / regulation feeds may be high-trust (KIPO patent search) or low-trust (random web scrape). What's the operator's decision policy? Per-source allowlist? Per-feed `trust_level` override? **Open.**
4. **Confidence scoring.** `EvidenceItem.confidence` is `float ∈ [0, 1]` with no defined meaning. Calibration options: extractor self-evaluation, downstream T10 success rate, operator acceptance rate, or some combination. Same question as `RequirementSpec.confidence` ([`V2_REQUIREMENT_SPEC_SCHEMA.md`](V2_REQUIREMENT_SPEC_SCHEMA.md) §11 Q8). **Open.**
5. **Evidence refresh / versioning.** When the applicant's roster updates, do existing `EvidencePool` instances become stale? Three options: (a) immutable per-`pool_id` (operator must re-retrieve manually), (b) mutable in place (T4 re-runs and updates items by `evidence_id`), (c) versioned with `pool_id` suffix and old pools archived. Versioning interacts with `BlockSpec.evidence_refs[*].evidence_id` — re-retrieval may invalidate cited IDs. **Open.**
6. **UI review flow for sensitive / low-confidence evidence.** When an item is flagged `usable_for_generation = false`, the operator reviews it in the UI. Where in the UI? Inline with the block being generated, or a separate review queue at retrieval time? Affects how the schema's `usable_for_generation` field is expected to flip during operator review. **Open.**
7. **Deduplication policy.** When the same patent appears in two roster snapshots (e.g. last year and this year), should T4 emit two `EvidenceItem`s or one? Affects how `requirement_id` mapping works (one item, two requirements, vs two items with same `row_id`). **Open.**
8. **Cross-pool sharing.** A given roster row (e.g. KR10-2024-0123456 patent) may serve multiple templates / submissions for the same applicant. Does each template's pool re-retrieve, or do pools share a per-applicant evidence cache? Caching reduces retrieval cost; cross-pool sharing complicates the immutability question above. **Open.**

## 12. Non-Goals

Explicit statements of what this document does **not** introduce:

- **No retrieval implementation.** No retrieval engine, no SQL query builder, no vector store client, no external API client.
- **No vector DB implementation.** The schema accommodates `document_chunk` retrieval but does not specify a vector store backend or embedding model. Phase 5 of the v2 roadmap ([`ARCHITECTURE_V2_GLOBAL_PLANNING.md`](ARCHITECTURE_V2_GLOBAL_PLANNING.md) §9) is the home for that decision.
- **No prompt changes.** [`STAGE5_PROMPT_BASELINE.md`](STAGE5_PROMPT_BASELINE.md) S5-I6 / S5-I7 invariants are preserved. The eventual `## Evidence` block is a future additive change, not implied by this schema.
- **No Stage 4 / Stage 5 / Stage 6 changes.** v1 baselines stay green. The schema describes data; the integration into the Stage 4-evolved T7 / T8 paths is described in [`V2_GLOBAL_PLAN_SCHEMA.md`](V2_GLOBAL_PLAN_SCHEMA.md) §11–§12 and [`V2_REQUIREMENT_SPEC_SCHEMA.md`](V2_REQUIREMENT_SPEC_SCHEMA.md) §9, not here.
- **No reconstruction changes.** [`STAGE9_RECONSTRUCTION_BASELINE.md`](STAGE9_RECONSTRUCTION_BASELINE.md) S9-I1 through S9-I9 are unaffected. Evidence does not flow into `Patch.value`; only the LLM-generated summary that cites it does.
- **No GPU required.** The structured-query retrieval path (`source_kind == "roster_row"`) is CPU-only. Vector retrieval (`document_chunk`) may use a GPU at the embedding-layer side, but the schema is GPU-agnostic.
- **No tests added.** Schema validation, retrieval-mock tests, and round-trip tests are deferred to a later task that may add `tests/test_evidence_pool_schema.py` if the operator approves.
- **No CLAUDE.md guardrails added.** Like `V2_GLOBAL_PLAN_SCHEMA.md` and `V2_REQUIREMENT_SPEC_SCHEMA.md`, this is a draft schema, not a frozen baseline. A "Stage T4 baseline" rule is premature.

The full v2 implementation roadmap (Phases 1-5) lives in [`ARCHITECTURE_V2_GLOBAL_PLANNING.md`](ARCHITECTURE_V2_GLOBAL_PLANNING.md) §9. This document describes the contract that T4 emits; it does not describe how to build T4.

---

## Cross-references

- [`ARCHITECTURE.md`](ARCHITECTURE.md) — current Stage 1-9 architecture (canonical for shipped behavior).
- [`ARCHITECTURE_V2_GLOBAL_PLANNING.md`](ARCHITECTURE_V2_GLOBAL_PLANNING.md) — v2 11-stage architecture; T4 is described in §3 + §4.
- [`V2_FIELD_FLOW_NOTES.md`](V2_FIELD_FLOW_NOTES.md) — verified field flow across Stages 1-9; defines what T4 may NOT modify (IR, scaffold, RequirementIndex).
- [`V2_REQUIREMENT_SPEC_SCHEMA.md`](V2_REQUIREMENT_SPEC_SCHEMA.md) — upstream producer; `RequirementSpec.evidence_policy` drives T4 retrieval shape.
- [`V2_GLOBAL_PLAN_SCHEMA.md`](V2_GLOBAL_PLAN_SCHEMA.md) — downstream consumer; `BlockSpec.evidence_refs[*].evidence_id` resolves into this pool.
- [`V2_ARCHITECTURE_REVIEW_SUMMARY.md`](V2_ARCHITECTURE_REVIEW_SUMMARY.md) §6 — recommended next branches; this branch (`feature/v2-evidence-pool-schema`) is the first listed.
