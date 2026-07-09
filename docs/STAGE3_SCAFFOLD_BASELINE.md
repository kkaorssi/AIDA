# Stage 3 scaffold baseline

This document pins the Stage 3 (template scaffold extraction) invariants
for the MVP fixture `uploads/사업계획서_양식.hwpx`. Every Stage-3
behavior fixed during the MVP debugging cycle is protected by a test
in [tests/test_stage3_scaffold_baseline.py](../tests/test_stage3_scaffold_baseline.py).
Run those tests before moving to Stage 4 (writing_spec) debugging.

## Purpose of Stage 3

Build a **reusable structural spec** of the form template — zones,
sections, ※ guidance attachments, table specs — from a Stage-1 IR that
has already been classified by Stage 2. Stage 3 is deterministic, IR-
only (no LLM, no project brief), and runs once at upload time.

Downstream stages consume the scaffold:

- Stage 4 (`writing_spec.py`) reads `TableSpec.fields[*].is_check_only`,
  `TableSpec.meta.instruction_table_candidate`, and the section/zone
  index to decide fill modes.
- Stage 5 (`section_planner.py`) reads `SectionSpec.parent_heading_id`
  to build the storyboard.
- Stage 6 (`prompt_builder.py`) reads guidance notes and zone context
  via the scaffold.

## What Stage 3 owns

- **Zone formation** — one `ZoneSpec` per depth-1 heading.
- **Section hierarchy** — one `SectionSpec` per heading, with depth /
  numbering / `parent_heading_id` / `zone_id`.
- **Guidance index** — every ※ paragraph attached to its preceding
  heading section as a `GuidanceNote`.
- **Table classification** — coarse type (`summary_table`,
  `swot_table`, `data_table`, `small_table`).
- **Per-cell field roles** — `label`, `value_field`, `instruction`,
  `content_field`, plus the structural `is_check_only` flag for
  ☐-paired blank cells.
- **Additive metadata pass-through** — `IRTable.meta` (Stage-1 hint)
  is copied verbatim into `TableSpec.meta` so downstream stages can
  read structural metadata from the scaffold.

## What Stage 3 does NOT own

