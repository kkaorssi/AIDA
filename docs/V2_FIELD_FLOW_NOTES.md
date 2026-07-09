# AIDA v2 Field Flow Notes

> **Status**: read-only architecture register grounded in source inspection
> performed on the `docs/global-planning-architecture` branch.
> Every claim cites `path:line`. No assumptions. No code changes.
> Companion to [`ARCHITECTURE_V2_GLOBAL_PLANNING.md`](ARCHITECTURE_V2_GLOBAL_PLANNING.md);
> intended to be referenced by v2 planning work without re-deriving the
> v1 contracts.

---

## 1. Stage-by-Stage Metadata Flow

### Stage 1 — IR (`src/ir/converter.py` → `src/ir/schema.py`)

Constructs an `IRDocument` (`schema.py:197-204`). Every unit carries a frozen contract:

- **`IRParagraph`** (`schema.py:81-89`): `id`, `position`, `level`, `text`, `embedding_text`, `constraints`, `preserved`, `writable_fields`.
- **`IRHeading`** (`schema.py:99-108`): `id`, `position`, `depth`, `numbering`, `title`, `embedding_text`, `constraints`, `preserved`, `writable_fields`.
- **`IRTableCell`** (`schema.py:120-134`): `id`, `table_id`, `row`, `col`, `is_header`, `text`, `embedding_text`, `constraints`, `preserved`, `writable_fields`, **`blocks: list[dict] | None`**.
- **`IRTable`** (`schema.py:148-163`): `id`, `position`, `caption`, `row_count`, `col_count`, `embedding_text`, `cells`, `preserved`, **`meta: dict | None`** (currently only `instruction_table_candidate: bool`).
- **`IRImage`** (`schema.py:177-186`): `id`, `position`, `format`, `width_cm`, `height_cm`, `context_before`, `context_after`, `embedding_text`, `preserved`.

`preserved` sub-objects (`schema.py:20-77`):

| Type | Fields |
|---|---|
| `IRPreservedParagraph` | `styleIDRef`, `paraPrIDRef`, `charPrIDRef`, **`prefix`** |
| `IRPreservedHeading` | `styleIDRef`, `paraPrIDRef`, `charPrIDRef` |
| `IRPreservedTable` | `child_index`, `border_fill_id`, `table_width_hwpx` |
| `IRPreservedTableCell` | `col_span`, `row_span`, `styleIDRef`, `paraPrIDRef`, `charPrIDRef`, `border_fill_id` |
| `IRPreservedImage` | `binary_item_id`, `width_hwpx`, `height_hwpx`, `child_index` |

`IRTableCell.blocks[i]` (built by `_cell_blocks` at `converter.py:206-262`):

```
{
  "order":    int,    # 0-based document-order index inside the cell
  "type":     "paragraph",
  "text":     str,    # joined run text, .strip()-ed
  "prefix":   str,    # one of "-" / "○" / "●" / "·" / ""
  "style_id": str,    # paragraph-level styleIDRef
  "para_pr":  str,    # paragraph-level paraPrIDRef
}
```

Trailing marker-only blocks are dropped after the last meaningful block (`converter.py:256-261`). Ordering is fully deterministic.

ID conventions (`converter.py:402, 415`; `models.py:15`):
- Paragraphs: `p_<idx>`
- Headings: `h_<idx>`
- Tables: `t_<idx>`
- Cells: `tc_<table_idx>_<row>_<col>`

### Stage 2 — Slot classification (`src/pipeline/slot_classifier.py`)

Mutates the IR in place. `classify_ir_units(ir)` at `slot_classifier.py:270-283` writes:
- `unit["slot_class"]`: one of seven values (`SHORT_VALUE_FIELD`, `HEADING_FIELD`, `DETAIL_SLOT`, `KEYWORD_SLOT`, `INSTRUCTION_OR_EXAMPLE`, `CHECKLIST_OR_META`, `NON_FILL_TARGET` — `slot_classifier.py:73-79`).
- `unit["slot_label_subtype"]`: one of `"person"`, `"organization"`, `"short_label"`, or absent — only set when an identity label matches (`slot_classifier.py:141-157`).

`DRAFTABLE_CLASSES` (`slot_classifier.py:81-87`): the subset of slot_classes eligible to enter the LLM path.
`SLOT_CLASS_TO_FIELD_TYPE` (`slot_classifier.py:91-99`) and `LABEL_SUBTYPE_TO_FIELD_TYPE` (`slot_classifier.py:103-107`): the bridges from classification to prompt field-type.

### Stage 3 — Template scaffold (`src/pipeline/template_scaffold.py`)

