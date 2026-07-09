# AIDA - LLM-Based Document Editing System for HWP/HWPX

## Language Policy

- All responses, reasoning, file content, and documentation must be written in English.
- Korean text is permitted only when it appears as data inside HWP/HWPX document content — never as communication, comments, or documentation.

---

A system that enables natural-language-based partial editing of HWP/HWPX documents.
An meaning-oriented Intermediate Representation (IR) sits between the original format and LLM processing, preserving structure while editing content.

---

## Invariants

These principles must never be violated across the entire design.

1. **Separation of original format and LLM processing format** — Never pass raw HWP/HWPX directly to the LLM
2. **Meaning-unit based processing** — Split documents into semantic units for processing
3. **Partial edit approach** — Modify only the target of change; never regenerate the full document
4. **Context-based processing** — Retrieve context beyond the edit target and provide it to the LLM
5. **Document structure preservation** — Maintain the original formatting, layout, and styles

---

## Key Documents

| Document | Role | Change Frequency |
|----------|------|-----------------|
| `ARCHITECTURE.md` | Absolute system structure. Defines layers, module boundaries, data flow | Rarely |
| `SESSION_SNAPSHOT.md` | Current progress state. Records completed / in-progress / blocked items | Every session |
| `ROADMAP.md` | Detailed phased plan. Milestones, priorities, dependencies | Periodic |

---

## Forbidden Behaviors

- **Full document regeneration** — Do not replace partial edits with full-document generation
- **Arbitrary structural changes** — Do not alter the original document's formatting/layout without justification
- **Over-engineering beyond current phase** — Do not implement features that are not yet needed
- **Workaround fixes that violate invariants** — Do not apply temporary fixes that break the core principles

---

## Stage 1 IR baseline — check before Stage 2–9 debugging

For any Stage 2–9 symptom (prompt, LLM output, review, reconstruction),
first confirm Stage 1 IR is not the cause:

1. `pytest tests/test_stage1_ir_baseline.py -v` must be green.
2. For a new HWPX template, run
   `python scripts/debug_pipeline_stage.py stage1 --input <file> --out debug_stage_runs/<id>`
   and skim `01_ir/BEFORE.md` for recognisable structure.
3. If table-cell text, block hierarchy, heading chain, or
   `instruction_table_candidate` metadata regresses, **fix Stage 1
   first** — do not infer prompt or LLM problems from bad IR.

See [docs/STAGE1_IR_BASELINE.md](../docs/STAGE1_IR_BASELINE.md) for the
seven invariants (I1–I7) and the grep commands for manual verification.

---

## Stage 2 classification baseline — check before Stage 3 scaffold debugging

Stage 2 labels semantic intent only.  Routing policy lives in
Stage 3–4.  For any Stage 3+ symptom, first confirm Stage 2 is green:

1. `pytest tests/test_stage2_classification_baseline.py -v` must pass.
2. Do not treat every `detail_slot` as a bug.  Body blanks, check-only
   blanks, and SWOT blanks all legitimately share `detail_slot` at
   Stage 2 — the distinguishing protections live at Stage 3 scaffold
   (`TableFieldSpec.is_check_only`) or Stage 4 writing_spec
   (`is_swot_body`, `is_unguided_body`).
3. Do not solve `○` / `-` length or bullet-depth constraints by
   expanding `slot_class`; those belong to Stage 6 prompt, Stage 7
   normalization, and Stage 8 review.
4. Do not add new `slot_class` values without an explicit operator
   decision — the seven-class taxonomy is part of the baseline.

See [docs/STAGE2_CLASSIFICATION_BASELINE.md](../docs/STAGE2_CLASSIFICATION_BASELINE.md)
for the seven invariants (I1–I7) and the grep commands.

---

## Stage 3 scaffold baseline — check before Stage 4+ debugging

Stage 3 owns the structural scaffold (zones, sections, guidance,
table specs).  It does NOT own slot_class taxonomy, fill-mode routing,
or bullet-depth/length constraints.  Before working on Stage 4+:

1. `pytest tests/test_stage3_scaffold_baseline.py -v` must be green.
2. `TableSpec.meta` pass-through must be preserved — `t_52.meta.instruction_table_candidate` must remain `True` and the value-check guard must continue to forbid `table_type == "instruction_table"`.
3. `t_52` stays `small_table` with the additive meta hint.  Year
   labels (`<1차연도>` / `<2차연도>`) stay **boundary anchors**, not
   parent headings: following `(1)/(2)` headings keep
   `parent_heading_id == h_102`.
4. Do not add new `table_type` values casually.  A new type forces
   every existing Stage-4 switch to handle it — use
   `TableSpec.meta` for additive hints unless there is an explicit
   operator-level design decision.