- Slot-class taxonomy (Stage 2 owns it; Stage 3 must not redefine
  what's writable vs. not).
- Fill-mode routing (`direct_fill / template_fill / llm_generate /
  author_manual / skip` — Stage 4 owns these).
- Bullet-depth, length, or tone constraints — Stage 6 (prompt) and
  Stage 7 (normalize) / Stage 8 (review) own these.
- Year-aware writing-spec routing — there is no consumer yet; see
  "Future TODO" below.

## Known fixed issues (this baseline)

| # | Issue | Fix |
|---|---|---|
| 1 | `IRTable.meta.instruction_table_candidate` was silently dropped at scaffold time | Added `meta: dict | None = None` to `TableSpec`; populated from `IRTable.meta` in `extract_template_scaffold` (additive pass-through, no reinterpretation). |
| 2 | `t_2` summary table fell into synthetic `zone_pre` because `사업계획서 요약문` was a paragraph, not a heading | Stage-1 narrow exact-match pattern promotes the prologue title to a depth-1 heading; Stage 3 then anchors a prologue zone for it and `t_2` lives in that zone. |
| 3 | `<1차연도>` / `<2차연도> (해당시 작성)` were paragraphs and invisible to the scaffold | Stage-1 narrow regex `^<\d+차연도>` promotes them to depth-3 headings; Stage 3 exposes them as `SectionSpec` boundary anchors parented at `다. 추진 계획`. |
| 4 | (none — guidance index already had zero orphans on this fixture) | — |
| 5 | (none — table classifications were already correct) | — |

## Baseline invariants

The test file groups assertions under **S3-I1 … S3-I8** so a reviewer
can jump from a failing test name to the corresponding invariant.

- **S3-I1 — Zone count and identity (3 zones).**
  `zone_사업계획서 요약문` (anchored by the promoted prologue heading
  at position 0) → `zone_1` (`상용화 대상 제품·서비스 개요`) →
  `zone_2` (`추진 전략 및 계획`).
- **S3-I2 — `t_2` association.** `table_type=summary_table`,
  `zone_id=zone_사업계획서 요약문`. The prologue heading is the
  natural ancestor for the summary table.
- **S3-I3 — `t_52` instruction-meta pass-through.**
  `table_type=small_table`, `meta.instruction_table_candidate=True`.
  An exhaustive guard asserts no `TableSpec` ever uses the value
  `"instruction_table"` — the additive meta channel is the contract,
  not a new type label.
- **S3-I4 — `t_75` SWOT.** `table_type=swot_table`. No cell flagged
  `is_check_only` — the SWOT body cells are routed to `author_manual`
  by Stage 4, not by Stage 3.
- **S3-I5 — `t_85` data_table with 12 check-only cells.** The
  `(label | ☐)` pair pattern across rows 1–4 yields exactly 12 cells
  with `is_check_only=True`.
- **S3-I6 — Guidance index has zero orphans.** Every ※ paragraph
  resolves to a non-empty `target_heading_id`. Guidance count = 26 on
  this fixture.
- **S3-I7 — Year-boundary headings are anchors, not parents.**
  `h_106` (`<1차연도>`) and `h_121` (`<2차연도> (해당시 작성)`) are
  depth-3 SectionSpec entries with `numbering=""` and
  `parent_heading_id=h_102` (`다. 추진 계획`). The following
  `(1)/(2)` headings (`h_107`, `h_114`, `h_122`, `h_129`) all retain
  `parent_heading_id=h_102` — same-level siblings, not children.
- **S3-I8 — Section count.** Exactly **80** sections on the MVP
  fixture (77 pre-fix + 1 prologue + 2 year boundaries). Pinned
  exactly; a future template change cannot silently shift the
  structure.

## Boundary decision: year labels are anchors, not parents

Year boundaries inside `다. 추진 계획` (`<1차연도>` / `<2차연도>`) are
exposed as **depth-3 `SectionSpec` siblings of `(1)/(2)`** — not as
ancestors. Three reasons:

1. **Source fidelity.** The original Korean form positions year labels
   as in-line section markers, not as enclosing headings. Promoting
   them to a parent depth would mis-represent the document.
2. **Document-wide consistency.** `(1)` is depth 3 throughout the
   document. Re-depthing only the `(1)`s under year boundaries would
   require a context-aware depth resolver — bigger than the boundary
   fix itself, and fragile against new templates.
3. **Year scope is derivable.** Downstream consumers can answer "which
   year does this `(1)` belong to?" by a one-pass position-range scan
   over the year-boundary anchors. No data is lost.

## Future TODO — `year_scope` (do not preempt)

If and when a Stage-4 routing consumer actually needs year-aware
behavior (e.g. routing first-year objectives differently from
second-year ones), Stage 3 can grow a parallel `year_scopes: list[YearScopeSpec]`
field per parent section. Spec sketch:

```
@dataclass
class YearScopeSpec:
    parent_heading_id: str          # e.g. "h_102"
    year_label: str                  # e.g. "<1차연도>"
    boundary_heading_id: str         # e.g. "h_106"
    section_ids: list[str]           # children that belong to this year
    position_start: int
    position_end: int
```

This stays additive (no parent-edge change), backwards-compatible (no
existing field touched), and lets the boundary anchors do the work
they already represent.

**Trigger:** a Stage-4 feature actually needs it. Until then, this is
speculative scaffolding and should not be built.

## Boundary warnings

- **Do NOT add `instruction_table` as a new `table_type` value.** The
  `meta.instruction_table_candidate` channel already carries that
  information. A new type label would force every existing Stage-4
  branch that switches on `table_type` to handle a new case, which
  would be a much larger change than the operator-level design
  decision warrants.
- **Do NOT solve Stage-4 writing quality (bullet length, prose tone,
  ○/- formatting) by changing Stage 3.** Those concerns live in Stage
  6 (prompt), Stage 7 (normalize), and Stage 8 (review). Stage 3
  should remain a structural scaffold, not a routing oracle.
- **Do NOT modify Stage 1 or Stage 2 to fix Stage 4 behavior.** If a
  Stage 4 symptom traces upstream, fix it at the actual layer that
  causes the structural mistake. Stage 1 / Stage 2 baselines are
  pinned for exactly this reason.

## How to run

```bash
# Full baseline (23 tests, ~0.3s on MVP fixture).
pytest tests/test_stage3_scaffold_baseline.py -v

# Together with the upstream baselines.
pytest tests/test_stage1_ir_baseline.py tests/test_stage3_scaffold_baseline.py -v

# Manual scaffold inspection.
python scripts/debug_pipeline_stage.py stage1 \
    --input uploads/사업계획서_양식.hwpx \
    --out debug_stage_runs/stage3_check
python scripts/debug_pipeline_stage.py stage3 \
    --run debug_stage_runs/stage3_check
less debug_stage_runs/stage3_check/03_scaffold/summary.md
```

The `summary.md` produced by the stage runner shows:

- Zone count, section count, guidance count, table-type breakdown.
- An "Instruction-table candidates (additive hint)" block listing
  tables whose `meta.instruction_table_candidate` is True (currently
  `t_52` only).
- Sample guidance attachments mapped to their target headings.
