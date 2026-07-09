# Stage 1 IR baseline

This document pins the Stage 1 (HWPX → IR) invariants for the MVP
fixture `uploads/사업계획서_양식.hwpx`. Every bug discovered while
hardening Stage 1 is protected by a test in
[tests/test_stage1_ir_baseline.py](../tests/test_stage1_ir_baseline.py).
Run those tests before moving to any Stage 2–9 debugging.

## Why Stage 1 was hardened

The real Korean business-plan template exposed several subtle IR bugs
that made downstream debugging misleading. Prompt-quality work is
wasted if the IR the LLM sees is already wrong, so Stage 1 is now
locked down with a dedicated regression-test file.

## Bugs found and fixed

| # | Symptom | Root cause | Fix |
|---|---------|------------|-----|
| 1 | Multi-paragraph table cells flattened to one blob | `_cell_text` joined runs with `""`; no per-paragraph view | `IRTableCell.blocks` captures per-`<hp:p>` structure |
| 2 | Trailing `-○ -` noise attached to cleaned cells | HWPX cells keep blank marker paragraphs as padding | `_strip_trailing_marker_noise` + block-level trim |
| 3 | Visible text after `<hp:lineBreak/>` dropped | `t.text` reads only the string before the first child; tail lived on `.tail` | `_hp_t_text` / `_paragraph_text` use `itertext()` |
| 4 | Flat `text` and `blocks` disagreed | two independent extractors | blocks now share the same cleanup |
| 5 | Body chain (`1. → 가. → (1) → (가) → bullet`) visibility doubtful | untested | pinned via `test_I5_*` |
| 6 | Instruction-only tables impossible to distinguish | no signal from Stage 1 | additive `IRTable.meta.instruction_table_candidate` |
| 7 | Inspection Markdown showed doubled `(가) (가)` stubs and marker-only `<br>` artifacts | renderer used raw IR text | stub placeholder + block-aware cell render |

## Invariants that must never regress

The test file groups assertions under **I1–I7** so a reviewer can jump
from a failing test name to the corresponding invariant.

- **I1 — tc_2_7_1 text preservation.** `text` and `blocks[0].text` both
  contain `"핵심 성과지표) 작성(500자 내외)"`; `blocks` length is 6;
  prefix sequence is exactly `["○", "-", "-", "○", "-", "-"]`.
- **I2 — tc_2_8_1 / tc_2_5_1 text preservation.** Both cells carry
  the full trailing parenthetical that the old lineBreak truncation
  dropped. Synthetic XML proves the extractor handles
  `<hp:t><lineBreak/>tail</hp:t>` shapes.
- **I3 — Trailing marker-only block cleanup.** `tc_2_5_1`,
  `tc_2_6_1`, `tc_2_8_1` expose no `-` / `○` trailing blocks.
  `tc_2_7_1` keeps all six meaningful sub-bullets. Cells whose
  entire content is marker-only are left alone.
- **I4 — `text` and `blocks` agree.** Every surviving block's
  meaningful content appears in the flat `text`; flat `text` itself
  no longer has strippable trailing marker noise.
- **I5 — Body hierarchy preserved.** `h_17` (depth 3) → `h_20`
  (depth 4, title == numbering == `(가)`) → `p_21`
  (`preserved.prefix == "- "`). Parent resolution works.
- **I6 — Instruction-table hint is additive only.** `t_52` carries
  `meta.instruction_table_candidate = True`; `t_2` (summary),
  `t_75` (SWOT), `t_85` (checklist) do NOT. No effect on any cell's
  `slot_class`.
- **I7 — Inspection Markdown is useful.** `BEFORE.md` contains
  `"핵심 성과지표"`, `"요약작성(500자"`, `"시장현황 작성요령"`; shows
  multi-block cells with `<br>- 주요내용1`, `<br>- 주요내용2` lines;
  carries no `<br>[-○●·]<br>` artifacts; stub headings render as
  `"(가) _(제목 미입력)_"`.

## How to run Stage 1 only

```bash
# One-shot: build the frozen Stage 1 bundle for the real fixture.
python scripts/debug_pipeline_stage.py stage1 \
    --input uploads/사업계획서_양식.hwpx \
    --out debug_stage_runs/stage1_final_check

# Manual text checks — every line should return at least one hit.
grep -n "핵심 성과지표" debug_stage_runs/stage1_final_check/01_ir/BEFORE.md
grep -n "요약작성(500자" debug_stage_runs/stage1_final_check/01_ir/BEFORE.md
grep -n "시장현황 작성요령" debug_stage_runs/stage1_final_check/01_ir/BEFORE.md

# No output expected from this one — marker-only artifacts are gone.
grep -n "<br>[-○●·]<br>" debug_stage_runs/stage1_final_check/01_ir/BEFORE.md || \
    echo "OK: no marker-only <br> artifacts"
```

## How to run the regression tests

```bash
# Full baseline (28 tests, < 1 s on MVP fixture).
pytest tests/test_stage1_ir_baseline.py -v

# Subset that does NOT require the real fixture (synthetic XML only).
pytest tests/test_stage1_ir_baseline.py -k "synthetic"
```

If any of the I1–I7 checks fails, the regression lives in Stage 1 — do
not start chasing it in the prompt, writing-spec, or LLM stages.

## Adding a new HWPX template

1. Put the file under `uploads/`.
2. Run `scripts/debug_pipeline_stage.py stage1` against it and read
   `01_ir/BEFORE.md`. The structure should be recognisable as the
   original Korean document — headings, bullets, tables.
3. Spot-check the three grep commands above (adapted to the template's
   own text). If any phrase is missing from the flat `text`, the
   extractor has a new edge case. Fix it in Stage 1 before moving on.
4. Only then run the classifier, scaffold, and LLM-facing stages.

## Out of scope for this baseline

- Style / color hints (blue or red guidance text) — tracked in
  `ARCHITECTURE.md §Stage-2/3 TODO`.
- Reconstruction-side uses of `HwpxDocument._get_para_text` —
  deferred until the reconstruction round-trip is re-audited.
- Per-run formatting fidelity (bold/italic spans within one
  paragraph) — listed under `ARCHITECTURE.md §Known Limitations`.
