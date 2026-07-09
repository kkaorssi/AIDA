# Stage 6 LLM-generation baseline

This document pins the Stage 6 (LLM transport) behavior on the MVP
fixture `uploads/사업계획서_양식.hwpx`. Every invariant is protected by a
test in [tests/test_stage6_llm_baseline.py](../tests/test_stage6_llm_baseline.py).
Run those tests before moving to Stage 7+ (normalize, review,
reconstruct) debugging.

## Purpose of Stage 6

Stage 6 is a **transport layer**. It owns one job: take the
`messages` list produced by Stage 5, hand it to the configured
`LLMClient.stream`, collect every yielded chunk into a `full_text`
string, and pass that string through `dump_llm_output` to the debug
sink. Nothing else.

Stage 6 has no parsing logic, no JSON validation, no marker
manipulation, no retry, and no quality scoring. The bytes that come
off the wire reach Stage 7 byte-for-byte.

## Active components

| Symbol | Path | Role |
|---|---|---|
| `for chunk in self._llm.stream(messages): chunks.append(chunk)` | [src/pipeline/editor.py:884-886](../src/pipeline/editor.py#L884) | The only LLM invocation in `stream_draft`. Lives inside the `LLM_GENERATE` branch. |
| `full_text = "".join(chunks)` | [src/pipeline/editor.py:888](../src/pipeline/editor.py#L888) | Stage 6's output artifact. |
| `dbg.dump_llm_output(unit_id, full_text)` | [src/pipeline/editor.py:889](../src/pipeline/editor.py#L889) → [src/pipeline/debug_export.py:254](../src/pipeline/debug_export.py#L254) | Writes the raw bytes to `06_llm_output/<uid>.txt` when debug export is enabled. Passive copy. |
| `LLMClient.stream` | [src/llm/base.py:36](../src/llm/base.py#L36) | Abstract contract; `VLLMClient`, `OpenAIClient`, `AnthropicClient` all implement `stream(messages) -> Iterator[str]`. |
| `ModelRouter.for_task("generate")` | [src/llm/router.py:36](../src/llm/router.py#L36) | Returns the `generate`-task client; cached on `editor._llm` at construction time ([editor.py:302](../src/pipeline/editor.py#L302)). |

## Inputs Stage 6 consumes

| From | Field | Used for |
|---|---|---|
| Stage 5 | `messages: list[dict]` (system + user) | The argument to `_llm.stream`. Must arrive byte-equal to what `build_draft_prompt` returned. |
| Editor state | `self._llm` (a single `LLMClient`) | The transport target. Backend-agnostic. |

## Outputs Stage 6 produces

- **`full_text: str`** — concatenated stream chunks. The single artifact
  Stage 7 entries off (`json.loads(full_text)`).
- **One `{"data": "<chunk>"}` SSE event per yielded delta** — emitted to
  the client *as the chunk arrives*, before concatenation. Stage 6 must
  not alter chunks before yield (see S6-I3).
- **One `06_llm_output/<uid>.txt` file** when debug export is enabled —
  byte-identical to `full_text` (S6-I6).

Stage 6 does **not** produce: `EditPatch`, validity flag, normalised
value, parsed JSON, or any unit_done payload.

## Streaming model

```
build_draft_prompt(...)          ← Stage 5 ends here
        │
        ▼  messages: list[dict]
self._llm.stream(messages)        ← Stage 6 begins here
        │
        ├─ chunk 1 ──▶ chunks.append(chunk)  ──▶  yield {"data": chunk}   (live SSE)
        ├─ chunk 2 ──▶ chunks.append(chunk)  ──▶  yield {"data": chunk}
        │   …
        └─ chunk N ──▶ chunks.append(chunk)  ──▶  yield {"data": chunk}
        │
        ▼
full_text = "".join(chunks)       ← Stage 6's output artifact
        │
        ▼
dbg.dump_llm_output(uid, full_text)   ← passive copy to disk
        │
        ▼
json.loads(full_text)             ← Stage 7 begins here
```

The chunk yield is **live** — the client sees tokens as they arrive,
before `full_text` exists. This is intentional (it powers the
streaming UI). Stage 6's contract is that the chunks yielded equal the
chunks accumulated; concatenation order is preserved.

## Boundaries

### Boundary with Stage 5

Stage 5 hands Stage 6 a fully-constructed `messages` list (S5-I6
through S5-I9 pin its blocks). Stage 6 must **not**:

- Re-template, re-sort, or re-format any block.
- Append an assistant priming message.
- Inject system-prompt suffixes (Anthropic's `_inject_schema_into_system`
  is a backend-internal concern of `AnthropicClient.complete`, **not**
  the streaming path).
- Strip or rewrite the user message before sending.

S6-I7 pins this with byte-equality between
`build_draft_prompt`'s return value and what `_llm.stream` receives.

### Boundary with Stage 7

Stage 7 (`normalize_draft_value` and downstream review) begins **after**
`dump_llm_output`. The order is:

1. `_llm.stream` chunks → `full_text` (Stage 6)
2. `dump_llm_output(uid, full_text)` (Stage 6 — passive copy)
3. `json.loads(full_text)` (Stage 7 entry)
4. `raw_value = str(patch_data.get("value", ""))` (Stage 7 — extract)
5. `normalize_draft_value(raw_value, unit)` (Stage 7 — first mutation)

S6-I5 pins step 2 < step 5 in event order for every unit. S6-I8 pins
that step 4's `raw_value` equals what the model emitted, byte for
byte — Stage 6 has not stripped markers / numbering / prefixes.

## Baseline invariants on the MVP fixture

The test file groups assertions under **S6-I1 … S6-I8** so a reviewer
can jump from a failing test name to the corresponding invariant.

- **S6-I1 — LLM call count.** Exactly **99** `_llm.stream` invocations
  on the MVP fixture. Matches Stage 5's prompt count (S5-I1) and
  Stage 4's `LLM_GENERATE` count (S4-I2).

- **S6-I2 — Fill-mode gate.** `skip` / `direct_fill` /
  `template_fill` / `author_manual` branches short-circuit before
  the stream call. Pinned breakdown of unit_done events on the MVP
  fixture: `{llm_generate: 99, skip: 16, author_manual: 4,
  template_fill: 3, direct_fill: 2}`. The 16 SKIPs are draftables
  that Stage 4 demotes (e.g. identity-blank-without-brief-value);
  the rest of Stage 4's 125 SKIPs are pre-filtered out by
  `_collect_draft_units` and never enter `stream_draft`.

- **S6-I3 — Chunk concatenation is exact.** For every LLM call,
  `full_text == "".join(chunks)`. No trimming, no JSON repair, no
  chunk merging tweaks. The on-disk artifact equals the canned LLM
  response byte-for-byte.

- **S6-I4 — Raw string, not dict.** `dump_llm_output` receives a
  `str`, not a parsed dict. JSON parsing is Stage 7's first action —
  Stage 6 hands raw bytes downstream.

- **S6-I5 — `dump_llm_output` strictly precedes `normalize_draft_value`.**
  Per-unit event ordering pinned: dump at index *i*, normalize at
  index *j*, *i* < *j*. Also pins that what `normalize_draft_value`
  receives is the JSON-extracted `value` (Stage 7's `json.loads` ran
  in between), never the raw `full_text` — proving Stage 6 did not
  pre-extract / pre-mutate.

- **S6-I6 — Disk dump matches raw text.** When debug export is
  enabled, every `06_llm_output/<uid>.txt` is byte-identical to the
  canned response. Exactly one dump per LLM call (no double-dump,
  no skipped dump). The dump path is a passive copy, not a
  normalisation surface.

- **S6-I7 — Messages reaching the LLM equal Stage 5 output.** For
  every call, `_llm.stream(messages)` receives the byte-equal list
  that `build_draft_prompt` returned. Always exactly two messages
  with roles `[system, user]`. No re-templating, no role swap, no
  header injection between Stage 5 and Stage 6.

- **S6-I8 — Stage 6 mutates nothing.** The canned response carries
  deliberate `-`, `○`, and `1.` markers in its `value` field; the
  `raw_value` reaching `normalize_draft_value` equals that string
  byte-for-byte. Stage 6 does not restore preserved prefixes, strip
  markers, inject numbering, or rewrite the value in any way. Marker
  stripping / numbering removal is Stage 7's contract
  (`content_normalizer.normalize_draft_value`).

## Known limitations

These are intentional non-features at Stage 6. Each one belongs
elsewhere; do not "fix" any of them by editing the streaming path.

### No timeout

`for chunk in self._llm.stream(messages):` has no per-unit deadline.
A hung backend will block `stream_draft` indefinitely on a single
unit. The outer try/finally at [editor.py:687, 1018-1024](../src/pipeline/editor.py#L1018)
catches `GeneratorExit` (client disconnect) but only finalises debug
artifacts; it cannot bound the iterator itself.

A timeout, if added later, must be wrapped around the iterator at
the `LLMClient.stream` boundary (per-backend), not inside
`stream_draft`'s loop body.

### No structured-output enforcement

`VLLMClient.complete` and `OpenAIClient.complete` honor
`response_schema` (json_schema / json_object), but `stream()` does
not pass `response_format`. The draft pipeline relies entirely on
the prompt's JSON contract for valid output shape.

This is a deliberate cost: streaming structured output requires
either backend-specific feature flags (OpenAI), full json_schema
support (vLLM, version-dependent), or a lazy parse approach. Until a
weak-model regression actually surfaces, the prompt contract is
sufficient.

### No retry inside Stage 6

`stream_draft`'s LLM call is one-shot per unit. On JSON parse
failure the unit is recorded as `parse_failed` at
[editor.py:986-1003](../src/pipeline/editor.py#L986) and the loop
advances. (Retry exists in `EditStep.run` for the single-unit
`stream_edit` path only — see [steps.py:136-175](../src/pipeline/steps.py#L136).)

This is intentional: bulk drafting prefers throughput and surfaces
problem units to the operator via the debug bundle. A retry layer,
if added, must be a wrapper above `_llm.stream`, not a behavior
change inside Stage 6's transport.

### No temperature / max_tokens / top_p control on the streaming path

The streaming `chat.completions.create` calls in
`VLLMClient.stream` and `OpenAIClient.stream` pass only `model`,
`messages`, and `stream=True`. Backend defaults apply (vLLM /
OpenAI: model default; Anthropic: `max_tokens=4096` is
`__init__`-time hardcoded at [anthropic_client.py:24](../src/llm/anthropic_client.py#L24)).

Output length / determinism cannot be tuned without editing the
client classes. Defer until a Stage-6-quality study identifies an
actual deterministic-output need.

## Boundary warnings

- **Do NOT fix JSON-parse / JSON-validity issues by editing Stage 6.**
  The fix is either a Stage 5 prompt change (sharpen the JSON
  contract) or a model swap. Stage 6 must hand off whatever bytes
  came off the wire — that is its job.
- **Do NOT fix bullet / marker / numbering / tone / length issues
  by editing Stage 6.** Marker stripping is Stage 7
  (`content_normalizer`). Tone / length / repetition is Stage 6's
  prompt (Stage 5) plus Stage 8 (`draft_review`).
- **Do NOT add formatting logic in Stage 6.** Any per-chunk
  rewriting / case conversion / whitespace collapsing / `${var}`
  expansion violates the "transport layer" contract and silently
  diverges the on-wire bytes from the on-disk debug artifact.
- **Do NOT inject prompt edits in Stage 6.** A change between
  `build_draft_prompt` and `_llm.stream` would silently bypass the
  Stage-5 baseline. S6-I7 will catch this, but the fix belongs at
  Stage 5, not Stage 6.
- **Do NOT modify Stage 1, 2, 3, 4, or 5 to fix Stage 6 behavior.**
  If a Stage 6 symptom traces upstream, fix it at the actual layer
  that produces the wrong structural input. The earlier-stage
  baselines are pinned for exactly this reason.

## How to run

```bash
# Full baseline (19 tests, < 2s on MVP fixture; no real LLM call).
pytest tests/test_stage6_llm_baseline.py -v

# Together with the upstream baselines.
pytest tests/test_stage1_ir_baseline.py \
       tests/test_stage3_scaffold_baseline.py \
       tests/test_stage4_writing_spec_baseline.py \
       tests/test_stage5_prompt_baseline.py \
       tests/test_stage6_llm_baseline.py -v

# Manual prompt + raw output inspection (no LLM call).
python scripts/debug_pipeline_stage.py stage1 \
    --input uploads/사업계획서_양식.hwpx \
    --out debug_stage_runs/stage6_check
python scripts/debug_pipeline_stage.py stage2 --run debug_stage_runs/stage6_check
python scripts/debug_pipeline_stage.py stage3 --run debug_stage_runs/stage6_check
python scripts/debug_pipeline_stage.py stage4 --run debug_stage_runs/stage6_check
python scripts/debug_pipeline_stage.py stage5 --run debug_stage_runs/stage6_check
# Stage 6 dry-run via the test fixture:
pytest tests/test_stage6_llm_baseline.py -v
```

A live-LLM Stage 6 run is exercised by `scripts/validate_draft.py`
(see `docs/VALIDATION_PROTOCOL.md`), which writes
`debug_runs/<run_id>/06_llm_output/*.txt` artifacts that can be
inspected directly. The baseline tests above use a stub LLM so they
are deterministic, hermetic, and fast.
