# Session Snapshot

## Status

Phases 1 → 6-A complete, plus v2 Steps 1A, 1B, 2, 3A, and 3B shipped.
Branch: `feature/v2-block-index-reconstruction`.
Tests: **1258 passing, 1 deselected (e2e)**.
Lint: ruff clean on all modified files.
Scorecard: 9/9 pre-gen checks green (`python scripts/validate_draft.py --pre-only`).

Shipped on this branch (in addition to Phase 1/2/2.5 and prior v2 work):

### v2 Step 3A — Generation-side block_index matching and iteration (this session)

| Item | Description |
|---|---|
| `_plan_sub_blocks()` | New private helper in `src/pipeline/writing_spec.py`; returns sorted, deduplicated `list[int]` of explicit `block_index` values for a given `unit_id` from the content plan; `None` plan → `[]`; whole-cell `block_index=None` excluded; bool and non-int defensively ignored |
| Sub-block expansion in `stream_draft()` | After storyboard build, `stream_draft()` expands each table-cell unit that has explicit plan sub-blocks into separate virtual copies — one per `block_index` — using shallow copy (`{**unit, "block_index": bi}`); original cell dict is never mutated; units without plan sub-blocks are unaffected |
| `block_index` in `patch_dict` | All three fill-mode paths (direct_fill, template_fill, llm_generate) add `patch_dict["block_index"] = bi` when the active unit carries a non-None `block_index`; key is absent otherwise (backward compat) |
| `_attach_v2_meta()` matching | No changes needed — it already reads `unit.get("block_index")`; the injected key makes the lookup work for real document units for the first time |
| `v2_source` compatibility | `_attach_v2_source_to_patch_dict()` unchanged; works correctly for sub-block units because the `WritingSpec` now has v2 fields populated via the injected `block_index` |
| Backward compat | No content_plan → expansion never runs; whole-cell plan → `_plan_sub_blocks()` returns `[]`; output byte-identical to v1 |
| Tests | +16 in `tests/test_v2_stage3a_block_iteration.py` — `_plan_sub_blocks()` (9 tests: None/empty/single/multi/dedup/None-excluded/other-uid/non-int/bool) + editor iteration behavior (7 tests: call count, block_index in patch, unit-dict injection, no-plan once, whole-cell-plan once, paragraphs unaffected, mutation guard) |

### v2 Step 3B — Reconstruction-side block_index plumbing (this session)

| Item | Description |
|---|---|
| `EditPatch.block_index` | New `block_index: int \| None = None` optional field added to `EditPatch` in `src/pipeline/models.py`; default `None` preserves all existing caller behavior unchanged (no required fields added) |
| `patch_from_edit_patch()` update | `src/pipeline/patch_contract.py` table-cell path now passes `block_index=edit_patch.block_index` into `PatchTarget(...)`; all other unit types (paragraph, heading, document, skip) are unaffected |
| `_apply_cell_block()` reachability | `HwpxEngineAdapter._apply_cell()` dispatches to `_apply_cell_block()` when `patch.target.block_index is not None`; this dispatch was already implemented in the adapter (Step 3A-adjacent); Step 3B closes the gap by ensuring `block_index` reaches `PatchTarget` from the approve path |
| Pydantic v2 parse | `MultiApproveRequest.patches: list[EditPatch]` transparently parses `block_index` — no schema changes to `src/api/models.py` required; absent `block_index` key defaults to `None` |
| Browser pass-through (no code change required) | `static/index.html` stores `d.patch` verbatim in `state.draftPatches` and serializes `combinedPatches` to `/approve/multi` without field projection. `block_index` survives the browser round-trip as a natural consequence — no browser code change was needed or made. Extra keys (`v2_source`) are silently ignored by Pydantic v2 (`extra='ignore'` default). |
| Backward compat | `block_index=None` (default) → `PatchTarget.block_index is None` → `_apply_cell()` takes the existing whole-cell path; byte-identical behavior for all browser-originated approve calls |
| Tests | +20 in `tests/test_v2_stage3b_block_reconstruction.py` — Section A: `EditPatch.block_index` field contract (4); Section B: `patch_from_edit_patch()` carries `block_index` for table_cell (3); Section C: non-cell types unaffected (4); Section D: op, shape, target.block_index correct together (5); Section E: Pydantic v2 parse (3); Section F: browser round-trip simulation (1) |

