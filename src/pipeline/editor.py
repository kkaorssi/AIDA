"""DocumentEditor — core edit pipeline connecting IR, retrieval, and LLM layers.

Workflow for edit():
  1. Retrieve top-5 relevant IR units from ChromaDB + document summary
  2. Run AnalyseStep (LLM 1): identify what needs to change and why
  3. Run EditStep (LLM 2): generate EditPatch with validation + auto-retry
  4. Return EditResult

stream_edit() follows the same retrieval + analysis path (LLM 1 blocking), then
streams LLM 2 tokens directly for SSE delivery.  Validation happens client-side
on the accumulated full response.
"""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from typing import Iterator

from src.ir.converter import HwpxToIR
from src.ir.utils import get_parent_heading_id
from src.llm.base import LLMClient
from src.llm.router import ModelRouter
from src.pipeline.agent import DocumentInvariants, MultiEditResult, StepInput
from src.pipeline.invariants import InvariantExtractor
from src.pipeline.models import EditPatch, EditResult
from src.pipeline.patch_contract import Patch, patch_from_edit_patch
from src.pipeline.context_assembly import (
    assemble_slot_context,
    build_context_assets,
)
from src.pipeline.content_normalizer import normalize_draft_value
from src.pipeline.debug_export import make_exporter
from src.pipeline.draft_review import review_draft_output, validate_v2_review
from src.pipeline.project_brief import extract_project_brief
from src.pipeline.prompt_builder import (
    build_draft_prompt,
    build_edit_prompt,
    format_already_covered_block,
    format_guidance_block,
    format_v2_plan_block,
)
from src.pipeline.section_planner import build_section_storyboard, format_section_role_block
from src.pipeline.slot_classifier import (
    DRAFTABLE_CLASSES,
    classify_unit,
)
from src.pipeline.section_skeletons import select_skeleton
from src.pipeline.writing_spec import (
    AUTHOR_MANUAL,
    DIRECT_FILL,
    LLM_GENERATE,
    SKIP,
    TEMPLATE_FILL,
    WritingSpec,
    _plan_sub_blocks,
    build_writing_spec,
)
from src.pipeline.steps import FIELD_MAP, AnalyseStep, EditStep
from src.pipeline.validator import validate_semantic
from src.retrieval.store import IRVectorStore

_log = logging.getLogger(__name__)

N_CONTEXT_UNITS = 5

# Matches a leading number + Korean noun phrase before an object particle or action verb.
# Used to extract a section reference from the user request for retrieval.
# Example: "4 오픈소스 생태계 기여도 항목을 읽고 ..." → "4 오픈소스 생태계 기여도"
_SECTION_REF_RE = re.compile(
    r"^(\d[\d\s\-\.]*[가-힣][가-힣\w\s]{2,60}?)"
    r"(?=\s*(?:항목|부분|단락|내용|섹션)?\s*(?:을|를))"
)


def _collection_name_from_path(hwpx_path: str) -> str:
    """Derive a stable collection name from an HWPX file path."""
    return Path(hwpx_path).stem


def _parse_patch(raw: str) -> EditPatch:
    """Parse the LLM JSON response into an EditPatch.

    Raises:
        ValueError: if the response is not valid JSON or is missing required fields.
    """
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as e:
        raise ValueError(f"LLM response is not valid JSON: {e}\nResponse: {raw!r}") from e

    required = ("unit_id", "field", "value", "reasoning")
    missing = [k for k in required if k not in data]
    if missing:
        raise ValueError(f"LLM response missing fields: {missing}")

    return EditPatch(
        unit_id=str(data["unit_id"]),
        field=str(data["field"]),
        value=str(data["value"]),
        reasoning=str(data["reasoning"]),
    )


def _build_draft_trace(
    edit_patch: EditPatch,
    unit: dict,
    spec: WritingSpec,
) -> Patch:
    """Build a traceable Patch for v2 audit purposes.

    Wraps ``patch_from_edit_patch`` with v2 traceability kwargs from the
    active ``WritingSpec``.  The resulting Patch carries a fully-populated
    :class:`~src.pipeline.patch_contract.PatchSource` including v2 fields.
    It is **not** passed to the engine adapter or used for HWPX reconstruction.

    When ``spec`` has no v2 metadata (all ``v2_*`` fields are ``None``),
    ``Patch.source.v2_*`` fields are also ``None``.
    """
    return patch_from_edit_patch(
        edit_patch,
        unit,
        fill_mode=spec.fill_mode,
        brief_bucket=spec.brief_bucket,
        template_source=spec.template_source,
        v2_requirement_id=spec.v2_requirement_id,
        v2_block_id=spec.v2_block_id,
        v2_category=spec.v2_category,
    )


def _attach_v2_source_to_patch_dict(
    patch_dict: dict,
    edit_patch: EditPatch,
    unit: dict,
    spec: WritingSpec,
) -> None:
    """Attach ``v2_source`` traceability to *patch_dict* in-place.

    When the active ``WritingSpec`` has any v2 metadata (``v2_block_id``,
    ``v2_requirement_id``, or ``v2_category`` is not ``None``), builds a
    trace :class:`~src.pipeline.patch_contract.Patch` via
    :func:`_build_draft_trace` and writes its v2 source fields into
    ``patch_dict["v2_source"]``.

    When no v2 metadata is present, *patch_dict* is left exactly as
    received — the ``"v2_source"`` key is **not** added and no empty
    object is inserted.  Existing consumers (browser UI, approve endpoint,
    reconstructor) are unaffected because:

    * The browser reads only ``patch.unit_id / .field / .value / .reasoning``.
    * ``MultiApproveRequest`` parses ``EditPatch`` fields; extra keys are ignored.
    * The reconstructor creates its own ``Patch`` from the ``EditPatch`` and
      never reads ``patch_dict``.  ``PatchSource.v2_*`` on the reconstruction
      Patch remain ``None`` in the live approve path (WritingSpec is not
      present at reconstruction time — full reconstruction traceability is
      deferred).
    """
    if (
        spec.v2_block_id is None
        and spec.v2_requirement_id is None
        and spec.v2_category is None
    ):
        return  # no v2 metadata — leave patch_dict unchanged
    _tp = _build_draft_trace(edit_patch, unit, spec)
    patch_dict["v2_source"] = {
        "requirement_id": _tp.source.v2_requirement_id,
        "block_id": _tp.source.v2_block_id,
        "category": _tp.source.v2_category,
        "fill_mode": _tp.source.fill_mode,
    }
    _log.debug(
        "v2 patch trace [%s]: req=%s block=%s cat=%s",
        _tp.patch_id,
        _tp.source.v2_requirement_id,
        _tp.source.v2_block_id,
        _tp.source.v2_category,
    )


