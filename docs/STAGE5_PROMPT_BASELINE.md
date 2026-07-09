# Stage 5 Prompt baseline

This document pins the Stage 5 (`build_draft_prompt` invoked from
`DocumentEditor.stream_draft`) behavior on the MVP fixture
`uploads/사업계획서_양식.hwpx`. Every invariant is protected by a test in
[tests/test_stage5_prompt_baseline.py](../tests/test_stage5_prompt_baseline.py).
Run those tests before moving to Stage 6+ (LLM call, normalize, review,
reconstruction) debugging.

## Purpose of Stage 5

Convert each `LLM_GENERATE` `WritingSpec` from Stage 4 into a concrete
OpenAI-format message pair (`system` + `user`) that the LLM consumes at
Stage 6. Stage 5 owns prompt **composition** only; it does **not** make
fill-mode decisions, classify slots, or score LLM output.

Stage 5 is deterministic given the inputs and never calls the LLM.

## Inputs Stage 5 consumes

| From Stage | Field | Used for |
|---|---|---|
| L1 / IR | `unit["preserved"]["prefix"]` | local-marker block (`- `, `○ `, `● `) |
| L1 / IR | `unit.text` / `unit.title` / `numbering` / `depth` / `row` / `col` | "Target section to fill" block |
| L2 / brief | `ProjectBrief.to_prompt_block()` | "Project Brief (extracted facts)" block |
| L2 / brief | brief background text | "Applicant background information" block |
| Stage 3 | `GuidanceNote` ※ snippets (via `WritingSpec.guidance_notes`) | "Form guidance" block |
| Stage 4 | `WritingSpec.fill_mode` | gate — only `LLM_GENERATE` reaches Stage 5 |
| Stage 4 | `WritingSpec.field_type` | system-message field-type constraint |
| Stage D / planner | `SectionRole` from `build_section_storyboard` | "Section guidance" block |
| Stage K | recently-accepted patches | "Already covered" block |
| Stage L2 | vector-store RAG hits | "Surrounding sections" block (empty in inspection mode) |

## Prompt structure

Each prompt is a list of two messages: `[system, user]`.

### System message

A static template (`_DRAFT_SYSTEM`) that defines the LLM's role,
output JSON shape, structural-marker rules, and Korean tone. The
constraint metadata stanza (`max_chars`, `required`) is rendered from
`unit.constraints`. When `field_type` is one of `heading_title`,
`person_identity`, `organization_name`, `short_label`,
`keyword_field`, or `instruction_template`, an additional
`## Field-type constraint:` block is appended; for `general_content`
no extra block is rendered.

### User message — block composition

Order is fixed and matches the template in `prompt_builder._DRAFT_USER_TEMPLATE`:

| Block | Header | Source | Conditional |
|---|---|---|---|
| Project Brief | `## Project Brief (extracted facts)` | `assets.brief_prompt_block` | Always present (omitted only when the brief is empty — never on the MVP fixture). |
| Section guidance | `## Section guidance` | `format_section_role_block(storyboard[uid])` | Present when storyboard yields a non-trivial role (sibling differentiation or topic match). |
| Form guidance | `## Form guidance (※ notes from the template)` | `format_guidance_block(spec.guidance_notes)` | Present iff `len(spec.guidance_notes) > 0`. |
| Already covered | `## Already covered in nearby sections (avoid repeating)` | `format_already_covered_block(history)` | Present once accepted patches accumulate during a stream_draft run; empty in single-prompt inspection. |
| Target section | `## Target section to fill` | `_format_unit_content(unit)` | Always present. Carries the parent heading title, unit type / id / numbering / current text. |
| Local marker | `Note: this is ONE entry in a '...'-prefixed list...` | `_detect_local_marker(unit, context_units)` | Present iff the unit's `preserved.prefix` (or a sibling's) starts with `-`, `○`, or `●`. Suppressed for headings. |
| Background text | `## Applicant background information ...` | raw background text | Always present. |
| Surrounding sections | `## Surrounding sections (for tone and style reference)` | `_format_context_units(context_units)` | Always present. ※-prefixed paragraphs are filtered to avoid double-emission of guidance. |