### v2 Step 1B — Live API optional content_plan plumbing (previous session)

| Item | Description |
|---|---|
| `DraftRequest.content_plan` | `dict \| None = None` — optional field in `src/api/models.py`; existing callers that send only `background_text` are unaffected |
| Router validation | `src/api/router.py` imports `validate_content_plan` from `src.planning.global_plan`; if `body.content_plan` is not None, errors are checked; HTTP 400 with `{"content_plan_errors": [...]}` returned for invalid plans; `build_content_plan()` is NOT called in the router |
| `stream_draft()` signature | Extended to `def stream_draft(self, collection_name, background_text, *, content_plan: dict \| None = None)`; keyword-only, default None; existing positional callers unchanged |
| `build_writing_spec()` call sites | Both call sites inside `stream_draft()` — table-cell path (line ~754) and main paragraph/heading path (line ~823) — now forward `content_plan=content_plan` |
| Debug export | `dump_input()` extended with optional `content_plan` kwarg; writes `content_plan_id` and `content_plan_blocks` to `meta.json` when plan is present; full plan body is NOT dumped |
| Browser | Not changed — browser sends `{background_text}` only; Pydantic treats absent `content_plan` as None; SSE payload shape unchanged |
| Stage 6 | Not changed |
| Approve/download flow | Not changed |
| Tests | +27 in `tests/test_v2_live_content_plan_api.py` — DraftRequest model (6), router validation logic (8), editor signature/propagation (7), live v2 reachability (6) |

### Remaining deferred items

- **Browser UI for content_plan input** — operator must POST via API directly; no browser widget
- **Evidence snippet injection** — `evidence_refs` in `PatchSource`/prompt is count-only; no RAG retrieval
- **Reconstruction-time Patch.source v2 traceability** — `PatchSource.v2_*` remain None in the live approve path; `WritingSpec` is not available at reconstruction time

### v2 Step 2 — PatchSource v2 traceability (previous session)

| Item | Description |
|---|---|
| Fields | `PatchSource.v2_requirement_id`, `v2_block_id`, `v2_category` — optional `str | None = None` fields, appended after existing v1 fields |
| `patch_from_edit_patch()` | Accepts 3 new optional kwargs (`v2_requirement_id`, `v2_block_id`, `v2_category`) passed through to PatchSource; all default to `None` |
| `editor.py` | Imports `Patch`, `patch_from_edit_patch`, `WritingSpec`; adds `_build_draft_trace(edit_patch, unit, spec)` and `_attach_v2_source_to_patch_dict(patch_dict, edit_patch, unit, spec)` helpers; `_attach_v2_source_to_patch_dict` is called for every LLM-generate draft patch before appending to `all_patch_dicts` — adds `patch_dict["v2_source"]` when v2 metadata is present, no-op otherwise |
| `patch_dict["v2_source"]` | `{"requirement_id", "block_id", "category", "fill_mode"}` — additive key in accepted-patch payload; browser ignores it; approve API parses `EditPatch` fields only; reconstruction unaffected |
| Serialization | `Patch.to_json_dict()` uses `asdict(self.source)` — new fields automatically included; no manual format changes |
| Engine adapter | Not modified; engine is source-blind by design |
| Stage 6 | Not modified |
| Reconstruction Patch | `PatchSource.v2_*` remain `None` in the live approve path — `WritingSpec` is not available at reconstruction time. Full reconstruction-time traceability is deferred. |
| Tests | +35 in `tests/test_v2_patchsource_trace.py` (10 added by correction): PatchSource defaults, explicit v2 fields, `patch_from_edit_patch` v2 kwargs, `to_json_dict` auto-serialization, `_build_draft_trace` with/without v2 metadata, `_attach_v2_source_to_patch_dict` with/without v2 metadata, additive key behavior, backward compat |

### v2 Step 2 deferred items (superseded by Step 1B above)

_(Formerly listed as "Remaining deferred items" — moved to Step 1B section above.)_

### v2 Step 1A — `llm_directive` threaded Stage 4 → 5 (previous session)