def _get_original_content(unit: dict) -> str:
    """Extract the current editable content from an IR unit."""
    utype = unit.get("$type", "")
    if utype == "paragraph":
        return unit.get("text", "")
    if utype == "heading":
        return unit.get("title", "")
    if utype in ("table_cell",):
        return unit.get("text", "")
    if utype == "document":
        return unit.get("summary", "")
    return unit.get("embedding_text", "")


def _get_parent_heading_id(target_unit: dict, ir: dict) -> str | None:
    """Return the id of the nearest preceding heading in *ir* before *target_unit*.

    For table_cell units (which carry no ``position`` field) the lookup is
    redirected through the parent table, which does have a position.
    """
    top_level = ir.get("units", [])
    if target_unit.get("$type") == "table_cell":
        table_id = target_unit.get("table_id")
        parent_table = next((u for u in top_level if u.get("id") == table_id), None)
        if parent_table is None:
            return None
        return get_parent_heading_id(parent_table, top_level)
    return get_parent_heading_id(target_unit, top_level)


def _parent_heading_chain_titles(ir: dict, heading_id: str | None) -> tuple[str, ...]:
    """Return the ancestor chain of heading titles leading to *heading_id*.

    Walks all headings at or before *heading_id* in document order and keeps
    the strictly-ascending-depth ancestor chain.  Returns titles from the
    outermost ancestor down to (but not including) the heading itself.

    Used by skeleton selection to recover section-type keywords from deeper
    ancestors when the nearest parent heading is a plain ordinal like "(가)".
    """
    if not heading_id:
        return ()
    units = ir.get("units", [])
    target: dict | None = None
    for u in units:
        if u.get("$type") == "heading" and u.get("id") == heading_id:
            target = u
            break
    if target is None:
        return ()
    target_pos = float(target.get("position", 0))

    chain: list[tuple[int, str, str]] = []
    ordered = sorted(
        (u for u in units if u.get("$type") == "heading"),
        key=lambda u: float(u.get("position", 0)),
    )
    for u in ordered:
        if float(u.get("position", 0)) >= target_pos:
            break
        depth = int(u.get("depth", 0))
        chain = [c for c in chain if c[0] < depth]
        chain.append((depth, u.get("id", ""), u.get("title", "") or ""))
    return tuple(title for _, _, title in chain if title)


# Structural marker characters used for leading-marker stripping in post-processing.
_MARKER_CHARS = set("-○●·")


def _clean_draft_value(value: str, unit: dict) -> str:
    """Post-process LLM-generated draft value to prevent structural conflicts.

    1. Strip leading marker characters that would duplicate the preserved prefix.
    2. Strip leading heading numbering that reconstruction prepends.
    3. For marker-prefix units, collapse multi-line output to the first entry.
    """
    utype = unit.get("$type", "")
    preserved = unit.get("preserved", {})
    prefix = (preserved.get("prefix") or "").strip()

    if prefix:
        cleaned = value.lstrip()
        while cleaned and cleaned[0] in _MARKER_CHARS:
            cleaned = cleaned[1:].lstrip()
        value = cleaned

    if utype == "heading":
        numbering = (unit.get("numbering") or "").strip()
        if numbering:
            stripped = value.lstrip()
            if stripped.startswith(numbering):
                value = stripped[len(numbering):].lstrip()

    if prefix and "\n" in value:
        lines = [ln.strip() for ln in value.split("\n") if ln.strip()]
        cleaned_lines: list[str] = []
        for line in lines:
            cl = line
            while cl and cl[0] in _MARKER_CHARS:
                cl = cl[1:].lstrip()
            if cl:
                cleaned_lines.append(cl)
        value = cleaned_lines[0] if cleaned_lines else value.split("\n")[0].strip()

    return value.strip()


def _is_draftable(unit: dict) -> bool:
    """Return True if *unit* is a blank field that the draft pipeline should fill.

    Reads the pre-computed ``slot_class`` set by ``classify_ir_units()`` at
    upload time.  Falls back to on-the-fly classification if the key is
    missing (e.g. in tests with hand-built unit dicts).
    """
    sc = unit.get("slot_class")
    if sc is None:
        sc = classify_unit(unit)
    return sc in DRAFTABLE_CLASSES


def _collect_draft_units(top_level_units: list[dict]) -> list[dict]:
    """Return draftable units in document order.

    Only units with empty content are returned — the draft pipeline fills
    blank form fields.  Table cells are unnested from their parent table units
    and interleaved at the table's document position.

    Ordering within a table follows row-major order (row 0 col 0, row 0 col 1,
    row 1 col 0, …).
    """
    result: list[tuple[float, dict]] = []
    for u in top_level_units:
        utype = u.get("$type")
        if utype in ("paragraph", "heading"):
            if _is_draftable(u):
                result.append((float(u.get("position", 0)), u))
        elif utype == "table":
            tbl_pos = float(u.get("position", 0))
            for cell in u.get("cells", []):
                if _is_draftable(cell):
                    row, col = cell.get("row", 0), cell.get("col", 0)
                    # Fractional offset keeps cells ordered within the table slot
                    # without colliding with adjacent top-level unit positions.
                    result.append((tbl_pos + (row * 1000 + col + 1) * 1e-7, cell))
    return [u for _, u in sorted(result, key=lambda x: x[0])]


