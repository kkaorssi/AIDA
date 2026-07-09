"""FastAPI router — all AIDA API endpoints."""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, UploadFile
from fastapi.responses import FileResponse
from sse_starlette.sse import EventSourceResponse

from src.api.dependencies import (
    get_editor,
    get_reconstructor,
    get_upload_path,
    record_upload,
)
from src.api.models import (
    ApproveRequest,
    DraftRequest,
    EditRequest,
    EditResponse,
    MultiApproveRequest,
    MultiApproveResponse,
    PreviewRequest,
    PreviewResponse,
    TreeUnit,
    UnitsResponse,
    UploadResponse,
)
from src.pipeline.preview_renderer import render_document_html
from src.ir.utils import get_parent_heading_id
from src.ir.converter import HwpxToIR
from src.pipeline.editor import DocumentEditor
from src.planning.global_plan import validate_content_plan
from src.reconstruction.reconstructor import HwpxReconstructor, ReconstructionError

_log = logging.getLogger(__name__)
router = APIRouter()

_UPLOAD_DIR = Path(os.environ.get("UPLOAD_DIR", "./uploads"))
_OUTPUT_DIR = Path(os.environ.get("OUTPUT_DIR", "./outputs"))


# ---------------------------------------------------------------------------
# POST /documents/upload
# ---------------------------------------------------------------------------

@router.post("/documents/upload", response_model=UploadResponse)
async def upload_document(
    file: UploadFile,
    editor: DocumentEditor = Depends(get_editor),
) -> UploadResponse:
    """Accept an HWPX file, convert to IR, ingest into the vector store."""
    if not (file.filename or "").lower().endswith(".hwpx"):
        raise HTTPException(status_code=400, detail="Only .hwpx files are accepted.")

    _UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    dest = _UPLOAD_DIR / (file.filename or "upload.hwpx")
    dest.write_bytes(await file.read())

    collection_name = editor.load_document(str(dest))
    record_upload(collection_name, str(dest))

    ir = editor.get_ir(collection_name)
    unit_count = len(ir.get("units", []))
    summary = ir.get("summary", "")

    return UploadResponse(
        collection_name=collection_name,
        unit_count=unit_count,
        summary=summary,
    )


# ---------------------------------------------------------------------------
# GET /documents/{collection_name}/units
# ---------------------------------------------------------------------------

@router.get("/documents/{collection_name}/units", response_model=UnitsResponse)
async def get_document_units(
    collection_name: str,
    editor: DocumentEditor = Depends(get_editor),
) -> UnitsResponse:
    """Return heading and paragraph units for the section tree.

    Units are sorted by document position.  parent_heading_id is derived
    positionally from the in-memory IR cache (no extra ChromaDB round-trip).
    """
    try:
        ir = editor.get_ir(collection_name)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Document '{collection_name}' not loaded.")

    raw_units: list[dict] = ir.get("units", [])

    # Build a flat ordered list that includes headings, paragraphs, and
    # table cells (unnested from their parent table units).  Cells are
    # sorted into document order using their parent table's position plus a
    # fractional row/col offset so they appear immediately after the table.
    # Empty table cells are retained — blank-form fillable fields are empty.
    flat: list[tuple[float, dict, str]] = []  # (sort_key, unit_dict, unit_type)
    for u in raw_units:
        utype = u.get("$type", "")
        if utype == "heading":
            flat.append((float(u.get("position", 0)), u, utype))
        elif utype == "paragraph":
            # Exclude guidance/instruction/meta paragraphs from the tree.
            # These are ※-prefixed notes and non-fill targets that are not
            # part of the document structure the user navigates.
            sc = u.get("slot_class", "")
            text = (u.get("text") or "").strip()
            if sc == "non_fill_target" and text.startswith("※"):
                continue
            flat.append((float(u.get("position", 0)), u, utype))
        elif utype == "table":
            tbl_pos = float(u.get("position", 0))
            for cell in u.get("cells", []):
                row, col = cell.get("row", 0), cell.get("col", 0)
                flat.append((tbl_pos + (row * 1000 + col + 1) * 1e-7, cell, "table_cell"))
    flat.sort(key=lambda x: x[0])

    tree_units: list[TreeUnit] = []
    for _, u, utype in flat:
        if utype == "heading":
            display_text = u.get("title", "")
            depth = int(u.get("depth", 1))
            level = ""
            position = int(u.get("position", 0))
            parent_id = get_parent_heading_id(u, raw_units)
        elif utype == "paragraph":
            display_text = u.get("text", "")[:60]
            depth = 0
            level = u.get("level", "")
            position = int(u.get("position", 0))
            parent_id = get_parent_heading_id(u, raw_units)
        else:  # table_cell
            cell_text = u.get("text", "")
            display_text = (cell_text[:60] if cell_text
                            else f"[행{u.get('row', 0) + 1}/열{u.get('col', 0) + 1}] (빈 칸)")
            depth = 0
            level = ""
            # Derive position + parent heading via the parent table
            table_id = u.get("table_id")
            parent_table = next(
                (t for t in raw_units if t.get("id") == table_id), None
            )
            position = int(parent_table.get("position", 0)) if parent_table else 0
            parent_id = (get_parent_heading_id(parent_table, raw_units)
                         if parent_table else None)

        tree_units.append(TreeUnit(
            unit_id=u["id"],
            unit_type=utype,
            depth=depth,
            text=display_text,
            level=level,
            position=position,
            parent_heading_id=parent_id,
        ))

    return UnitsResponse(units=tree_units)