| Item | Description |
|---|---|
| Field | `WritingSpec.v2_llm_directive: dict | None = None` — fifth v2 additive field |
| Stage 4 | `_attach_v2_meta()` extracts `block["llm_directive"]` and attaches via `replace()`; type-guarded (`isinstance(directive, dict)`) |
| Stage 5 | `format_v2_plan_block()` accepts `v2_llm_directive` kwarg; renders `Topic: {topic}` and `Must include: {items}` when present and non-empty |
| Stage 6 call | `editor.py` passes `v2_llm_directive=spec.v2_llm_directive` into `format_v2_plan_block()` |
| Guard | `not any([..., v2_llm_directive])` updated — directive-only calls still produce a plan block |
| Byte-identical | All-`None` (v1 default) still returns `""` → byte-identical to pre-step output |
| Tests | +17 new (4 in Stage 4 file, 6 in Stage 5 file) |

Shipped on this branch (in addition to Phase 1/2/2.5):

- Phase 3 — Template Scaffold (Stage G), Writing Spec with 5 fill modes (Stage H),
  brief-extraction upgrades (Stage I), guidance-aware generation (Stage J).
- Phase 4 — Cross-zone anti-repetition (Stage K); document-engine seam:
  `Patch` contract, `DocumentEngine` protocol, `HwpxEngineAdapter`,
  reconstructor routed through the adapter; `AUTHOR_MANUAL` fill mode;
  UI slot-status badges.
- Phase 5-A — Section skeletons (13 types) for `author_manual` slots; the
  editor event carries `skeleton { type, title, bullets, contract }`.
- Phase 5-B — rhwp integration spike landed as a documented blocked spike:
  `MemoryEngine` reference implementation + `RhwpAdapter` stub behind
  `AIDA_RHWP_ENABLED`; 20 tests.
- Phase 5-C — HTML preview + diff review surface (`preview_renderer.py`,
  `POST /documents/{collection}/preview`, preview panel + per-patch diff
  toggle in `static/index.html`).
- Phase 6-A — Inline authoring for manual slots: textarea + skeleton toolbar
  per manual diff; user-authored patches ride the same `/preview` and
  `/approve/multi` channels; `AUTHOR_MANUAL` event now carries `field`.
- Beta-flow audit polish — silent `/approve/multi` failure paths now
  preserve review state and surface an error; review summary counter stays
  live as the user types; slot-badge legend row above the review list.

---

## Completed

### Phase 1 baseline
- Full edit pipeline: upload HWPX → IR → ChromaDB → LLM → EditPatch → reconstruct → download
- 2-step LLM pipeline: AnalyseStep (LLM 1) → EditStep (LLM 2) via AgentStep interface
- Session continuity: approved edit re-indexes reconstructed HWPX into ChromaDB
- Section tree endpoint + collapsible left-panel tree
- Section-range context: units under target heading merged with similarity results
- Draft mode: full-document generation from background text (`/draft/stream` + `/approve/multi`)
- 3-panel UI: section tree (left), edit panel (center), collapsible RAG context panel (right)
- Docker dev environment: source mount + uvicorn `--reload`

### Phase 2 additions (Fix 1–4, Add 1–4)

| Item | Description |
|---|---|
| Fix 1 | FIELD_MAP — code determines `unit_id` and `field`; LLM outputs `value` only |
| Fix 2 | IR structural layer — `WRITABLE_FIELDS_MAP` in `schema.py`; `writable_fields` per unit |
| Fix 3 | Context bounded to section-range in all edit paths; cross-section similarity removed |
| Fix 4 | Draft mode user review gate; silent auto-approve removed |
| Add 1 | `SectionPlan` dataclass — structured AnalyseStep→EditStep handoff (goal, tone, must_include, forbidden, length_policy) |
| Add 2 | `DocumentInvariants` — session-level cache; section structure passed to AnalyseStep |
| Add 3 | `validate_semantic()` in all streaming paths; `valid`/`error` field in `unit_done` SSE event |
| Add 4 | `ModelRouter` — `PLAN_LLM_BACKEND` routes Step 1 to API model; Step 2 stays on-premises |

### Phase 5 — Content-placement and output-shaping fixes (this session)