Returns a `TemplateScaffold` (`template_scaffold.py:122-142`):

- `zones: list[ZoneSpec]` (`template_scaffold.py:52-60`): `zone_id`, `heading_id`, `title`, `position`, `subsection_count`.
- `sections: list[SectionSpec]` (`template_scaffold.py:63-76`): `heading_id`, `numbering`, `title`, `depth`, `position`, `parent_heading_id`, `zone_id`, `child_heading_count`, `child_paragraph_count`, `is_draftable`.
- `guidance: list[GuidanceNote]` (`template_scaffold.py:79-87`): `unit_id`, `text`, `target_heading_id`, `target_heading_title`, `zone_id`.
- `tables: list[TableSpec]` (`template_scaffold.py:103-119`): `table_id`, `position`, `row_count`, `col_count`, `zone_id`, `table_type`, `fields: list[TableFieldSpec]`, **`meta: dict | None`** (additive Stage-1 hint pass-through).
- Per-cell `TableFieldSpec` (`template_scaffold.py:90-100`): `cell_id`, `row`, `col`, `role`, `label`, `slot_class`, `is_check_only`.

The scaffold is immutable after build; it is sidecar to the IR (does not mutate it).

### Stage 4 — WritingSpec (`src/pipeline/writing_spec.py`)

`build_writing_spec(unit, ctx, scaffold, brief, *, heading_id="")` (`writing_spec.py:261-268`) → `WritingSpec` (`writing_spec.py:56-86`):

```
WritingSpec:
  unit_id: str
  slot_class: str
  fill_mode: str                  # one of FILL_MODES (writing_spec.py:47-49)
  field_type: str
  direct_value: str
  brief_bucket: str
  template_source: str
  zone_id: str
  table_id: str
  table_type: str
  cell_role: str
  row_label: str
  field_family: str
  guidance_notes: tuple[str, ...]
  hard_contract: str
  skip_reason: str
```

`FILL_MODES` is closed at five values (`writing_spec.py:40-49`): `direct_fill`, `template_fill`, `llm_generate`, `author_manual`, `skip`.

`SlotContext` (`context_assembly.py:84-114`) is the per-slot input carrier and exposes: `brief`, `brief_prompt_block`, `doc_summary`, `background_text`, `slot_class`, `field_type`, `hard_constraint`, `parent_heading_title`, `context_units`, `local_marker`, `direct_fill_value`, `section_role: SectionRole | None`.

### Stage 5 — Prompt construction (`src/pipeline/prompt_builder.py`)

`build_draft_prompt(target_unit, context_units, doc_summary, background_text, *, parent_heading_title, field_type, section_role_block, brief_block, guidance_block, already_covered_block)` (`prompt_builder.py:663-759`) → `list[dict]` (exactly two entries: `{role: "system"}, {role: "user"}`).

System message (`_DRAFT_SYSTEM` at `prompt_builder.py:581-627`) renders:
- `unit.constraints.{max_chars, required}` via `_format_constraints` (`prompt_builder.py:383-392`).
- One of seven `_FIELD_TYPE_BLOCKS` selected by `field_type` (`prompt_builder.py:162-212`).

User message blocks (fixed order at `prompt_builder.py:629-650`):
- `## Project Brief (extracted facts)` — from `assets.brief_prompt_block`.
- `## Section guidance` — from `format_section_role_block(SectionRole)`.
- `## Form guidance (※ notes from the template)` — from `format_guidance_block(spec.guidance_notes)`. Conditional on non-empty.
- `## Already covered in nearby sections` — from `format_already_covered_block(zone_vals)`.
- Target section block — from `_format_unit_content(unit)`, reads `unit["text"]`/`unit["title"]`/`unit["numbering"]`/`unit["depth"]`/`unit["row"]`/`unit["col"]`.
- Parent heading line — from `parent_heading_title`.
- Local marker note — from `_detect_local_marker(unit, context_units)`, reads `unit.preserved.prefix`.
- `## Applicant background information` — raw `background_text`.
- `## Surrounding sections` — from `_format_context_units(context_units)`; ※-prefixed paragraphs filtered out (`prompt_builder.py:395-421`).

### Stage 6 — LLM transport (`src/pipeline/editor.py:884-889` + `src/llm/*`)

```python
for chunk in self._llm.stream(messages):
    chunks.append(chunk)
    yield {"data": chunk}
full_text = "".join(chunks)
dbg.dump_llm_output(unit_id, full_text)
```

Only `messages: list[dict]` reaches `_llm.stream` (`llm/base.py:36-47`). No `response_schema` is passed on the streaming path (`vllm_client.py:56-65`, `openai_client.py:55-64`, `anthropic_client.py:111-123`). Output is `Iterator[str]`. No retry, no timeout, no temperature override.

