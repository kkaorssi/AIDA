# AIDA — LLM-Based Partial Document Editing for HWP/HWPX

AIDA (AI Document Assistant) is a system for natural-language-driven **partial**
editing and automated drafting of Korean HWP/HWPX documents — most notably
government/corporate business-plan (사업계획서) forms. A semantic Intermediate
Representation (IR) sits between the raw document format and the LLM, so the
model never touches HWPX XML directly and only the targeted content is
regenerated, never the whole document.

---

## Why this exists

Feeding an entire HWPX file to an LLM and asking it to "fill in the form" throws
away everything that makes the format usable afterward: paragraph styles,
table layout, run-level character properties, outline numbering. It also
forces a full-document rewrite for a one-field edit, which is both wasteful
and unsafe — a single bad generation can corrupt structure the user never
asked to change.

AIDA instead converts the document into a two-layer IR once, classifies every
unit's semantic role, and generates or edits **one unit at a time** against a
bounded context. The original XML structure is preserved and only the
targeted `unit_id` is patched back in.

## Invariants

Non-negotiable across the whole system:

1. **Separation of format and processing** — raw HWPX is never passed to the LLM.
2. **Meaning-unit processing** — documents are split into semantic units before processing.
3. **Partial edit approach** — only the targeted unit is modified; no full-document regeneration.
4. **Context-based processing** — relevant context is retrieved and given alongside the edit target.
5. **Document structure preservation** — original formatting, layout, and styles are maintained.
6. **Deterministic fill first** — code-level direct fill is preferred over LLM generation whenever structured data suffices.
7. **Template fidelity** — the form's structural contract (sections, tables, markers, separators) is never broken by generation.

## Pipeline architecture

A 9-layer pipeline, each with an explicit input/output contract. Layers 1–4
run once per document/project pair; layers 5–9 run per draftable slot.

```
L1  Template Analysis      HWPX → IR → slot_class + Template Scaffold (zones, sections, guidance)
L2  Project Understanding  background_text → ProjectBrief (identity, offering, tech, keywords)
L3  Writing Spec           Scaffold + Brief → fill_mode per unit (direct_fill / template_fill / llm_generate / author_manual / skip)
L4  Section Planning       Sibling differentiation, year scoping, anti-repetition roles
L5  Deterministic Fill     Direct/template values written without any LLM call
L6  Controlled Generation  LLM call scoped to one slot, with brief + role + hard constraints
L7  Content Normalization  Strip leaked markers/numbering, fix multi-line shape
L8  Validation & Review    Heading contract, contamination, sibling/cross-zone repetition, length limits
L9  Reconstruction         Patch → HWPX XML write via a document-engine adapter, styles preserved
```

See [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) for the full design,
per-layer module map, and the [v2 global-planning direction](docs/ARCHITECTURE_V2_GLOBAL_PLANNING.md)
that extends this with a block-level content plan.

## Key features

- **HWPX ↔ IR conversion** with a semantic layer (LLM-visible) and a structural layer (styles, prefixes, writable fields) kept separate.
- **7-class slot classification** (`short_value_field`, `heading_field`, `detail_slot`, `keyword_slot`, `instruction_or_example`, `checklist_or_meta`, `non_fill_target`) computed once at upload.
- **Template Scaffold** — reusable per-form structural spec (zone map, section hierarchy, table cell roles, `※`-guidance index) independent of any project.
- **5-mode Writing Spec** routing every slot to the cheapest correct fill strategy before any LLM call happens.
- **Section storyboard** for sibling differentiation and year-scoped content, reducing repetition across `(가)/(나)` and multi-year sections.
- **Document-engine seam** (`Patch` / `DocumentEngine` protocol / `HwpxEngineAdapter`) — the drafting pipeline talks to an engine-agnostic patch contract, not the HWPX engine directly.
- **Manual-authoring fallback** — unguided long-form slots (e.g. SWOT bodies) surface with the form's own `※` guidance and a skeleton instead of forcing free LLM prose.
- **Streaming draft/edit UI** — SSE-based per-unit progress, HTML preview + diff review, multi-patch approval.
- **Real-document validation harness** (`scripts/validate_draft.py`) — a 9-check pre-generation scorecard plus post-generation quality checks, classified by pipeline layer.