5. Do not modify Stage 1 or Stage 2 to fix Stage 4 behavior.  If a
   Stage 4 symptom traces upstream, fix it at the actual layer that
   causes the structural mistake — the Stage 1 / Stage 3 baselines
   are pinned for exactly this reason.

See [docs/STAGE3_SCAFFOLD_BASELINE.md](../docs/STAGE3_SCAFFOLD_BASELINE.md)
for the eight invariants (S3-I1–S3-I8), the year-boundary design
decision, and the deferred `year_scope` follow-up.

---

## Stage 4 WritingSpec baseline — check before Stage 5+ debugging

Stage 4 (`build_writing_spec`) routes each unit into one of five
fill modes: `direct_fill / template_fill / llm_generate /
author_manual / skip`.  Before working on Stage 5+:

1. `pytest tests/test_stage4_writing_spec_baseline.py -v` must be
   green.
2. Do not modify Stage 1, Stage 2, or Stage 3 to fix Stage 4
   symptoms.  If a Stage 4 routing decision regresses, the cause is
   either a Stage 4 logic bug or an upstream baseline regression —
   fix it at the actual layer.
3. Do not add new `fill_mode` values casually.  Each value carries a
   downstream contract (Stage 6 prompt, Stage 7 normalize, Stage 8
   review, Stage L9 reconstruction); a sixth value forces switch
   updates everywhere.
4. Do not treat instruction-only tables (`t_52`-style) as fill
   targets.  Stage 1 keyword detection +
   `IRTable.meta.instruction_table_candidate` + Stage-2 classifier
   gate are the contract; never bypass them at Stage 4.
5. Do not fix LLM output quality (bullet length, tone, ○/- shape) at
   Stage 4.  Those concerns live in Stage 6 / 7 / 8.

See [docs/STAGE4_WRITING_SPEC_BASELINE.md](../docs/STAGE4_WRITING_SPEC_BASELINE.md)
for the nine invariants (S4-I1–S4-I9), the routing-rule order, the
year-boundary inertness decision, and the documented summary-narrative
exception.

---

## Stage 5 Prompt baseline — check before Stage 6+ debugging

Stage 5 (`build_draft_prompt` invoked from
`DocumentEditor.stream_draft`) composes the system + user message
pair fed to the LLM at Stage 6.  Before working on Stage 6+:

1. `pytest tests/test_stage5_prompt_baseline.py -v` must be green.
2. Do not modify Stage 4 to fix prompt issues.  Stage 4 picks the
   `fill_mode` / `field_type`; if a prompt looks wrong, the cause is
   either a Stage 5 composition bug, a storyboard / brief / guidance
   block bug, or an upstream baseline regression — fix it at the
   actual layer.
3. Do not inject heuristic logic across all prompts.  New
   per-document or per-section heuristics belong in Stage 4 (slot
   class / fill mode / field type) or Stage D (storyboard role),
   not in `build_draft_prompt`.  The prompt builder must stay
   declarative — block in, block out.
4. Do not add new prompt blocks casually.  Each block carries a
   downstream contract (Stage 7 normalize, Stage 8 review) and pushes
   prompts toward the context limit.  A sixth field-type constraint
   block or a new top-level block forces a consumer update everywhere.
5. Do not fix LLM output quality (bullet length, tone, repetition,
   ○/- shape) at Stage 5.  Those concerns live in Stage 6 (LLM
   call) / Stage 7 (normalize) / Stage 8 (review).

See [docs/STAGE5_PROMPT_BASELINE.md](../docs/STAGE5_PROMPT_BASELINE.md)
for the ten invariants (S5-I1–S5-I10), the prompt-block composition
table, the year-scope inertness decision, and the inspection-mode
limitation.

---

## Stage 6 LLM-generation baseline — check before Stage 7+ debugging

Stage 6 is the **transport layer**: it hands the Stage-5 `messages` to
`LLMClient.stream`, joins the streamed chunks into `full_text`, and
copies that to the debug sink.  No parsing, no marker rewriting, no
retry, no quality scoring.  Before working on Stage 7+:

1. `pytest tests/test_stage6_llm_baseline.py -v` must be green.
2. Stage 6 must not mutate model output.  The `messages` reaching
   `_llm.stream` must be byte-equal to what `build_draft_prompt`
   returned (S6-I7); the `full_text` reaching `dump_llm_output` and
   Stage 7 must be byte-equal to `"".join(chunks)` (S6-I3, S6-I8).
3. Do not add formatting logic in Stage 6.  Marker stripping,
   numbering removal, prefix restoration, JSON repair, whitespace
   collapsing — none of these belong in the transport layer.  They
   live in Stage 7 (`content_normalizer.normalize_draft_value`) or
   later.
4. Do not fix prompt / model issues at Stage 6.  JSON-parse failures
   trace to the Stage-5 prompt contract or model selection — fix
   them there, not by post-processing the streamed bytes.
