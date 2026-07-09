# Architecture

## Purpose

AIDA is an LLM-based system for partial, natural-language-driven editing and
automated drafting of HWP/HWPX documents.  A semantic Intermediate Representation
(IR) bridges the original format and LLM processing, preserving document
structure while generating or editing content.

> **Forward-looking direction**: see
> [`ARCHITECTURE_V2_GLOBAL_PLANNING.md`](ARCHITECTURE_V2_GLOBAL_PLANNING.md)
> for the next-architecture design (template → requirements → RAG →
> proposal strategy → global content plan → block-level slots).  This
> document remains canonical for currently-shipped Stage 1-9 behavior;
> v2 captures the migration roadmap that addresses the documented
> limitations in the per-stage baselines.

---

## Invariants

Non-negotiable design principles across all phases.

1. **Separation of format and processing** — Raw HWPX is never passed to the LLM.
2. **Meaning-unit processing** — Documents are split into semantic units before processing.
3. **Partial edit approach** — Only targeted portions are modified; no full-document regeneration.
4. **Context-based processing** — Relevant context is retrieved and provided alongside the target.
5. **Document structure preservation** — Original formatting, layout, and styles are maintained.
6. **Deterministic fill first** — Prefer code-level direct fill over LLM generation when structured data suffices.
7. **Template fidelity** — The form's structural contract (sections, tables, markers, separators) is never broken by generation.

---

## Target Pipeline Architecture

The pipeline is organized into 9 layers.  Each layer has a clear input/output
contract.  Layers 1–4 run once per document+project pair; layers 5–9 run per
draftable slot.

```
┌─────────────────────────────────────────────────────────────────┐
│ L1  Template Analysis         (once per form)                   │
│     HWPX → IR → slot_class per unit                             │
│     + Template Scaffold (zone map, section hierarchy, labels)   │
├─────────────────────────────────────────────────────────────────┤
│ L2  Project Understanding     (once per background text)        │
│     background_text → ProjectBrief (identity, offering, tech,   │
│     execution, keywords)                                        │
├─────────────────────────────────────────────────────────────────┤
│ L3  Writing Spec              (once per document+project pair)  │
│     Template Scaffold + ProjectBrief → SlotPlan per unit        │
│     fill_mode: direct_fill / template_fill / llm_generate / skip│
├─────────────────────────────────────────────────────────────────┤
│ L4  Section Planning          (once per document)               │
│     Section Storyboard: sibling differentiation, year scoping,  │
│     topic assignment, anti-repetition constraints               │
├─────────────────────────────────────────────────────────────────┤
│ L5  Deterministic Fill        (per slot, no LLM)                │
│     direct_fill: brief value → patch (org name, product, etc.)  │
│     template_fill: scaffold pattern → patch (year labels, etc.) │
├─────────────────────────────────────────────────────────────────┤
│ L6  Controlled Generation     (per slot, LLM)                   │
│     Only for detail_slot and heading_field                       │
│     Input: brief + role + hard constraints                       │
│     Output: JSON {value, reasoning} or {skip, reasoning}        │
├─────────────────────────────────────────────────────────────────┤
│ L7  Content Normalization     (per slot, post-generation)        │
│     Strip duplicate markers, normalize multi-line, fix shape     │
├─────────────────────────────────────────────────────────────────┤
│ L8  Validation & Review       (per slot + cross-slot)            │
│     Heading contract, instruction contamination, sibling         │
│     repetition, slot shape, field-type length limits             │
├─────────────────────────────────────────────────────────────────┤
│ L9  Reconstruction            (per accepted patch)               │
│     EditPatch → HWPX XML modification via preserved metadata     │
│     Multi-paragraph cell writing, prefix prepend, style preserve │
└─────────────────────────────────────────────────────────────────┘
```

---

## Current Implementation Status

