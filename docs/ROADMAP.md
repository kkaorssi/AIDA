# Roadmap

## Overview

- **Goal:** Production-quality Korean business-plan drafting from HWPX templates
- **Architecture:** 9-layer pipeline (see `ARCHITECTURE.md`)
- **Validation:** Real-document scorecard (`scripts/validate_draft.py`)

---

## Completed

### Phase 1: Core Pipeline ✅

- HWPX → IR converter with semantic/structural layer split
- Internal RAG (ChromaDB, 2-level context)
- LLM abstraction layer (vLLM / OpenAI / Anthropic)
- Edit pipeline with format compliance validation
- FastAPI + SSE streaming UI
- HWPX reconstruction from IR

### Phase 2: Pipeline & UX ✅

- 2-step LLM pipeline (AnalyseStep + EditStep) with AgentStep interface
- Session continuity: auto re-index after approve
- 3-panel UI: section tree, edit panel, collapsible RAG context
- FIELD_MAP: code determines unit_id and field; LLM outputs value only
- Section-range bounded context in all edit paths
- Draft mode: full-document generation from background text
- Blank-form support: table cells exposed, multi-section HWPX reading

### Phase 2.5: Draft Quality Pipeline (Stages A–F) ✅

| Stage | Layer | What it added |
|---|---|---|
| A | L1 | `slot_classifier.py` — 7 slot classes, `classify_unit()` runs at upload |
| B | L2 | `project_brief.py` — `ProjectBrief` dataclass, rule-based extraction |
| B.5 | L3 | `context_assembly.py` — `ContextAssets`, `SlotContext`, assembly seam |
| C | L3 | `slot_planner.py` — `SlotPlan` with `direct_fill` / `llm_generate` / `skip` |
| D | L4 | `section_planner.py` — `SectionRole`, sibling differentiation, year scoping |
| E | L7 | `content_normalizer.py` — multi-line preservation, marker dedup, cell multiline |
| F | L8 | `draft_review.py` — instruction contamination, heading contract, repetition |

### Validation & UI fixes ✅

- `scripts/validate_draft.py` — executable 20-check acceptance scorecard
- `docs/VALIDATION_PROTOCOL.md` — root-cause classification (L1–L9), reporting contract
- Brief extraction: "당사는 X으로" org pattern + "X(Y)의 상용화" product pattern
- Tree filtering: `※`-prefixed guidance excluded from document tree
- Content panel: table cell type label + blank slot messaging

---

## Current Position

**Scorecard**: Pre-gen 9/9 pass, full 19/20 pass (sibling repetition [L5] at 5 pairs — model quality limit)

**Architecture gap**: Layers L1–L9 are all implemented at a basic level.
The remaining quality improvements require enriching L1 (Template Scaffold)
and L3 (Writing Spec) with form-derived structural intelligence that the
current pipeline does not yet extract.

---

## Phase 3: Template Scaffold + Writing Spec

### Goal

Add the Template Scaffold layer so the pipeline understands the **form's
structural contract** (zones, guidance notes, table semantics, sibling
expectations) before combining it with the project brief to create a
concrete Writing Spec per slot.

### Stage G: Template Scaffold Extraction ✅ COMPLETE

- [x] **Zone map**: 2 zones from depth-1 headings + implicit `zone_pre` for summary table
- [x] **Guidance index**: 26 `※` notes mapped to target heading + zone
- [x] **Table spec**: 5 tables classified (summary_table, swot_table, data_table, small_table) with per-cell field roles (label/value_field/instruction/content_field)
- [x] **Section spec**: 77 sections with depth, parent, zone, child counts, draftable flag
- [x] Cached per template at upload via `InvariantExtractor.extract_scaffold()`
- [x] 17 regression tests in `test_template_scaffold.py` including real-document validation
- **Files:** New `template_scaffold.py`; updated `invariants.py`, `editor.py`

### Stage H: Writing Spec (Intermediate Document Plan) ✅ COMPLETE