def _find_unit_in_ir(ir: dict, unit_id: str) -> dict | None:
    """Find a unit dict in the IR by id (including table cells)."""
    for unit in ir.get("units", []):
        if unit["id"] == unit_id:
            return unit
        if unit["$type"] == "table":
            for cell in unit.get("cells", []):
                if cell["id"] == unit_id:
                    return cell
    return None


class DocumentEditor:
    """Orchestrates the full HWPX edit pipeline.

    Args:
        llm_client:   Configured LLMClient backend.
        vector_store: Configured IRVectorStore instance.
    """

    def __init__(
        self,
        llm_client: LLMClient | None = None,
        vector_store: IRVectorStore | None = None,
        *,
        router: ModelRouter | None = None,
    ) -> None:
        """Initialise the editor with either a ModelRouter or a bare LLMClient.

        Args:
            llm_client:   Bare LLMClient for backwards compatibility.  When
                          provided without *router*, it is wrapped in a
                          ModelRouter so both "plan" and "generate" tasks use
                          the same client.
            vector_store: Configured IRVectorStore instance.
            router:       ModelRouter that can route "plan" and "generate"
                          tasks to different backends.  Takes precedence over
                          llm_client when both are supplied.

        Raises:
            ValueError: If neither router nor llm_client is provided.
        """
        if router is not None:
            self._router = router
        elif llm_client is not None:
            self._router = ModelRouter(llm_client)
        else:
            raise ValueError("Either 'router' or 'llm_client' must be provided.")

        # self._llm = generate client — used directly by streaming helpers and
        # EditStep; kept as a shorthand so streaming code stays readable.
        self._llm = self._router.for_task("generate")
        self._store = vector_store
        self._ir_cache: dict[str, dict] = {}                      # collection_name → IR dict
        self._invariants_cache: dict[str, DocumentInvariants] = {}  # collection_name → invariants
        self._scaffold_cache: dict[str, object] = {}               # collection_name → TemplateScaffold

    # ------------------------------------------------------------------
    # Document loading
    # ------------------------------------------------------------------

    def load_document(self, hwpx_path: str) -> str:
        """Convert HWPX to IR and ingest all units into the vector store.

        Args:
            hwpx_path: Path to the .hwpx file.

        Returns:
            collection_name used to address this document in subsequent calls.
        """
        ir = HwpxToIR().convert(hwpx_path)
        collection_name = _collection_name_from_path(hwpx_path)
        self._store.ingest(ir, collection_name)
        self._ir_cache[collection_name] = ir
        self._invariants_cache[collection_name] = InvariantExtractor.extract(ir, collection_name)
        self._scaffold_cache[collection_name] = InvariantExtractor.extract_scaffold(ir)
        return collection_name

    def get_ir(self, collection_name: str) -> dict:
        """Return cached IR dict for collection_name. Raises KeyError if not loaded."""
        return self._ir_cache[collection_name]

    def get_invariants(self, collection_name: str) -> DocumentInvariants | None:
        """Return cached DocumentInvariants for collection_name, or None if not cached."""
        return self._invariants_cache.get(collection_name)

    def get_scaffold(self, collection_name: str):
        """Return cached TemplateScaffold for collection_name, or None."""
        return self._scaffold_cache.get(collection_name)

    # ------------------------------------------------------------------
    # Edit pipeline
    # ------------------------------------------------------------------

    def edit(self, collection_name: str, request: str) -> EditResult:
        """Run the full 2-step edit pipeline with validation and auto-retry.

        Step 1 (AnalyseStep): LLM identifies what needs to change and why.
        Step 2 (EditStep):    LLM generates the EditPatch; validated with retry.

        Args:
            collection_name: From load_document().
            request:         Natural-language edit instruction from the user.

        Returns:
            EditResult with patch, before/after content, validity flag, and retry count.
        """
        ir = self._ir_cache.get(collection_name)
        invariants = self.get_invariants(collection_name)
        context_units, doc_summary, target_unit = self._retrieve(collection_name, request, ir)
        before = _get_original_content(target_unit) if target_unit else ""

        step_input = StepInput(
            user_request=request,
            target_unit=target_unit or {},
            context_units=context_units,
            document_summary=doc_summary,
            extra={"invariants": invariants},
        )

        analyse_out = AnalyseStep(self._router.for_task("plan")).run(step_input)

        edit_input = StepInput(
            user_request=request,
            target_unit=target_unit or {},
            context_units=context_units,
            document_summary=doc_summary,
            extra={
                "reasoning": analyse_out.reasoning,
                "edit_instruction": analyse_out.extra.get("edit_instruction", ""),
                "section_plan": analyse_out.extra.get("section_plan"),
                "ir": ir,
            },
        )
        edit_out = EditStep(self._llm).run(edit_input)

        after = edit_out.patch.value if edit_out.patch else ""
        return EditResult(
            patch=edit_out.patch,
            before=before,
            after=after,
            valid=edit_out.valid,
            retry_count=edit_out.extra.get("retry_count", 0),
            error=edit_out.error,
        )

    def multi_edit(self, collection_name: str, request: str) -> MultiEditResult:
        """Run the 2-step edit pipeline over all editable units in the target section.

        Iterates every paragraph and table_cell unit returned by _retrieve().
        For each unit, AnalyseStep determines whether a change is needed
        (no_change=True skips the unit).  EditStep is run only on units that need
        changes.  All valid patches are collected and returned together.

        Args:
            collection_name: From load_document().
            request:         Natural-language edit instruction from the user.

        Returns:
            MultiEditResult with one StepOutput per edited unit and the document summary.
        """
        ir = self._ir_cache.get(collection_name)
        invariants = self.get_invariants(collection_name)
        context_units, doc_summary, target_unit = self._retrieve(collection_name, request, ir)

        editable_units = [
            u for u in context_units
            if u.get("$type") in ("paragraph", "table_cell")
        ]
        if not editable_units and target_unit is not None:
            editable_units = [target_unit]

        patches = []
        for unit in editable_units:
            step_input = StepInput(
                user_request=request,
                target_unit=unit,
                context_units=context_units,
                document_summary=doc_summary,
                extra={"invariants": invariants},
            )
            analyse_out = AnalyseStep(self._router.for_task("plan")).run(step_input)

            if analyse_out.extra.get("no_change", False):
                continue

            edit_input = StepInput(
                user_request=request,
                target_unit=unit,
                context_units=context_units,
                document_summary=doc_summary,
                extra={
                    "reasoning": analyse_out.reasoning,
                    "edit_instruction": analyse_out.extra.get("edit_instruction", ""),
                    "section_plan": analyse_out.extra.get("section_plan"),
                    "ir": ir,
                },
            )
            edit_out = EditStep(self._llm).run(edit_input)
            patches.append(edit_out)

        return MultiEditResult(patches=patches, summary=doc_summary)

    def stream_multi_edit(self, collection_name: str, request: str) -> Iterator[dict]:
        """Stream multi-unit edits as SSE event dicts.

        Runs AnalyseStep synchronously per unit (no_change units are silently
        skipped), then streams EditStep LLM tokens for each unit that needs a change.

        Yields dicts with optional ``event`` key and required ``data`` key, suitable
        for direct forwarding to sse_starlette.

        Event sequence per edited unit::

            {"event": "unit_start", "data": '{"unit_id": "...", "unit_index": N, "total": M}'}
            {"data": "<token>"}  ...one or more token chunks...
            {"event": "unit_done", "data": '{"patch": {...}, "before": "...", "after": "..."}'}

        Final event after all units::

            {"event": "all_done", "data": '{"patches": [...], "total_edited": N}'}

        Args:
            collection_name: From load_document().
            request:         Natural-language edit instruction.

        Yields:
            SSE event dicts.
        """
        ir = self._ir_cache.get(collection_name)
        invariants = self.get_invariants(collection_name)
        context_units, doc_summary, target_unit = self._retrieve(collection_name, request, ir)

        editable_units = [
            u for u in context_units
            if u.get("$type") in ("paragraph", "table_cell")
        ]
        if not editable_units and target_unit is not None:
            editable_units = [target_unit]

        total = len(editable_units)
        all_patch_dicts: list[dict] = []
        unit_index = 0

        for unit in editable_units:
            step_input = StepInput(
                user_request=request,
                target_unit=unit,
                context_units=context_units,
                document_summary=doc_summary,
                extra={"invariants": invariants},
            )
            analyse_out = AnalyseStep(self._router.for_task("plan")).run(step_input)

            if analyse_out.extra.get("no_change", False):
                continue

            yield {
                "event": "unit_start",
                "data": json.dumps({
                    "unit_id": unit.get("id"),
                    "unit_index": unit_index,
                    "total": total,
                }),
            }
            unit_index += 1

            messages = build_edit_prompt(
                request,
                unit,
                context_units,
                doc_summary,
                reasoning=analyse_out.reasoning,
                edit_instruction=analyse_out.extra.get("edit_instruction", ""),
                section_plan=analyse_out.extra.get("section_plan"),
            )

            chunks: list[str] = []
            for chunk in self._llm.stream(messages):
                chunks.append(chunk)
                yield {"data": chunk}

            full_text = "".join(chunks)
            before = _get_original_content(unit)
            section_plan = analyse_out.extra.get("section_plan")

            try:
                patch_data = json.loads(full_text)
                patch = EditPatch(
                    unit_id=unit.get("id", ""),
                    field=FIELD_MAP.get(unit.get("$type", ""), "text"),
                    value=str(patch_data.get("value", "")),
                    reasoning=str(patch_data.get("reasoning", "")),
                )
                valid_sem, sem_error = validate_semantic(patch.value, unit, section_plan)
                patch_dict = {
                    "unit_id": patch.unit_id,
                    "field": patch.field,
                    "value": patch.value,
                    "reasoning": patch.reasoning,
                }
                if valid_sem:
                    all_patch_dicts.append(patch_dict)
                    unit_done_data = json.dumps({
                        "valid": True,
                        "patch": patch_dict,
                        "before": before,
                        "after": patch.value,
                        "reasoning": patch.reasoning,
                        "error": None,
                    })
                else:
                    unit_done_data = json.dumps({
                        "valid": False,
                        "patch": None,
                        "before": before,
                        "after": "",
                        "reasoning": patch.reasoning,
                        "error": sem_error,
                    })
            except Exception:
                unit_done_data = json.dumps({
                    "valid": False,
                    "patch": None,
                    "before": before,
                    "after": "",
                    "reasoning": "",
                    "error": "patch parse failed",
                })

            yield {"event": "unit_done", "data": unit_done_data}

        yield {
            "event": "all_done",
            "data": json.dumps({
                "patches": all_patch_dicts,
                "total_edited": len(all_patch_dicts),
            }),
        }

    def stream_draft(
        self,
        collection_name: str,
        background_text: str,
        *,
        content_plan: dict | None = None,
    ) -> Iterator[dict]:
        """Stream draft generation for all editable units in document order.

        Iterates every paragraph, heading, and table_cell unit in the IR.
        Table cells are unnested from their parent table units so that blank-form
        documents — which store fillable content in table cells rather than
        paragraphs — are fully processed.  No AnalyseStep is run — the LLM
        writes directly from the background text and section context.

        SSE event sequence per unit::

            {"event": "unit_start", "data": '{"unit_id": "...", "unit_index": N, "total": M}'}
            {"data": "<token>"}  ...one or more token chunks...
            {"event": "unit_done", "data": '{"patch": {...}, "before": "...", "after": "..."}'}

        Final event after all units::

            {"event": "all_done", "data": '{"patches": [...], "total_edited": N}'}

        Args:
            collection_name: From load_document().
            background_text: User-provided project/company background information.
            content_plan:    Optional v2 ContentPlan dict.  When provided (and
                             validated by the router), forwarded to
                             ``build_writing_spec()`` so matching blocks can
                             populate ``WritingSpec.v2_*`` fields, which in turn
                             drive ``format_v2_plan_block()`` and the Step 2
                             ``patch_dict["v2_source"]`` traceability.  When
                             ``None`` (default), all v2 fields remain ``None``
                             and output is byte-identical to v1.

        Yields:
            SSE event dicts.
        """
        ir = self._ir_cache.get(collection_name)
        if ir is None:
            return

        # Debug export (no-op unless AIDA_DEBUG_EXPORT is set).
        dbg = make_exporter(collection_name)
        dbg.dump_input(
            collection_name=collection_name,
            background_text=background_text,
            source_file=ir.get("source_file", ""),
            content_plan=content_plan,
        )
        dbg.dump_ir(ir)
        dbg.dump_classification(ir)
        dbg.dump_scaffold(self._scaffold_cache.get(collection_name))

        doc_summary = self._store.get_document_summary(collection_name)

        # Stage B: extract project brief once before the per-slot loop.
        brief = extract_project_brief(background_text)
        assets = build_context_assets(brief, doc_summary, background_text, ir)

        # Collect all editable units: paragraphs, headings, and table cells
        # (unnested from their parent table units).  _collect_draft_units()
        # preserves document order and retains empty cells for blank forms.
        editable_units = _collect_draft_units(ir.get("units", []))

        # Stage H extension: collect non-draftable summary-table cells that
        # the WritingSpec can upgrade to template_fill (e.g. keyword cells).
        scaffold = self._scaffold_cache.get(collection_name)
        if scaffold:
            existing_ids = {u.get("id") for u in editable_units}
            for u in ir.get("units", []):
                if u.get("$type") != "table":
                    continue
                ts = scaffold.get_table(u.get("id", ""))
                if not ts or ts.table_type != "summary_table":
                    continue
                for cell in u.get("cells", []):
                    cid = cell.get("id", "")
                    if cid in existing_ids:
                        continue
                    if cell.get("slot_class") != "non_fill_target":
                        continue
                    ctx = assemble_slot_context(cell, assets)
                    spec = build_writing_spec(cell, ctx, scaffold, brief, content_plan=content_plan)
                    if spec.fill_mode == TEMPLATE_FILL:
                        editable_units.append(cell)
                        existing_ids.add(cid)
            editable_units.sort(
                key=lambda u: float(u.get("position", 0))
                if u.get("$type") != "table_cell"
                else 0,
            )

        # Stage D: build section storyboard once for sibling differentiation.
        storyboard = build_section_storyboard(editable_units, ir)

        # v2 Step 3A: expand table-cell units that have explicit block_index
        # entries in the content_plan into separate virtual unit copies — one
        # per planned sub-block.  Whole-cell (block_index=None) and plan-absent
        # cells are unaffected.  The original cell dict is never mutated.
        if content_plan is not None:
            _expanded: list[dict] = []
            for _u in editable_units:
                if _u.get("$type") == "table_cell":
                    _sub = _plan_sub_blocks(content_plan, _u["id"])
                    if _sub:
                        for _bi in _sub:
                            _expanded.append({**_u, "block_index": _bi})
                        continue
                _expanded.append(_u)
            editable_units = _expanded

        total = len(editable_units)
        all_patch_dicts: list[dict] = []
        unit_index = 0
        # Stage F: track accepted values per parent heading for repetition detection.
        accepted_by_parent: dict[str, list[str]] = {}
        # Stage K: track accepted values per zone for cross-section repetition.
        accepted_by_zone: dict[str, list[str]] = {}

        # Debug finalize must run even when the generator is torn down
        # (GeneratorExit on client disconnect, LLM stall, mid-stream error).
        # Without this try/finally, stages 06–09 + index.md never appear on
        # disk if anything inside the loop aborts.  Inner try/except keeps
        # debug failures from masking a real production exception.
        try:
         for unit in editable_units:
            # Section-range context: units under the same parent heading.
            context_units: list[dict] = []
            parent_heading_title = ""
            heading_id = _get_parent_heading_id(unit, ir)
            if heading_id is not None:
                try:
                    context_units = self._store.get_units_by_section(
                        collection_name, heading_id
                    )
                except Exception:
                    pass
                heading_unit = _find_unit_in_ir(ir, heading_id)
                if heading_unit:
                    parent_heading_title = heading_unit.get("title", "")

            # For table cells, inject the parent table into context_units so
            # prompt builder can still see sibling cell labels if needed.
            if unit.get("$type") == "table_cell":
                table_id = unit.get("table_id", "")
                parent_table = next(
                    (u for u in ir.get("units", []) if u.get("id") == table_id),
                    None,
                )
                if parent_table is not None:
                    ids_present = {u.get("id") for u in context_units}
                    if table_id not in ids_present:
                        context_units = [parent_table] + context_units

            # Stage B.5 + D: assemble per-slot context with storyboard role.
            unit_role = storyboard.get(unit.get("id", ""))
            slot_ctx = assemble_slot_context(
                unit,
                assets,
                context_units=context_units,
                parent_heading_title=parent_heading_title,
                section_role=unit_role,
            )
            field_type = slot_ctx.field_type

            # Stage H: build writing spec — decides fill mode with scaffold awareness.
            scaffold = self._scaffold_cache.get(collection_name)
            spec = build_writing_spec(
                unit, slot_ctx, scaffold, brief,
                heading_id=heading_id or "",
                content_plan=content_plan,
            )
            field_type = spec.field_type
            dbg.dump_writing_spec(unit, spec)

            before = _get_original_content(unit)

            yield {
                "event": "unit_start",
                "data": json.dumps({
                    "unit_id": unit.get("id"),
                    "unit_index": unit_index,
                    "total": total,
                }),
            }
            unit_index += 1

            # ── Skip: emit skip event, no LLM call ──
            if spec.fill_mode == SKIP:
                unit_done_data = json.dumps({
                    "valid": False,
                    "skipped": True,
                    "patch": None,
                    "before": before,
                    "after": "",
                    "reasoning": spec.skip_reason,
                    "error": None,
                    "fill_mode": SKIP,
                    "guidance": list(spec.guidance_notes),
                })
                yield {"event": "unit_done", "data": unit_done_data}
                continue

            # ── Author manual (Phase 4 beta cut + Phase 5-A skeleton) ──
            if spec.fill_mode == AUTHOR_MANUAL:
                chain_titles = _parent_heading_chain_titles(ir, heading_id)
                skeleton = select_skeleton(
                    table_type=spec.table_type,
                    cell_row=unit.get("row", 0),
                    cell_col=unit.get("col", 0),
                    role=(unit_role.role if unit_role else ""),
                    parent_heading_title=parent_heading_title,
                    parent_chain_titles=chain_titles,
                    guidance_notes=spec.guidance_notes,
                )
                unit_done_data = json.dumps({
                    "valid": False,
                    "manual": True,
                    "patch": None,
                    "before": before,
                    "after": "",
                    "reasoning": spec.skip_reason or "Author manually (beta scope)",
                    "error": None,
                    "fill_mode": AUTHOR_MANUAL,
                    "field": FIELD_MAP.get(unit.get("$type", ""), "text"),
                    "parent_heading": parent_heading_title,
                    "guidance": list(spec.guidance_notes),
                    "skeleton": {
                        "type": skeleton.section_type,
                        "title": skeleton.title,
                        "bullets": list(skeleton.bullet_hints),
                        "contract": skeleton.writing_contract,
                    },
                })
                yield {"event": "unit_done", "data": unit_done_data}
                continue

            # ── Direct fill: create patch from brief, no LLM call ──
            if spec.fill_mode == DIRECT_FILL:
                patch = EditPatch(
                    unit_id=unit.get("id", ""),
                    field=FIELD_MAP.get(unit.get("$type", ""), "text"),
                    value=spec.direct_value,
                    reasoning=f"Direct fill from brief ({spec.brief_bucket})",
                )
                patch_dict = {
                    "unit_id": patch.unit_id,
                    "field": patch.field,
                    "value": patch.value,
                    "reasoning": patch.reasoning,
                }
                # v2 Step 3A: surface sub-cell block_index in the patch payload.
                if (_bi := unit.get("block_index")) is not None:
                    patch_dict["block_index"] = _bi
                all_patch_dicts.append(patch_dict)
                unit_done_data = json.dumps({
                    "valid": True,
                    "patch": patch_dict,
                    "before": before,
                    "after": patch.value,
                    "reasoning": patch.reasoning,
                    "error": None,
                    "fill_mode": DIRECT_FILL,
                })
                yield {"event": "unit_done", "data": unit_done_data}
                continue

            # ── Template fill: scaffold-derived value, no LLM call ──
            if spec.fill_mode == TEMPLATE_FILL:
                patch = EditPatch(
                    unit_id=unit.get("id", ""),
                    field=FIELD_MAP.get(unit.get("$type", ""), "text"),
                    value=spec.direct_value,
                    reasoning=f"Template fill ({spec.template_source}: {spec.row_label})",
                )
                patch_dict = {
                    "unit_id": patch.unit_id,
                    "field": patch.field,
                    "value": patch.value,
                    "reasoning": patch.reasoning,
                }
                # v2 Step 3A: surface sub-cell block_index in the patch payload.
                if (_bi := unit.get("block_index")) is not None:
                    patch_dict["block_index"] = _bi
                all_patch_dicts.append(patch_dict)
                unit_done_data = json.dumps({
                    "valid": True,
                    "patch": patch_dict,
                    "before": before,
                    "after": patch.value,
                    "reasoning": patch.reasoning,
                    "error": None,
                    "fill_mode": TEMPLATE_FILL,
                })
                yield {"event": "unit_done", "data": unit_done_data}
                continue

            # ── LLM generate: stream with brief + storyboard + guidance ──
            role_block = format_section_role_block(unit_role)
            g_block = format_guidance_block(spec.guidance_notes)
            zone_vals = accepted_by_zone.get(spec.zone_id, []) if spec.zone_id else []
            covered_block = format_already_covered_block(zone_vals)
            v2_block = format_v2_plan_block(
                v2_block_id=spec.v2_block_id,
                v2_requirement_id=spec.v2_requirement_id,
                v2_category=spec.v2_category,
                v2_evidence_refs=spec.v2_evidence_refs,
                v2_llm_directive=spec.v2_llm_directive,
            )
            messages = build_draft_prompt(
                unit,
                context_units,
                doc_summary,
                background_text,
                parent_heading_title=parent_heading_title,
                field_type=field_type,
                section_role_block=role_block,
                brief_block=assets.brief_prompt_block,
                guidance_block=g_block,
                already_covered_block=covered_block,
                plan_block=v2_block,
            )
            dbg.dump_prompt(
                unit.get("id", ""),
                messages,
                marker_info={
                    "field_type": field_type,
                    "target_preserved_prefix": (
                        (unit.get("preserved") or {}).get("prefix") or ""
                    ),
                    "parent_heading_title": parent_heading_title,
                    "zone_id": spec.zone_id,
                    "guidance_count": len(spec.guidance_notes),
                },
            )

            chunks: list[str] = []
            for chunk in self._llm.stream(messages):
                chunks.append(chunk)
                yield {"data": chunk}

            full_text = "".join(chunks)
            dbg.dump_llm_output(unit.get("id", ""), full_text)

            try:
                patch_data = json.loads(full_text)
                if patch_data.get("skip") is True:
                    dbg.dump_review(
                        unit.get("id", ""),
                        raw_value=full_text,
                        normalized_value="",
                        valid=False,
                        error="",
                        status="skipped",
                    )
                    unit_done_data = json.dumps({
                        "valid": False,
                        "skipped": True,
                        "patch": None,
                        "before": before,
                        "after": "",
                        "reasoning": str(patch_data.get("reasoning", "")),
                        "error": None,
                        "fill_mode": LLM_GENERATE,
                    })
                else:
                    raw_value = str(patch_data.get("value", ""))
                    cleaned_value = normalize_draft_value(raw_value, unit)
                    patch = EditPatch(
                        unit_id=unit.get("id", ""),
                        field=FIELD_MAP.get(unit.get("$type", ""), "text"),
                        value=cleaned_value,
                        reasoning=str(patch_data.get("reasoning", "")),
                    )
                    valid_sem, sem_error = validate_semantic(
                        patch.value, unit, None, field_type=field_type,
                    )
                    # Stage F + K: post-generation review with zone-level repetition check.
                    if valid_sem:
                        parent_id = (unit_role.group_id if unit_role else "__root__")
                        sibling_vals = accepted_by_parent.get(parent_id, [])
                        zone_review_vals = (
                            accepted_by_zone.get(spec.zone_id, [])
                            if spec.zone_id else []
                        )
                        valid_sem, sem_error = review_draft_output(
                            patch.value,
                            unit,
                            accepted_sibling_values=sibling_vals,
                            accepted_zone_values=zone_review_vals,
                        )

                    # v2 passive warnings — never alter valid_sem or sem_error.
                    v2_warnings: list[str] = []
                    if spec.v2_category is not None or spec.v2_block_id is not None:
                        v2_warnings = validate_v2_review(
                            patch.value,
                            v2_category=spec.v2_category,
                            v2_evidence_refs=spec.v2_evidence_refs,
                            v2_block_id=spec.v2_block_id,
                            v2_requirement_id=spec.v2_requirement_id,
                        )

                    patch_dict = {
                        "unit_id": patch.unit_id,
                        "field": patch.field,
                        "value": patch.value,
                        "reasoning": patch.reasoning,
                    }
                    # Attach v2 traceability to patch_dict before appending so
                    # the accepted-patch payload and debug dump carry v2_source.
                    # No-op when spec has no v2 metadata; additive otherwise.
                    _attach_v2_source_to_patch_dict(patch_dict, patch, unit, spec)
                    # v2 Step 3A: surface sub-cell block_index in the patch payload.
                    if (_bi := unit.get("block_index")) is not None:
                        patch_dict["block_index"] = _bi
                    if valid_sem:
                        all_patch_dicts.append(patch_dict)
                        parent_id = (unit_role.group_id if unit_role else "__root__")
                        accepted_by_parent.setdefault(parent_id, []).append(patch.value)
                        if spec.zone_id:
                            accepted_by_zone.setdefault(spec.zone_id, []).append(patch.value)
                        dbg.dump_review(
                            unit.get("id", ""),
                            raw_value=raw_value,
                            normalized_value=patch.value,
                            valid=True,
                            error="",
                            status="accepted",
                        )
                        _accepted_done: dict = {
                            "valid": True,
                            "patch": patch_dict,
                            "before": before,
                            "after": patch.value,
                            "reasoning": patch.reasoning,
                            "error": None,
                            "fill_mode": LLM_GENERATE,
                        }
                        if v2_warnings:
                            _accepted_done["v2_warnings"] = v2_warnings
                        unit_done_data = json.dumps(_accepted_done)
                    else:
                        dbg.dump_review(
                            unit.get("id", ""),
                            raw_value=raw_value,
                            normalized_value=patch.value,
                            valid=False,
                            error=sem_error or "",
                            status="rejected",
                        )
                        _rejected_done: dict = {
                            "valid": False,
                            "patch": None,
                            "before": before,
                            "after": "",
                            "reasoning": patch.reasoning,
                            "error": sem_error,
                            "fill_mode": LLM_GENERATE,
                        }
                        if v2_warnings:
                            _rejected_done["v2_warnings"] = v2_warnings
                        unit_done_data = json.dumps(_rejected_done)
            except Exception:
                dbg.dump_review(
                    unit.get("id", ""),
                    raw_value=full_text,
                    normalized_value="",
                    valid=False,
                    error="patch parse failed",
                    status="parse_failed",
                )
                unit_done_data = json.dumps({
                    "valid": False,
                    "patch": None,
                    "before": before,
                    "after": "",
                    "reasoning": "",
                    "error": "patch parse failed",
                    "fill_mode": LLM_GENERATE,
                })

            yield {"event": "unit_done", "data": unit_done_data}

         dbg.dump_patches(all_patch_dicts)
         dbg.dump_preview_note()
         dbg.finalize()

         yield {
             "event": "all_done",
             "data": json.dumps({
                 "patches": all_patch_dicts,
                 "total_edited": len(all_patch_dicts),
             }),
         }
        finally:
            try:
                dbg.dump_patches(all_patch_dicts)
                dbg.dump_preview_note()
                dbg.finalize()
            except Exception:
                pass

    def stream_edit(self, collection_name: str, request: str) -> Iterator[dict]:
        """Stream the single-unit edit pipeline as SSE event dicts.

        Step 1 (AnalyseStep) runs synchronously before streaming begins.
        Step 2 streams LLM tokens, then emits a ``unit_done`` event containing
        the validated patch (or an error if semantic validation fails).

        Event sequence::

            {"data": "<token>"}  ...one or more token chunks...
            {"event": "unit_done", "data": '{"valid": ..., "patch": ..., ...}'}

        The ``unit_done`` payload always includes:
          - ``valid`` (bool)
          - ``patch`` (dict or null)
          - ``before`` (str)
          - ``after`` (str)
          - ``reasoning`` (str)
          - ``error`` (str or null)

        Yields:
            SSE event dicts.
        """
        ir = self._ir_cache.get(collection_name)
        invariants = self.get_invariants(collection_name)
        context_units, doc_summary, target_unit = self._retrieve(collection_name, request, ir)

        step_input = StepInput(
            user_request=request,
            target_unit=target_unit or {},
            context_units=context_units,
            document_summary=doc_summary,
            extra={"invariants": invariants},
        )
        analyse_out = AnalyseStep(self._router.for_task("plan")).run(step_input)
        section_plan = analyse_out.extra.get("section_plan")

        messages = build_edit_prompt(
            request,
            target_unit or {},
            context_units,
            doc_summary,
            reasoning=analyse_out.reasoning,
            edit_instruction=analyse_out.extra.get("edit_instruction", ""),
            section_plan=section_plan,
        )

        target_unit_or_empty = target_unit or {}
        field = FIELD_MAP.get(target_unit_or_empty.get("$type", ""), "text")
        target_id = target_unit_or_empty.get("id", "")
        before = _get_original_content(target_unit_or_empty) if target_unit else ""

        chunks: list[str] = []
        for chunk in self._llm.stream(messages):
            chunks.append(chunk)
            yield {"data": chunk}

        full_text = "".join(chunks)

        try:
            data = json.loads(full_text)
            missing = [k for k in ("value", "reasoning") if k not in data]
            if missing:
                raise ValueError(f"LLM response missing fields: {missing}")
            value = str(data["value"])
            reasoning = str(data["reasoning"])

            valid_sem, sem_error = validate_semantic(value, target_unit_or_empty, section_plan)

            if valid_sem:
                patch_dict = {
                    "unit_id": target_id,
                    "field": field,
                    "value": value,
                    "reasoning": reasoning,
                }
                unit_done_data = json.dumps({
                    "valid": True,
                    "patch": patch_dict,
                    "before": before,
                    "after": value,
                    "reasoning": reasoning,
                    "error": None,
                })
            else:
                unit_done_data = json.dumps({
                    "valid": False,
                    "patch": None,
                    "before": before,
                    "after": "",
                    "reasoning": reasoning,
                    "error": sem_error,
                })
        except Exception as exc:
            unit_done_data = json.dumps({
                "valid": False,
                "patch": None,
                "before": before,
                "after": "",
                "reasoning": "",
                "error": str(exc),
            })

        yield {"event": "unit_done", "data": unit_done_data}

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _retrieve(
        self,
        collection_name: str,
        request: str,
        ir: dict | None,
    ) -> tuple[list[dict], str, dict | None]:
        """Retrieve context units, document summary, and pick a target unit.

        Context is bounded to the section-range of the target unit:
          1. Similarity search is used ONLY to select the best target_unit.
          2. Context units = parent heading + all units in the same section
             (via get_units_by_section).  No cross-section similarity hits.

        Returns:
            (context_units, doc_summary, target_unit_dict)
            context_units is a list of raw unit dicts (not score dicts).
            target_unit is the selected edit target, or None if retrieval fails.
        """
        # Extract a focused section-reference query for retrieval when the request
        # contains a leading number + Korean noun phrase (e.g. "4 오픈소스 생태계 기여도
        # 항목을 읽고 분석하여 수정해줘" → "4 오픈소스 생태계 기여도").  Falls back to
        # the full request string when no section reference is detected.
        m = _SECTION_REF_RE.match(request.strip())
        retrieval_query = m.group(1).strip() if m else request

        try:
            similarity_results = self._store.search(collection_name, retrieval_query, n_results=N_CONTEXT_UNITS)
            doc_summary = self._store.get_document_summary(collection_name)
        except Exception:
            similarity_results = []
            doc_summary = ""

        # --- Target unit selection (similarity results used here only) ---
        target_unit: dict | None = None
        if similarity_results:
            top_result = similarity_results[0]
            if top_result["unit_type"] == "table_cell":
                # The highest-scoring result is a labeled form field.  Use it
                # directly — the paragraph-length preference must not override an
                # explicit field-label match (strong field-label priority).
                target_unit = top_result["unit_dict"]
            else:
                target_unit = top_result["unit_dict"]
                # Prefer paragraph over heading; among paragraphs prefer the longest
                # by embedding_text length — body content is longer than short bullet
                # header lines (e.g. "ㅇ 오픈소스 생태계 기여 계획") which would otherwise
                # rank first and misdirect the edit to the wrong semantic level.
                para_results = [r for r in similarity_results if r["unit_type"] == "paragraph"]
                if para_results:
                    target_unit = max(
                        para_results,
                        key=lambda r: len(r["unit_dict"].get("embedding_text", "")),
                    )["unit_dict"]
                else:
                    for r in similarity_results:
                        if r["unit_type"] in ("heading", "table_cell"):
                            target_unit = r["unit_dict"]
                            break

        # Fallback: use IR cache if retrieval returned nothing.
        # Walk top-level units in position order; prefer paragraphs and
        # headings, but also check inside tables so that blank-form documents
        # (which have no paragraph units) can still select a cell.
        if target_unit is None and ir is not None:
            units = ir.get("units", [])
            for u in units:
                if u["$type"] in ("paragraph", "heading"):
                    target_unit = u
                    break
            if target_unit is None:
                for u in units:
                    if u["$type"] == "table":
                        cells = u.get("cells", [])
                        if cells:
                            target_unit = cells[0]
                            break

        # --- Context assembly: section-range only, no similarity hits ---
        # Prepend the parent heading so the LLM sees the section title, then
        # append all body units in the same section.
        context_units: list[dict] = []
        if target_unit is not None and ir is not None:
            heading_id = _get_parent_heading_id(target_unit, ir)
            if heading_id is not None:
                heading_unit = _find_unit_in_ir(ir, heading_id)
                if heading_unit is not None:
                    context_units.append(heading_unit)
                try:
                    section_units = self._store.get_units_by_section(collection_name, heading_id)
                    context_units.extend(section_units)
                except Exception:
                    _log.warning(
                        "Section-range retrieval failed for heading '%s'.",
                        heading_id,
                    )

        return context_units, doc_summary, target_unit