| Layer | Module(s) | Status |
|---|---|---|
| L1 Template Analysis | `ir/converter.py`, `slot_classifier.py`, `invariants.py`, `template_scaffold.py` | **Implemented** — IR conversion + slot classification + Template Scaffold (zone map, guidance index, table spec, section spec) cached per template at upload. |
| L2 Project Understanding | `project_brief.py` | **Implemented** — rule-based extraction with split representative/project-lead, cleaned English keywords. LLM-based fallback deferred. |
| L3 Writing Spec | `writing_spec.py`, `context_assembly.py` | **Implemented** — 5 fill modes: `direct_fill` / `template_fill` / `llm_generate` / `author_manual` / `skip`; guidance notes attached for guided LLM slots. |
| L4 Section Planning | `section_planner.py` | **Implemented** — deterministic role/topic assignment + sibling differentiation. |
| L5 Deterministic Fill | `editor.py` (`stream_draft`) | **Implemented** — org name, product name, keywords from brief. Template-based fill **planned**. |
| L6 Controlled Generation | `prompt_builder.py`, `editor.py` | **Implemented** — brief + role + constraints in prompt. |
| L7 Content Normalization | `content_normalizer.py` | **Implemented** — marker stripping, multi-line, duplicate fix. |
| L8 Validation & Review | `validator.py`, `draft_review.py` | **Implemented** — heading contract, contamination, repetition, shape. |
| L9 Reconstruction | `reconstructor.py`, `hwpx_engine.py` | **Implemented** — paragraph, heading, cell patching with style preservation. |

---

## V2 Implementation Status

> V2 adds a global planning layer above the per-slot Stage 1–9 pipeline.
> The table below distinguishes what is **implemented and shipping** from
> what is **design-only** (documented in
> [`ARCHITECTURE_V2_GLOBAL_PLANNING.md`](ARCHITECTURE_V2_GLOBAL_PLANNING.md)).

| Component | Location | Status |
|---|---|---|
| `ContentPlan` / `BlockSpec` / `TemplateAnchor` schema | `src/planning/global_plan.py` | **Implemented** — `validate_content_plan()`, 30 tests |
| `GlobalPlan` validator | `src/planning/global_plan.py` | **Implemented** |
| `ContentPlan` builder | `src/planning/content_plan.py` | **Implemented** — `build_content_plan()`, 19 tests |
| `PatchTarget.block_index` | `src/pipeline/patch_contract.py` | **Implemented** — `int | None` for sub-unit block addressing |
| `HwpxEngineAdapter._apply_cell_block()` | `src/doc_engine/hwpx_adapter.py` | **Implemented** — block-indexed cell patching, 18 tests |
| Stage 4 — `content_plan` input seam | `src/pipeline/writing_spec.py` | **Implemented** — optional `content_plan` dict → v2 metadata on `WritingSpec` (`v2_block_id`, `v2_requirement_id`, `v2_category`, `v2_evidence_refs`, `v2_llm_directive`) |
| Stage 5 — v2 plan prompt block | `src/pipeline/prompt_builder.py` | **Implemented** — `format_v2_plan_block()` + `plan_block` kwarg; renders `topic` and `must_include` from `v2_llm_directive`; zero byte change when absent |
| Stage 8 — plan-aware warnings | `src/pipeline/draft_review.py` | **Implemented** — `validate_v2_review()` returns passive warning list; never blocks |
| Stage 6 orchestration wiring | `src/pipeline/editor.py` | **Implemented** — v2 metadata threaded from `WritingSpec` → prompt → warnings |
| Live API `content_plan` plumbing | `src/api/models.py`, `src/api/router.py`, `src/pipeline/editor.py` | **Implemented** — `DraftRequest.content_plan: dict \| None = None`; router validates with `validate_content_plan()` and rejects invalid plans with HTTP 400; `stream_draft(*, content_plan=...)` forwards to both `build_writing_spec()` call sites. Browser sends `{background_text}` only; omitting `content_plan` is zero-change. |
| `PatchSource` v2 traceability | `src/pipeline/patch_contract.py` | **Implemented** — `v2_requirement_id`, `v2_block_id`, `v2_category` fields on `PatchSource`; `_attach_v2_source_to_patch_dict()` + `_build_draft_trace()` in `editor.py` embed v2 source into the accepted `patch_dict` payload when `WritingSpec` has v2 metadata. **Limitation**: the HWPX reconstruction `Patch.source.v2_*` remain `None` in the live approve path — `WritingSpec` is not available at reconstruction time. Full reconstruction-time traceability is deferred. |
| Generation-side `block_index` matching | `src/pipeline/writing_spec.py`, `src/pipeline/editor.py` | **Implemented (Step 3A)** — `_plan_sub_blocks()` returns sorted non-None `block_index` values from the plan for a given `unit_id`; `stream_draft()` expands table-cell units with explicit sub-block plan entries into one virtual copy per `block_index` before the main loop; each copy carries `{"block_index": <int>}` so `_attach_v2_meta()` can match the correct plan block; `patch_dict` gains `"block_index": <int>` for sub-cell patches. |
| `EditPatch.block_index` + `patch_from_edit_patch()` plumbing | `src/pipeline/models.py`, `src/pipeline/patch_contract.py` | **Implemented (Step 3B)** — `EditPatch` gains optional `block_index: int \| None = None`; `patch_from_edit_patch()` copies `edit_patch.block_index` into `PatchTarget.block_index` for table-cell units; `HwpxEngineAdapter._apply_cell_block()` is now reachable via the live `/approve/multi` path; Pydantic v2 parses `block_index` in `MultiApproveRequest.patches` transparently. |
| Strategy schema | `docs/V2_PROPOSAL_STRATEGY_SCHEMA.md` | **Design document** — not yet a code artifact |
| Evidence pool / Roster schema | `docs/` | **Design documents** — not yet integrated as live data sources |
| RAG retrieval layer | — | **Not implemented** — deferred |
| Global plan → Stage 6 enforcement | — | **Not implemented** — plan metadata reaches Stage 5 prompt; LLM output is not constrained by it |

