# AIDA Architecture v2 — Global Planning + Block-Level Slots

> **Status**: forward-looking design document. Captures the architectural
> direction AIDA is moving toward, the limitations of the current
> slot-first pipeline that motivate it, and a phased migration plan.
> No runtime code reflects this yet — the current pipeline is the
> Stage 1-9 stack documented in
> [`ARCHITECTURE.md`](ARCHITECTURE.md) and the per-stage baselines.

## 1. Current Stage 1-9 architecture (slot-first) — summary

| Stage | What it does | Key seam |
|---|---|---|
| **L1 IR conversion** | HWPX bytes → semantic units (paragraphs, headings, table cells, blocks). Captures `preserved` style metadata per element and `instruction_table_candidate` hints. | Read-only of original XML; no edits. |
| **L2 Slot classification** | One `slot_class` per IR unit (`detail_slot`, `heading_field`, `non_fill_target`, `instruction_or_example`, `checklist_or_meta`, `short_value_field`, `keyword_slot`). | Pure intent labelling; no routing. |
| **L3 Template scaffold** | Zone map, section hierarchy with parent links, ※-guidance index, per-cell `TableFieldSpec` (incl. `is_check_only`). | One-shot per template; LLM-free. |
| **L4 WritingSpec** | Per-unit `fill_mode` ∈ `{direct_fill, template_fill, llm_generate, author_manual, skip}`; pulls per-slot guidance via ancestor walk. | The fan-out point — every downstream stage operates per-slot. |
| **L5 Section storyboard** | Sibling differentiation, year-section detection, topic-keyword inference. Produces `SectionRole` per unit. | Inputs to the prompt; no patch yet. |
| **L6 Prompt** | `build_draft_prompt` composes `[system, user]` from brief + role + guidance + already-covered + target. | Block-in / block-out; no hidden state. |
| **L7 LLM transport** | `_llm.stream(messages)`; chunks → `full_text`. No parse, no quality scoring, no retry. | Pure transport. |
| **L8 Normalization** | `normalize_draft_value`: strip leaked markers, strip heading numbering, multi-line collapse for prefixed slots. | Verdict-blind — still a string. |
| **L8' Review** | `validate_semantic` + `review_draft_output` (instruction contamination, heading contract, bullet-entry shape, sibling/zone repetition). Returns `(bool, str)` — no value mutation. | The accept/reject gate. |
| **L9 Reconstruction** | `HwpxReconstructor.apply_patch` → `HwpxEngineAdapter` → `clone_para_with_text` / `set_cell_text_blocks`. Reapplies `preserved.prefix` and heading `numbering`. | Pure XML mutation; no content judgment. |

**Per-stage baselines pinned in tests** under `tests/test_stage{1,2,3,4,5,6,7,8,9}_*_baseline.py` and `docs/STAGE{1..9}_*.md`. The contract surface is regression-protected.

## 2. Known limitations of the current slot-first design

These are not bugs — they are **architectural ceilings** that the slot-first design hits when the form needs more than one paragraph per IR unit, or when the content needs to come from somewhere other than the LLM.

### 2.1 One unit = one element

`Patch.value` carries `text: str` or `lines: tuple[str, ...]` — no per-block style channel. A multi-paragraph cell like the production `tc_2_7_1` (6 alternating ○-header / − bullet paragraphs) is one IR unit at the patch contract level. A single LLM string cannot reproduce per-block textual alternation, and the patch carries no `paraPrIDRef` overrides. Documented as **S9-I5 / S9-I6** in
[STAGE9_RECONSTRUCTION_BASELINE.md](STAGE9_RECONSTRUCTION_BASELINE.md).

### 2.2 No global plan, only sibling differentiation

The Section Storyboard differentiates siblings by index ("you are sibling 2 of 4 — focus on the secondary aspect") and by topic-keyword on the parent heading. It does **not** decide what specific topic each sibling should cover *across the entire form*. The model is asked to differentiate locally; it has no view of "what's already been said two sections ago" beyond the ad-hoc "already covered" block.

Consequence on the MVP fixture under Qwen2.5-7B: 4 of 99 LLM units rejected at Stage 8 for sibling repetition. All four are true positives (the model literally produced near-duplicates). The sharper model could only marginally help — the structural cause is "no per-form plan up front", not "weak prompt".