- [x] `WritingSpec` frozen dataclass: unit_id, slot_class, fill_mode, field_type, direct_value, brief_bucket, template_source, zone_id, table_id, table_type, cell_role, row_label, hard_contract, skip_reason
- [x] `build_writing_spec()` replaces `plan_slot()` in `stream_draft()` — uses scaffold + brief + classification
- [x] `template_fill` mode: summary-table instruction cells with matching brief value → deterministic fill
- [x] Summary narrative cells (개요, 목표, 주요내용, 기대효과) upgraded from skip → llm_generate
- [x] 10 regression tests in `test_writing_spec.py` including real-document validation
- **Files:** New `writing_spec.py`; updated `editor.py`
- **Impact:** Before: 2 direct_fill, 112 llm_generate, 8 skip. After: 2 direct_fill, 1 template_fill, 116 llm_generate, 3 skip

### Stage I: Brief Extraction Quality Upgrade ✅ COMPLETE

- [x] Split person extraction: `representative_name` (대표이사/CEO) vs `project_lead` (사업책임자/연구책임자)
- [x] Fragment filtering: Korean verb endings rejected from tech/keyword extraction
- [x] Explicit keyword label detection: "핵심 키워드:", "English keywords:" labels
- [x] English keyword cleanup: ASCII-only regex, Korean character rejection, stopword stripping
- [x] 10 new regression tests in `test_project_brief.py`
- **Files:** Updated `project_brief.py`
- **Method:** Still rule-based; LLM-based fallback deferred to a future stage
- **Impact:** project_lead now populated; keyword lists are clean terms not fragments

### Stage J: Guidance-Aware Generation ✅ COMPLETE

- [x] `_collect_guidance()` selects section-specific ※ notes via scaffold heading lookup
- [x] `guidance_notes` tuple added to WritingSpec (only for `llm_generate` slots)
- [x] `format_guidance_block()` renders notes as "## Form guidance" prompt section
- [x] `build_draft_prompt()` accepts and injects `guidance_block` parameter
- [x] `stream_draft()` wires guidance from WritingSpec → prompt builder
- [x] 9 regression tests covering attachment, section specificity, deterministic exclusion
- **Files:** Updated `writing_spec.py`, `prompt_builder.py`, `editor.py`
- **Impact:** 51 of 116 llm_generate slots now receive section-specific guidance
- **Deferred:** Zone-specific writing instructions, table-aware cell position context

---

## Phase 4: Quality Hardening

### Stage K: Cross-Zone Repetition Reduction ✅ COMPLETE

- [x] Zone-level accepted content tracking in `stream_draft()` (`accepted_by_zone`)
- [x] `check_cross_section_repetition()` — SequenceMatcher at 0.70 threshold for same-zone cross-heading check
- [x] `format_already_covered_block()` — prompt injection of recently accepted content summaries
- [x] `build_draft_prompt()` accepts `already_covered_block` for zone-level differentiation
- [x] 11 regression tests for cross-section repetition, prompt injection, and edge cases
- **Files:** Updated `draft_review.py`, `prompt_builder.py`, `editor.py`
- **Deferred:** Embedding-based similarity, LLM-based paraphrase detection

### Phase 3 design: engine boundary + beta scope ✅ DESIGN LANDED

Real-fixture telemetry pre-Phase 4: **4 of 122 slots deterministic (3.3%)**,
116 through `llm_generate`, 65 of those without guidance. Design deliverable
shipped in ARCHITECTURE.md §Document Engine Boundary.

Post-Phase 4 (implemented): **4 deterministic + 66 llm_generate (guided) +
50 author_manual + 2 skip**. 41% of slots moved from free LLM to manual-
author surfacing.

**Beta scope cuts (recommended):**

- **Keep shipping**: identity `direct_fill` (org/rep/lead/product),
  summary-table `template_fill` (product name, keywords), summary narrative
  cells (개요/목표/기대효과) with guidance, heading drafting with contract,
  instruction preservation (`※`, `○` instructions skipped cleanly).
- **Stop auto-generating for beta**: SWOT body cells, multi-year body plans,
  long body narratives with no scaffold guidance. Surface them as
  user-authored slots with the ※ guidance visible instead of LLM prose.
- **Postpone**: Stage L domain checks beyond summary contract, Stage M UI
  refinements, cross-section consistency (L/M scope).

