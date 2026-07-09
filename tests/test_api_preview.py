"""Tests for the /preview endpoint.

The endpoint delegates to ``render_document_html``; these tests check
request/response plumbing and overlay integration.
"""

from __future__ import annotations

from unittest.mock import MagicMock

from fastapi.testclient import TestClient

from main import app
from src.api.dependencies import get_editor


_COLLECTION = "preview-doc"

_PREVIEW_IR = {
    "$type": "document",
    "source_file": "preview.hwpx",
    "created_at": "2026-04-21T00:00:00Z",
    "summary": "",
    "external_context": None,
    "style_registry": {"charPrs": {}, "fonts": {}, "styles": {}},
    "units": [
        {
            "$type": "heading", "id": "h_0", "position": 0, "depth": 1,
            "numbering": "1.", "title": "사업 개요",
            "embedding_text": "1. 사업 개요",
            "constraints": {}, "preserved": {},
        },
        {
            "$type": "paragraph", "id": "p_1", "position": 1,
            "text": "이전 내용입니다.",
            "embedding_text": "이전 내용입니다.",
            "constraints": {}, "preserved": {},
        },
        {
            "$type": "heading", "id": "h_2", "position": 2, "depth": 1,
            "numbering": "2.", "title": "추진 계획",
            "embedding_text": "2. 추진 계획",
            "constraints": {}, "preserved": {},
        },
    ],
}


def _mock_editor():
    editor = MagicMock()
    editor.get_ir.return_value = _PREVIEW_IR
    return editor


def test_preview_no_patches_renders_full_document():
    editor = _mock_editor()
    app.dependency_overrides[get_editor] = lambda: editor
    try:
        with TestClient(app) as client:
            resp = client.post(
                f"/documents/{_COLLECTION}/preview",
                json={"patches": []},
            )
        assert resp.status_code == 200
        data = resp.json()
        html = data["html"]
        assert "사업 개요" in html
        assert "이전 내용입니다." in html
        assert "추진 계획" in html
    finally:
        app.dependency_overrides.pop(get_editor, None)


def test_preview_with_patches_shows_diff():
    editor = _mock_editor()
    app.dependency_overrides[get_editor] = lambda: editor
    try:
        with TestClient(app) as client:
            resp = client.post(
                f"/documents/{_COLLECTION}/preview",
                json={
                    "patches": [
                        {
                            "unit_id": "p_1",
                            "value": "갱신된 본문.",
                            "fill_mode": "llm_generate",
                        }
                    ],
                },
            )
        assert resp.status_code == 200
        html = resp.json()["html"]
        assert "<del" in html
        assert "<ins" in html
        assert "갱신된" in html
        assert "aida-fill-llm_generate" in html
    finally:
        app.dependency_overrides.pop(get_editor, None)


def test_preview_section_filter_restricts_output():
    editor = _mock_editor()
    app.dependency_overrides[get_editor] = lambda: editor
    try:
        with TestClient(app) as client:
            resp = client.post(
                f"/documents/{_COLLECTION}/preview",
                json={"patches": [], "section_id": "h_0"},
            )
        assert resp.status_code == 200
        html = resp.json()["html"]
        assert "사업 개요" in html
        assert "이전 내용입니다." in html
        assert "추진 계획" not in html
    finally:
        app.dependency_overrides.pop(get_editor, None)


def test_preview_unknown_collection_returns_404():
    editor = MagicMock()
    editor.get_ir.side_effect = KeyError("nope")
    app.dependency_overrides[get_editor] = lambda: editor
    try:
        with TestClient(app) as client:
            resp = client.post(
                "/documents/missing/preview",
                json={"patches": []},
            )
        assert resp.status_code == 404
    finally:
        app.dependency_overrides.pop(get_editor, None)


def test_preview_renders_user_authored_manual_patch():
    """Phase 6-A: a user-written author_manual patch should overlay onto the
    preview and carry the author_manual CSS tag for provenance.
    """
    editor = _mock_editor()
    app.dependency_overrides[get_editor] = lambda: editor
    try:
        with TestClient(app) as client:
            resp = client.post(
                f"/documents/{_COLLECTION}/preview",
                json={
                    "patches": [
                        {
                            "unit_id": "p_1",
                            "value": "사용자가 직접 작성한 수동 내용.",
                            "fill_mode": "author_manual",
                        }
                    ],
                },
            )
        assert resp.status_code == 200
        html = resp.json()["html"]
        assert "사용자가 직접 작성한 수동 내용." in html
        assert "aida-fill-author_manual" in html
        # Diff shape holds: the previous text is replaced
        assert "<del" in html and "이전 내용입니다." in html
        assert "<ins" in html
    finally:
        app.dependency_overrides.pop(get_editor, None)


def test_preview_response_contains_wrapper_div():
    editor = _mock_editor()
    app.dependency_overrides[get_editor] = lambda: editor
    try:
        with TestClient(app) as client:
            resp = client.post(
                f"/documents/{_COLLECTION}/preview",
                json={"patches": []},
            )
        html = resp.json()["html"]
        assert html.startswith('<div class="aida-preview">')
        assert html.endswith("</div>")
    finally:
        app.dependency_overrides.pop(get_editor, None)