5. Do not modify Stage 1–5 to fix Stage 6 symptoms.  If Stage 6
   misbehaves, the cause is either a Stage-6 transport bug, a
   client-class bug under `src/llm/`, or an upstream baseline
   regression — fix it at the actual layer.
6. The four documented Stage-6 limitations (no timeout, no
   structured-output enforcement on stream, no retry, no
   temperature control) are intentional non-features.  Adding any
   of them is a design decision, not a baseline fix — open a
   discussion before extending the transport contract.

See [docs/STAGE6_LLM_BASELINE.md](../docs/STAGE6_LLM_BASELINE.md)
for the eight invariants (S6-I1–S6-I8), the streaming model, the
Stage-5 / Stage-7 boundary contracts, and the documented
limitations.

---

## Stage 7 Normalization baseline — check before Stage 8+ debugging

Stage 7 is the **structural normalizer**: `normalize_draft_value`
strips leaked bullet markers and heading numbering from the
JSON-extracted `value`, then hands a plain string to Stage 8.  It
reads only `unit["$type"]`, `unit["preserved"]["prefix"]`, and
`unit["numbering"]`.  Before working on Stage 8+:

1. `pytest tests/test_stage7_normalization_baseline.py -v` must be
   green.
2. Stage 7 must not call the LLM.  It is pure-Python, deterministic,
   side-effect-free.  Any LLM call introduced inside the normalizer
   violates the transport-layer separation that Stage 6 enforces.
3. Stage 7 must not reject content.  Length, tone, repetition,
   instruction-contamination, and heading-shape policies live at
   Stage 8 (`validate_semantic`, `review_draft_output` + check
   functions).  A Stage 7 raise / `return None` would silently bypass
   Stage 8 review.
4. Stage 7 must not restore HWP prefixes.  A paragraph with
   `preserved.prefix='- '` returns body content without the marker;
   re-prepending happens at Stage 9
   (`HwpxEngineAdapter._apply_paragraph`).  Restoring prefix at
   Stage 7 would double-prepend at the engine boundary.
5. Do not fix reconstruction / indentation symptoms at Stage 7.
   `paraPrIDRef` fidelity, multi-paragraph cell rendering, and bullet
   indent regressions all live in Stage 9 (engine adapter and
   `clone_para_with_text`).  Stage 7 picks markers; it does not
   police layout.
6. Do not broaden the marker alphabet, add Markdown handling, or
   add `field_type` plumbing without a documented design decision.
   The four documented deferred items (S7-D1 paragraph numbering,
   S7-D2 Markdown, S7-D3 broader bullet alphabet, S7-D4 mixed-marker
   collapse) are intentional non-features — pinned by S7-I9 in the
   baseline.

See [docs/STAGE7_NORMALIZATION_BASELINE.md](../docs/STAGE7_NORMALIZATION_BASELINE.md)
for the nine invariants (S7-I1–S7-I9), the four-step rule order, the
documented heading-marker-fix, and the deferred non-feature catalog.

---

## Stage 8 Review baseline — check before Stage 9+ debugging

Stage 8 is the **review verdict layer**: `validate_semantic` +
`review_draft_output` and its check helpers run after Stage 7
normalization and gate the patch into Stage 9 reconstruction.  Stage 8
returns `(bool, error_message)` — never a transformed value.  Before
working on Stage 9+:

1. `pytest tests/test_stage8_review_baseline.py -v` must be green.
2. Stage 8 must not call the LLM.  No `OpenAIClient`, `AnthropicClient`,
   `VLLMClient`, `LLMClient`, `ModelRouter`, no `httpx`/`requests`/
   `urllib`.  Pure-Python verdict layer.  If LLM-based content
   judgment is wanted, that is a *new* layer (global planning /
   pre-generation), not an extension of Stage 8.
3. Stage 8 must not mutate document structure.  Every check returns
   `tuple[bool, str]`.  No content_normalizer imports, no `apply_patch`,
   no `HwpxReconstructor`/`HwpxEngineAdapter`, no filesystem I/O.
   The seam is `str + unit → verdict`, full stop.
4. Do not weaken repetition checks (`SIBLING_SIMILARITY_THRESHOLD =
   0.65`, `CROSS_SECTION_SIMILARITY_THRESHOLD = 0.70`) without
   evidence of false positives.  The 4 rejections observed on the
   MVP fixture under Qwen2.5-7B are all true positives — lowering
   thresholds would silently re-admit duplications operators have
   already flagged.
5. Duplicate prevention belongs to a future planning / prompt
   architecture, NOT to Stage 8 threshold tuning.  The streaming
   single-pass architecture means Stage 8 inherits a structural
   ordering bias (only prior-accepted siblings are visible at
   decision time).  The right fix is a global-planning layer that
   runs before generation, not a sharper streaming filter.