| Item | Description |
|---|---|
| Fix I | `HwpxToIR._paragraph()` — bare structural markers (`-`, `○`, `●`, `·`) now produce `text=""` and `preserved.prefix="<marker> "` so reconstruction writes `"- generated content"` instead of discarding the marker |
| Fix J | `build_draft_prompt` — `_detect_field_type()` inspects the row-header label of blank table cells (via parent table in context_units) and adds a typed hint to the system prompt (`person_identity`, `organization_name`, `short_label`, `heading_title`) |
| Fix K | `build_draft_prompt` — `_detect_local_marker()` reads `preserved.prefix` of nearby paragraph units and adds a concise-entry hint when a `- ` or `○ ` marker pattern dominates the section |
| Fix L | Draft system prompt updated: skip option (`{"skip": true, "reasoning": "..."}`) added as explicit fallback when background information is insufficient for a typed field |
| Fix M | `stream_draft` — `patch_data.get("skip") is True` now emits a `unit_done` event with `skipped=True`, `valid=False`, `error=None` instead of a generic parse-failure error |

### Phase 6 — Target-classification, rendering, and approval-flow fixes (this session)

| Item | Description |
|---|---|
| Fix N | `_detect_field_type()` — new `instruction_template` type for `○`-prefixed cells with formatting instructions (e.g. "5개 이내 작성하고 쉼표로 구분"); column header fallback when row header is empty |
| Fix O | `_SHORT_LABEL_FIELDS` expanded: `신청사업명`, `제품/서비스명`, `서비스명`, `제품명` now correctly typed as short_label |
| Fix P | `_FIELD_TYPE_BLOCKS` — all type blocks strengthened: explicit "ONLY" constraints, example headings, "no descriptions" rules, instruction-template formatting guidance |
| Fix Q | `_DRAFT_SYSTEM` — structural marker prohibition ("NEVER include -, ○, ●, · at start of value"), heading numbering prohibition, single-slot-only content rule |
| Fix R | `_clean_draft_value()` — post-processing in `stream_draft()`: strips duplicate leading markers, strips heading numbering, collapses multi-line output for marker-prefix slots to first entry |
| Fix S | `_DRAFT_LOCAL_MARKER_BLOCK` — rewritten to explicitly state "this is ONE entry", "do NOT include the marker prefix", "do NOT generate content for other items" |
| Fix T | Frontend `_showDraftReview()` — re-enables `btnDraftApprove` on review panel open (was stale-disabled after first approve), disables when 0 patches; zero-patch summary message added |
| Fix U | Frontend `unit_done` handler — skipped units now render `(건너뜀)` progress row instead of being silently dropped |

### Phase 6 Task 1 — Target classification and fillability gating (this session)

| Item | Description |
|---|---|
| Fix V | `stream_draft()` — parent table injected into context_units for table cells; without this, `_detect_field_type()` could never find row/column header labels in production (all cells returned `general_content`) |
| Fix W | `_detect_field_type()` — new `keyword_field` type for `○`-prefixed cells mentioning 핵심용어/키워드; keyword detection fires before generic `instruction_template` |
| Fix X | `CHECKLIST_RE` — new regex for checklist/check-only patterns (해당 사항에 체크/선택/표시); `_is_draftable()` excludes matching cells/paragraphs from drafting |
| Fix Y | `FIELD_TYPE_MAX_CHARS` — hard character limits by field type (person=20, org=40, short_label=40, heading=25, keyword=100); enforced in `validate_semantic()` |
| Fix Z | `validate_semantic()` — accepts `field_type` kwarg; rejects values exceeding type-specific length limits |
| Fix AA | `_SHORT_LABEL_FIELDS` — expanded with contact/date/financial fields (연락처, 전화번호, 설립일, 총사업비, etc.) |
| Tests | 19 new: checklist exclusion (4), keyword detection (3), field-type validation (8), parent table injection (2), end-to-end label enforcement (2) |

### Stage A — Unified slot classifier (this session)

| Item | Description |
|---|---|
| New | `src/pipeline/slot_classifier.py` — central `classify_unit()` function with 7 slot classes: `short_value_field`, `heading_field`, `detail_slot`, `keyword_slot`, `instruction_or_example`, `checklist_or_meta`, `non_fill_target` |
| New | `classify_ir_units(ir)` — bulk annotation; runs once at upload time from `InvariantExtractor.extract()` |
| Refactor | `_is_draftable()` in `editor.py` — now reads pre-computed `slot_class` (3-line body, was 40+ lines of scattered regex logic) |
| Refactor | `stream_draft()` — reads `slot_class` → derives `field_type` via `SLOT_CLASS_TO_FIELD_TYPE` mapping; passes `field_type` to `build_draft_prompt()` |
| Refactor | `build_draft_prompt()` — accepts optional `field_type` kwarg; skips internal `_detect_field_type()` re-derivation when provided |
| Removed | `_PLACEHOLDER_MARKER_RE`, `_INSTRUCTION_VERBS_RE` from `editor.py` (moved to `slot_classifier.py`) |
| Tests | 37 new in `test_slot_classifier.py`: all 7 slot classes, strong-label priority, draftability integration, bulk annotation, prompt builder consumption |