### Stage 7 — Normalization (`src/pipeline/content_normalizer.py:26-63`)

`normalize_draft_value(value, unit) -> str` reads only:
- `unit["$type"]`
- `unit["preserved"]["prefix"]`
- `unit["numbering"]`

Returns a plain `str`, `.strip()`-ed.

### Stage 8 — Review (`src/pipeline/validator.py` + `src/pipeline/draft_review.py`)

Called at `editor.py:921-937`:

```python
validate_semantic(patch.value, unit, None, field_type=field_type)
review_draft_output(
    patch.value, unit,
    accepted_sibling_values=sibling_vals,
    accepted_zone_values=zone_review_vals,
)
```

`validate_semantic` (`validator.py:74-142`) reads `patch_value`, `target_unit.constraints.max_chars`, `target_unit["$type"]`, `field_type` (→ `FIELD_TYPE_MAX_CHARS`), `section_plan.forbidden` (None on draft path).

`review_draft_output` (`draft_review.py:227-285`) reads `value`, `unit["slot_class"]`, `unit["$type"]`, `unit["preserved"]["prefix"]`, `accepted_sibling_values`, `accepted_zone_values`. Threshold constants pinned at `draft_review.py:67-68`: `SIBLING_SIMILARITY_THRESHOLD = 0.65`, `CROSS_SECTION_SIMILARITY_THRESHOLD = 0.70`.

Both layers return `(bool, error_message)` only — never a transformed value.

### Stage 9 — Reconstruction (`src/reconstruction/reconstructor.py` + `src/doc_engine/hwpx_adapter.py` + `src/hwpx_engine/hwpx_engine.py`)

Public entry: `HwpxReconstructor.apply_patch(orig_path, ir, EditPatch, out_path)` (`reconstructor.py:37-74`).

`patch_from_edit_patch(EditPatch, unit)` (`patch_contract.py:97-182`) → `Patch` (`patch_contract.py:67-94`):

```
Patch:
  patch_id: str
  op:       str       # set_text / set_title / set_cell_lines / skip
  target:   PatchTarget(unit_id, kind, table_id, row, col)
  value:    PatchValue(text: str, lines: tuple[str, ...])
  shape:    str
  source:   PatchSource(fill_mode, brief_bucket, template_source, reasoning)
```

`HwpxEngineAdapter.apply` (`hwpx_adapter.py:49-74`) dispatches by `target.kind`:
- `KIND_PARAGRAPH` → `_apply_paragraph` (`hwpx_adapter.py:112-133`).
- `KIND_HEADING` → `_apply_heading` (`hwpx_adapter.py:135-181`); routes by `preserved.styleIDRef ∈ {"2","3","4"}` (`hwpx_adapter.py:30`) to either `clone_para_with_text` or table-wrapped `set_cell_text`.
- `KIND_TABLE_CELL` → `_apply_cell` (`hwpx_adapter.py:183-235`) → `set_cell_text_blocks(cell, lines)` (`hwpx_engine.py:405-502`).

The engine reads `unit.preserved.*` and `unit.numbering` directly from the IR argument; it does NOT read `Patch.source` (purely traceability).

---

## 2. Metadata Survival Table