### V2 data flow (current runtime)

```
Background text + HWPX template
         │ (Stage 1–3 — unchanged)
         ▼
    IR + Template Scaffold + ProjectBrief
         │ (Stage 4)          ↑
         ▼                    │ ContentPlan (optional)
    WritingSpec  ◄────────────┘
    [v2_block_id, v2_category, v2_evidence_refs, v2_requirement_id, v2_llm_directive
     attached when ContentPlan present; all None otherwise]
         │ (Stage 5)
         ▼
    LLM prompt  ◄──  format_v2_plan_block() (injected only when v2 metadata present)
         │ (Stage 6 — unchanged transport)
         ▼
    LLM raw output
         │ (Stage 7 — unchanged normalization)
         ▼
    normalized value
         │ (Stage 8)
         ▼
    review verdict (bool, str)            ← review_draft_output() — unchanged
  + validate_v2_review() → [warnings]     ← passive, non-blocking, empty when no v2 metadata
         │ (Stage 9 — unchanged reconstruction)
         ▼
    HWPX patch applied
```

When no `ContentPlan` is passed: all v2 fields remain `None`, no plan block is
injected, `validate_v2_review()` is not called, and the pipeline output is
byte-identical to the Stage 1–9 baseline behavior.

---

## V2 Integration Principles

These principles govern every v2 additive change and must not be violated
when extending v2 further:

1. **Strictly additive** — V2 code is added alongside v1 code, never replacing it.
   All v2 entry points are guarded by `if content_plan is not None` or equivalent.
2. **Backward-compatible by default** — Every v2 parameter defaults to `None` or `""`.
   Existing call sites pass zero new arguments and produce byte-identical output.
3. **Non-blocking warnings** — `validate_v2_review()` returns `list[str]`, never
   raises, and is never used as a pass/fail gate.  Stage 8 blocking logic
   (`review_draft_output`) is untouched.
4. **Stage 6 is not modified** — The LLM transport layer remains a pure pass-through.
   Plan guidance reaches the model only through the Stage 5 prompt text.
5. **Frozen dataclass safety** — `WritingSpec` is `frozen=True`; v2 fields are
   attached via `dataclasses.replace()` after all v1 routing completes, so the
   five fill-mode routing paths are untouched.
6. **No unit_id encoding** — Block indices are carried in a separate `block_index`
   field on `PatchTarget` and `TemplateAnchor`, never appended to `unit_id` strings.

---

## V2 Current Limitations

These are intentional scope cuts for the current implementation phase, not bugs.
Each requires upstream architecture work to address:

1. **Plan does not constrain generation** — The `content_plan` injects a guidance
   block into the Stage 5 prompt, but the LLM is not structurally prevented from
   ignoring it.  No output shape enforcement beyond the Stage 8 passive warnings.
2. **Evidence is not grounded** — `evidence_fill` category triggers a prompt note
   and a Stage 8 warning when refs are missing, but evidence text is never
   retrieved or injected into the prompt.  RAG retrieval is not yet implemented.
3. **Plan does not override fill-mode routing** — `WritingSpec.fill_mode` is set
   by v1 Stage 4 rules; the v2 category is a parallel annotation, not a routing
   override.  An `evidence_fill` block still uses the v1-determined fill mode.
4. **Strategy not linked to content plan** — `docs/V2_PROPOSAL_STRATEGY_SCHEMA.md`
   documents the strategy→requirements→plan chain, but no code yet reads a
   strategy document to drive `build_content_plan()`.
5. **Block-level generation and reconstruction fully functional end-to-end** —
   Steps 3A and 3B are both shipped, and no browser code change was required.
   The LLM is called once per planned sub-block (`_plan_sub_blocks()` + virtual-unit
   expansion — Step 3A); the server emits `patch_dict["block_index"]` in each
   `unit_done` SSE event.  The browser stores the full `d.patch` object verbatim in
   `state.draftPatches` and retransmits it to `/approve/multi` without field projection
   — `block_index` is preserved in transit as a natural consequence of this design.
   On the server side, `EditPatch.block_index` is parsed by Pydantic v2
   (Step 3B), forwarded by `patch_from_edit_patch()` into `PatchTarget.block_index`
   (Step 3B), and dispatched to `_apply_cell_block()` in `HwpxEngineAdapter`.
   The complete path is:
   `patch_dict["block_index"]` → SSE `unit_done` → browser pass-through →
   `MultiApproveRequest` → `EditPatch.block_index` → `PatchTarget.block_index` →
   `_apply_cell_block()`.
   No remaining browser-side work is needed for this path.

---

## V2 Next Steps

Ordered by dependency:

1. **Evidence retrieval (RAG)** — Implement the roster / evidence-pool pipeline;
   populate `evidence_refs` in `BlockSpec` from retrieved rows.
2. **Plan → fill-mode override** — Allow `v2_category` to override Stage 4 routing
   (e.g. `evidence_fill` forces `llm_generate` with evidence context injected).
3. **Strategy → plan integration** — Write `build_content_plan_from_strategy()` that
   reads a `ProposalStrategy` document and produces a `ContentPlan`.
4. **Multi-block paragraph splitting** — Extend Stage 1 IR + Stage 9 adapter to
   support multiple addressable blocks per paragraph unit.
5. **Global deduplication** — Use the `ContentPlan` block topology to pre-assign
   unique topics before generation, replacing the streaming per-sibling repetition
   check with a pre-generation anti-repetition contract.

---

## Template Scaffold Layer (implemented)

### What it adds

Current L1 converts HWPX to IR and classifies each unit's slot type.  The
Template Scaffold adds a **reusable structural spec** derived from the form
itself — independent of any specific project.

### Template Scaffold contents

| Component | Description | Example |
|---|---|---|
| **Zone map** | Document divided into named zones by depth-1/2 headings | "1. 상용화 대상 제품·서비스 개요", "2. 추진 전략 및 계획" |
| **Section spec** | Per-section: expected topic, slot types, sibling count, guidance notes | Section "(가)" under "기술 원리" → tech_principle zone, 1-of-2 siblings |
| **Table spec** | Per-table: which cells are labels, which are fillable, row/col semantics | Summary table: row 0 = headers, col 0 = labels, col 1 = values |
| **Guidance index** | `※`-prefixed notes mapped to their target section | "※ 대상기술 원리를 통상의 지식을 가진 자가..." → applies to 기술 원리 zone |

### Why this matters

1. **Reusability** — The same form template produces the same scaffold regardless of project.  Scaffold can be cached and reused.
2. **Stronger context** — Each slot knows its zone, its guidance notes, and its neighbor structure before generation.
3. **Template-based fill** — Some slots (year labels, section markers, table headers) can be filled from the scaffold directly without project brief or LLM.

---

## Writing Spec (Intermediate Document Plan — implemented)