### Stage B + B.5 — Project Brief and Context Assembly (this session)

| Item | Description |
|---|---|
| New | `src/pipeline/project_brief.py` — `ProjectBrief` dataclass (identity, offering, technology, execution, keywords) + `extract_project_brief()` rule-based extractor |
| New | `src/pipeline/context_assembly.py` — `ContextAssets` (document-level, built once), `SlotContext` (per-slot), `build_context_assets()`, `assemble_slot_context()` |
| Refactor | `stream_draft()` — extracts `ProjectBrief` once before per-slot loop; builds `ContextAssets` once; calls `assemble_slot_context()` per slot to derive `field_type` + `direct_fill_value` |
| Feature | `SlotContext.direct_fill_value` — when brief provides an exact value for a short_value/keyword slot, stored for future code-level fill (Stage C) |
| Tests | 38 new in `test_project_brief.py`: identity extraction (6), offering (3), tech/keywords (4), goals (1), missing-stays-empty (5), prompt block (3), context assets (5), slot assembly (6), integration (5) |

### Stage C — Slot Assignment Plan (this session)

| Item | Description |
|---|---|
| New | `src/pipeline/slot_planner.py` — `SlotPlan` frozen dataclass + `plan_slot()` function; fill modes: `direct_fill`, `llm_generate`, `skip` |
| Refactor | `stream_draft()` — calls `plan_slot()` per unit; branches on fill_mode: `direct_fill` creates patch without LLM, `skip` emits skip event without LLM, `llm_generate` streams as before |
| Behavior | Short-value fields (`신청사업명`, `주관기관`, `대표이사`, etc.) now **direct-filled** from brief or **skipped** — never prose-generated by LLM |
| Behavior | Keyword slots (`핵심용어`) now **direct-filled** from brief keywords or **skipped** |
| Behavior | Instruction/checklist/meta/non-fill slots now **skipped** at plan level (no LLM call) |
| Tests | 19 new in `test_slot_planner.py`: direct_fill (4), skip-when-missing (3), llm_generate (2), skip non-fill classes (3), strong-label enforcement (1), stream_draft integration (4), plan structure (1), unused-import removed (1) |

### Stage D — Section Storyboard / sibling differentiation (this session)

| Item | Description |
|---|---|
| New | `src/pipeline/section_planner.py` — `SectionRole` frozen dataclass + `build_section_storyboard()` + `format_section_role_block()` |
| Refactor | `SlotContext` — new `section_role: SectionRole | None` field |
| Refactor | `assemble_slot_context()` — accepts `section_role` kwarg |
| Refactor | `build_draft_prompt()` — accepts `section_role_block` kwarg; injects into user message before local marker block |
| Refactor | `stream_draft()` — builds storyboard once before per-slot loop; passes role per unit to context assembly and prompt builder |
| Behavior | `(가)`/`(나)` siblings get distinct role + focus + anti-repetition |
| Behavior | `1차년도`/`2차년도` get year-scoped roles (foundation vs expansion) |
| Behavior | Topic keywords (기술, 시장, 추진, etc.) inferred from parent heading title |
| Tests | 16 new in `test_section_planner.py`: sibling differentiation (2), year sections (4), detail slot siblings (2), topic inference (1), format block (3), slot context integration (2), prompt injection (2) |

### Stage E — Structural rendering / content normalization (this session)