6. Do not fix generation quality at Stage 8.  Length / tone /
   sibling differentiation are owned by Stage 5 prompt and the
   model.  Do not fix HWPX rendering at Stage 8 — indentation /
   paragraph fidelity / cell shape live in Stage 9.

See [docs/STAGE8_REVIEW_BASELINE.md](../docs/STAGE8_REVIEW_BASELINE.md)
for the ten invariants (S8-I1–S8-I10), the rule order, the
true-positive evidence, the documented ordering-bias limitation, and
the deferred global-planning solution.

---

## Stage 9 Reconstruction baseline — patch application only

Stage 9 is the **patch-application layer**: given a `Patch` accepted
by Stage 8 and the original HWPX file, write the patch into the
document XML and save.  Stage 9 is a one-way structural transform —
it does not generate, normalize, validate, reject, plan, or compare
patches.  Before working on Stage 9:

1. `pytest tests/test_stage9_reconstruction_baseline.py -v` must be
   green.
2. Do not fix generation quality at Stage 9.  Length, tone, sibling
   differentiation, instruction contamination — these belong at
   Stage 5 prompt and Stage 8 review.  Stage 9 receives whatever
   text Stage 8 accepted and writes it verbatim.
3. Do not modify review logic from Stage 9.  Stage 8 owns the
   accept/reject verdict.  Adding rejection at Stage 9 would
   silently bypass the documented Stage 8 baseline.
4. Do not implement global planning at Stage 9.  Block-level
   topology, per-cell block topic distribution, sibling
   differentiation belong at Stage 3-5.  When a future redesign
   adds a global planner + block-level patch contract, those
   changes go upstream — Stage 9 just consumes the new contract.
5. Reconstruction must remain patch-application only.  No content
   inspection, no XML re-derivation from the IR, no cross-patch
   coordination.  Each `apply_patch` call is independent.
6. Do not modify legacy `set_cell_text` / `set_cell_text_multiline`
   to "fix" cell behavior.  The new `set_cell_text_blocks` is the
   active path for cell patches; legacy functions exist for
   `_apply_heading` (table-wrapped writes) and for spike tools in
   `hwpx_tools/`.  Changing them risks unrelated regressions.
7. The known limitations are intentional and pinned — 1-unit =
   1-element assumption (S9-I5), text-only patch contract (S9-I6),
   run flattening, textual prefix re-application.  Each requires
   either a contract change or upstream work to address; none can
   be fixed inside Stage 9 alone.

See [docs/STAGE9_RECONSTRUCTION_BASELINE.md](../docs/STAGE9_RECONSTRUCTION_BASELINE.md)
for the nine invariants (S9-I1–S9-I9), the per-handler behavior
specs, the documented limitations, and the explicit decision to
defer block-level generation to a future global-planning redesign.

---

## Current Phase

Phases 1 → 6-A complete, plus beta-flow audit polish. Nine pipeline layers
(L1–L9) implemented end-to-end. Document-engine seam landed (`Patch`
contract, `DocumentEngine` protocol, `HwpxEngineAdapter`). Manual-author
track (`AUTHOR_MANUAL` fill mode + skeletons + inline authoring UI) and
HTML preview / diff review surface are shipped.

Current branch `feature/phase5` is release-ready; next action is the PR
to `main`. See `docs/ROADMAP.md` for intentionally deferred items and
`docs/SESSION_SNAPSHOT.md` for the current status block.

---

## Real-Document Validation Discipline

See `docs/VALIDATION_PROTOCOL.md` for the full protocol and acceptance scorecard.

### Validation commands

```bash
# Pre-generation only (always required, <2s, no LLM):
python scripts/validate_draft.py --pre-only

# With LLM (when LLM-facing code changed):
VLLM_BASE_URL=http://localhost:18081/v1 \
VLLM_MODEL_NAME=/home/a100gnt/models/Qwen2.5-7B-Instruct \
python scripts/validate_draft.py --max-units 30
```

### Mandatory checks before reporting a draft-quality task as done

1. `pytest tests/ -m "not e2e"` — all pass
2. `ruff check src/ tests/` — all pass
3. `python scripts/validate_draft.py --pre-only` — scorecard: all 9 pre-gen checks pass
4. If LLM-facing code changed: `python scripts/validate_draft.py --max-units 30` — report full scorecard
5. Classify every failure by pipeline stage `[L1]`–`[L9]`
6. Separate: **code-fixable** / **model-quality** / **information-missing** / **human-review-only**

### Forbidden claims

- "All outputs are high quality" — LLM is non-deterministic
- "Sibling repetition solved" — without validation evidence
- "PDF verified" — no HWPX-to-PDF converter available