**Engine-boundary diagnosis (see `ARCHITECTURE.md` §Document Engine
Boundary):** `hwpx_engine.py` is 3,507 lines but the drafting pipeline uses
only 8 of its methods; the rest is style/layout/page/column machinery unused
during drafting. The right fix is to define a document-engine interface and
keep AIDA on the planning/validation side.

### Phase 4: Engine seam + beta cuts ✅ COMPLETE

- [x] **Patch contract** — `src/pipeline/patch_contract.py` with
  `Patch / PatchTarget / PatchValue / PatchSource`; ops `set_text`,
  `set_title`, `set_cell_lines`, `skip`.
- [x] **DocumentEngine protocol** — `src/doc_engine/base.py` (runtime-
  checkable) with `open / apply / save`.
- [x] **HwpxEngineAdapter** — `src/doc_engine/hwpx_adapter.py` wraps the
  8 methods of `HwpxDocument` actually used during drafting.
- [x] **Reconstructor routed through adapter** — `reconstructor.py` no
  longer imports `hwpx_engine` directly; converts `EditPatch` into the
  engine-agnostic `Patch` and delegates.
- [x] **`AUTHOR_MANUAL` fill mode** — WritingSpec routes SWOT body cells
  and unguided body narratives to `author_manual` instead of `llm_generate`.
  Headings, summary narrative cells, and guided detail slots remain on LLM.
- [x] **UI slot-status badges** — `static/index.html` renders per-slot
  badges (DIRECT / TEMPLATE / AI / MANUAL / SKIP) in both the progress
  stream and the review panel; manual slots show the form's ※ guidance
  inline.
- [x] **Patch / adapter / author_manual regression tests** —
  `test_patch_contract.py` (7 tests), `test_doc_engine.py` (7 tests),
  `test_writing_spec.py` (6 Phase-4 tests), updated integration tests.
- **Files:** `src/pipeline/patch_contract.py`, `src/doc_engine/base.py`,
  `src/doc_engine/hwpx_adapter.py`, `src/reconstruction/reconstructor.py`,
  `src/pipeline/writing_spec.py`, `src/pipeline/editor.py`,
  `static/index.html`
- **Impact (real fixture):** llm_generate 116 → 66; author_manual 0 → 50
  (4 SWOT cells + 46 unguided body narratives).
- **Deferred:** `RhwpAdapter` (requires rhwp to be available); structural
  patch ops (`insert_bullet`, `replace_table`); summary table ↔ detail
  consistency; domain checks beyond summary narrative.

### Phase 5-A: Section skeletons + manual-author UX ✅ COMPLETE

- [x] `src/pipeline/section_skeletons.py` — `SectionSkeleton` dataclass +
  catalog of 13 skeleton types (market, goal, effect, utilization,
  technology, current_status, execution_plan, competitive_analysis, 4 SWOT
  quadrants, generic) + deterministic `select_skeleton()` using
  `SectionRole`/heading-chain/guidance signals.
- [x] `editor.py` — `_parent_heading_chain_titles()` walks ancestor headings;
  AUTHOR_MANUAL events now carry `skeleton { type, title, bullets, contract }`.
- [x] SWOT quadrant detection by `(table_type, row, col)` — strength /
  weakness / threat / opportunity resolved without row-label dependency.
- [x] `static/index.html` — manual slots render a structured skeleton block
  (title tag, bullet checklist, writing contract, ※ guidance footer) in
  both the progress stream and the review panel.
- [x] 25 new tests in `test_section_skeletons.py`; 2 integration tests in
  `test_edit_pipeline.py` for the editor → event → skeleton path.
- **Files:** `src/pipeline/section_skeletons.py`, `src/pipeline/editor.py`,
  `static/index.html`
- **Impact (real fixture):** 48 of 50 manual slots (96%) get a
  section-specific skeleton; only 2 fall back to the generic structure.
  Distribution: execution_plan 21, technology 5, utilization 5,
  current_status 4, goal 4, effect 3, market 2, SWOT (4 quadrants) 4,
  generic 2.
- **Deferred:** copy-skeleton-to-clipboard action; embedded authoring
  textarea per manual slot; richer per-quadrant SWOT hints from scaffold
  guidance notes.