| Item | Description |
|---|---|
| New | `src/pipeline/content_normalizer.py` — `normalize_draft_value()` replaces `_clean_draft_value()`; `split_for_cell_lines()` for multi-paragraph cell rendering |
| New | `HwpxDocument.set_cell_text_multiline()` — creates one `<hp:p>` per line in table cells (HWPX ignores `\n` in a single `<hp:t>`) |
| Refactor | `_patch_table_cell()` in reconstructor — auto-detects `\n` in patch value and switches to `set_cell_text_multiline()` |
| Refactor | `stream_draft()` — uses `normalize_draft_value()` instead of `_clean_draft_value()` |
| Behavior | Multi-line detail content (e.g. `- item1\n- item2`) preserved as separate paragraphs in HWPX cells |
| Behavior | Year boundaries (`1차년도\n2차년도`) preserved as separate lines |
| Behavior | Duplicate markers (`- -`) fixed per-line |
| Behavior | Marker-prefix units (single-entry slots) still collapse to first line |
| Tests | 21 new in `test_content_normalizer.py`: marker stripping (3), heading numbering (2), duplicate markers (3), multiline behavior (4), cell line splitting (3), HWPX multiline writing (4), reconstruction integration (1), end-to-end (1) |

### Stage F — Post-generation draft review / validation (this session)

| Item | Description |
|---|---|
| New | `src/pipeline/draft_review.py` — `review_draft_output()` + individual check functions |
| Check | **Instruction contamination** — regex detects 작성하시오, 기재하시오, N개 이내 작성, 쉼표로 구분, 해당 사항 체크 |
| Check | **Heading contract** — max 20 chars, reject sentence-ending patterns (합니다, 한다, etc.) |
| Check | **Slot shape** �� duplicate marker detection (e.g. `- -`) |
| Check | **Sibling repetition** — SequenceMatcher ratio ≥ 65% against accepted siblings under same parent heading |
| Refactor | `stream_draft()` — tracks `accepted_by_parent` dict; calls `review_draft_output()` after `validate_semantic()` passes; invalid outputs get `valid=False` with descriptive error |
| Tests | 30 new in `test_draft_review.py`: contamination (7), heading contract (5), slot shape (4), sibling repetition (5), top-level review (6), stream_draft integration (3) |

### Phase 4 — TOC block filtering (this session)

| Item | Description |
|---|---|
| Fix H | `HwpxToIR.convert()` — `_TOC_TITLE_RE` detects "목차" title paragraph; `_toc_mode` flag suppresses all subsequent heading-pattern paragraphs until an empty separator ends the block; tables and images also terminate TOC mode |
| Verified | Real `사업계획서_양식.hwpx`: section1 children [0]-[10] (TOC title + 10 entries) are now excluded; children [12]+ (real body headings/content) are unaffected |
| Tests | 6 new: `test_toc_title_not_in_units`, `test_toc_entries_not_in_units`, `test_body_heading_present_after_toc`, `test_body_paragraph_present_after_toc`, `test_no_toc_document_unaffected`, `test_toc_with_spaces_in_title_filtered` |

### Phase 4 — Classification + routing hardening (previous session)

| Item | Description |
|---|---|
| Fix E | `_is_draftable()` — `○`-prefix paragraphs: instruction/label heuristic distinguishes replaceable guidance (long body or instruction verbs) from preserved field labels (≤20 chars, no verbs) |
| Fix F | `_retrieve()` — strong field-label priority: when top similarity result is a `table_cell`, use it directly instead of overriding with lowest-ranked paragraph |
| Fix G | `_is_draftable()` — `○`-prefix body paragraphs now included (matches table cell behavior from Fix B); `※` guidance correctly excluded via existing logic |
| Verified | `※` lines never become headings; `1.` / `가.` / `(1)` / `(가)` hierarchy correctly detected at depths 1–4 |

### Phase 4 — Blank-form drafting system (four sequential fixes)

| Item | Description |
|---|---|
| Fix A | Table cells unnested from parent tables in `stream_draft()` and `/units` endpoint — blank-form body now appears in UI tree and draft pipeline |
| Fix B | Empty table cells indexed in ChromaDB via synthetic embedding text — blank fields now reachable via single-unit `edit()`/`stream_edit()` |
| Fix C | Synthetic embedding enrichment — blank cell text built from heading → caption → column header → row header → coordinates priority order |
| Fix D | Multi-section HWPX reading — `HwpxDocument.open()` now loads all `section*.xml` files; `set_global_child()` routes patches to correct section; `_is_draftable()` guard prevents drafting of already-authored content |

---

## Architecture Rules — All PASS