# ---------------------------------------------------------------------------
# POST /documents/{collection_name}/edit
# ---------------------------------------------------------------------------

@router.post("/documents/{collection_name}/edit", response_model=EditResponse)
async def edit_document(
    collection_name: str,
    body: EditRequest,
    editor: DocumentEditor = Depends(get_editor),
) -> EditResponse:
    """Run the full edit pipeline (validation + auto-retry) and return the result."""
    try:
        editor.get_ir(collection_name)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Document '{collection_name}' not loaded.")

    result = editor.edit(collection_name, body.request)
    return EditResponse(
        before=result.before,
        after=result.after,
        valid=result.valid,
        patch=result.patch,
        error=result.error,
    )


# ---------------------------------------------------------------------------
# POST /documents/{collection_name}/edit/stream
# ---------------------------------------------------------------------------

@router.post("/documents/{collection_name}/edit/stream")
async def stream_edit_document(
    collection_name: str,
    body: EditRequest,
    editor: DocumentEditor = Depends(get_editor),
) -> EventSourceResponse:
    """Stream LLM output tokens as SSE. Final event carries the full accumulated text."""
    try:
        editor.get_ir(collection_name)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Document '{collection_name}' not loaded.")

    async def generate():
        unit_done_payload: dict | None = None
        for event in editor.stream_edit(collection_name, body.request):
            if event.get("event") == "unit_done":
                try:
                    unit_done_payload = json.loads(event["data"])
                except Exception:
                    pass
            else:
                yield event

        if unit_done_payload is not None:
            done_data = json.dumps({
                "valid":     unit_done_payload.get("valid", True),
                "patch":     unit_done_payload.get("patch"),
                "before":    unit_done_payload.get("before", ""),
                "after":     unit_done_payload.get("after", ""),
                "reasoning": unit_done_payload.get("reasoning", ""),
                "error":     unit_done_payload.get("error"),
            })
        else:
            done_data = json.dumps({"valid": False, "error": "stream produced no result"})
        yield {"event": "done", "data": done_data}

    return EventSourceResponse(generate())


# ---------------------------------------------------------------------------
# POST /documents/{collection_name}/approve
# ---------------------------------------------------------------------------

@router.post("/documents/{collection_name}/approve")
async def approve_edit(
    collection_name: str,
    body: ApproveRequest,
    editor: DocumentEditor = Depends(get_editor),
    reconstructor: HwpxReconstructor = Depends(get_reconstructor),
) -> dict:
    """Apply a validated patch to the original HWPX and write the output file."""
    original_path = get_upload_path(collection_name)
    if original_path is None:
        raise HTTPException(
            status_code=404,
            detail=f"No uploaded file found for '{collection_name}'.",
        )

    try:
        ir = editor.get_ir(collection_name)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Document '{collection_name}' not loaded.")

    _OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    output_path = _OUTPUT_DIR / body.output_filename

    try:
        reconstructor.apply_patch(original_path, ir, body.patch, str(output_path))
    except ReconstructionError as exc:
        raise HTTPException(status_code=422, detail=str(exc))

    # Re-index the reconstructed document so the next edit starts from the
    # updated content rather than the original upload (session continuity).
    re_indexed = False
    try:
        new_ir = HwpxToIR().convert(str(output_path))
        editor._store.replace_collection(collection_name, new_ir)
        editor._ir_cache[collection_name] = new_ir
        re_indexed = True
    except Exception:
        _log.warning(
            "Re-indexing failed for '%s' after approve — next edit will use stale IR.",
            collection_name,
        )

    return {
        "download_url": f"/documents/{collection_name}/download/{body.output_filename}",
        "re_indexed": re_indexed,
    }


# ---------------------------------------------------------------------------
# POST /documents/{collection_name}/edit/stream/multi
# ---------------------------------------------------------------------------

@router.post("/documents/{collection_name}/edit/stream/multi")
async def stream_multi_edit_document(
    collection_name: str,
    body: EditRequest,
    editor: DocumentEditor = Depends(get_editor),
) -> EventSourceResponse:
    """Stream multi-unit edit tokens as SSE.

    Emits unit_start / unit_done events per edited unit, then all_done.
    The caller collects patches from unit_done events and submits them to
    /approve/multi for reconstruction.
    """
    try:
        editor.get_ir(collection_name)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Document '{collection_name}' not loaded.")

    async def generate():
        for item in editor.stream_multi_edit(collection_name, body.request):
            yield item

    return EventSourceResponse(generate())