## Baseline invariants on the MVP fixture

The test file groups assertions under **S5-I1 … S5-I10** so a reviewer
can jump from a failing test name to the corresponding invariant.

- **S5-I1 — Total prompt count.** Exactly **99** prompts — one per
  `LLM_GENERATE` `WritingSpec` (matches S4-I2).

- **S5-I2 — Fill-mode gate.** Every prompt's underlying spec has
  `fill_mode == LLM_GENERATE`. The other four modes (`skip`,
  `direct_fill`, `template_fill`, `author_manual`) produce zero
  prompts — they bypass `build_draft_prompt` via early `continue`
  branches in `stream_draft`.

- **S5-I3 — `t_52` instruction table.** Zero prompts. The Stage-1
  metadata hint + Stage-2 instruction-or-example gate + Stage-4 SKIP
  is a layered defense; this invariant pins the resulting Stage-5
  behavior.

- **S5-I4 — `t_75` SWOT table.** Zero prompts. SWOT body cells route
  to `author_manual` at Stage 4 (S4-I5).

- **S5-I5 — `t_85` data table with checklist.** Zero prompts. All 40
  cells SKIP at Stage 4 (S4-I6).

- **S5-I6 — Mandatory blocks.** Every prompt's user message contains
  the `## Project Brief (extracted facts)` and
  `## Target section to fill` headers. The Project Brief is the
  primary fact source; the Target section block carries the unit the
  LLM is asked to fill.

- **S5-I7 — Guidance block tracks `guidance_count`.** 95 prompts with
  `guidance_count > 0` carry `## Form guidance (※ notes from the
  template)`; the 4 prompts with `guidance_count == 0` (the documented
  summary-narrative cells `tc_2_5_1 / tc_2_6_1 / tc_2_7_1 / tc_2_8_1`
  — matches S4-I8) do **not** carry the block. Adding a stray block
  for the no-guidance cells would invite the LLM to echo ※ markers
  from unrelated guidance.

- **S5-I8 — Bullet contract.** Detail-slot paragraphs whose
  `preserved.prefix` starts with `-`, `○`, or `●` carry the
  `Note: this is ONE entry in a '...'-prefixed list...` block; that
  block is what stops the LLM from emitting the marker character
  (reconstruction prepends it). `heading_title` prompts never carry
  the block — a heading is a label, not a list entry.

- **S5-I9 — Field-type constraint.** All 50 `heading_title` prompts
  (matches S4-I7) carry the
  `## Field-type constraint: section heading` block in the system
  message — that block is what forces 5–15 character title output.
  `general_content` prompts carry no `## Field-type constraint:`
  block at all.

- **S5-I10 — Year-boundary inertness.** Year-boundary anchors
  `<1차연도>` (`h_106`) and `<2차연도> (해당시 작성)` (`h_121`)
  produce zero prompts (they SKIP at Stage 4, S4-I9). The `(1)/(가)/-`
  writing targets that follow each year boundary
  (`h_107 / h_108 / p_109` and `h_122 / h_123 / p_124`) produce
  prompts that do **not** carry year information — no `1차연도`,
  `2차연도`, `year_1_scope`, `year_2_scope`, or year-specific focus
  fragment appears anywhere in the prompt. `h_107` and `h_122` system
  messages are byte-identical; user-message divergence is limited to
  storyboard sibling-index and the `ID:` line.

## Known design decisions

### Year scope is ignored at the prompt layer

Year-boundary anchors deliberately do not propagate into prompts:

- They classify as `non_fill_target` at Stage 2 and SKIP at Stage 4,
  so they reach Stage 5 already filtered out.
- The storyboard's year detector (`section_planner._YEAR_RE` matches
  `n차년도`, not `n차연도`) does not trigger for the MVP fixture's
  `<n차연도>` anchors — which is intentional. Year scoping is a
  deferred Stage-3 enhancement (`year_scope`); see
  `docs/STAGE3_SCAFFOLD_BASELINE.md` for the deferred spec.