### What it adds

Combines Template Scaffold + ProjectBrief into a per-slot **Writing Spec** —
an explicit intermediate document plan that determines exactly what each slot
should contain before any LLM call happens.

### Writing Spec per slot

| Field | Source | Example |
|---|---|---|
| `slot_id` | IR | `tc_2_1_1` |
| `zone` | Template Scaffold | "Summary Table" |
| `slot_class` | L1 classification | `short_value_field` |
| `fill_mode` | Writing Spec logic | `direct_fill` |
| `source_field` | ProjectBrief field | `product_or_service_name` |
| `direct_value` | Brief lookup | `"AIDA"` |
| `guidance_note` | Template Scaffold | `"※ 상용화 대상 제품·서비스 명칭 작성"` |
| `section_role` | L4 storyboard | `"technology: primary aspect"` |
| `hard_contract` | Slot class rules | `"max 30 chars, no sentences"` |

### Fill mode decision tree (5 modes, post-Phase 4)

```
slot_class == short_value_field AND brief has matching value?
  → direct_fill (from brief)

slot_class == keyword_slot AND brief has keywords?
  → direct_fill (comma-separated from brief)

summary-table instruction cell with matching brief field?
  → template_fill (scaffold + brief, no LLM)

slot_class == instruction_or_example OR checklist_or_meta?
  → skip

slot_class == heading_field?
  → llm_generate (with heading contract)

slot_class == detail_slot AND guidance or storyboard role available?
  → llm_generate (with section role + guidance + anti-repetition)

SWOT body cell OR unguided detail slot without scaffold support?
  → author_manual (UI surfaces skeleton + ※ guidance for the user to write)

Otherwise:
  → skip
```

---

## IR Layer Design

The IR is split into two layers per unit.  The LLM only sees the semantic layer.

### Semantic layer (LLM-visible)

| Field | Description |
|---|---|
| `unit_id` | Stable identifier — set by code, never by LLM |
| `$type` | `paragraph`, `heading`, `table_cell`, `document`, `image` |
| `text` / `title` / `summary` | Editable content field |
| `slot_class` | Classification: `short_value_field`, `heading_field`, `detail_slot`, `keyword_slot`, `instruction_or_example`, `checklist_or_meta`, `non_fill_target` |
| `depth` | Heading depth (1–4); 0 for non-headings |
| `position` | Document order index |

### Structural layer (LLM-invisible, preserved for reconstruction)

| Field | Description |
|---|---|
| `preserved.styleIDRef` | HWPX style ID |
| `preserved.paraPrIDRef` | Paragraph property reference |
| `preserved.charPrIDRef` | Character property reference |
| `preserved.prefix` | Structural marker (e.g. `"- "`, `"○ "`) |
| `writable_fields` | Allowed fields per type: `paragraph→["text"]`, `heading→["title"]` |

---

## Pipeline Modules

