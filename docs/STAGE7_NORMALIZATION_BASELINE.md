# Stage 7 normalization baseline

This document pins the Stage 7 (`normalize_draft_value` and helpers in
`src/pipeline/content_normalizer.py`) behavior. Every invariant is
protected by a test in
[tests/test_stage7_normalization_baseline.py](../tests/test_stage7_normalization_baseline.py).
Run those tests before moving to Stage 8+ (review, reject decisions,
reconstruction) debugging.

## Purpose of Stage 7

Stage 7 is the **structural normalizer**. It owns one job: take the
JSON-extracted `value` field from Stage 6 and clean structural markers
(bullet characters and heading numbering) so the value reaching
Stage 8 / Stage 9 carries body content only.

Stage 7 is pure-Python, deterministic, side-effect-free, and never
calls the LLM. It reads only three structural keys from the IR unit:
`$type`, `preserved.prefix`, and (for headings) `numbering`.

## Active components

| Symbol | Path | Role |
|---|---|---|
| `normalize_draft_value(value, unit)` | [content_normalizer.py:26](../src/pipeline/content_normalizer.py#L26) | Entry point — applies the four-step normalization in order. |
| `_strip_leading_markers(value)` | [content_normalizer.py:66](../src/pipeline/content_normalizer.py#L66) | Iteratively strips leading `-`, `○`, `●`, `·`. |
| `_normalize_multiline(value, prefix)` | [content_normalizer.py:74](../src/pipeline/content_normalizer.py#L74) | Branches on `prefix`: prefix → collapse to first non-empty cleaned line; no prefix → preserve all lines and clean per-line. |
| `_fix_duplicate_markers(text)` | [content_normalizer.py:108](../src/pipeline/content_normalizer.py#L108) | Collapses runs of the **same** marker char (`- - -` → `-`). Mixed runs unchanged. |
| `split_for_cell_lines(value)` | [content_normalizer.py:125](../src/pipeline/content_normalizer.py#L125) | Helper consumed by Stage L9 (reconstructor) for multi-paragraph cells; not invoked inside `normalize_draft_value`. |
| Call site | [editor.py:914](../src/pipeline/editor.py#L914) | `cleaned_value = normalize_draft_value(raw_value, unit)`. The single Stage-7 invocation per LLM unit. |

## Input / output boundary

**Input**:
- `value: str` — the JSON-extracted `value` field from Stage 6's `full_text`. Stage 7 trusts that `json.loads` already happened upstream (boundary verified by S6-I5).
- `unit: dict` — the IR unit dict. Three keys read:
  - `unit["$type"]` — `"heading"` / `"paragraph"` / `"table_cell"`
  - `unit["preserved"]["prefix"]` — bullet marker for prefixed paragraphs (`"- "`, `"○ "`, …); empty/None for headings and most cells
  - `unit["numbering"]` — heading numbering token (`"(가)"`, `"1."`, `"가."`)

**Output**: a plain `str`. Always `.strip()`-ed at the end.

Stage 7 does not produce: an `EditPatch`, validity flag, prefix-restored value, structured cell-paragraph list, parsed JSON, or any disk artifact.

## Rules in order

The function applies four rules in this strict order:

| Step | Condition | Action |
|---|---|---|
| **1. Marker strip** | `prefix` non-empty **OR** `utype == "heading"` (post-fix) | `_strip_leading_markers` strips iteratively any of `{-, ○, ●, ·}` from the start. |
| **2. Heading numbering strip** | `utype == "heading"` and the value (after `lstrip`) **starts with the exact `numbering` token** | Strip the numbering plus any following whitespace. Exact-prefix match only. |
| **3. Multiline handling** | `"\n" in value` | If `prefix`: collapse to first non-empty post-strip line. Else: preserve all non-empty lines, run `_fix_duplicate_markers` on each. |
| **4. Duplicate-marker collapse** | always | `_fix_duplicate_markers` collapses leading runs of the **same** marker char. Mixed runs (`- ○`) are not collapsed. |

Composition tables (verified by the baseline):

| Heading raw | numbering | After step 1 | After step 2 (final) |
|---|---|---|---|
| `(가) 사업 개요` | `(가)` | `(가) 사업 개요` *(no markers to strip)* | `사업 개요` |
| `- 사업 개요` | `''` | `사업 개요` | `사업 개요` |
| `○ 사업 개요` | `''` | `사업 개요` | `사업 개요` |
| `- (가) 사업 개요` | `(가)` | `(가) 사업 개요` | `사업 개요` |
| `○ (가) 사업 개요` | `(가)` | `(가) 사업 개요` | `사업 개요` |
| `사업 개요` | `(가)` | `사업 개요` (gate fires no-op) | `사업 개요` |

## Baseline invariants

The test file groups assertions under **S7-I1 … S7-I9** so a reviewer
can jump from a failing test name to the corresponding invariant.

- **S7-I1 — Return type.** `normalize_draft_value` always returns a
  `str`. Never a list, dict, tuple, or `None`. Stage 7 is a string-in /
  string-out contract.

- **S7-I2 — Heading numbering strip.** Headings whose value begins
  with the matching `numbering` token have that token stripped:
  `(가) 사업 개요` (numbering=`(가)`) → `사업 개요`. Multiple Korean
  numbering shapes pinned (`1.`, `(나)`, `(다)`, `가.`). Miss case is
  pinned too: a value that does NOT start with the numbering token
  passes through.

- **S7-I3 — Heading marker strip (post-fix).** Headings with empty
  `preserved.prefix` strip a leaked bullet marker: `- 사업 개요` →
  `사업 개요`, `○ 사업 개요` → `사업 개요`, `● 핵심 기능` → `핵심 기능`.
  Step 1 + step 2 compose: `- (가) 사업 개요` (numbering=`(가)`) →
  `사업 개요`. Iterative strip handles chained markers
  (`- ○ 사업 개요` → `사업 개요`).

- **S7-I4 — Prefixed paragraphs strip leading markers.** Body bullets
  with `preserved.prefix` lose the duplicated marker:
  `- 첫 번째 항목` (prefix=`'- '`) → `첫 번째 항목`. Chained markers
  also collapse (`- - 첫 번째 항목` → `첫 번째 항목`).

- **S7-I5 — Prefixed paragraphs collapse multiline.** Single-entry
  slots keep only the first non-empty post-strip line:
  `- 첫째\n- 둘째\n- 셋째` (prefix=`'- '`) → `첫째`. Blank-only lines
  are skipped.

- **S7-I6 — Non-prefix table cells preserve markers and multiline.**
  Summary-table narrative cells (e.g. `tc_2_5_1`) carry empty
  `preserved.prefix` and rely on the `○` staying intact for visual
  structure. `○ 핵심 기술` → `○ 핵심 기술`. Multi-line cells preserve
  all lines (`- 항목1\n- 항목2` round-trips). Year-section bullets
  remain separate lines.

- **S7-I7 — Stage 7 does NOT restore the preserved prefix.** A
  paragraph with `preserved.prefix='- '` and value `- 첫 번째 항목`
  returns `첫 번째 항목` — without the `- ` prefix. Re-prepending the
  marker is **Stage 9's** job
  (`HwpxEngineAdapter._apply_paragraph` at
  [hwpx_adapter.py:125](../src/doc_engine/hwpx_adapter.py#L125)).
  Symmetric for headings: numbering is stripped, never restored;
  Stage 9 prepends.

- **S7-I8 — Stage 7 does NOT perform review / validation.** Any
  string passes through:
  - 5000-char text → returned (length policy → Stage 8 `validate_semantic` / `check_heading_contract`)
  - Repeated text → returned (sibling repetition → Stage 8 `check_sibling_repetition`)
  - `※ 작성 요령 …` → returned verbatim (instruction contamination → Stage 8 `check_instruction_contamination`)
  - Sentence-shaped headings → returned (heading contract → Stage 8 `check_heading_contract`)
  - Empty / whitespace-only → returns `""` (no exception)
  Stage 7 *never* raises on any string.

- **S7-I9 — Known non-features pinned.** These are deliberate gaps:
  - Paragraph numbering (`1. 본문`, `(가) 본문`, `1) 본문`) is **not**
    stripped when no marker-strip path runs. Numbering removal is
    heading-only.
  - When the marker-strip path on a prefixed paragraph exposes a
    leading numbering (`- 1. 본문` → step 1 strips `-` → `1. 본문`),
    the numbering survives (no second numbering pass for paragraphs).
  - Markdown headers (`## 제목`, `**굵은 제목**`, `# 본문`) are not
    cleaned. The marker alphabet is intentionally narrow.
  - Unicode `•` (U+2022), `▪` (U+25AA), Markdown `* ` / `+ ` bullets
    are NOT in `_MARKER_CHARS` and pass through.
  - Mixed-marker runs (`- ○ 항목` for non-prefix units) are not
    collapsed — `_DUPLICATE_MARKER_RE` requires identical chars.

## What Stage 7 does NOT own

- **Prompt quality / model output shape** — Stage 5 prompt + Stage 6
  transport. Stage 7 cannot fix a bad prompt.
- **JSON parsing** — Stage 6's `json.loads`. Parse failures never
  reach Stage 7.
- **Review / rejection** — Stage 8 (`validate_semantic`,
  `review_draft_output` and its check functions). Stage 7 never
  rejects, never raises.
- **HWPX reconstruction / paragraph-style fidelity** — Stage 9
  (`HwpxEngineAdapter._apply_paragraph` / `_apply_heading` /
  `_apply_cell`). Indentation, paraPrIDRef, prefix re-prepending,
  cell multi-paragraph rendering all happen there.

## Completed fix

**Heading marker leakage** (this session). Pre-fix, `_strip_leading_markers`
ran only when `preserved.prefix` was non-empty; heading slots have
empty prefix so leaked bullets like `- 사업 개요` survived to Stage 9.
Post-fix, the gate also fires for `utype == "heading"`. Behavior
asserted by S7-I3 (positive) and the non-heading regression tests
(S7-I6 cell preservation, S7-I9 paragraph numbering pinning).

The change is purely additive — one widened condition at
[content_normalizer.py:46](../src/pipeline/content_normalizer.py#L46).
No new code paths, no new state, no `field_type` plumbing.

## Known deferred issues

These are catalogued from the prior diagnosis report; **none** are
Stage-7-local fixes for this session. Each requires either a
prompt-side change (preferred) or an explicit operator-level Stage-7
extension.

| ID | Issue | Why deferred |
|---|---|---|
| **S7-D1** | Paragraph numbering cleanup (`1. 본문` / `(가) 본문` survives in body bullets) | Out of scope for the heading-marker-fix task. Most leakage is upstream of Stage 7 (Stage 5 prompt rules); fixing in normalizer adds regex surface that may rewrite legitimate Korean ordinals in content. |
| **S7-D2** | Markdown cleanup (`## 제목`, `**bold**`, `# 본문`) | Markdown leakage is a model-side instruction-following defect. The Stage 5 system prompt already says "plain Korean text only"; the right fix is sharpening that, not building a Markdown parser at Stage 7. |
| **S7-D3** | Broader bullet alphabet (`•`, `▪`, `* `, `+ `) | Same family as S7-D2: extending `_MARKER_CHARS` would silently affect every consumer (the duplicate-marker regex too). Defer until live evidence shows these characters arrive on the MVP fixture. |
| **S7-D4** | Mixed-marker run collapse (`- ○ 항목` → `?`) | Not a defect — summary-table cells legitimately use mixed markers per line. Collapsing would corrupt cell shape. |

## Boundary warnings

- **Do NOT fix Stage 8 rejection or Stage 9 rendering at Stage 7.**
  Stage 7 picks structural markers; it does not police content
  quality (length, tone, repetition) or reconstruction
  (paragraph-style fidelity, prefix re-prepending). Mixing those
  concerns into normalize would re-introduce the very seam this
  baseline locks down.
- **Do NOT add `field_type` plumbing.** Stage 7 reads only `$type`,
  `preserved.prefix`, and `numbering` from the unit dict.
  `WritingSpec.field_type` (from Stage 4) is invisible at Stage 7
  and should remain so until a documented design decision adds it.
- **Do NOT broaden the marker alphabet casually.** Adding `•` / `▪` /
  `*` / `+` to `_MARKER_CHARS` changes both `_strip_leading_markers`
  *and* `_DUPLICATE_MARKER_RE`. The current set
  (`-`, `○`, `●`, `·`) is the Korean business-document alphabet on
  the MVP fixture; widening it can collapse legitimate cell content.
- **Do NOT add Markdown handling at Stage 7.** The prompt contract
  says plain Korean text. If Markdown leaks consistently, sharpen
  the Stage 5 system message — Stage 7 is not the cleanup floor for
  prompt-quality issues.
- **Do NOT modify Stage 1, 2, 3, 4, 5, or 6 to fix Stage 7 behavior.**
  If a Stage-7 symptom traces upstream, fix it at the actual layer.
  The earlier-stage baselines are pinned for exactly this reason.

## How to run

```bash
# Full Stage 7 baseline (43 tests, < 0.1s; pure-Python, no fixtures).
pytest tests/test_stage7_normalization_baseline.py -v

# Together with the legacy normalize tests (12 marker-leakage regression
# tests + 22 pre-existing tests).
pytest tests/test_content_normalizer.py tests/test_stage7_normalization_baseline.py -v

# Together with all upstream baselines.
pytest tests/test_stage1_ir_baseline.py \
       tests/test_stage3_scaffold_baseline.py \
       tests/test_stage4_writing_spec_baseline.py \
       tests/test_stage5_prompt_baseline.py \
       tests/test_stage6_llm_baseline.py \
       tests/test_stage7_normalization_baseline.py -v

# Whole non-e2e suite.
pytest tests/ -m "not e2e"
```

Stage 7 runs in microseconds per call and has no external
dependencies — these tests should always be cheap to run as part of
any pipeline-touching change.