## Tech stack

| Category | Choice |
|---|---|
| Language | Python 3.11 |
| Web framework | FastAPI + SSE streaming |
| IR format | JSON |
| Vector store | ChromaDB (embedded) |
| LLM (on-premises) | Qwen2.5-7B-Instruct via vLLM (A100) |
| LLM (optional) | OpenAI / Anthropic, behind a common `LLMClient` interface |
| Package manager | Poetry |
| Container | Docker + Compose |

## Project layout

```
src/
  ir/            IR schema + HWPX → IR converter                  (L1)
  pipeline/      slot classifier, brief, writing spec, section     (L1-L8)
                 planner, prompt builder, normalizer, review, editor
  planning/      v2 global-plan / content-plan schema + builder
  doc_engine/    DocumentEngine protocol + HWPX / memory / rhwp adapters
  hwpx_engine/   low-level HWPX ZIP/XML manipulation                (L9)
  hwpx_tools/    HWPX inspection / bridge spike scripts
  llm/           LLMClient abstraction (vLLM / OpenAI / Anthropic) + router
  retrieval/     ChromaDB-backed context retrieval
  reconstruction/ patch application entry points
  api/           FastAPI routes, request/response models
scripts/         validate_draft.py, debug_pipeline_stage.py
tests/           pytest suite (1259 tests) + per-stage baseline suites
static/          browser UI (upload, section tree, draft/edit review)
docs/            architecture, per-stage baselines, roadmap, validation protocol
```

## Getting started

```bash
poetry install          # or: pip install -r requirements exported from poetry.lock
docker compose up       # app on :18080, source-mounted with --reload
```

Environment (`.env`): LLM backend selection (`LLM_BACKEND`, `PLAN_LLM_BACKEND`),
`VLLM_BASE_URL` / `VLLM_MODEL_NAME` for the on-premises model, plus API keys
if routing any step to OpenAI/Anthropic.

### Validation (required before reporting draft-quality work as done)

```bash
pytest tests/ -m "not e2e"                     # 1259 tests
ruff check src/ tests/
python scripts/validate_draft.py --pre-only    # 9/9 pre-gen checks, no LLM, <2s

# with a running vLLM backend:
VLLM_BASE_URL=http://localhost:18081/v1 \
VLLM_MODEL_NAME=/path/to/Qwen2.5-7B-Instruct \
python scripts/validate_draft.py --max-units 30
```

See [`docs/VALIDATION_PROTOCOL.md`](docs/VALIDATION_PROTOCOL.md) for the full
acceptance scorecard and failure-classification discipline.

## Documentation

| Document | Purpose |
|---|---|
| [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) | Canonical system design — layers, invariants, module map, patch contract |
| [`docs/ARCHITECTURE_V2_GLOBAL_PLANNING.md`](docs/ARCHITECTURE_V2_GLOBAL_PLANNING.md) | Forward-looking design: template → requirements → RAG → strategy → global content plan |
| [`docs/ROADMAP.md`](docs/ROADMAP.md) | Phased plan, completed stages, deferred items |
| [`docs/SESSION_SNAPSHOT.md`](docs/SESSION_SNAPSHOT.md) | Current in-progress/blocked status |
| [`docs/VALIDATION_PROTOCOL.md`](docs/VALIDATION_PROTOCOL.md) | Real-document validation protocol and scorecard |
| [`docs/portfolio_summary.md`](docs/portfolio_summary.md) | Project summary — background, features, impact, design tradeoffs |
| `docs/STAGE{1-9}_*_BASELINE.md` | Per-layer regression baseline: invariants, forbidden fixes, grep checks |

## Current status

Phases 1 → 6-A complete, plus the v2 block-index generation/reconstruction
steps. All nine pipeline layers (L1–L9) are implemented end-to-end; the
document-engine seam, manual-authoring track, and HTML preview/diff review
surface are shipped. See `docs/SESSION_SNAPSHOT.md` for the live status
block and `docs/ROADMAP.md` for intentionally deferred work.
