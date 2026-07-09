# Stage 2 classification baseline

This document pins the Stage 2 (slot classification) invariants for the
MVP fixture `uploads/사업계획서_양식.hwpx`. Every classification
outcome discussed in the Stage-2 hardening cycle is protected by a
test in [tests/test_stage2_classification_baseline.py](../tests/test_stage2_classification_baseline.py).
Run those tests before moving to Stage 3 (scaffold) debugging.

## Purpose of Stage 2

Assign each IR unit a stable `slot_class` that expresses its
**semantic intent** — content target, identity value, heading,
instruction text, checklist area, or non-editable decoration. Stage 2
is deterministic, cell-local (plus optional parent-table context), and
LLM-free.

Downstream stages consume this label:

- Stage 3 (`template_scaffold.py`) uses `slot_class` alongside cell
  position to build `TableFieldSpec.role` and the check-only /
  instruction-table hints.
- Stage 4 (`writing_spec.py`) maps `slot_class` + scaffold metadata
  into a fill mode (`direct_fill / template_fill / llm_generate /
  author_manual / skip`).
- Stage 6 (`prompt_builder.py`) chooses a field-type block from
  `SLOT_CLASS_TO_FIELD_TYPE`.

Stage 2 must **not** decide all downstream writing behavior. It labels
intent; routing decisions live in Stage 3/4.

## Slot-class definitions

| Class | When it fires | Typical origin |
|---|---|---|
| `non_fill_target` | Labels, ※ guidance, already-authored content, decorative headers, tables/images/document root | default for non-empty cells without instruction verbs; `※` paragraphs |
| `detail_slot` | Blank body paragraph, blank cell with no identity label and no instruction hint | main drafting target |
| `heading_field` | Heading whose `title` is empty or equal to `numbering` | form stubs like `(가)` / `(나)` |
| `short_value_field` | Blank cell whose near-left / row-0 / col-0 label matches an identity pattern (인명·기관명·사업명 …) | summary-table identity rows |
| `keyword_slot` | `○`-prefixed cell whose body contains 핵심용어 / 키워드 / keyword | summary-table keyword rows |
| `instruction_or_example` | `○`-prefixed cell with instruction verbs or format hints; OR **any blank cell inside a table flagged `meta.instruction_table_candidate`** | 작성요령 / 예시 structures |
| `checklist_or_meta` | `○`-prefixed text matching 해당.*체크 / ✓ / 선택 / 표시 patterns | already-written checklist markers |

## Known bug found and fixed

Stage 1 publishes an additive hint `IRTable.meta.instruction_table_candidate = True` for tables whose cell text contains Korean form-meta phrases (`작성요령 / 유의사항 / 작성방법 / 기재요령 / 참고사항`). Before the fix, Stage 2's cell-local classifier did not read this hint, so blank padding cells inside an instruction-only table landed in `detail_slot` → Stage 4 could route them to `llm_generate` and write body prose into a padding cell.

On the real fixture this was visible as `tc_52_0_1` (blank sibling of `"시장현황 작성요령"`) → `detail_slot`.

**Fix:** inside `classify_unit`, blank table-cell branch, **after identity-label lookup**, consult `parent_table.meta.instruction_table_candidate`. If True, return `INSTRUCTION_OR_EXAMPLE` instead of the default `DETAIL_SLOT`.

Identity routing runs first so a blank cell whose row label matches `주관기관` keeps `SHORT_VALUE_FIELD` even inside an instruction-candidate table. The gate affects **only** blank cells and **only** tables that carry the Stage-1 hint.

## Exact expected classifications for critical units

Anchored on `uploads/사업계획서_양식.hwpx`. These are enforced in the baseline test file under the matching invariant number.

**I1 — Histogram baseline:**

| slot_class | count |
|---|---:|
| `non_fill_target` | 111 |
| `detail_slot` | 61 |
| `heading_field` | 50 |
| `instruction_or_example` | 7 |
| `short_value_field` | 4 |
| **total** | **233** |

**I2 — Instruction table `t_52`:** `tc_52_0_0 = non_fill_target`, `tc_52_0_1 = instruction_or_example`, `tc_52_1_0 = instruction_or_example`. No cell in `t_52` is `detail_slot`.

**I3 — Body hierarchy:** `h_20 / h_22 = heading_field`; `p_21 / p_23 = detail_slot`.

**I4 — Check-only table `t_85`:** `tc_85_1_3 / _1_7 / _1_9 = detail_slot` (check-only protection is Stage 3, **not** Stage 2).

**I5 — SWOT table `t_75`:** `tc_75_1_0 / _1_1 / _3_0 / _3_1 = detail_slot` (the `author_manual` cut lives in Stage 4).

