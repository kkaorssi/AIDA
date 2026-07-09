# Stage 4 WritingSpec baseline

This document pins the Stage 4 (`build_writing_spec`) routing decisions
for the MVP fixture `uploads/사업계획서_양식.hwpx`. Every invariant is
protected by a test in
[tests/test_stage4_writing_spec_baseline.py](../tests/test_stage4_writing_spec_baseline.py).
Run those tests before moving to Stage 5+ (section storyboard, prompt,
LLM, review, reconstruction) debugging.

## Purpose of Stage 4

Convert the Stage-3 scaffold + Stage-2 classification + project brief
into a per-unit `WritingSpec` that decides **how** the unit is filled.
Stage 4 is deterministic, LLM-free, and uses only structural signals.

## Inputs Stage 4 consumes

| From Stage | Field | Used for |
|---|---|---|
| L1 / IR | `unit["preserved"]["prefix"]` | bullet shape (read by Stage 6 later) |
| L2 / brief | `ProjectBrief` (organization/product/keywords/...) | direct_fill / template_fill values |
| Stage 2 | `slot_class`, `slot_label_subtype` | top-level routing branch |
| Stage 3 | `TableSpec.table_type`, `fields[*].is_check_only`, `fields[*].cell_role` | structural gates |
| Stage 3 | `scaffold.get_section / get_guidance_for_section` | ancestor-walk guidance lookup |
| Stage 3 | `TableSpec.meta` (instruction_table_candidate) | not directly read; Stage-2 already converts blank cells via this hint |

## Fill modes (5 values — closed taxonomy)

| Mode | Meaning |
|---|---|
| `direct_fill` | A specific brief field maps to this slot — no LLM call. Used for identity blanks (신청사업명 / 주관기관 / etc.). |
| `template_fill` | Scaffold + brief produce a deterministic value (e.g. summary-table product name, keyword list). No LLM call. |
| `llm_generate` | The LLM writes the value. Carries `guidance_notes` (※ snippets) when a section/ancestor has them. |
| `author_manual` | The user must write content manually. Currently used for SWOT body cells and unguided body narratives without scaffold support. |
| `skip` | No content is produced. Labels, ※ guidance, instruction text, check-only cells, and "identity blank with no brief value" all SKIP. |

**Do not add a sixth value casually.** Each mode has a downstream
contract (Stage 6 prompt builder, Stage 7 normalizer, Stage 8 review,
Stage L9 reconstruction). Adding a new mode forces a switch update at
every consumer.

## Routing rules (current logic)

Order inside `build_writing_spec`:

1. **Resolve scaffold metadata** for table cells (table_type, cell role,
   row label, `is_check_only`).
2. **Check-only gate** — if `is_check_only`, return SKIP immediately.
3. **Summary-table keyword cell override** — if the cell is in a
   summary table and its text matches the keyword pattern, route to
   `template_fill` from `brief.korean_keywords` / `brief.english_keywords`.
4. **Non-draftable classes** — `non_fill_target` and `checklist_or_meta`
   return SKIP.
5. **Summary-table instruction cells** — short-name pattern → template_fill;
   identity label → direct_fill (or skip when brief lacks the value);
   narrative label (개요/목표/주요내용/기대효과) → llm_generate via the
   summary-narrative branch.
6. **Other instruction/example cells** → SKIP.
7. **Table-cell identity routing** — `_resolve_identity_label` matches
   row/col labels against the brief's identity buckets; produces
   direct_fill (or skip when brief lacks the value).
8. **`short_value_field`** → direct_fill (when brief has the value) or skip.
9. **`keyword_slot`** → direct_fill (when brief has keywords) or skip.
10. **`heading_field` / `detail_slot`** → llm_generate with guidance
    via `_collect_guidance` (ancestor walk), unless the cell is a SWOT
    body cell (→ author_manual) or an unguided non-summary body
    narrative (→ author_manual).

## Baseline invariants on the MVP fixture

The test file groups assertions under **S4-I1 … S4-I9** so a reviewer
can jump from a failing test name to the corresponding invariant.

- **S4-I1 — Total count.** 233 WritingSpec records (one per IR unit
  after table-cell flattening; matches the Stage-2 unit count).
- **S4-I2 — fill_mode distribution.**

  | mode | count |
  |---|---:|
  | `skip` | 125 |
  | `llm_generate` | 99 |
  | `author_manual` | 4 |
  | `template_fill` | 3 |
  | `direct_fill` | 2 |

  No mode appears outside this five-value set.

- **S4-I3 — `t_2` summary table.** 2 direct_fill (신청사업명, 주관기관)
  + 3 template_fill (제품·서비스명, keyword cells) + 4 llm_generate
  (summary narrative cells) + 20 skip = 29 cells. Identity routing and
  narrative routing both work.

- **S4-I4 — `t_52` instruction table.** All 3 cells SKIP. The blank
  cell `tc_52_0_1` (Stage-1 metadata-flagged sibling of "시장현황 작성요령")
  is converted to `instruction_or_example` by Stage 2 and SKIP'd by
  Stage 4. **No writing target is created** in this instruction-only
  table.

- **S4-I5 — `t_75` SWOT.** 4 author_manual content cells (rows 1, 3) +
  4 skip label cells (rows 0, 2). Stage-4 beta-cut routes SWOT body
  cells to manual authoring rather than LLM generation.