### Phase 5-B: rhwp integration spike ✅ COMPLETE (blocked, documented)

Outcome: **B — honest blocked spike**.  ``rhwp`` is not available in the
current environment (not on PyPI, no source in `/home/a100gnt` or `/opt`,
no Rust toolchain).  No functional RhwpAdapter could be implemented yet.

Deliverables:

- [x] `src/doc_engine/memory_adapter.py` — `MemoryEngine`, an in-memory
  `DocumentEngine` that applies the full Phase-4 patch op set
  (set_text / set_title / set_cell_lines / skip) without touching HWPX.
  Proves the seam is backend-agnostic and gives future integrators a
  reference implementation.
- [x] `src/doc_engine/rhwp_adapter.py` — `RhwpAdapter` skeleton that
  conforms to the `DocumentEngine` protocol (runtime-checkable), probes
  for the rhwp Python binding, and raises `DocumentEngineError` with a
  precise reason when disabled or when the library is missing.  Behind
  env flag `AIDA_RHWP_ENABLED`; never invoked by the default path.
- [x] `scripts/rhwp_spike_demo.py` — end-to-end demonstration that an
  AIDA patch stream applies cleanly to a non-HWPX engine.
- [x] 20 tests in `test_rhwp_spike.py` covering MemoryEngine op paths,
  RhwpAdapter stub behavior, and guardrails that the default draft flow
  does not import rhwp.
- **Files:** `src/doc_engine/memory_adapter.py`,
  `src/doc_engine/rhwp_adapter.py`, `src/doc_engine/__init__.py`,
  `scripts/rhwp_spike_demo.py`, `tests/test_rhwp_spike.py`.
- **Blockers documented:** rhwp availability; unknown rhwp API surface;
  style preservation guarantees (paraPr / charPr / styleIDRef equivalents);
  locator scheme (global-index vs. tree-walk).
- **Next realistic step:** make rhwp importable (vendor or pip), then
  map each beta op to a real rhwp primitive using the contract in
  `rhwp_adapter.py`'s module docstring.

### Phase 5-C: HTML preview + diff review surface ✅ COMPLETE

- [x] `src/pipeline/preview_renderer.py` — pure renderer:
  `render_document_html(ir, patches, section_id)`,
  `render_unit_html(unit, patch_value, fill_mode, patches_by_unit_id)`,
  `render_text_diff_html(before, after)`.  Supports headings (depth 1–4),
  paragraphs (with preserved markers), simple tables (row-major grid,
  sparse-grid filled), word-level diff overlay, slot-mode CSS tagging
  (`aida-fill-direct_fill` / `aida-fill-template_fill` /
  `aida-fill-llm_generate` / `aida-fill-author_manual`), HTML-escape-safe.
- [x] `POST /documents/{collection}/preview` — accepts `patches` (unit_id /
  value / fill_mode) and optional `section_id`; returns `{html}`.  Patches
  are not applied to the IR; they overlay for preview only.
