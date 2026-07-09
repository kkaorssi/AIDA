# Stage 8 review baseline

This document pins the Stage 8 review behavior on the MVP fixture
(`uploads/사업계획서_양식.hwpx`) under Qwen2.5-7B-Instruct. Every
invariant is protected by a test in
[tests/test_stage8_review_baseline.py](../tests/test_stage8_review_baseline.py).
Run those tests before moving to Stage 9+ debugging.

## Purpose of Stage 8

Stage 8 is the **review** layer: given a normalized value (post
Stage 7) and the IR unit it targets, return a `(bool, error_message)`
verdict. Accepted values become `EditPatch` objects fed to Stage 9
reconstruction; rejected values are dropped and the unit is reported
as failed in the unit_done stream.

Stage 8 is **structural and content-aware** — but never quality-aware
in a generative sense. It does not ask "is this prose good?"; it
asks "does this string match the slot's structural and uniqueness
contract?".

## Active components

| Symbol | Path | Role |
|---|---|---|
| `validate_semantic(value, unit, section_plan, *, field_type)` | [src/pipeline/validator.py:74](../src/pipeline/validator.py#L74) | First gate. Rejects empty/whitespace, oversized, forbidden-expression, no-op-vs-original. |
| `review_draft_output(value, unit, *, accepted_sibling_values, accepted_zone_values)` | [src/pipeline/draft_review.py:227](../src/pipeline/draft_review.py#L227) | Top-level review. Runs the per-rule checks below in order. |
| `check_instruction_contamination(value)` | [draft_review.py:75](../src/pipeline/draft_review.py#L75) | Reject when the LLM echoed instruction-text fragments (`작성 요령`, `※`, `가이드`, `구체적으로 기술`, `해당 사항.*체크`, …). |
| `check_heading_contract(value)` | [draft_review.py:83](../src/pipeline/draft_review.py#L83) | For headings: max 20 chars, no sentence-ending particles, no `합니다 / 입니다 / 한다` endings. |
| `check_slot_shape(value, slot_class)` | [draft_review.py:96](../src/pipeline/draft_review.py#L96) | Detect duplicate leading markers (`- - …`, `○ ○ …`). |
| `check_bullet_entry_shape(value)` | [draft_review.py:116](../src/pipeline/draft_review.py#L116) | For prefixed detail slots: max 200 chars, ≤ 1 marker-line, ≤ 2 non-empty lines. |
| `check_sibling_repetition(value, accepted)` | [draft_review.py:152](../src/pipeline/draft_review.py#L152) | Character-level `SequenceMatcher.ratio` against prior accepted siblings under the same parent group. Threshold `SIBLING_SIMILARITY_THRESHOLD = 0.65`. Length gate: skip if normalized < 10 chars. |
| `check_cross_section_repetition(value, zone_values)` | [draft_review.py:186](../src/pipeline/draft_review.py#L186) | Same idea against same-zone, different-parent-section values. Threshold `CROSS_SECTION_SIMILARITY_THRESHOLD = 0.70`. Length gate: skip if normalized < 20 chars. |
| Call site | [src/pipeline/editor.py:921-937](../src/pipeline/editor.py#L921) | `validate_semantic` → if pass → `review_draft_output`. Both run inside the `LLM_GENERATE` branch only. |

## Inputs and outputs

**Input** to Stage 8:
- `value: str` — the Stage-7 normalized value (body content only; no preserved prefix, no heading numbering).
- `unit: dict` — IR unit. Stage 8 reads `$type`, `slot_class`, `preserved.prefix`, `constraints`, and (`title` / `text` / `summary`) for the no-op check.
- `accepted_sibling_values: list[str]` — values already accepted under the same storyboard `group_id` (parent heading group) earlier in document order.
- `accepted_zone_values: list[str]` — values accepted in the same zone but under different parent headings.
- `section_plan: SectionPlan | None` — only set on the single-unit `stream_edit` path; carries `forbidden` expressions.
- `field_type: str` — pre-computed from Stage 4. Drives `FIELD_TYPE_MAX_CHARS` length cap.

**Output**: a `(bool, str)` tuple per check. Stage 8 **never returns a transformed value** — its contract is verdict-only. The original value flows unchanged to the patch (or is dropped).

## Rules in order

`review_draft_output` runs the checks in this exact order at
[draft_review.py:248-285](../src/pipeline/draft_review.py#L248):

| # | Rule | Applies to | Effect of fail |
|---|---|---|---|
| 1 | Instruction contamination | all units | reject — `Output contains instruction text: '<token>'` |
| 2 | Heading contract | `slot_class == "heading_field"` or `$type == "heading"` | reject — heading too long / sentence-shaped / particles |
| 3 | Slot shape | all units (signature carries `slot_class` for future use) | reject — `Output contains duplicate structural markers` |
| 3b | Bullet-entry shape | `preserved.prefix` set + `slot_class in {detail_slot, heading_field}` | reject — too long / multiple marker lines / too many paragraphs |
| 4 | Sibling repetition | when `accepted_sibling_values` non-empty | reject — `Output is too similar to an existing sibling (similarity=N%, threshold=65%)` |
| 5 | Cross-section repetition | when `accepted_zone_values` non-empty | reject — `Output repeats content from another section in this zone (similarity=N%, threshold=70%)` |

Before any of these, [validator.py:74](../src/pipeline/validator.py#L74) runs:

| # | Rule | Effect of fail |
|---|---|---|
| a | Empty / whitespace | reject — value is blank |
| b | `constraints.max_chars` | reject — value exceeds the unit's character budget |
| c | `FIELD_TYPE_MAX_CHARS[field_type]` | reject — field-type-specific cap (heading_title 25, person_identity 20, etc.) |
| d | `section_plan.forbidden` substring match | reject — contains forbidden expression |
| e | No-op vs original | reject — value identical to existing unit content |

Both layers must pass before the unit is patched.

## Baseline invariants

The test file groups assertions under **S8-I1 … S8-I10** so a reviewer
can jump from a failing test name to the corresponding invariant.

- **S8-I1 — Valid normal outputs pass.** A short heading title, a
  single-sentence body bullet, and a normal summary-cell narrative
  all clear `review_draft_output` and `validate_semantic` when the
  input is well-formed.

- **S8-I2 — JSON-parse failure is not Stage 8's responsibility.**
  Stage 8 receives a parsed Python `str`, never raw JSON. Functions
  must accept any string without raising — JSON-shaped strings,
  malformed bytes, the Qwen Korean→Chinese drift artifact. Stage 8
  modules do **not** import `json`, do **not** define `JSONDecodeError`
  handlers, and do **not** implement parsing. The parse failure
  surface lives at [editor.py:986](../src/pipeline/editor.py#L986)
  (`status="parse_failed"`), strictly upstream.

- **S8-I3 — Heading contract.** `check_heading_contract` rejects
  values exceeding `HEADING_MAX_CHARS = 20`, values ending with
  `합니다 / 입니다 / 한다 / 이다 / 했다 / 하였다 / 됩니다 / 있습니다`,
  and values ending with sentence-particle phrases (` 위한$ /  대한$ /
   하는$ /  것이다$ / …`). Short title-shaped values like
  `사업 개요`, `핵심 기능`, `AIDA` pass.

- **S8-I4 — Bullet-entry shape.** `check_bullet_entry_shape` rejects
  bodies > 200 chars, ≥ 2 marker-prefixed lines (the `(?:^|\n)\s*[-○●·]`
  pattern), and > 2 non-empty lines. Single-sentence inputs and
  empty inputs pass.

- **S8-I5 — Sibling repetition rejects identical content.** Mirrors
  the production observation for `h_114 / h_143`: when the LLM
  emits a heading title byte-identical to a previously accepted
  sibling, the second occurrence is rejected at 100 % similarity.
  This catches both the immediate predecessor case and the
  earlier-sibling-in-history case.

- **S8-I6 — Sibling repetition rejects high-similarity paraphrase.**
  Mirrors `p_45 / p_152`: paragraph bodies that share most of their
  structure with a prior sibling (~ 84-90 %) are rejected at the
  0.65 threshold. Distinct paragraphs about different topics
  (different stems and nouns) clear the threshold. The threshold
  constant `SIBLING_SIMILARITY_THRESHOLD = 0.65` is pinned to
  prevent silent drift.

- **S8-I7 — Sibling repetition does not fire without prior history.**
  When `accepted_sibling_values == []` (sibling 1 in any group),
  `check_sibling_repetition` returns `(True, "")`. Empty candidates
  pass. Candidates whose normalized form is < 10 chars are also
  skipped — pinned because lowering the gate would expose
  numbering-only headings (`(가)` → empty after strip) to bogus
  rejections.

- **S8-I8 — Stage 8 does not call the LLM.** The review modules
  must not import any LLM client (`OpenAIClient`, `AnthropicClient`,
  `VLLMClient`, `LLMClient`, `ModelRouter`, `openai`, `anthropic`)
  or any HTTP / network primitives (`httpx`, `requests`, `urllib`).
  Pure-Python verdict layer.

- **S8-I9 — Stage 8 does not normalize / mutate the value.** Every
  Stage-8 check returns `tuple[bool, str]`; the value is never
  rewritten. The review modules must not import
  `content_normalizer` or `normalize_draft_value`. Stage 7 (clean)
  and Stage 8 (judge) are separated on purpose; combining them
  would couple the verdict to a structural transform and silently
  hide regressions in either direction.

- **S8-I10 — Stage 8 does not reconstruct HWPX.** No imports from
  `src.reconstruction`, `src.doc_engine`, or `src.hwpx_engine`.
  No `apply_patch`, no `HwpxReconstructor`, no `HwpxEngineAdapter`.
  No filesystem I/O (`open(`, `Path(`, `read_text`, `write_text`,
  `shutil`, `zipfile`).

## Confirmed finding (this run)

**The current sibling rejections are true positives, not metric false
positives.** On the MVP fixture under Qwen2.5-7B-Instruct, 4 of 99
LLM units rejected — all four by sibling repetition:

| unit_id | score | what happened |
|---|---:|---|
| `h_114` | 100 % | byte-identical short heading to an earlier sibling |
| `h_143` | 100 % | byte-identical short heading to an earlier sibling |
| `p_45` | 90 % | paragraph paraphrase of an earlier sibling (same topic, near-same wording) |
| `p_152` | 84 % | paragraph paraphrase of an earlier sibling (same UX claim) |

All four are genuine duplications that the operator would want
flagged. Even a stricter threshold (0.80) would still reject all
four. **Do not weaken `SIBLING_SIMILARITY_THRESHOLD` based on this
run** — there is no evidence of false positives.

See the prior diagnosis report for the full per-reject trace
(parent group, prior accepted history, recomputed similarity).

## Known limitation

### Ordering bias

`check_sibling_repetition` only compares against `accepted_sibling_values`
— values *already accepted before* the current candidate, never
against later siblings. Concretely:
- Sibling 1 in any group cannot be rejected for sibling-repetition
  (history is empty).
- Sibling N faces an accumulated history of N-1 prior values; the
  more siblings, the more pairwise comparisons must clear the
  threshold.
- A *later* sibling and an *earlier* one can be near-duplicates;
  whichever is reviewed second loses, regardless of which is
  "better" content.

This is **structural, not a bug**. Stage 8 is a streaming verdict
layer — at the moment of decision for unit *N*, future siblings do
not yet exist. The asymmetry is therefore inherent to a
single-pass-streaming architecture.

### Long-term solution: global planning

The proper fix for duplicate prevention across an entire form is
**not** a Stage 8 threshold or metric change. It belongs in a future
**global-planning layer** that runs *before* generation begins:

- Plan distinct topics / scopes for every parent-group sibling at
  upload time.
- Pass per-unit topic constraints into Stage 5 prompt construction.
- Have Stage 8 verify the plan was followed, not invent semantic
  differentiation post-hoc.

That layer does not exist yet and is intentionally out of scope.
Stage 8's current sibling/zone checks are a useful streaming safety
net, but they cannot prevent duplication — only catch it after the
fact.

### Korean similarity metric

The character-level `SequenceMatcher.ratio()` is structurally naïve
for Korean (agglutinative endings; no morpheme awareness). On this
run it produced no false positives, but the long-tail risk on a
different model or a denser-overlap fixture is real. Replacing it
with a Korean-morpheme-aware similarity (Jaccard over morphemes,
embedding cosine, etc.) is a future option — **not** for the
current baseline. Pinning the threshold at 0.65 here documents the
current operating point.

## Boundary warnings

- **Do NOT fix generation quality at Stage 8.** Length / tone /
  domain accuracy / sibling differentiation are owned by Stage 5
  prompt + the model + the (future) global-planning layer.
  Sharpening Stage 8 thresholds to "force better generation" is
  miscategorised work.
- **Do NOT fix HWPX rendering at Stage 8.** Indentation, paragraph
  style fidelity, multi-paragraph cell shape, prefix re-prepending
  all live in Stage 9 (`HwpxEngineAdapter`). Stage 8 is a verdict
  layer; it cannot influence what reconstruction does with an
  accepted patch.
- **Do NOT weaken the sibling/zone repetition checks without
  evidence of false positives.** The four rejections in the
  current run are true positives. Lowering `SIBLING_SIMILARITY_THRESHOLD`
  or shortening the comparison metric would silently re-admit the
  exact duplications operators have already complained about.
- **Do NOT add LLM-based judgment at Stage 8.** The review layer is
  intentionally pure-Python. If LLM-based content judgment is
  wanted, that is a *new* layer (Stage 8.5 / global planning), not
  an extension of Stage 8.
- **Do NOT couple Stage 7 and Stage 8.** Stage 7 cleans markers,
  Stage 8 judges. The seam between them is a `str -> str` (Stage 7)
  followed by `(str, unit) -> (bool, str)` (Stage 8). Merging them
  would silently couple normalization to verdict and hide
  regressions in either layer.

## How to run

```bash
# Full Stage 8 baseline (33 tests, < 0.1s; pure-Python, no fixtures).
pytest tests/test_stage8_review_baseline.py -v

# Together with all upstream baselines.
pytest tests/test_stage1_ir_baseline.py \
       tests/test_stage3_scaffold_baseline.py \
       tests/test_stage4_writing_spec_baseline.py \
       tests/test_stage5_prompt_baseline.py \
       tests/test_stage6_llm_baseline.py \
       tests/test_stage7_normalization_baseline.py \
       tests/test_stage8_review_baseline.py -v

# Whole non-e2e suite.
pytest tests/ -m "not e2e"
```

Stage 8 has no external dependencies and runs in microseconds per
call — these tests are always cheap to include in any
pipeline-touching change.