# ---------------------------------------------------------------------------
# POST /documents/{collection_name}/approve/multi
# ---------------------------------------------------------------------------

@router.post("/documents/{collection_name}/approve/multi", response_model=MultiApproveResponse)
async def approve_multi_edit(
    collection_name: str,
    body: MultiApproveRequest,
    editor: DocumentEditor = Depends(get_editor),
    reconstructor: HwpxReconstructor = Depends(get_reconstructor),
) -> MultiApproveResponse:
    """Apply a list of patches sequentially and write a single output file.

    Each patch is applied to the output of the previous step, using the same
    original HWPX as the structural template for the first patch.  The vector
    store is re-indexed once after all patches are applied.
    """
    original_path = get_upload_path(collection_name)
    if original_path is None:
        raise HTTPException(
            status_code=404,
            detail=f"No uploaded file found for '{collection_name}'.",
        )

    try:
        ir = editor.get_ir(collection_name)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Document '{collection_name}' not loaded.")

    _OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    output_path = _OUTPUT_DIR / body.output_filename

    total_applied = 0
    current_path = original_path

    for patch in body.patches:
        try:
            reconstructor.apply_patch(current_path, ir, patch, str(output_path))
            current_path = str(output_path)
            total_applied += 1
        except ReconstructionError as exc:
            _log.warning(
                "Multi-approve: patch for unit '%s' failed: %s",
                patch.unit_id,
                exc,
            )

    re_indexed = False
    if total_applied > 0:
        try:
            new_ir = HwpxToIR().convert(str(output_path))
            editor._store.replace_collection(collection_name, new_ir)
            editor._ir_cache[collection_name] = new_ir
            re_indexed = True
        except Exception:
            _log.warning(
                "Re-indexing failed for '%s' after multi-approve — next edit will use stale IR.",
                collection_name,
            )

    return MultiApproveResponse(
        download_url=f"/documents/{collection_name}/download/{body.output_filename}",
        re_indexed=re_indexed,
        total_applied=total_applied,
    )


# ---------------------------------------------------------------------------
# POST /documents/{collection_name}/draft/stream
# ---------------------------------------------------------------------------

@router.post("/documents/{collection_name}/draft/stream")
async def stream_draft_document(
    collection_name: str,
    body: DraftRequest,
    editor: DocumentEditor = Depends(get_editor),
) -> EventSourceResponse:
    """Stream draft generation for all paragraph units as SSE.

    Iterates every paragraph unit in document order, generates content from
    background_text using build_draft_prompt, and streams SSE events in the
    same format as /edit/stream/multi:
      unit_start / token chunks / unit_done per unit, then all_done.

    The caller collects patches from unit_done events and submits them to
    /approve/multi for reconstruction.
    """
    try:
        editor.get_ir(collection_name)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Document '{collection_name}' not loaded.")

    # v2 — validate content_plan when provided.
    # Callers that omit the field or pass null proceed without any plan validation.
    if body.content_plan is not None:
        plan_errors = validate_content_plan(body.content_plan)
        if plan_errors:
            raise HTTPException(
                status_code=400,
                detail={"content_plan_errors": plan_errors},
            )

    async def generate():
        for item in editor.stream_draft(
            collection_name,
            body.background_text,
            content_plan=body.content_plan,
        ):
            yield item

    return EventSourceResponse(generate())


# ---------------------------------------------------------------------------
# POST /documents/{collection_name}/preview
# ---------------------------------------------------------------------------

@router.post("/documents/{collection_name}/preview", response_model=PreviewResponse)
async def preview_document(
    collection_name: str,
    body: PreviewRequest,
    editor: DocumentEditor = Depends(get_editor),
) -> PreviewResponse:
    """Render the IR (optionally scoped to a section) as compact review HTML.

    Accepts an optional list of patch overlays so the caller can preview
    unapproved changes before running reconstruction.  Each overlay item
    carries a ``fill_mode`` so the renderer can tag slots with their
    provenance.
    """
    try:
        ir = editor.get_ir(collection_name)
    except KeyError:
        raise HTTPException(
            status_code=404,
            detail=f"Document '{collection_name}' not loaded.",
        )
    overlays = [p.model_dump() for p in body.patches]
    html = render_document_html(
        ir,
        patches=overlays,
        section_id=body.section_id,
    )
    return PreviewResponse(html=html)


# ---------------------------------------------------------------------------
# GET /documents/{collection_name}/download/{filename}
# ---------------------------------------------------------------------------

@router.get("/documents/{collection_name}/download/{filename}")
async def download_document(collection_name: str, filename: str) -> FileResponse:
    """Serve a reconstructed HWPX file for download."""
    file_path = _OUTPUT_DIR / filename
    if not file_path.exists():
        raise HTTPException(status_code=404, detail=f"File '{filename}' not found.")
    return FileResponse(
        path=str(file_path),
        media_type="application/octet-stream",
        filename=filename,
    )
