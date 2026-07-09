"""Pydantic request/response models for the FastAPI layer."""

from __future__ import annotations

from pydantic import BaseModel

from src.pipeline.models import EditPatch


class UploadResponse(BaseModel):
    collection_name: str
    unit_count: int
    summary: str


class EditRequest(BaseModel):
    request: str


class ApproveRequest(BaseModel):
    patch: EditPatch
    output_filename: str


class EditResponse(BaseModel):
    before: str
    after: str
    valid: bool
    patch: EditPatch | None
    error: str | None


class DraftRequest(BaseModel):
    background_text: str  # user-provided context about their project/company
    # Optional v2 ContentPlan dict.  When omitted or null the pipeline
    # behaves identically to v1 (byte-for-byte equivalent output).
    # When provided, must pass validate_content_plan(); invalid plans are
    # rejected at the router with HTTP 400.
    content_plan: dict | None = None


class MultiApproveRequest(BaseModel):
    patches: list[EditPatch]
    output_filename: str


class MultiApproveResponse(BaseModel):
    download_url: str
    re_indexed: bool
    total_applied: int


class TreeUnit(BaseModel):
    unit_id: str
    unit_type: str          # "heading" or "paragraph"
    depth: int              # heading depth (1–3); 0 for non-headings
    text: str               # title for headings; first 60 chars of text for paragraphs
    level: str              # paragraph level: "main", "sub", or "" for headings
    position: int           # document order
    parent_heading_id: str | None


class UnitsResponse(BaseModel):
    units: list[TreeUnit]


class PreviewPatchItem(BaseModel):
    """A single overlay item for the preview renderer.

    Accepts any EditPatch-shaped dict plus optional ``fill_mode`` so the
    preview can tag slots with their provenance (direct_fill / template_fill
    / llm_generate / author_manual).
    """
    unit_id: str
    value: str = ""
    fill_mode: str = ""


class PreviewRequest(BaseModel):
    patches: list[PreviewPatchItem] = []
    section_id: str | None = None


class PreviewResponse(BaseModel):
    html: str
