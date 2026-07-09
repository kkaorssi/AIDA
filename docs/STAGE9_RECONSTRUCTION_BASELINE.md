# Stage 9 reconstruction baseline

This document pins the Stage 9 (HWPX patch application) behavior on
the MVP fixture. Every invariant is protected by a test in
[tests/test_stage9_reconstruction_baseline.py](../tests/test_stage9_reconstruction_baseline.py).
Run those tests before proposing any reconstruction change.

## Purpose of Stage 9

Stage 9 is the **patch-application layer**. Given a `Patch` (already
accepted by Stage 8) and the original HWPX file, write the patch into
the document XML and save the result. It is a one-way transform: IR-
patch → XML mutation → HWPX bytes.

Stage 9 does **not** generate, normalize, validate, reject, plan, or
compare patches. Quality decisions are upstream (Stages 5-8); structural
decisions about block-level layout require a contract change that does
not exist today (see "Architectural decision" below).

## Active components

| Symbol | Path | Role |
|---|---|---|
| `HwpxReconstructor.apply_patch(orig, ir, EditPatch, out)` | [src/reconstruction/reconstructor.py:37](../src/reconstruction/reconstructor.py#L37) | Public entry. Validates field/unit-type compatibility, converts the legacy `EditPatch` into engine `Patch` via `patch_from_edit_patch`, opens the engine, applies, saves. |
| `_validate_field(unit_type, field)` | [reconstructor.py:80](../src/reconstruction/reconstructor.py#L80) | Structural rejection — paragraph→text, heading→title, table_cell→text, document→summary. The only "rejection" in Stage 9. |
| `patch_from_edit_patch(EditPatch, unit)` | [src/pipeline/patch_contract.py:97](../src/pipeline/patch_contract.py#L97) | Builds the engine `Patch`. Routes table_cell values containing `\n` to `OP_SET_CELL_LINES`; otherwise `OP_SET_TEXT`. Heading → `OP_SET_TITLE`. |
| `HwpxEngineAdapter.apply(patch)` | [src/doc_engine/hwpx_adapter.py:49](../src/doc_engine/hwpx_adapter.py#L49) | Dispatches by `target.kind`: paragraph / heading / cell / document. |
| `_apply_paragraph` | [hwpx_adapter.py:112](../src/doc_engine/hwpx_adapter.py#L112) | Reads `unit.preserved.prefix`, prepends to value, calls `clone_para_with_text`. |
| `_apply_heading` | [hwpx_adapter.py:135](../src/doc_engine/hwpx_adapter.py#L135) | Builds `numbering + " " + value`. Routes by `styleIDRef`: `{2,3,4}` → `clone_para_with_text`; else → table-wrapped, write into cell (0, 0) via `set_cell_text`. |
| `_apply_cell` | [hwpx_adapter.py:183](../src/doc_engine/hwpx_adapter.py#L183) | Wraps single-line and multi-line patches into `lines: list[str]`, delegates to `set_cell_text_blocks`. |
| `set_cell_text_blocks(cell, lines)` | [src/hwpx_engine/hwpx_engine.py:405](../src/hwpx_engine/hwpx_engine.py#L405) | Structure-preserving cell writer — replaces text per paragraph in place, empties trailing or appends clones-of-last. **Used by adapter for all cell patches.** |
| `set_cell_text` / `set_cell_text_multiline` | [hwpx_engine.py:300, 344](../src/hwpx_engine/hwpx_engine.py#L300) | **Legacy** functions. Unchanged. Still used by `_apply_heading` (table-wrapped path) and by `hwpx_tools/` spike scripts. Adapter does NOT use them for cell patches. |
| `clone_para_with_text(template, text, paraPr, charPr, styleID)` | [hwpx_engine.py:408](../src/hwpx_engine/hwpx_engine.py#L408) | Deep-copy a paragraph, replace text in first run, set IDs. Drops secondary runs. |

## Patch input/output boundary

**Input** — one `Patch` per call. Carries:
- `op` — `set_text` / `set_title` / `set_cell_lines` / `skip`.
- `target` — `unit_id`, `kind`, plus `table_id` / `row` / `col` for cells.
- `value` — `PatchValue(text: str, lines: tuple[str, ...])`.
- `source` — debug metadata (fill_mode, brief_bucket, reasoning).

**`PatchValue` exposes only `text` and `lines`.** There is no per-block `paraPrIDRef` / `styleIDRef` channel and no metadata field. This is the architectural constraint that defines Stage 9's reach.

**Output** — an HWPX file at `out_path`, byte-identical to the original except for the elements named by the patch. No secondary writes (no debug, no review, no log).

## `_apply_paragraph` behavior

- Reads `unit.preserved.{prefix, paraPrIDRef, charPrIDRef, styleIDRef}`.
- Computes `new_text = (prefix + value) if prefix else value` — **prefix is re-applied as text**.
- Calls `clone_para_with_text` with the IDs from `preserved`.
- Replaces the global child at `child_idx` parsed from `unit_id`.

`clone_para_with_text` then:
- Deep-copies the template paragraph (preserves XML structure of the first paragraph wholesale).
- Removes `linesegarray` (forces 한글 to recompute layout on open).
- Applies `paraPrIDRef` / `styleIDRef` / `charPrIDRef` as element attributes.
- Sets the new text in the first `<hp:t>` of the first `<hp:run>`.
- **Drops all secondary runs** in the new paragraph (one run per output paragraph).

## `_apply_heading` behavior

- Computes `new_text = (numbering + " " + value).strip() if numbering else value`.
- **Routing depends on `preserved.styleIDRef`**:
  - `styleIDRef in {"2","3","4"}` → paragraph-style heading → `clone_para_with_text` like `_apply_paragraph`.
  - else (the MVP fixture's 80/80 case, all `styleIDRef='0'`) → **table-wrapped heading** → finds the wrapping `<hp:tbl>` at `children[child_idx]`, gets cell (0, 0), writes the new text via legacy `set_cell_text`.

The text written carries the numbering token so the rendered cell shows `"(가) AIDA"`.

## `_apply_cell` behavior

- Builds `lines: list[str]` from `patch.value`:
  - `OP_SET_CELL_LINES` → `list(patch.value.lines)`.
  - `OP_SET_TEXT` → `[patch.value.text]` (single-element list).
- Calls `set_cell_text_blocks(cell, lines)`.

`set_cell_text_blocks` then handles three layout cases:
- **N lines = N paragraphs** → write each line into `paras[i]` in place; per-paragraph `paraPrIDRef`/`styleIDRef`/`charPrIDRef` preserved verbatim (no flatten).
- **N lines < N paragraphs** → write into `paras[:N]`, **empty** each `paras[N:]` (set first `<hp:t>` to `""`). Original paraPr survives — cell retains visual height.
- **N lines > N paragraphs** → write into `paras[:M]`, **append** deep-copy clones of the LAST original paragraph. Appended paragraphs inherit `paras[-1]`'s style.

In all three cases, secondary runs and secondary `<hp:t>` siblings within each paragraph are dropped (one logical run per output paragraph).

## Baseline invariants

The test file groups assertions under **S9-I1 … S9-I9** so a reviewer
can jump from a failing test name to the corresponding invariant.

- **S9-I1 — Paragraph patch preserves prefix re-application.** `unit.preserved.prefix` is prepended to the patch value before writing. `paraPrIDRef`, `styleIDRef`, `charPrIDRef` are forwarded from `preserved` to `clone_para_with_text`. Empty prefix → no prepending.

- **S9-I2 — Heading patch preserves numbering + generated title.** Both routing branches (table-wrapped via cell (0,0) and paragraph-style via `clone_para_with_text`) write `numbering + " " + value`. Empty numbering → just `value`.

- **S9-I3 — Single-line cell patch replaces text, preserves layout.** `OP_SET_TEXT` on a single-paragraph cell rewrites the text in place. On a multi-paragraph cell (the production `tc_2_7_1` 6-block case) `paras[0]` gets the new text and `paras[1:]` are emptied but kept — geometry preserved, original `paraPrIDRef` retained on every paragraph.

- **S9-I4 — Multi-line cell patch writes N paragraphs.** `OP_SET_CELL_LINES` with N strings + N original paragraphs writes each line into the corresponding paragraph, **preserving per-paragraph style** (no flatten to `paras[0]`). With more lines than paragraphs, extras are appended as clones of `paras[-1]`.

- **S9-I5 — Documented limitation: original block content is overwritten, not preserved.** When a flat single-line patch arrives at a multi-paragraph cell, Stage 9 does NOT heuristically split the text by `○ ` / `- ` markers to recover the original alternation. The original cell's per-block text is lost; the cell ends with one filled paragraph + N-1 empty paragraphs. Recovering original alternation requires a Stage-4 block-level generation contract or a Stage-9 heuristic — both deferred.

  Also pinned: the `Patch` dataclass has no `blocks` / `block_values` / `per_block_styles` channel — one `op` and one `PatchValue` per Patch.

- **S9-I6 — Documented limitation: patch contract carries text only.** `PatchValue` exposes only `text: str` and `lines: tuple[str, ...]`. No per-block `paraPrIDRef` / `styleIDRef` / `charPrIDRef` metadata. As a consequence, appended paragraphs always inherit the last existing paragraph's style — Stage 9 cannot invent a different style because the patch does not carry one.

- **S9-I7 — Reconstruction does NOT call the LLM.** Modules `reconstructor.py`, `hwpx_adapter.py`, `patch_contract.py` import no LLM clients (`OpenAIClient`, `AnthropicClient`, `VLLMClient`, `LLMClient`, `ModelRouter`), no SDK packages (`openai`, `anthropic`), no network primitives (`httpx`, `requests`, `urllib`).

- **S9-I8 — Reconstruction does NOT review / reject content.** No imports of `draft_review`, `validator`, or any of their check functions. Source inspection confirms no `max_chars`, `similarity`, `repetition`, `instruction_contamination`, `forbidden`, `no_op` references in `reconstructor.py`. A "low-quality" patch (very long, contains `※`, etc.) is applied verbatim — Stage 9 has no opinion on content.

- **S9-I9 — Reconstruction consumes accepted patches only.** The only rejection paths are **structural**: `_validate_field` for unit-type/field mismatches (`paragraph + title` → reject) and `_find_unit` for unknown `unit_id` → `ReconstructionError`. There is no content quality filtering; the "accepted" property is enforced upstream by Stage 8.

## Known limitations

These are intentional non-features. Each requires either upstream
work (Stage 4-7) or a contract change (Stage 9). None can be fixed
inside Stage 9 alone without breaking the seam.

### One-unit-one-element assumption

The patch contract maps one IR unit to one writing target. Headings and body paragraphs fit naturally (1 element each). **Multi-paragraph cells** like `tc_2_7_1` (6 blocks: ○-header / − bullet / − bullet / ○-header / − bullet / − bullet) are one IR unit but six XML elements.

A single Patch carries one `text` (or one `lines` list of strings). It cannot carry "block 1 should be an ○-header, blocks 2-3 are − bullets, block 4 is another ○-header, …".

**Effect**: when the LLM produces a flat string for a multi-paragraph cell, Stage 9 writes that string into `paras[0]` and empties the rest. The original visual block alternation (○/−/−/○/−/−) is overwritten — Stage 9 cannot reconstruct it from the LLM output.

### Table-cell block collapse (mitigated, not eliminated)

Pre-existing destructive collapse (`set_cell_text` deleting `paras[1:]`) was **fixed** by routing `_apply_cell` through `set_cell_text_blocks`. The cell now retains its 6-paragraph geometry. **However**, the *content* of the trailing 5 paragraphs is emptied — the original instructional template text is lost. Recovering it would require either keeping the original text (creating a Frankenstein cell with new + stale content) or carrying per-block patch values (contract change).

### Run flattening

`clone_para_with_text` drops all `<hp:run>` elements except the first. A paragraph that originally had two runs (e.g. a marker run with bold charPr + a body run with regular charPr) becomes a single-run paragraph after reconstruction. Glyph-level character formatting on non-first runs is lost.

This is a deliberate simplification — the patch carries a single `text` string per element, so "which character props apply to which substring" cannot be expressed.

### Textual prefix re-application

`unit.preserved.prefix` is prepended as **literal text** to `<hp:t>`. There is no detection of paraPr-defined auto-bullets (e.g. `<hp:listIDRef>`). If a paragraph has both a paraPr auto-bullet AND a textual marker that Stage 1 captured as prefix, Stage 9 writes the textual marker, and 한글 renders auto-bullet + textual marker together → visible double-bullet.

On the MVP fixture, the four observed bullet paragraphs (`p_21`, `p_45`, `p_109`, `p_124`) carry `text=""` and `prefix='- '`, indicating the original was a textual `-` (no paraPr auto-bullet). The latent risk surface for paraPr-auto-bullet templates is not exercised here.

### No global planning

Sibling differentiation, cross-section topic distinction, and per-block content alternation are **not** decided at Stage 9. They cannot be — by the time a patch arrives at Stage 9 the LLM has already produced its text, Stage 8 has accepted it, and the patch contract permits no per-block override.

The current 4 sibling-repetition rejections on the MVP fixture (Stage 8 baseline) are a *symptom* of the missing global planner: the model produced near-duplicate content for adjacent siblings because nothing told it not to.

## Architectural decision: do NOT solve block-level generation in Stage 9

A future redesign will replace slot-centric generation with global
planning + a block-level patch contract. The relevant contract
extensions, **when they happen**, are:

- A new patch op `OP_SET_CELL_BLOCKS` with `value: list[BlockValue]` where each `BlockValue` carries `(text, paraPrIDRef, styleIDRef, charPrIDRef, prefix?)`.
- A pre-generation **planner** that runs before any LLM call, decides per-cell block topology and per-sibling topic differentiation, and stores the plan in a new IR field consumed by Stage 4.
- A per-block writing-spec emission at Stage 4 (one `LLM_GENERATE` per cell block instead of per cell).

**Until that redesign exists**, the following are explicitly out of
scope for Stage 9:

- Heuristic text-splitting at Stage 9 (no `\n` / `- ` / `○ ` parsing of the patch value to invent block boundaries).
- Per-block style synthesis (no inferring `paraPrIDRef` from the LLM's output content).
- Auto-recovery of original block content when the patch underspecifies (no merging old + new text).
- LLM-based block-shape decisions (Stage 9 does not call the LLM).

Stage 9 must remain a pure patch-application layer. Adding block-
level reasoning here would silently couple reconstruction to
generation and make the future redesign harder to land.

## Boundary warnings

- **Do NOT fix generation quality at Stage 9.** Length, tone, sibling differentiation, instruction contamination → Stage 5 prompt + Stage 8 review.
- **Do NOT modify review logic at Stage 9.** Stage 8 owns the accept/reject verdict. Adding rejection at Stage 9 would silently bypass the documented Stage 8 baseline.
- **Do NOT implement global planning at Stage 9.** The redesign belongs at Stage 3-5 (planner, scaffold extension, prompt construction). Stage 9's job is to apply a patch, not to decide it.
- **Reconstruction must remain patch-application only.** No content inspection, no XML re-derivation from the IR (the original XML is the source of truth for everything except the patched element), no cross-patch coordination (each `apply_patch` call is independent).
- **Do NOT modify legacy `set_cell_text` / `set_cell_text_multiline` to "fix" cell behavior.** The new `set_cell_text_blocks` is the active path; the legacy functions exist for `_apply_heading` (table-wrapped writes into single-paragraph cells) and for spike tools in `hwpx_tools/`. Changing them risks unrelated regressions.
- **Do NOT modify Stage 1, 2, 3, 4, 5, 6, 7, or 8 to fix Stage 9 behavior.** The earlier-stage baselines are pinned.

## How to run

```bash
# Full Stage 9 baseline (21 tests, < 0.1s; pure-Python XML, no fixtures).
pytest tests/test_stage9_reconstruction_baseline.py -v

# Together with all upstream baselines.
pytest tests/test_stage1_ir_baseline.py \
       tests/test_stage3_scaffold_baseline.py \
       tests/test_stage4_writing_spec_baseline.py \
       tests/test_stage5_prompt_baseline.py \
       tests/test_stage6_llm_baseline.py \
       tests/test_stage7_normalization_baseline.py \
       tests/test_stage8_review_baseline.py \
       tests/test_stage9_reconstruction_baseline.py -v

# Whole non-e2e suite.
pytest tests/ -m "not e2e"

# Manual end-to-end inspection (writes a real reconstructed HWPX).
AIDA_DEBUG_EXPORT=1 \
VLLM_BASE_URL=http://localhost:18081/v1 \
VLLM_MODEL_NAME=/home/a100gnt/models/Qwen2.5-7B-Instruct \
python scripts/validate_draft.py --max-units 200
# Then POST to /documents/{collection}/approve/multi to produce the
# output HWPX and inspect the on-disk artifact.
```

Stage 9 has no external dependencies (no LLM, no network, no
filesystem outside `apply_patch`'s named arguments) — these tests are
always cheap to include.