- Year-1 children (`h_107 / h_108 / p_109`) and Year-2 children
  (`h_122 / h_123 / p_124`) therefore receive structurally identical
  prompts modulo storyboard sibling-index and `ID:`. This is the
  correct behavior until a Stage-3+ consumer of year scope exists.

A future agent who wants year-specific prompt differentiation must
add the `year_scope` structure at Stage 3, expose it on
`WritingSpec` at Stage 4, and consume it via a new optional block at
Stage 5 — **not** by special-casing the prompt builder against
heading text.

### Instruction-table protection happens upstream

Stage 5 emits zero prompts for `t_52` because Stage 1's
`instruction_table_candidate` hint, Stage 2's blank-cell gate, and
Stage 4's instruction-or-example SKIP have already removed every
cell from the LLM-generate set. Stage 5 itself does **not** read
`TableSpec.meta` or `IRTable.meta` — the gate is upstream. If Stage
5 ever needed to override an instruction-table cell, the upstream
gate would have a bug; fix it there.

### SWOT body cells are author-manual

Stage 4 routes the four SWOT body cells in `t_75` to `author_manual`
(beta-cut decision — S4-I5). They never reach Stage 5. This is by
design: the LLM lacks context to populate a four-quadrant matrix
coherently from a single short brief.

### Vector-store context is empty in inspection mode

`scripts/debug_pipeline_stage.py stage5` builds prompts with empty
`context_units` for non-table-cell units (table cells inject only
the parent table). Production runs append Stage-L2 RAG hits.
Baseline assertions therefore must not depend on any specific
sibling text appearing in the `## Surrounding sections` block — the
baseline pins **block presence** and **gate decisions**, not RAG
content.

## Boundary warnings

- **Do NOT fix LLM output quality (bullet length, repetition, tone,
  ○/- shape) by changing the prompt template.** Those concerns live
  in Stage 6 (LLM call), Stage 7 (content normalizer), and Stage 8
  (draft review). Stage 5 picks blocks; it does not police LLM
  output.
- **Do NOT add a sixth field-type constraint block casually.** Each
  block carries a downstream contract (Stage 7 normalize, Stage 8
  review). Adding a new block forces consumers to handle the new
  field-type and risks pushing prompts past the model's effective
  context.
- **Do NOT inject heuristic logic across all prompts.** New
  per-document or per-section heuristics belong in Stage 4 (`fill_mode`
  / `field_type` decision) or Stage D (storyboard role), not in
  `build_draft_prompt`. The prompt builder must stay declarative.
- **Do NOT modify Stage 1, 2, 3, or 4 to fix Stage 5 behavior.** If a
  Stage 5 symptom traces upstream, fix it at the actual layer that
  produces the wrong structural input. The earlier-stage baselines
  are pinned for exactly this reason.
- **Do NOT introduce year-aware prompt logic without a Stage-3
  `year_scope` design.** The boundary anchors are intentionally
  inert — a year-aware prompt that detects year scope by parsing
  heading text would be speculative scaffolding and would silently
  diverge from the (deferred) `year_scope` spec.

## How to run

```bash
# Full baseline (27 tests, < 2s on MVP fixture).
pytest tests/test_stage5_prompt_baseline.py -v

# Together with the upstream baselines.
pytest tests/test_stage1_ir_baseline.py \
       tests/test_stage3_scaffold_baseline.py \
       tests/test_stage4_writing_spec_baseline.py \
       tests/test_stage5_prompt_baseline.py -v

# Manual prompt inspection (no LLM).
python scripts/debug_pipeline_stage.py stage1 \
    --input uploads/사업계획서_양식.hwpx \
    --out debug_stage_runs/stage5_check
python scripts/debug_pipeline_stage.py stage2 --run debug_stage_runs/stage5_check
python scripts/debug_pipeline_stage.py stage3 --run debug_stage_runs/stage5_check
python scripts/debug_pipeline_stage.py stage4 --run debug_stage_runs/stage5_check
python scripts/debug_pipeline_stage.py stage5 --run debug_stage_runs/stage5_check
less debug_stage_runs/stage5_check/05_prompt/summary.md
```
