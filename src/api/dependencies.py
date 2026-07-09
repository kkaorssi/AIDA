"""Application-scoped singletons exposed via FastAPI Depends."""

from __future__ import annotations

from src.pipeline.editor import DocumentEditor
from src.reconstruction.reconstructor import HwpxReconstructor
from src.retrieval.store import IRVectorStore

_editor: DocumentEditor | None = None
_reconstructor: HwpxReconstructor | None = None
_upload_paths: dict[str, str] = {}  # collection_name → original uploaded file path


def get_editor() -> DocumentEditor:
    """Return the application-scoped DocumentEditor singleton.

    LLM client is created on first call so the app starts without LLM_BACKEND
    being set — edit endpoints will fail at request time if it is absent.
    """
    global _editor
    if _editor is None:
        from src.llm.factory import build_router
        _editor = DocumentEditor(vector_store=IRVectorStore(), router=build_router())
    return _editor


def get_reconstructor() -> HwpxReconstructor:
    """Return the application-scoped HwpxReconstructor singleton."""
    global _reconstructor
    if _reconstructor is None:
        _reconstructor = HwpxReconstructor()
    return _reconstructor


def record_upload(collection_name: str, path: str) -> None:
    """Store the original uploaded file path keyed by collection_name."""
    _upload_paths[collection_name] = path


def get_upload_path(collection_name: str) -> str | None:
    """Return the original uploaded file path, or None if not found."""
    return _upload_paths.get(collection_name)