| # | Rule | Status |
|---|---|---|
| a | LLM never writes XML directly | PASS |
| b | LLM does not guess `unit_id` | PASS |
| c | LLM does not decide `field` | PASS |
| d | Invariants not prompt-injected every call | PASS |
| e | Context bounded to section-range | PASS |
| f | Structure validation before saving | PASS |
| g | Diff shown before applying | PASS |
| h | No save without diff | PASS |

---

## Key Implementation Details (Phase 4)

- `HwpxDocument._section_roots: list[ET.Element]` — all section XML roots, indexed in numeric order
- `HwpxDocument._section_offsets: list[int]` — cumulative child count; maps global index to section
- `HwpxDocument.set_global_child(global_idx, elem)` — reconstructor uses this instead of `section_root[idx]`
- `HwpxDocument.section_root` — preserved as alias to `_section_roots[0]` for backward compat
- `_is_draftable(unit)` — returns True only for units with empty content (blank fields)
- `_collect_draft_units()` — applies `_is_draftable()`; only blank cells/headings/paragraphs drafted
- Real document (`사업계획서_양식.hwpx`): section0 has 3 children, section1 has 168 — previously only section0 was loaded (2 IR units); now 167 IR units, 21 draftable blank fields

---

## Next

### Immediate

- **Open PR `feature/phase5` → `main`** — this branch is the release-ready
  beta integration. See the PR title and summary at the bottom of
  `docs/ROADMAP.md` (Phase 6-A section) and the deferred list below.

### Intentionally deferred (post-merge)

- rhwp integration — requires `rhwp` to be importable; contract is already
  documented in `src/doc_engine/rhwp_adapter.py` module docstring.
- LLM-based brief extraction fallback — current rule-based extractor is
  sufficient for the beta fixtures.
- Stage L domain checks beyond summary contract (SWOT content contract,
  year-scope enforcement); Stage M UI refinements (section tree
  expand/collapse at depth 3+, RAG tab).
- Per-patch failure breakdown in `/approve/multi` response (partial-apply
  warning is shown as a single badge today).
- Inline AI-assisted bullet expansion for manual slots; per-slot
  undo/history in the review panel.
- CI cleanup (known noisy; out of scope for this PR per the finalization
  brief).

### Real-document validation status (`scripts/validate_draft.py`)

**Pre-generation scorecard**: 9/9 pass

| Check | Status | Notes |
|---|---|---|
| Pre-gen: brief extraction | **Pass** | org="지앤티솔루션", product="AIDA" |
| Pre-gen: classification | **Pass** | heading_field / detail_slot / short_value_field counts green |
| Pre-gen: direct fill | **Pass** | tc_2_1_1 = product name, tc_2_2_1 = org name |
| Pre-gen: storyboard | **Pass** | sibling groups + role propagation to child detail slots |
| LLM-facing scorecard | **Not re-run this round** | No LLM-facing code changed after Phase 6-A audit polish; the last `--max-units` run shipped with Phase 5-C. |
| PDF visual | **N/A** | no HWPX-to-PDF converter (documented limitation) |

Post-Phase-4 slot distribution on the real fixture (`사업계획서_양식.hwpx`,
122 draftable slots): **4 direct_fill + 2 template_fill + 66 llm_generate
(guided) + 50 author_manual + 2 skip**. 41% of slots moved from free LLM
to manual-author surfacing with skeleton support vs. the pre-Phase-4 state
(4/1/116/0/2 distribution).

---

## Infrastructure

- GPU: A100 ×2; GPU 1 running vLLM (Qwen2.5-7B-Instruct, port 18081); GPU 0 available
- `PLAN_LLM_BACKEND`: optional; falls back to `LLM_BACKEND` if unset
- Dev: `docker compose up` (source mount + `--reload`)
- CI: GitHub Actions (lint: `ruff check src/ tests/`; test: `pytest tests/ -m "not e2e"`)
- CI uses Poetry 2.x (`>=2.0,<3`); `poetry.lock` is now tracked (lock-version 2.1)
- Poetry not in PATH on dev machine — use `python -m pytest` / `python -m ruff` directly

---

## Dropped / Changed

- `IR_SPEC.md`: dropped, superseded by `ARCHITECTURE.md` IR Layer Design section
- EXAONE-3.5-7.8B: replaced by Qwen2.5-7B-Instruct before any production use
- MLflow: deferred to Phase 3