### 2.3 Fact-source confusion

Stage 4's `direct_fill` covers a tiny subset of facts (organization name, product name) extracted from a free-text background paragraph. Everything else — patents held, R&D projects executed, papers published, awards, revenue, customer lists, certifications — currently lands in either `llm_generate` (fabrication risk) or `author_manual` (operator ends up filling everything important by hand).

The LLM has no principled way to refuse to invent data when no source-of-truth exists. Stage 8 review catches some symptoms (instruction contamination, repetition) but not "did the model make up a patent number?".

### 2.4 RAG slot is a Phase-2 stub

The Stage 5 prompt template reserves `## External knowledge context (Phase 2 — empty in Phase 1)` ([prompt_builder.py:256](../src/pipeline/prompt_builder.py#L256)). Today this is always `[No external context available]`. There is no retrieval over the applicant's prior documents, no retrieval over external sources, no plan-time use of retrieval. RAG is not just "absent in code" — there is no architectural plan for *when* it should fire and *what* it should produce.

### 2.5 Streaming verdict, ordering bias

Stage 8's sibling-repetition check sees only *prior accepted* siblings in document order. Sibling 1 cannot be rejected for repetition; sibling 6 is checked against 5 prior values. If sibling 1 is the wrong topic and sibling 6 is the right one, sibling 6 still loses. Pinned and accepted as a structural limitation in [STAGE8_REVIEW_BASELINE.md](STAGE8_REVIEW_BASELINE.md).

### 2.6 Block-shape collapse on tables

Even with the Stage 9 fix that preserves cell *geometry* (paragraph count) for multi-paragraph cells, the *content alternation* (○-header / − bullet pattern) is not reconstructed from a flat LLM string — paras[0] gets the new content, paras[1:] are emptied. The original instructional template content is overwritten. Pinned as **S9-I5**.

## 3. Target architecture — 11 stages with global planning + block-level slots

```
┌──────────────────────────────────────────────────────────────────┐
│ T1  Template Parsing               (HWPX bytes → IR)             │
│     [unchanged from L1]                                          │
├──────────────────────────────────────────────────────────────────┤
│ T2  Structure Modeling             (IR → scaffold)               │
│     Zones, sections, ※ guidance, table specs.                    │
│     [evolves from L2 + L3 — adds explicit block-level addressing │
│      so a cell carries (block_id, paraPr, prefix, role) tuples]  │
├──────────────────────────────────────────────────────────────────┤
│ T3  Requirement Extraction         (form → what the form asks)   │
│     Read instruction text + guidance ※ + heading semantics       │
│     to produce a structured RequirementSpec per section:         │
│       - what facts are needed (org name, patent count, …)        │
│       - what narratives are expected (개요, 기대효과, 추진 계획)  │
│       - what evidence types qualify (R&D records, papers, …)     │
│       - what is sensitive / requires_author_review               │
│     LLM-assisted; produces a structured spec, not free text.      │
├──────────────────────────────────────────────────────────────────┤
│ T4  Knowledge Retrieval / RAG      (build the evidence pool)     │
│     INPUT: RequirementSpec + applicant assets:                   │
│       - prior documents (사업계획서, 결과보고서, R&D records)     │
│       - structured rosters (patent list CSV, papers BibTeX, …)   │
│       - external knowledge (industry stats, market data)          │
│     OUTPUT: EvidencePool keyed by requirement_id:                │
│       { req_id: [ EvidenceItem(text, source, confidence) ] }     │
│     RAG is a PRE-GENERATION step — populates the plan, not       │
│     just the prompt.                                             │
├──────────────────────────────────────────────────────────────────┤
│ T5  Proposal Strategy              (positioning, narrative spine)│
│     LLM-assisted, RAG-grounded.  Produces a ProposalStrategy:    │
│       - core_thesis (one sentence)                               │
│       - positioning_axes (vs. status quo, vs. competitors)        │
│       - milestones / roadmap (year 1, year 2, …)                  │
│       - risks + mitigations                                      │
│     NOT free prose — structured fields the planner consumes.     │
├──────────────────────────────────────────────────────────────────┤
│ T6  Global Content Plan            (form-wide topic allocation)  │
│     Resolve duplication BEFORE generation:                        │
│       - assign each requirement a target section                  │
│       - decide per-block topic (e.g. block 3 in tc_2_7_1 covers   │
│         year-2 milestones; block 5 covers KPIs)                   │
│       - mark sections that pull from EvidencePool vs. strategy    │
│     OUTPUT: ContentPlan = list[BlockSpec] where BlockSpec is the │
│     unit Stage T8 generates.                                     │
├──────────────────────────────────────────────────────────────────┤
│ T7  Content Allocation             (per-block fill mode decision)│
│     [evolves from L4 / writing_spec.py]                          │
│     Per-block routing into FOUR data categories (see §5):         │
│       direct_fill / evidence_fill / llm_generate / author_manual │
│     Carries the block's plan-id, requirement-id, evidence-ref.    │
├──────────────────────────────────────────────────────────────────┤
│ T8  Block-Level Generation         (per BlockSpec, only when     │
│                                     llm_generate or evidence_fill)│
│     [evolves from L5 / L6]                                       │
│     Prompt carries: BlockSpec + plan context + evidence subset    │
│     + sibling already-covered.  evidence_fill prompts INCLUDE     │
│     the evidence and instruct: "summarize ONLY using this; if     │
│     insufficient, return skip".                                   │
├──────────────────────────────────────────────────────────────────┤
│ T9  Normalization                  (per block)                   │
│     [unchanged from L8 — same marker strip / numbering rules]    │
├──────────────────────────────────────────────────────────────────┤
│ T10 Review                         (per block + cross-block)     │
│     [evolves from L8' — adds plan-coverage check, evidence       │
│      grounding check, requires_author_review propagation]        │
├──────────────────────────────────────────────────────────────────┤
│ T11 Reconstruction                 (per accepted patch)          │
│     [evolves from L9 — Patch.value carries block_id, the engine  │
│      writes per-block paraPr/styleIDRef faithfully]              │
└──────────────────────────────────────────────────────────────────┘
```

Sub-stages T3-T6 are the new **planning core** that doesn't exist today. Sub-stages T1, T2, T7, T9, T10, T11 are **evolutions** of the current L1, L2/L3, L4, L7, L8, L9 — keeping the existing seam shapes but widening the contract.

## 4. Where RAG belongs

### Wrong place — Stage 5 prompt only

Today's `## External knowledge context` placeholder in the prompt template implies "RAG = retrieve and stuff into the prompt". This is the **wrong** decomposition for AIDA's domain:

- A patent-list retrieval that lands inline in a generic prompt cannot influence *which section* the patent claims belong in.
- Sibling differentiation requires a global view of all retrieved evidence, decided once, not re-retrieved per slot.
- The model can't reason about "do I have enough evidence to write this section?" if retrieval is just appended to the prompt and the model is told to "use it if relevant".

### Right place — pre-generation, plan-time

```
T3 RequirementExtraction  ─┐
                           ▼
                    T4 RAG / Retrieval  ───►  EvidencePool
                           │
                           ▼
T5 ProposalStrategy ◄──────┤  (strategy is built USING the evidence)
                           ▼
                    T6 Global Content Plan  ──►  per-block plan
                                              │
                                              ▼
                                     T7 Content Allocation
                                              │
                                              ▼
                                  T8 Block-Level Generation
                                  (prompt carries the relevant
                                   evidence subset, not the whole pool)
```

RAG at T4 produces structured `EvidenceItem` objects keyed by requirement, not free text. The planner at T6 decides which evidence goes into which block; the generator at T8 receives only the relevant subset.

### Sources

| Source class | Examples | Storage |
|---|---|---|
| **Applicant prior documents** | past 사업계획서, 결과보고서, technical reports | Local vector store, indexed at upload |
| **Applicant structured rosters** | patent CSV, papers BibTeX, R&D project list | Local relational store, queried by structured spec |
| **External knowledge** | industry stats, regulation text, market reports | External vector store / API |
| **Operator authoring** | sensitive facts, year-specific KPIs | Inline at T7 / T10 (`requires_author_review`) |

The first three feed T4. The fourth is a deliberate *non-source* — declared via `author_manual` allocation at T7.

## 5. Data categories — four, not five

The current five-mode taxonomy (`direct_fill`, `template_fill`, `llm_generate`, `author_manual`, `skip`) collapses to **four content categories** in v2 (skip is a non-fill, not a fill mode):

### 5.1 `direct_fill` — facts from structured rosters

| Examples | Source | LLM involvement |
|---|---|---|
| Company legal name, representative, address, business registration number, founding date | Structured roster (canonical company profile) | None |
| Product / service name, project name | Brief or roster | None |

**Hard rule**: if the value isn't in a roster row, the slot doesn't fill — it falls through to `author_manual`. No fuzzy match, no LLM bridging.

### 5.2 `evidence_fill` — narrative summaries grounded in evidence

| Examples | Source | LLM involvement |
|---|---|---|
| "List of patents related to this technology" | Patent roster + section requirement | LLM summarises ONLY the retrieved patents; cannot add unlisted patents |
| "Recent R&D track record (last 3 years)" | R&D project roster | LLM summarises; refuses (`skip`) when fewer than N records |
| "Key publications in the field" | Papers BibTeX | LLM summarises with structured citation |
| "Customer / pilot list" | Customer CSV | LLM summarises with anonymisation rules |
| "Team experience" | Personnel roster | LLM summarises career highlights |

**Hard rule**: the prompt MUST carry the evidence rows. The system message MUST say "summarise ONLY from the provided evidence; if the evidence is insufficient for the section's requirement, return a `skip` response". Stage T10 review verifies that every claim in the output appears in the evidence — claims not grounded → reject.

### 5.3 `llm_generate` — strategy, narrative, expected effects

| Examples | Source | LLM involvement |
|---|---|---|
| Executive summary | ProposalStrategy + brief | LLM generates from structured strategy |
| Section overview / 개요 | ProposalStrategy + section heading | LLM generates |
| Expected effects / 기대효과 | Strategy + evidence subset | LLM generates |
| Year-N milestones, risk mitigations | ContentPlan + strategy | LLM generates |
| Section transitions, framing language | LLM generates |

**Soft rule**: the LLM has creative latitude here, constrained by the strategy and the plan. No raw factual claims that aren't already in the strategy or evidence. T10 review enforces no-fabrication via plan-coverage check.

### 5.4 `author_manual` — sensitive / unsupported / out-of-scope

| Examples | Source | LLM involvement |
|---|---|---|
| Specific revenue figures (sensitive) | Operator | None |
| Specific contract values | Operator | None |
| Customer names where confidentiality applies | Operator | None |
| Anything required by the form but missing from rosters | Operator | None |
| SWOT body cells (current beta cut) | Operator | None |

The system **emits a clear authoring stub** with the form's expectation, the gathered evidence (so the operator doesn't have to re-search), and the section role. The operator's edit becomes the patch.

## 6. Migration from current Stage 1-9

The migration is **additive**, not destructive. Existing baselines stay green while new layers slot in.

### 6.1 Keep verbatim

| Current | v2 role |
|---|---|
| Stage 1 IR converter | T1 — unchanged. The IR captures everything the planner needs. |
| Stage 3 template scaffold | T2 — extended with explicit block-level addressing for cells (currently the `IRTableCell.blocks` list exists at Stage 1 but is dropped at the patch contract). |

### 6.2 Evolve in place

| Current | v2 role | What changes |
|---|---|---|
| Stage 4 `WritingSpec` | T7 Content Allocation | Routing input expands from `(slot_class, scaffold, brief)` to `(slot_class, scaffold, brief, ContentPlan, EvidencePool)`. Output adds a fifth fill mode (`evidence_fill`) and new fields `block_id`, `requirement_id`, `evidence_refs: list[str]`. |
| Stage 5 prompt | T8 Block-Level Generation | Prompt builder gains a `## Plan` block (block-id, requirement, role-in-plan) and an `## Evidence` block (only when `evidence_fill`). The five existing blocks stay shape-identical. |
| Stage 8 review | T10 Review | New checks: `check_plan_coverage` (the value addresses the requirement), `check_evidence_grounding` (every factual claim has a matching evidence row), `check_author_review_required` (escalates appropriately). Existing 6 checks remain. |
| Stage 9 reconstruction | T11 Reconstruction | `Patch.value` gains `block_id` and an optional `block_metadata` (paraPr override). `set_cell_text_blocks` becomes the canonical writer; legacy `set_cell_text` stays for heading-wrapped writes only. |

### 6.3 New layers (no current counterpart)

- **T3 RequirementExtraction** — a new module under `src/planning/`. Reads scaffold + ※ guidance + heading semantics, emits `RequirementSpec`. LLM-assisted but structured-output only.
- **T4 RAG / Retrieval** — a new module under `src/retrieval/v2/`. Vector store for prior docs, structured query layer for rosters. Emits `EvidencePool`.
- **T5 ProposalStrategy** — a new module under `src/planning/`. LLM-assisted, RAG-grounded, structured output (positioning axes, thesis, milestones, risks).
- **T6 Global Content Plan** — a new module under `src/planning/`. Allocates requirements to sections, decides per-block topic, marks `requires_author_review` slots up front.

Slot-first generation works fine without the planner — v2 is incremental.

## 7. Why factual tables / records are NOT generated by the LLM

### 7.1 R&D tables, patents, papers, awards, revenue, customer lists

These belong to **roster categories** (`direct_fill` for single-row identity facts; `evidence_fill` for multi-row narratives over a roster). They MUST originate from a structured source-of-truth:

- The applicant's patent roster (CSV / DB) — known patent numbers, known issue dates, known inventors.
- The applicant's papers list (BibTeX / DB) — exact titles, exact venues, exact years.
- The applicant's R&D project roster — exact project names, contract values, periods, principal investigators.
- The applicant's customer roster — anonymisation rules applied.

If the roster doesn't have the row, the slot **must not fill**. There is no LLM judgement that can substitute for an authoritative record.

### 7.2 The LLM may *summarise* — not *invent*

`evidence_fill` is the supervised channel for narrative content over factual data. The LLM:

- Receives the relevant roster rows in the prompt.
- Is instructed to summarise *only* from those rows.
- Must return `skip` when the evidence does not match the requirement.
- Is reviewed at T10 for grounding (every claim resolves to an evidence row).

This is the only safe way the LLM touches facts.

### 7.3 The LLM may *strategise* — over factual data

`llm_generate` for strategy / overview / expected effects operates on:

- The structured `ProposalStrategy` (already grounded in evidence at T5).
- The section requirement.
- Sibling already-covered context.

The LLM has creative latitude over *framing* — never over the underlying facts the strategy is built on.

### 7.4 Failure modes to prevent

| Failure | Source | v2 mitigation |
|---|---|---|
| Invented patent numbers | LLM `llm_generate` over patent section | T7 routes patent sections to `evidence_fill`; T10 grounding check catches stragglers; `skip` on insufficient evidence |
| Made-up revenue figures | LLM filling sensitive cells | T7 routes to `author_manual`; emits authoring stub |
| Wrong author names on cited papers | LLM hallucinating BibTeX | T7 routes to `evidence_fill` over papers roster |
| Phantom R&D projects | LLM combining real partial info | Same as patents — `evidence_fill` only |

## 8. Future patch contract

Today's `Patch.value`:

```python
class PatchValue:
    text: str
    lines: tuple[str, ...]
```

V2 `Patch.value` (sketch — not committed code):

```python
class BlockValue:
    block_id: str                  # T2-assigned address; stable across runs
    text: str                      # the body content, no markers / numbering
    source: SourceTag              # "direct_fill" / "evidence_fill" / "llm_generate" / "author_manual"
    evidence_refs: tuple[str, ...] # for evidence_fill, the roster-row IDs cited
    confidence: float              # planner / model-side estimate, 0.0-1.0
    requires_author_review: bool   # T10 may set; T11 leaves a "draft" marker

class PatchValue:
    text: str | None               # legacy single-string fallback (back-compat)
    lines: tuple[str, ...] | None  # legacy multi-string fallback
    blocks: tuple[BlockValue, ...] | None  # NEW — per-block payload
```

| Field | Why |
|---|---|
| **`block_id`** | T11 writes per-block; the engine knows which `<hp:p>` to address. Today it's positional (paragraph index inside the cell), which is fragile. |
| **`text`** | Body content only. T11 still re-applies prefix and numbering. |
| **`source`** | Audit + routing — T11 may set a visual hint for `requires_author_review` blocks (e.g. light highlight in the preview). |
| **`evidence_refs`** | Provenance trail. T10 grounding checks join on these IDs; the operator can drill from any block back to its roster rows. |
| **`confidence`** | Threshold-based escalation: low-confidence blocks auto-route to author_review. Not used to **reject** at T10; that remains a structural decision. |
| **`requires_author_review`** | The block is written, but flagged. The preview highlights it; export with the flag retained. |

The legacy `text` / `lines` fields stay for back-compat — Stage 1-9 patches continue to work without modification during the migration window.

## 9. Migration roadmap — five phases

Each phase is **independently shippable** and leaves the existing pipeline working. No phase requires the next phase.

### Phase 1 — Global plan prototype

- New module `src/planning/global_plan.py` with `ContentPlan` dataclass.
- Pure-rule prototype: no LLM, no RAG. Allocates requirements to sections deterministically based on heading text + scaffold structure.
- Plumb `ContentPlan` into Stage 4 as an *optional* input. When absent, Stage 4 behaves exactly as today.
- Test surface: `tests/test_global_plan.py` — does the planner allocate correctly on the MVP fixture?

### Phase 2 — Plan-aware prompts

- `build_draft_prompt` accepts an optional `plan_block` argument. When present, the prompt carries the per-section plan.
- New Stage 5 baseline: S5-I11 "plan_block present iff planner provided one". Existing S5-I1…I10 unchanged.
- Live LLM run on MVP fixture: does sibling-repetition rejection rate drop with plan-aware prompts?

### Phase 3 — `evidence_fill` mode for company facts

- New WritingSpec `fill_mode == "evidence_fill"`.
- Stage 4 routes specific labels (patents, R&D projects, papers, awards) to `evidence_fill` when a roster exists.
- Roster format (initially): a sidecar `roster.json` next to the HWPX upload. Vector / DB layer deferred.
- Stage 5 prompt carries the relevant roster rows.
- Stage 8 review adds `check_evidence_grounding`.
- Test surface: a synthetic roster-driven scenario in `tests/`.

### Phase 4 — Block-level patch contract

- Extend `Patch.value` with `blocks: tuple[BlockValue, ...]`.
- Stage 9 `_apply_cell` writes per-block when `blocks` is present; falls back to current behavior otherwise.
- Stage 9 baseline gains S9-I10 "blocks-channel writes per-block paraPr faithfully".
- For the production `tc_2_7_1` case, ContentPlan emits 6 blocks; T11 writes them in their original ○/-/-/○/-/- shape.

### Phase 5 — RAG knowledge layer

- Vector store for prior documents, structured query layer for rosters.
- New stage T4 reads from these sources, emits `EvidencePool`.
- T5 (ProposalStrategy) becomes RAG-grounded.
- LLM-assisted T3 (RequirementExtraction).
- Test surface: end-to-end on a real-world template + applicant roster bundle.

Phases 1-4 land entirely against the existing MVP fixture. Phase 5 needs a roster + multi-document corpus; until that exists, Phases 1-4 already buy most of the win (sibling differentiation, factual safety, cell-shape preservation).

---

## Cross-references

- [`ARCHITECTURE.md`](ARCHITECTURE.md) — current Stage 1-9 architecture (canonical for shipped behavior).
- [`ROADMAP.md`](ROADMAP.md) — phase tracker.
- [`STAGE9_RECONSTRUCTION_BASELINE.md`](STAGE9_RECONSTRUCTION_BASELINE.md) — pinned 1-unit-1-element + text-only-patch limitations that motivate Phase 4.
- [`STAGE8_REVIEW_BASELINE.md`](STAGE8_REVIEW_BASELINE.md) — pinned ordering-bias / no-global-planning limitation that motivates Phase 1-2.
- [`SESSION_SNAPSHOT.md`](SESSION_SNAPSHOT.md) — current progress state.