- **S4-I6 — `t_85` data table with checklist.** All 40 cells SKIP. The
  12 `is_check_only` cells SKIP via the early structural gate; the 28
  label / pre-marked cells SKIP via `non_fill_target`. Each check-only
  SKIP carries `skip_reason="Check-only cell in checklist table"`.

- **S4-I7 — Stub headings.** All 50 `heading_field` stubs (depth-4
  `(가)/(나)/(다)` and depth-3 `(1)/(2)` under 추진 계획) route to
  `llm_generate`. **All 50 carry guidance** via the ancestor walk.

- **S4-I8 — Guidance attachment.** Of the 99 `llm_generate` specs, 95
  carry at least one guidance note. The four guidance-less specs are
  the documented summary-narrative cells (`tc_2_5_1 / tc_2_7_1 /
  tc_2_8_1`) and the dedicated summary-narrative branch is what routes
  them — not the generic guidance gate.

- **S4-I9 — Year-boundary inertness.** `<1차연도>` (`h_106`) and
  `<2차연도> (해당시 작성)` (`h_121`) classify as `non_fill_target` at
  Stage 2 and SKIP at Stage 4. The `(1)/(가)/-` writing targets that
  follow each year boundary route normally — `llm_generate` with
  inherited guidance — because their parent chain still resolves to
  `다. 추진 계획` (h_102).

## Known design decisions

### Year-boundary anchors are inert at Stage 4

Year-boundary headings (`<1차연도>`, `<2차연도>`) are deliberately
**transparent** at this layer:

- They classify as `non_fill_target` (heading with title ≠ numbering,
  both non-empty), so Stage 4 routes them to SKIP.
- Following `(1)/(가)` writing targets retain their normal routing
  (parent at `h_102`, `llm_generate` with inherited guidance).
- Year scoping is **not represented** in `WritingSpec`. Two `(1)`
  headings — one under `<1차연도>` and one under `<2차연도>` — produce
  identical writing specs.

This is intentional. There is no Stage 5+ consumer of year scope today,
so building it would be speculative scaffolding. If a Stage 5+ feature
later needs year-aware routing, the right place to add it is a new
Stage-3 `year_scope` structure (deferred — see
`docs/STAGE3_SCAFFOLD_BASELINE.md`).

### Instruction-table protection happens via Stage 2, not Stage 4

The Stage-1 hint `IRTable.meta.instruction_table_candidate` is consumed
by Stage 2's classifier, which converts blank instruction-table cells
to `instruction_or_example`. Stage 4 then SKIPs those cells via the
generic instruction branch.

Stage 4 itself does **not** read `TableSpec.meta`. This is a layered
defense, not a duplicate gate: if Stage 2's classifier-side gate were
ever removed, blank cells in `t_52` would silently regress to
`detail_slot → llm_generate` or `author_manual`. The Stage-2 baseline
pins the gate; this baseline pins the resulting Stage-4 behavior
(I4 + S4-I4).

### Summary-narrative cells are the only documented guidance-less LLM specs

Three cells in the summary table (`tc_2_5_1 / tc_2_7_1 / tc_2_8_1`)
route to `llm_generate` via the dedicated `_SUMMARY_NARRATIVE_LABELS`
branch in `build_writing_spec`, not via the generic guidance-attachment
path. They legitimately have `guidance_count == 0` because guidance
attachment for summary-table cells requires a heading_id, and these
cells live inside the prologue zone where attachment via row labels is
done by the dedicated branch instead.

This is documented (S4-I8) so a future agent doesn't try to "fix" the
zero-guidance count by widening the generic guidance gate, which would
double-attach guidance for the rest of the document.

## Boundary warnings

- **Do NOT fix LLM output quality (bullet length, tone, ○/- shape) by
  changing Stage 4.** Those concerns live in Stage 6 (prompt builder),
  Stage 7 (content normalizer), and Stage 8 (draft review). Stage 4
  picks a fill mode; it does not police LLM output.
- **Do NOT add new `fill_mode` values casually.** The five-value
  taxonomy is part of the baseline. Each mode has a downstream
  contract; expanding the set forces a switch update everywhere.
- **Do NOT treat instruction-only tables as fill targets.** The
  Stage-1 / Stage-2 metadata gate already keeps them SKIP'd. If a new
  template adds another instruction surface, extend the Stage-1 keyword
  list (`_INSTRUCTION_TABLE_KEYWORDS_RE`), not Stage 4's routing.
- **Do NOT modify Stage 1, 2, or 3 to fix Stage 4 behavior.** If a
  Stage 4 symptom traces upstream, fix it at the actual layer that
  produces the wrong structural input. The earlier-stage baselines are
  pinned for exactly this reason.

## How to run

```bash
# Full baseline (39 tests, < 0.3s on MVP fixture).
pytest tests/test_stage4_writing_spec_baseline.py -v

# Together with the upstream baselines.
pytest tests/test_stage1_ir_baseline.py \
       tests/test_stage3_scaffold_baseline.py \
       tests/test_stage4_writing_spec_baseline.py -v

# Manual WritingSpec inspection (no LLM).
python scripts/debug_pipeline_stage.py stage1 \
    --input uploads/사업계획서_양식.hwpx \
    --out debug_stage_runs/stage4_check
python scripts/debug_pipeline_stage.py stage4 \
    --run debug_stage_runs/stage4_check
less debug_stage_runs/stage4_check/04_writing_spec/summary.md
```