- [x] UI additions in `static/index.html`:
  - "전체 문서 미리보기" button in the review panel (fetches server-rendered
    preview with all current patches overlaid)
  - Per-patch "변경점 비교" toggle (client-side word-level diff matching
    the server renderer's `<del>`/`<ins>` shape)
  - CSS for preview, diff highlights, slot-mode tinting, and tables
- [x] Regression tests: `test_preview_renderer.py` (27 tests — diff,
  headings/paragraphs/tables, section filter, HTML-escape, real-fixture
  smoke), `test_api_preview.py` (5 endpoint tests).
- **Files:** `src/pipeline/preview_renderer.py`, `src/api/models.py`,
  `src/api/router.py`, `static/index.html`, `tests/test_preview_renderer.py`,
  `tests/test_api_preview.py`.
- **Impact (real fixture):** 21 KB of structured preview HTML rendered in
  <30 ms; 5 tables, 77 headings across 4 depth levels, 74 paragraphs.
  Section filter trims to ~4 KB per top-level section.  Reviewers can now
  see the whole document with changes highlighted, per-patch word-level
  diff, and slot-mode provenance inline — no HWP/PDF converter needed.
- **Deferred:** inline manual-slot authoring from the preview view; visual
  fidelity beyond structure/text (styles, page layout) — belongs in a
  future rhwp-backed viewer, not in this lightweight review surface.

### Phase 6-A: Inline authoring for manual slots ✅ COMPLETE

- [x] AUTHOR_MANUAL unit_done event now carries the writable `field` name
  (derived from `FIELD_MAP`) so the frontend can build EditPatch-shaped
  dicts from user-written text without guessing per unit type.
- [x] Inline editor under each manual diff in the review panel:
  - Skeleton + guidance block remain visible (unchanged from Phase 5-A)
  - New `<textarea>` with bullets-as-placeholder, per-character counter,
    and saved/unsaved status label
  - Toolbar: "템플릿 사용" (prefill textarea from skeleton bullets),
    "비우기" (clear)
  - `input` delegation mirrors the textarea value into
    `state.draftDiffs[i].authorText`, refreshes the "이후" pane live,
    and re-enables the approve button once any manual slot has content.
- [x] User-authored patches are merged into both:
  - `POST /preview` payload — so "전체 문서 미리보기" now shows manual
    text with `aida-fill-author_manual` tinting and a live diff overlay.
  - `POST /approve/multi` payload — manual patches ride the same
    reconstruction pipeline as direct/template/LLM patches.
- [x] Tests:
  - `test_preview_renderer.py::test_paragraph_author_manual_fill_mode_class`
  - `test_api_preview.py::test_preview_renders_user_authored_manual_patch`
  - `test_edit_pipeline.py::test_stream_draft_author_manual_event_includes_skeleton`
    strengthened to assert the new `field` key.
- **Files:** `src/pipeline/editor.py`, `static/index.html`,
  `tests/test_preview_renderer.py`, `tests/test_api_preview.py`,
  `tests/test_edit_pipeline.py`.
- **Impact:** Manual slots are now authored in place rather than in a
  separate tool; patch contract is unchanged (same `unit_id` / `field` /
  `value` shape as LLM and deterministic patches), so reconstruction and
  re-indexing paths are reused end-to-end.
- **Deferred:** inline AI-assisted bullet expansion; per-slot
  undo/history; inline editing for non-manual slots (out of scope — LLM
  output is reviewable via the diff toggle, not a retry loop).

### Beta-flow audit polish ✅ COMPLETE

- [x] `approveDraft()` — captures non-2xx / thrown fetch / `total_applied == 0`
  as a `failureMsg`, keeps the review panel visible, surfaces the error in
  `#draft-error`, and preserves streamed + manually-authored patches so the
  user can retry without losing work. On success, the top-bar validation
  badge shows "초안 저장 완료" or "부분 반영 (N/M개 반영)" when applicable.
- [x] Live review summary — `_refreshReviewSummary()` extracted and called
  from `_setManualValue()` so the "(N개 작성됨)" counter updates as the
  user types into manual slots.
- [x] Slot-type legend — compact dashed-border row above the review list
  explaining DIRECT / TEMPLATE / AI / MANUAL / SKIP in one line each.
- **Files:** `static/index.html` (UI-only; no backend changes).
- **Impact:** No more silent approve failures; the review surface is
  self-explanatory to a non-AI-native user on first open.
- **Deferred:** per-patch failure breakdown in `/approve/multi` response
  (requires server-side response shape change); `alert()` → inline toast
  in edit-mode `approveEdit()` (pre-existing, not introduced by this
  branch).

### Deferred quality items (post-beta)

- Stage L domain checks (SWOT/year/summary-narrative contract)
- Stage M UI refinement (tree expand/collapse, active highlight, RAG panel)
- Cross-section and cross-table consistency
- LLM-based brief extraction fallback
- Embedding-based similarity for anti-repetition
- Binary HWP support, PDF export

---

## Phase 5: Deployment & Hardening (post-beta)

- AWS deployment option
- Auth and multi-user support
- MLflow experiment tracking
- External knowledge RAG
- Edit history / undo

---

## Deferred (not currently planned)

- Multi-unit edit (single request edits multiple units)
- Intent-aware section targeting (pre-retrieval LLM step)
- Custom document renderer
- HWP (binary) support