**I6 — Summary table `t_2`:**
- Identity: `tc_2_1_1 / tc_2_2_1 = short_value_field`.
- Person identity: `tc_2_3_1 / tc_2_3_3 = short_value_field` with `slot_label_subtype = "person"`.
- Narrative (`○`-prefixed): `tc_2_5_1 / tc_2_7_1 / tc_2_8_1 = instruction_or_example`. (Stage-4 WritingSpec upgrades these to `LLM_GENERATE` via the summary-narrative branch — don't change the slot_class to work around that.)

**I7 — No bleed:** tables without the Stage-1 hint (`t_2`, `t_75`, `t_85`) do not gain `instruction_or_example` from the new gate.

## Boundary: Stage 2 vs. later stages

- **Stage 2** labels intent. It is cell-local (plus parent-table context) and deterministic.
- **Stage 3** (scaffold) enriches tables with structural metadata: zones, `TableFieldSpec` roles, `is_check_only`, `instruction_table_candidate`. Stage 3 can protect check-only blanks **without** needing a new `slot_class`.
- **Stage 4** (writing_spec) decides fill mode. This is the right place for policy cuts such as "SWOT body → `author_manual`" or "narrative summary cell → `llm_generate` regardless of `instruction_or_example` class".
- **Stage 6** (prompt_builder) picks a field-type block from `slot_class`. If the visible constraint is "1 concise sentence for a `- (빈 단락)`", that belongs in the prompt/normalizer/review contract, **not** in a new slot_class.

### Why `detail_slot` is broad

`detail_slot` is the **default writable candidate** for blank content that doesn't match any stronger signal. SWOT blanks, body paragraph blanks, and several data-table blanks all share this label because Stage 2 has no single test that separates them — the distinguishing signals live at Stage 3 (table shape) or Stage 4 (scaffold-aware routing). Treat `detail_slot` as "candidate for downstream policy", not "this will definitely be drafted by the LLM".

### Why `short_value_field` is identity-like, not body-depth-like

`short_value_field` fires **only** via `_match_short_value_label` on a cell's near-left / row-0 / col-0 label. It represents small identity values (organization name, project name, person name, dates). Do **not** treat it as "any short cell" — the rule uses a curated label set so the Stage-4 direct-fill path can map the slot to a specific `ProjectBrief` field with confidence.

### Why `○` / `-` structural constraints are not expressed by slot_class alone

Whether a `detail_slot` must produce a single-sentence bullet or a multi-paragraph narrative depends on `preserved.prefix` and scaffold context, not on slot class. That policy is enforced by:

- Stage 7 (`content_normalizer`) — collapses marker-prefix units to one line.
- Stage 8 (`draft_review.check_bullet_entry_shape`) — rejects oversize bullet entries.
- Stage 6 (`prompt_builder._DRAFT_LOCAL_MARKER_BLOCK`) — uses the target's own `preserved.prefix` to tell the LLM how long a single entry should be.

Do not invent a new slot_class to carry bullet-depth constraints.

## How to run Stage 2 only

```bash
# Full Stage-2 debug bundle on the MVP fixture.
python scripts/debug_pipeline_stage.py stage1 \
    --input uploads/사업계획서_양식.hwpx \
    --out debug_stage_runs/stage2_classification_check

python scripts/debug_pipeline_stage.py stage2 \
    --run debug_stage_runs/stage2_classification_check

# Human-readable summary (histogram + instruction-candidate breakdown).
less debug_stage_runs/stage2_classification_check/02_classification/summary.md

# Spot-check the critical units.
grep -n "tc_52_0_1" debug_stage_runs/stage2_classification_check/02_classification/classification.jsonl
grep -n "tc_85_1_3" debug_stage_runs/stage2_classification_check/02_classification/classification.jsonl
grep -n "p_21"      debug_stage_runs/stage2_classification_check/02_classification/classification.jsonl
grep -n "h_20"      debug_stage_runs/stage2_classification_check/02_classification/classification.jsonl
```

Expected for the four greps: `tc_52_0_1 → instruction_or_example`, `tc_85_1_3 → detail_slot`, `p_21 → detail_slot`, `h_20 → heading_field`.

## How to run the regression tests

```bash
# 38 tests, < 1 s on MVP fixture.
pytest tests/test_stage2_classification_baseline.py -v

# Skip the real-fixture tests (synthetic-only pass) when the HWPX is absent.
pytest tests/test_stage2_classification_baseline.py -k "synthetic"
```

If any I1–I7 test fails, the regression lives in Stage 2 — do not
start chasing it in Stage 3 scaffold, Stage 4 writing_spec, Stage 6
prompt, or later stages.

## Adding a new HWPX template

1. Put the file under `uploads/`.
2. Run `stage1` + `stage2` on it.
3. Read `02_classification/summary.md`. Expect roughly: mostly
   `non_fill_target`, a healthy `detail_slot` + `heading_field` block
   for body, a handful of `short_value_field` (identity labels), a
   small number of `instruction_or_example` (per ※ / 작성요령 style
   cells). If any of those buckets is empty or surprisingly large,
   Stage 2 or the Stage 1 hint may not fit the new template — fix
   that layer before moving to Stage 3.
4. Confirm that any new instruction-only tables flip blank cells to
   `instruction_or_example`, and that ordinary body tables still produce
   `detail_slot`.

## Out of scope for this baseline

- Check-only table routing (belongs to Stage 3 scaffold /
  Stage 4 writing_spec via `TableFieldSpec.is_check_only`).
- SWOT routing (`author_manual` cut in Stage 4).
- Bullet-depth / length contracts for `detail_slot` slots (Stage 6
  prompt, Stage 7 normalization, Stage 8 review).
- Adding new `slot_class` values. The seven-class taxonomy stays
  unless the operator explicitly decides to expand it.