| Field | Created at | Last available at | Lost at | Notes |
|---|---|---|---|---|
| `unit.id` | Stage 1 (`schema.py:82, 100, 120`) | Stage 9 (`Patch.target.unit_id`) | survives end-to-end | Parsed by `_child_index_from_id` (`hwpx_adapter.py:103-110`). |
| `unit.position` | Stage 1 (`schema.py:83, 101, 122`) | Stage 5 (used by `parent_heading` lookup at `editor.py:117-130`) | dropped at `EditPatch` boundary | Stage 9 does not need `position`; uses `_<idx>` parsing instead. |
| `unit.preserved.prefix` (paragraphs) | Stage 1 (`schema.py:24`) | Stage 9 (`hwpx_adapter.py:124-125`) | survives end-to-end | Re-applied as text at write time. |
| `unit.preserved.{paraPrIDRef, charPrIDRef, styleIDRef}` | Stage 1 (`schema.py:21-23, 33-35, 57-59`) | Stage 9 (forwarded to `clone_para_with_text` at `hwpx_adapter.py:128-131`) | survives end-to-end | Read directly from IR at apply-time. |
| `unit.preserved.{col_span, row_span, border_fill_id, table_width_hwpx, child_index}` | Stage 1 (`schema.py:43-65`) | not consumed downstream | n/a | Captured for round-trip but the engine adapter does not read them. |
| `unit.numbering` (heading) | Stage 1 (`schema.py:103`) | Stage 9 (`hwpx_adapter.py:148-152`) | survives end-to-end | Prepended as text. |
| `unit.depth`, `unit.title` (heading) | Stage 1 (`schema.py:102, 104`) | Stage 5 prompt | dropped at `EditPatch` boundary | Stage 9 reads `numbering` only. |
| `unit.text` / `unit.title` / `unit.summary` (existing content) | Stage 1 | Stage 8 (no-op-vs-original at `validator.py:131-140`) | dropped at `EditPatch` boundary | The "before" payload survives as unit_done event metadata at `editor.py:736-746` but not in the patch itself. |
| `unit.constraints` | Stage 1 (`schema.py:87, 105, 127`) | Stage 8 (`validator.py:111-123`) | dropped at `EditPatch` boundary | `max_chars`, `required` partially exposed in the prompt's constraint stanza. |
| `unit.is_header` (cells) | Stage 1 (`schema.py:124`) | not consumed downstream | n/a | Captured but unread by Stages 2-9. |
| `unit.embedding_text` | Stage 1 | Stage 5 (rendered in `## Surrounding sections` via `_format_context_units` at `prompt_builder.py:415-419`) | dropped at `EditPatch` boundary | Used for context display only. |
| `IRTableCell.blocks` | Stage 1 (`converter.py:206-262`) | **never read by any later stage** | n/a — never consumed | Per-`<hp:p>` view exists but is dropped immediately. **Critical for v2 block-level allocation** (see §4). |
| `IRTable.meta.instruction_table_candidate` | Stage 1 (`converter.py:201-203`) | Stage 2 classifier gate | dropped before Stage 3 | Pass-through into `TableSpec.meta` (`template_scaffold.py:114-119`) but not read after that. |
| `slot_class` | Stage 2 (`slot_classifier.py:270-283`, mutates IR in place) | Stage 8 bullet-entry/heading gates (`draft_review.py:248-285`) | dropped at `EditPatch` boundary | Used at every intermediate stage; NOT in `WritingSpec` snapshot beyond the `slot_class` field; NOT in `EditPatch`. |
| `slot_label_subtype` | Stage 2 (`slot_classifier.py:141-157`, set on identity hits only) | Stage 4 (consumed via `SlotContext.field_type` derivation at `context_assembly.py:181-185`) | dropped at `EditPatch` boundary | Resolved into `field_type`. |
| `field_type` | Stage 2/4 boundary (`context_assembly.py:178-185`) | Stage 5 (system-message constraint block) and Stage 8 (`FIELD_TYPE_MAX_CHARS`) | dropped at `EditPatch` boundary | `WritingSpec.field_type` snapshot survives Stage 4 → Stage 5 transition only. |
| `WritingSpec.{fill_mode, zone_id, table_type, cell_role, row_label, brief_bucket, template_source, field_family, hard_contract, skip_reason}` | Stage 4 (`writing_spec.py:56-86`) | Stage 5/6 (used in editor branching and `accepted_by_zone` keying) | dropped at `EditPatch` boundary | Consumed but not threaded forward. |
| `WritingSpec.guidance_notes` | Stage 4 ancestor walk (`writing_spec.py:217-258`) | Stage 5 (rendered in `## Form guidance` block) | dropped at `EditPatch` boundary | Becomes prompt text; identity lost. |
| `SectionRole.{group_id, parent_heading_title, sibling_index, sibling_count, role, focus_hint, anti_repetition}` | Stage 5 storyboard (`section_planner.py:27-37`) | Stage 5 prompt + editor's `accepted_by_parent` accumulator | dropped at `EditPatch` boundary | `group_id` survives in editor's local accumulator (`editor.py:925-950`) but not in any persisted artifact. |
| `accepted_sibling_values` / `accepted_zone_values` | runtime (editor, `editor.py:678-680`) | Stage 8 review check | discarded at end of `stream_draft` | Per-call accumulator only. |
| Prompt `messages` | Stage 5 | Stage 6 transport | discarded after `_llm.stream` | Persisted only via debug exporter to `05_prompt/<uid>.json`. |
| Stage 6 `full_text` | Stage 6 (`editor.py:888`) | Stage 7 entry (`editor.py:892` `json.loads(full_text)`) | discarded after JSON parse | Persisted only via debug exporter to `06_llm_output/<uid>.txt`. |
| `EditPatch.{unit_id, field, value, reasoning}` | Stage 7/8 (`editor.py:915-920`) | Stage 9 input | survives | The four-field minimum. |
| `Patch.target.{unit_id, kind, table_id, row, col}` | `patch_from_edit_patch` (`patch_contract.py:138-156`) | Stage 9 engine | survives end-to-end of patch lifecycle | Cells parse `(child_idx, row, col)` from `unit_id` per `hwpx_adapter.py:189-200`. |
| `Patch.value.{text, lines}` | `patch_from_edit_patch` (`patch_contract.py:48-53`) | Stage 9 engine | survives | The only payload channel. |
| `Patch.source.{fill_mode, brief_bucket, template_source, reasoning}` | `patch_from_edit_patch` (`patch_contract.py:56-63`) | Stage 9 engine — **but unread** | de facto dropped | Pure traceability metadata; engine adapter does not read it. |