| Module | Layer | Responsibility |
|---|---|---|
| `planning/global_plan.py` | V2 Planning | `validate_content_plan()` — schema validation for `ContentPlan` / `BlockSpec` / `TemplateAnchor` |
| `planning/content_plan.py` | V2 Planning | `build_content_plan()` — builds a `ContentPlan` from IR + template scaffold |
| `ir/converter.py` | L1 | HWPX → IR conversion |
| `ir/schema.py` | L1 | IR dataclass definitions, WRITABLE_FIELDS_MAP |
| `slot_classifier.py` | L1 | `classify_unit()` → 7 slot classes |
| `template_scaffold.py` | L1 | `extract_template_scaffold()` → zone map, guidance index, table spec, section spec |
| `section_skeletons.py` | L1/UI | `select_skeleton()` — 13 skeleton types for `author_manual` slots |
| `invariants.py` | L1 | `InvariantExtractor.extract()` — classification + document structure + scaffold |
| `project_brief.py` | L2 | `extract_project_brief()` — rule-based fact extraction |
| `context_assembly.py` | L3 | `ContextAssets` + `SlotContext` + `assemble_slot_context()` |
| `writing_spec.py` | L3 | `build_writing_spec()` → 5-mode plan per unit (direct / template / llm / manual / skip) |
| `section_planner.py` | L4 | `build_section_storyboard()` → `SectionRole` per unit |
| `prompt_builder.py` | L6 | `build_draft_prompt()`, `build_edit_prompt()`, guidance + already-covered blocks; `format_v2_plan_block()` (v2) |
| `content_normalizer.py` | L7 | `normalize_draft_value()`, `split_for_cell_lines()` |
| `draft_review.py` | L8 | `review_draft_output()` — post-generation + cross-zone checks; `validate_v2_review()` — passive v2 warnings (v2) |
| `validator.py` | L8 | `validate_semantic()`, `validate_patch()` |
| `preview_renderer.py` | Review | `render_document_html()`, `render_text_diff_html()` |
| `patch_contract.py` | Engine seam | `Patch` / `PatchTarget` / `PatchValue` / `PatchSource` |
| `doc_engine/base.py` | Engine seam | `DocumentEngine` protocol (runtime-checkable) |
| `doc_engine/hwpx_adapter.py` | L9 | `HwpxEngineAdapter` — wraps the 8 methods the drafting path uses |
| `doc_engine/memory_adapter.py` | L9 | `MemoryEngine` — in-memory engine for seam validation |
| `doc_engine/rhwp_adapter.py` | L9 | `RhwpAdapter` stub — gated by `AIDA_RHWP_ENABLED`; rhwp unavailable |
| `reconstructor.py` | L9 | `apply_patch()` → routes engine-agnostic Patch through adapter |
| `hwpx_engine.py` | L9 | Low-level HWPX ZIP/XML manipulation (driven by adapter only) |
| `editor.py` | Orchestrator | `stream_draft()`, `stream_edit()` — connects all layers |

---

## Model Routing

| Task | Model | Rationale |
|---|---|---|
| Project brief extraction | Code (regex) | Deterministic, <1ms |
| Slot classification | Code (rules) | Deterministic, <1ms |
| Slot planning | Code (rules) | Deterministic, <1ms |
| Section storyboard | Code (rules) | Deterministic, <1ms |
| Edit analysis (AnalyseStep) | API model (optional) | Complex reasoning |
| Content generation (draft/edit) | On-premises Qwen2.5-7B | Bulk generation |
| Template scaffold extraction | Code (rules) | Deterministic, extracted once at upload |
| Writing spec planning | Code (rules) | Deterministic, per slot |

---

## Validation Architecture

Real-document validation via `scripts/validate_draft.py`:

| Check Category | Checks | Method |
|---|---|---|
| Pre-generation (L1–L5) | Brief extraction, classification, planning, storyboard | Deterministic, no LLM |
| Generation (L6–L8) | Parse errors, heading contract, contamination, repetition, fact coverage | Post-generation analysis |

See `docs/VALIDATION_PROTOCOL.md` for the full acceptance scorecard.

---

## Tech Stack

| Category | Choice |
|---|---|
| Language | Python 3.11 |
| Web Framework | FastAPI |
| IR Format | JSON |
| Vector Store | ChromaDB (embedded) |
| LLM (on-premises) | Qwen2.5-7B-Instruct (vLLM, A100) |
| Package Manager | Poetry |
| Container | Docker + Compose |

---

## Known Limitations

1. **Intra-paragraph mixed formatting** — Only first run's charPrIDRef preserved.
2. **Position-encoded IDs** — Unit IDs encode child index; break on intermediate modification.
3. **Numbering reduced to plain text** — HWPX outline-numbering not reconstructed as live elements.
4. **No PDF conversion** — LibreOffice cannot read HWPX; visual verification requires Hangul.
5. **7B model quality ceiling** — Cross-zone repetition (5 pairs at 65%+ similarity) is a model-quality limit, not a code issue.

---

## Stage-2/3 TODO: guidance vs body presentation style

Korean form templates often format ※ guidance / 작성요령 text in a
distinct visual style (blue or red run color, italic, smaller font) while
body content uses the plain body style.  A future pipeline change should:

- Capture per-run color/italic hints at parse time as additive metadata
  (e.g. `preserved.style_hints: {"colored": true, "italic": true}`).  Do
  **not** use this as a standalone instruction detector — it is a weak
  signal that can produce false positives on emphasized content.
