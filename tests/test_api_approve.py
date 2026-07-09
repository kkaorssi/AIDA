"""Tests for the /approve endpoint — session continuity (re-indexing).

All file I/O, reconstruction, and ChromaDB calls are mocked.
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from main import app
from src.api.dependencies import get_editor, get_reconstructor

# ---------------------------------------------------------------------------
# Shared fixtures
# ---------------------------------------------------------------------------

_COLLECTION = "test-doc"

_SAMPLE_IR = {
    "$type": "document",
    "source_file": "test.hwpx",
    "created_at": "2026-04-13T00:00:00Z",
    "summary": "테스트 요약.",
    "external_context": None,
    "style_registry": {"charPrs": {}, "fonts": {}, "styles": {}},
    "units": [
        {
            "$type": "paragraph",
            "id": "p_1",
            "position": 1,
            "level": "main",
            "text": "수정된 내용입니다.",
            "embedding_text": "수정된 내용입니다.",
            "constraints": {"max_chars": None, "required": True},
            "preserved": {"styleIDRef": "1", "paraPrIDRef": "67", "charPrIDRef": "27"},
        }
    ],
}

_VALID_PATCH_BODY = {
    "patch": {
        "unit_id": "p_1",
        "field": "text",
        "value": "수정된 내용입니다.",
        "reasoning": "테스트 수정",
    },
    "output_filename": "test-doc_edited.hwpx",
}


def _make_mock_editor() -> tuple[MagicMock, MagicMock]:
    """Return (editor, store) mocks with pre-populated IR cache."""
    mock_store = MagicMock()
    editor = MagicMock()
    editor._store = mock_store
    editor._ir_cache = {_COLLECTION: _SAMPLE_IR}
    editor.get_ir.return_value = _SAMPLE_IR
    return editor, mock_store


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _approve(client: TestClient, collection: str = _COLLECTION):
    return client.post(f"/documents/{collection}/approve", json=_VALID_PATCH_BODY)


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

def test_approve_reindexes_on_success():
    """After a successful patch, replace_collection must be called with the new IR."""
    editor, mock_store = _make_mock_editor()
    mock_reconstructor = MagicMock()
    new_ir = dict(_SAMPLE_IR)  # distinct object to verify cache update

    app.dependency_overrides[get_editor] = lambda: editor
    app.dependency_overrides[get_reconstructor] = lambda: mock_reconstructor
    try:
        with (
            patch("src.api.router.get_upload_path", return_value="/uploads/test.hwpx"),
            patch("src.api.router.HwpxToIR") as MockIR,
        ):
            MockIR.return_value.convert.return_value = new_ir
            client = TestClient(app)
            response = _approve(client)
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    data = response.json()
    assert data["re_indexed"] is True
    assert "download_url" in data
    mock_store.replace_collection.assert_called_once_with(_COLLECTION, new_ir)
    assert editor._ir_cache[_COLLECTION] is new_ir


def test_approve_re_indexed_false_when_conversion_fails():
    """If HwpxToIR.convert raises, re_indexed must be False and the endpoint must still succeed."""
    editor, mock_store = _make_mock_editor()
    mock_reconstructor = MagicMock()

    app.dependency_overrides[get_editor] = lambda: editor
    app.dependency_overrides[get_reconstructor] = lambda: mock_reconstructor
    try:
        with (
            patch("src.api.router.get_upload_path", return_value="/uploads/test.hwpx"),
            patch("src.api.router.HwpxToIR") as MockIR,
        ):
            MockIR.return_value.convert.side_effect = RuntimeError("conversion failed")
            client = TestClient(app)
            response = _approve(client)
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.json()["re_indexed"] is False
    mock_store.replace_collection.assert_not_called()


def test_approve_404_when_upload_not_registered():
    """Approve returns 404 when no upload path is registered for the collection."""
    editor, _ = _make_mock_editor()
    mock_reconstructor = MagicMock()

    app.dependency_overrides[get_editor] = lambda: editor
    app.dependency_overrides[get_reconstructor] = lambda: mock_reconstructor
    try:
        with patch("src.api.router.get_upload_path", return_value=None):
            client = TestClient(app)
            response = _approve(client)
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 404


def test_approve_422_when_reconstruction_fails():
    """Approve returns 422 when apply_patch raises ReconstructionError."""
    from src.reconstruction.reconstructor import ReconstructionError

    editor, mock_store = _make_mock_editor()
    mock_reconstructor = MagicMock()
    mock_reconstructor.apply_patch.side_effect = ReconstructionError("bad patch")

    app.dependency_overrides[get_editor] = lambda: editor
    app.dependency_overrides[get_reconstructor] = lambda: mock_reconstructor
    try:
        with patch("src.api.router.get_upload_path", return_value="/uploads/test.hwpx"):
            client = TestClient(app)
            response = _approve(client)
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 422
    mock_store.replace_collection.assert_not_called()


# ---------------------------------------------------------------------------
# POST /documents/{collection_name}/approve/multi
# ---------------------------------------------------------------------------

_VALID_MULTI_PATCH_BODY = {
    "patches": [
        {
            "unit_id": "p_1",
            "field": "text",
            "value": "수정된 내용입니다.",
            "reasoning": "테스트 수정",
        }
    ],
    "output_filename": "test-doc_multi_edited.hwpx",
}


def _approve_multi(client: TestClient, collection: str = _COLLECTION):
    return client.post(f"/documents/{collection}/approve/multi", json=_VALID_MULTI_PATCH_BODY)


def test_approve_multi_applies_patches_and_reindexes():
    """POST /approve/multi applies all patches sequentially and re-indexes once."""
    editor, mock_store = _make_mock_editor()
    mock_reconstructor = MagicMock()
    new_ir = dict(_SAMPLE_IR)

    app.dependency_overrides[get_editor] = lambda: editor
    app.dependency_overrides[get_reconstructor] = lambda: mock_reconstructor
    try:
        with (
            patch("src.api.router.get_upload_path", return_value="/uploads/test.hwpx"),
            patch("src.api.router.HwpxToIR") as MockIR,
        ):
            MockIR.return_value.convert.return_value = new_ir
            client = TestClient(app)
            response = _approve_multi(client)
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    data = response.json()
    assert data["total_applied"] == 1
    assert data["re_indexed"] is True
    assert "download_url" in data
    mock_reconstructor.apply_patch.assert_called_once()
    mock_store.replace_collection.assert_called_once_with(_COLLECTION, new_ir)
    assert editor._ir_cache[_COLLECTION] is new_ir


def test_approve_multi_empty_patches_returns_zero():
    """POST /approve/multi with empty patches list returns 200 with total_applied=0."""
    editor, mock_store = _make_mock_editor()
    mock_reconstructor = MagicMock()

    app.dependency_overrides[get_editor] = lambda: editor
    app.dependency_overrides[get_reconstructor] = lambda: mock_reconstructor
    try:
        with patch("src.api.router.get_upload_path", return_value="/uploads/test.hwpx"):
            client = TestClient(app)
            response = client.post(
                f"/documents/{_COLLECTION}/approve/multi",
                json={"patches": [], "output_filename": "test-doc_multi_edited.hwpx"},
            )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    data = response.json()
    assert data["total_applied"] == 0
    assert data["re_indexed"] is False
    mock_reconstructor.apply_patch.assert_not_called()
    mock_store.replace_collection.assert_not_called()


def test_approve_multi_404_when_upload_not_registered():
    """POST /approve/multi returns 404 when no upload path is registered."""
    editor, _ = _make_mock_editor()
    mock_reconstructor = MagicMock()

    app.dependency_overrides[get_editor] = lambda: editor
    app.dependency_overrides[get_reconstructor] = lambda: mock_reconstructor
    try:
        with patch("src.api.router.get_upload_path", return_value=None):
            client = TestClient(app)
            response = _approve_multi(client)
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 404


def test_approve_multi_continues_when_one_patch_fails():
    """POST /approve/multi skips failed patches but applies successful ones."""
    from src.reconstruction.reconstructor import ReconstructionError

    two_patch_body = {
        "patches": [
            {"unit_id": "p_bad", "field": "text", "value": "실패", "reasoning": "테스트"},
            {"unit_id": "p_1",   "field": "text", "value": "성공", "reasoning": "테스트"},
        ],
        "output_filename": "test-doc_multi_edited.hwpx",
    }

    editor, mock_store = _make_mock_editor()
    mock_reconstructor = MagicMock()
    new_ir = dict(_SAMPLE_IR)
    # First patch fails, second succeeds
    mock_reconstructor.apply_patch.side_effect = [ReconstructionError("bad"), None]

    app.dependency_overrides[get_editor] = lambda: editor
    app.dependency_overrides[get_reconstructor] = lambda: mock_reconstructor
    try:
        with (
            patch("src.api.router.get_upload_path", return_value="/uploads/test.hwpx"),
            patch("src.api.router.HwpxToIR") as MockIR,
        ):
            MockIR.return_value.convert.return_value = new_ir
            client = TestClient(app)
            response = client.post(
                f"/documents/{_COLLECTION}/approve/multi", json=two_patch_body
            )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    data = response.json()
    assert data["total_applied"] == 1
    assert data["re_indexed"] is True