---

## 3. EditPatch Boundary (Critical Loss Point)

`EditPatch` (`models.py:9-18`) carries exactly four fields:

```
unit_id: str    # e.g. "p_42", "h_3", "tc_0_1_0"
field:   str    # "text" | "title" | "summary"
value:   str    # the post-Stage-7 normalized string
reasoning: str  # explanation for audit
```

This is constructed at `editor.py:915-920` and is **the entire payload** that flows into Stage 9.

### What survives the boundary

- The IR unit's `id` (the only handle Stage 9 understands).
- The single string `value`.
- The IR itself is also passed to `apply_patch` (`reconstructor.py:37-74`) so Stage 9 reads `unit.preserved.*` and `unit.numbering` from it directly.

### What is lost at the boundary

Everything carried *implicitly* through Stages 4-8 — `slot_class`, `slot_label_subtype`, `field_type`, `WritingSpec.*`, `SectionRole.*`, `guidance_notes`, `zone_id`, `parent_heading_id`, `accepted_sibling_values`, the prompt `messages`, the Stage 6 `full_text`, the JSON `reasoning` from the LLM (only its `value` field is normalized) — none of these reach Stage 9.

`Patch.source` carries some of this metadata for traceability (`patch_contract.py:56-63`) but is **not read** by `_apply_paragraph` / `_apply_heading` / `_apply_cell`. It is debug-only.

### Why this limits architecture

1. **No per-block targeting**: `value: str` plus a positional `unit_id` cannot say "this text goes into block 0; that text goes into block 3". Cells are written paragraph-by-paragraph in document order, not by `block_id`.
2. **No per-block style override**: even if v2 wanted to write a `○`-style header to block 0 and a `-`-style bullet to block 1 of the same cell, the patch carries no per-block paraPr/styleIDRef channel.
3. **No evidence trail at apply-time**: when an `evidence_fill` block is later applied, the engine has no way to record which roster rows backed it — there is no `evidence_refs` channel on `EditPatch` or `PatchValue`.
4. **No plan/requirement linkage**: a future audit ("which patches came from which requirement?") requires reading the debug exporter's `04_writing_spec/` files; the patch artifact alone does not have it.
5. **No author-review flag**: `requires_author_review` (a v2 concept) cannot ride in `EditPatch`; the operator has no per-patch indicator.

The architectural ceiling pinned by `STAGE9_RECONSTRUCTION_BASELINE.md` invariants S9-I5 and S9-I6 originates here.

---

## 4. Block-Level Limitation

### IR has blocks

`IRTableCell.blocks` (`schema.py:134`) is built by `_cell_blocks` (`converter.py:206-262`). Each entry has:

```
{ "order": int, "type": "paragraph", "text": str, "prefix": str, "style_id": str, "para_pr": str }
```

Confirmed deterministic in document order; trailing-marker-only blocks are stripped. For the production cell `tc_2_7_1`, this produces the 6-block view `[○, -, -, ○, -, -]` pinned by Stage 1 baseline I1.

### Patch does not have blocks

`PatchValue` (`patch_contract.py:48-53`):

```python
@dataclass(frozen=True)
class PatchValue:
    text: str = ""
    lines: tuple[str, ...] = ()
```

There is no `blocks` field. There is no per-block `paraPrIDRef` / `styleIDRef` / `prefix` channel. `EditPatch.value` (`models.py:17`) is `str` — it cannot hold a list of (text, style) tuples.

`patch_from_edit_patch` routes table cells (`patch_contract.py:138-164`):
- If `"\n" in edit_patch.value` → `OP_SET_CELL_LINES` with `lines: tuple[str, ...]`.
- Otherwise → `OP_SET_TEXT` with the single `text`.

`lines` is the closest thing to per-block content but it has no per-line style channel — every line shares the cell's first paragraph's style by default.

### Reconstruction is positional

`set_cell_text_blocks(cell, lines)` (`hwpx_engine.py:405-502`) addresses paragraphs **positionally**:

```python
paras = list(container.findall(f'{HP}p'))
# ...
common = min(n_lines, n_paras)
for i in range(common):
    _write_text_in_paragraph(paras[i], lines[i])
```

It does not consult `IRTableCell.blocks[i]["order"]`; it operates on whatever `<hp:p>` elements happen to be in the cell at apply-time, in document order. This is why the post-fix behavior (Stage 9 baseline S9-I3/S9-I4) preserves the *geometry* of the original cell but cannot reconstruct the original *content alternation* from a flat LLM string.

### Why this breaks multi-paragraph cells

For `tc_2_7_1` (6 blocks, alternating ○/-/-/○/-/-) the failure mode is:
- LLM produces a flat string (single line, no `\n`).
- `patch_from_edit_patch` builds `OP_SET_TEXT`.
- `_apply_cell` wraps it in `lines = [text]`, calls `set_cell_text_blocks(cell, [text])`.
- The function writes the text into `paras[0]`, empties `paras[1:5]`.
- Result: cell has 6 paragraphs, only the first carries new content; original ○/- shape is gone.

Recovering the original alternation would require either:
- a Stage-4 block-level generation contract (one prompt per block), or
- a Stage-9 heuristic that splits the flat string by `○`/`-` markers (explicitly forbidden by Stage 9 baseline).

Both are deferred to v2 architecture work.

---

## 5. Required v2 Sidecar Data

For a v2 `ContentPlan` that does not mutate the IR, scaffold, brief, or `EditPatch`, a per-block sidecar entry must persist:

### Address fields (must round-trip to Stage 9)

| Field | Source | Required for |
|---|---|---|
| `unit_id` | `IRParagraph.id` / `IRHeading.id` / `IRTableCell.id` | Stage 9 lookup. |
| `kind` | `unit["$type"]` | Engine adapter dispatch. |
| `block_index` (NEW) | `IRTableCell.blocks[i]["order"]` | Per-block addressing. **Cannot be encoded in the existing `unit_id` format** (see §6). |
| `table_id`, `row`, `col` (cells only) | `IRTableCell.{table_id, row, col}` | Already in `PatchTarget` (`patch_contract.py:42-45`). |

### Slot context (currently dropped at the EditPatch boundary)