- At reconstruction time, force generated body content to inherit the
  normal body style / default text color, never the guidance style of an
  adjacent ※ paragraph.

Out of scope for the current Stage 1 work — recorded here so future
stages can pick it up without re-discovering the motivation.

---

## Document Engine Boundary (Phase 4 implemented)

### Rationale

L9 was implemented by a 3,500-line `hwpx_engine.py` (styles, layout, pages,
headers/footers, columns, captions, borders, …) plus a thin
`reconstructor.py`. The drafting pipeline actually uses **8 methods** of that
engine: `open`, `save`, `get_children`, `set_global_child`,
`clone_para_with_text`, `get_cell`, `set_cell_text`, `set_cell_text_multiline`.
The rest is unused by drafting.

AIDA's value is in **planning, generation, and validation** (L1–L8). Rendering
and apply/save now live behind a protocol that another engine (e.g. `rhwp`)
can implement. As of Phase 4, `reconstructor.py` no longer imports
`hwpx_engine` directly — it delegates to `HwpxEngineAdapter` via
engine-agnostic `Patch` objects.

### Responsibility split

| Concern | Owner |
|---|---|
| HWPX → IR parsing at upload | AIDA (`ir/converter.py`) — stays, but the converter only needs a read-only HWPX reader |
| Slot classification, scaffold extraction, brief, writing spec, section plan, prompt building, generation, review | AIDA (L1–L8) |
| Applying a patch to an open document | Document engine |
| Preserving style, layout, page setup, headers/footers | Document engine |
| Saving / exporting HWPX | Document engine |
| PDF / other export | Document engine (future, optional) |

### Patch JSON contract (AIDA → document engine)

The patch is document-engine-agnostic. It names **what to write, where, and in
what shape** — the engine decides how to realize it in the underlying format.

```json
{
  "patch_id": "pat_42",
  "op": "set_text",
  "target": {
    "unit_id": "tc_2_1_1",
    "kind": "table_cell",
    "table_id": "t_2",
    "row": 1, "col": 1
  },
  "value": { "text": "AIDA" },
  "shape": "cell_text",
  "source": {
    "fill_mode": "direct_fill",
    "brief_bucket": "product_or_service_name",
    "reasoning": "Direct fill from brief (product_or_service_name)"
  }
}
```

Supported `op` values (beta):

| op | shape | Target kinds |
|---|---|---|
| `set_text` | `paragraph` / `cell_text` | `paragraph`, `table_cell` |
| `set_title` | `heading` | `heading` |
| `set_cell_lines` | `cell_multiline` | `table_cell` (multi-line) |
| `skip` | — | any (no-op, carries `reasoning`) |

Deferred op values (out of beta): `insert_bullet`, `insert_paragraph_after`,
`delete_unit`, `replace_table`. These require structural edits and will land
when the document engine seam is stable.

### Engine interface

```python
# src/doc_engine/base.py
@runtime_checkable
class DocumentEngine(Protocol):
    def open(self, path: str, ir: dict) -> None: ...
    def apply(self, patch: Patch) -> None: ...
    def save(self, out_path: str) -> None: ...
```

`HwpxEngineAdapter` (in `src/doc_engine/hwpx_adapter.py`) wraps
`HwpxDocument` to satisfy this protocol. A future `RhwpAdapter` would
implement the same interface against `rhwp`; the AIDA pipeline does not
depend on which concrete engine is behind the protocol.

### WritingSpec fill modes (Phase 4 update)

| Mode | Slot kinds | Behavior |
|---|---|---|
| `direct_fill` | Identity slots (org, rep, lead, product, keywords) | Patch from brief, no LLM |
| `template_fill` | Summary-table product/keyword cells | Patch from scaffold + brief, no LLM |
| `llm_generate` | Headings, guided detail slots, summary narrative cells | Prompted generation with review |
| `author_manual` | SWOT body cells, unguided body narratives | No LLM; UI surfaces as manual-author with ※ guidance |
| `skip` | non_fill_target, checklist, missing-source identity | No patch emitted |

The `author_manual` mode is a beta scope cut: rather than asking the 7B model
to write long unguided narrative, the system surfaces those slots for the
user to author manually with the form's ※ guidance visible inline.