| Field | Source | Currently dropped at |
|---|---|---|
| `slot_class` | Stage 2 | `EditPatch` |
| `slot_label_subtype` | Stage 2 | `EditPatch` |
| `field_type` | Stage 2/4 | `EditPatch` |
| `zone_id` | `WritingSpec.zone_id` | `EditPatch` |
| `parent_heading_id` | resolved at `editor.py:117-130` | `EditPatch` |
| `parent_heading_title` | resolved at `editor.py:700-702` | `EditPatch` |
| `section_role.group_id` | storyboard | `EditPatch` (survives only in editor's `accepted_by_parent` runtime accumulator) |

### Plan-only fields (NEW; do not exist anywhere today)

| Field | Notes |
|---|---|
| `plan_id`, `template_id`, `applicant_id`, `strategy_id` | top-level plan identifiers |
| `requirement_id` | FK to T3 RequirementSpec |
| `category` | one of `direct_fill / evidence_fill / llm_generate / author_manual` (a fifth fill_mode beyond the closed Stage 4 set; requires an explicit operator-level decision) |
| `evidence_refs: list[EvidenceRef]` | for `evidence_fill`; each `EvidenceRef` carries `evidence_id`, `source_kind`, `source_table`, `row_id`, `snippet`, `relevance` |
| `llm_directive: {topic, role_in_plan, must_include, forbidden, length_policy, tone}` | for `llm_generate` |
| `author_stub: {reason, form_expectation, gathered_evidence, section_role}` | for `author_manual` |
| `direct_fill: {source, key, fallback_to_author_manual}` | for `direct_fill` |
| `requires_author_review`, `confidence` | escalation flags |
| `depends_on: list[block_id]` | explicit graph edges for plan-aware ordering |

### Style fidelity

For block-level rendering Stage 9 today reads styles from the existing cell paragraphs (the original HWPX template), not from the IR or the patch. v2 can either:

- **(a)** Continue this pattern: the plan only specifies per-block *content*; per-block *style* comes from the existing paragraphs in the original cell. Holds when the original cell has at least as many paragraphs as the plan emits.
- **(b)** Add per-block style overrides to the patch contract (e.g., `BlockValue(text, paraPrIDRef, styleIDRef, charPrIDRef)`). Requires an additive `PatchValue.blocks` channel.

Option (a) is the smaller change.

---

## 6. Known Structural Constraints

### `PatchTarget.unit_id` parsing — no `#` suffix possible today

`_child_index_from_id` (`hwpx_adapter.py:103-110`):

```python
def _child_index_from_id(unit_id: str) -> int:
    parts = unit_id.split("_")
    try:
        return int(parts[1])
    except (IndexError, ValueError) as exc:
        raise DocumentEngineError(...)
```

`_apply_cell` (`hwpx_adapter.py:189-200`):

```python
parts = patch.target.unit_id.split("_")
if len(parts) < 4:
    raise DocumentEngineError("Malformed table_cell unit_id ...")
try:
    child_idx = int(parts[1])
    row       = int(parts[2])
    col       = int(parts[3])
except ValueError as exc:
    raise DocumentEngineError(...)
```

A `tc_2_7_1#0` ID would split to `["tc", "2", "7", "1#0"]`; `int("1#0")` raises `ValueError`. **Block-level addressing therefore requires a new field on `PatchTarget`**, not a suffix on `unit_id`. The cleanest additive shape is `PatchTarget.block_index: int = -1` (with `-1` meaning "whole cell, legacy behavior").

### One unit = one element

`Patch` carries exactly one `op`, one `target`, one `value` (`patch_contract.py:67-94`). There is no `Patch.batch` or `Patch.children`. A multi-paragraph cell maps to one `Patch` whose `value.lines` is a flat tuple of strings — not a list of structured block payloads.

### Stage 6 transport invariants

Pinned by `STAGE6_LLM_BASELINE.md` (S6-I1 through S6-I8):

- The `messages` list reaching `_llm.stream` is byte-equal to `build_draft_prompt`'s return value (S6-I7).
- `full_text` is byte-identical to `"".join(chunks)` (S6-I3).
- Stage 6 mutates nothing; markers, prefix, numbering all pass through (S6-I8).
- No retry, no timeout, no `response_format` on the streaming path.
- No LLM client / network primitives outside the `LLMClient.stream` path.

Any v2 change must not touch Stage 6.

### Stage 4 closed `fill_mode` set

`FILL_MODES` (`writing_spec.py:47-49`):

```python
FILL_MODES: frozenset[str] = frozenset({
    DIRECT_FILL, TEMPLATE_FILL, LLM_GENERATE, AUTHOR_MANUAL, SKIP,
})
```

Stage 4 baseline S4-I2 pins the exact distribution `{skip: 125, llm_generate: 99, author_manual: 4, template_fill: 3, direct_fill: 2} = 233` on the MVP fixture. Adding a sixth value (`evidence_fill`) is an explicit operator-level decision because every consumer (Stage 5 prompt, Stage 7 normalize, Stage 8 review, Stage 9 reconstruction) carries a switch on `fill_mode`.

### Other constraints

- `_PARA_HEADING_STYLE_IDS = {"2","3","4"}` (`hwpx_adapter.py:30`). All 80 MVP fixture headings have `styleIDRef='0'`, so they take the table-wrapped path. A future template with paragraph-style headings exercises the alternative branch.
- `slot_class` taxonomy is closed at seven values (`slot_classifier.py:73-79`). Pinned by Stage 2 baseline.
- `table_type` taxonomy is closed at four values (`summary_table`, `swot_table`, `data_table`, `small_table` — verified at `template_scaffold.py:178-209`). Pinned by Stage 3 baseline; `instruction_table` is explicitly forbidden as a value (S3-I3).

---

## 7. Corrections from Previous Assumptions

These corrections were established during the read-only field-flow inspection. They override claims made in earlier architecture turns where applicable.

### `block_id` parsing issue

**Earlier suggestion**: encode block addressing as `tc_2_7_1#0`.
**Correction**: the existing `_child_index_from_id` and `_apply_cell` parsers split on `_` only and call `int(parts[N])`. A `#`-suffix would land on `parts[3]` and trigger `ValueError`. The clean fix is to add a new `PatchTarget.block_index: int` field (additive contract change), not to overload `unit_id`. See §6.

### `SlotContext` field duplication

**Earlier omission**: `SlotContext.direct_fill_value` was treated as the canonical direct-fill source.
**Correction**: `assemble_slot_context` (`context_assembly.py:189-195`) precomputes `direct_fill_value`, but `build_writing_spec` re-derives `direct_value` from `brief` directly via `_brief_value` / `_resolve_identity_label` (`writing_spec.py:178-216`) and **does not consult `ctx.direct_fill_value`**. Two sources of truth coexist. v2 work that adds new direct-fill paths must consolidate to one.

### `ProjectBrief` field count

**Earlier claim**: 9 fields.
**Correction**: 10 fields. The previous list omitted `differentiators: list[str]` (`project_brief.py:150`). Note also that `to_prompt_block` (`project_brief.py:173-199`) does NOT render `differentiators` — it is silently dropped at the prompt boundary. v2 should decide whether to surface it or remove it.

The full list is: `organization_name`, `representative_name`, `project_lead`, `product_or_service_name`, `one_line_summary`, `key_technologies`, **`differentiators`**, `key_goals`, `korean_keywords`, `english_keywords`.

### Year-detection regex mismatch

**Earlier observation**: year-1 vs year-2 prompts are byte-identical at the system level (S5-I10).
**Newly clarified cause**: the storyboard's year detector at `section_planner.py:44` is `_YEAR_RE = re.compile(r"(\d)\s*차\s*년\s*도")` — matching `차년도` ("n-th calendar year"). The MVP fixture's year boundary text is `<n차연도>` using the character `연`, not `년`. The two are not the same Hangul syllable; the regex therefore does not fire. This is the structural reason the storyboard is year-blind on the MVP fixture, not just an accident of the data.

### Identity routing — two surfaces, not one

**Earlier omission**: `_resolve_identity_label` was treated as the only identity-routing gate.
**Correction**: there are two identity-routing surfaces:
- `_resolve_identity_label` (`writing_spec.py:178-196`) runs on table-cell row/col labels, producing direct_fill via `field_family`.
- `slot_label_subtype` (`slot_classifier.py:141-157`) runs at Stage 2, producing direct_fill via `SlotContext.field_value_for_subtype` resolution.

v2 plumbing must respect both gates, not just one.

### `Patch.source` is unread by the engine

**Earlier implication**: `Patch.source` carries metadata that downstream stages consume.
**Correction**: `Patch.source` (`patch_contract.py:56-63`) carries `fill_mode`, `brief_bucket`, `template_source`, `reasoning`, but the engine adapter (`hwpx_adapter.py`) does **not read** any of these in `_apply_paragraph` / `_apply_heading` / `_apply_cell`. `Patch.source` is debug-only; it can be extended freely (e.g. with `evidence_refs`, `confidence`, `requires_author_review`) without affecting the engine.

---

## 8. Implications for v2 Design

### GlobalPlan must be sidecar

The `EditPatch` boundary (§3) drops every Stage 4 / Stage 5 enrichment except `unit_id`, `field`, `value`, `reasoning`. A v2 plan that wants to influence routing, evidence grounding, or per-block style cannot live inside `EditPatch`. It must be an independent sidecar dataclass (e.g., `ContentPlan` with `BlockSpec` entries) consumed by:
- Stage 4 (Content Allocation) — to refine `fill_mode` per block.
- Stage 5 (Prompt) — to add per-block `## Plan` blocks.
- Stage 8 (Review) — for plan-coverage and evidence-grounding checks.
- Stage 9 (Reconstruction) — to read `block_index` if the patch contract is extended.

The plan does NOT mutate the IR (Stage 1 baseline forbids it), the scaffold (Stage 3 baseline forbids it), or the existing `WritingSpec` shape beyond additive fields.

### GlobalPlan must exist BEFORE Stage 5

Stage 5 prompt construction is the last point at which planning information can influence what the LLM sees. Once the prompt is built, Stage 6 transport is byte-frozen (S6-I7); inserting plan content after that point either breaks the baseline or fails to reach the model. Concretely:

- T6 (Global Content Plan) must run before any `LLM_GENERATE` unit enters `stream_draft`.
- The plan must be addressable per block_id at the moment Stage 5 builds the prompt for that block.
- Sibling differentiation by plan-topic (rather than by storyboard `sibling_index`) requires plan presence at prompt-build time.

The plan is therefore a *pre-generation artifact*, akin to the scaffold and the brief — not a per-prompt enrichment.

### Stage 6 must remain untouched

The four documented Stage-6 limitations (no timeout, no structured-output enforcement on stream, no retry, no temperature override) are intentional non-features pinned by S6-I1 through S6-I8. v2 work must not:

- Add planning-aware branching inside `_llm.stream`.
- Route different `category` blocks (`direct_fill`, `evidence_fill`, `llm_generate`) to different transport paths — the current "one stream call per `LLM_GENERATE` block" contract holds for v2's `evidence_fill` and `llm_generate` alike. `direct_fill` and `author_manual` continue to bypass Stage 6.
- Inject per-block evidence at chunk-streaming time.

The sole correct seam for plan integration is **Stage 5's prompt-block argument list** (additive `plan_block` parameter on `build_draft_prompt`). Stage 6 receives the resulting `messages` byte-equal to Stage 5's return value, exactly as today.
