"""End-to-end pipeline test with mocked LLM.

Tests the full upload → edit → approve → download flow.
DocumentEditor.edit() is mocked; all other components (HWPX→IR converter,
ChromaDB vector store, HwpxReconstructor) run with real implementations.

Note: unit_id="p_1" is used (not "p_0") because child index 0 in the
synthetic fixture is a heading (h_0), making p_1 the first valid paragraph.
"""

from __future__ import annotations

import zipfile
from pathlib import Path
from unittest.mock import MagicMock, patch

import chromadb
import pytest
from fastapi.testclient import TestClient

from main import app
from src.api.dependencies import get_editor, get_reconstructor
from src.pipeline.editor import DocumentEditor
from src.pipeline.models import EditPatch, EditResult
from src.reconstruction.reconstructor import HwpxReconstructor
from src.retrieval.store import IRVectorStore

FIXTURE = Path(__file__).parent / "fixtures" / "사업계획서.hwpx"
OUTPUT_PATH = Path("./outputs/e2e_output.hwpx")

# ---------------------------------------------------------------------------
# Shared singletons — real implementations except LLM
# ---------------------------------------------------------------------------

_mock_llm = MagicMock()
_editor = DocumentEditor(_mock_llm, IRVectorStore(_client=chromadb.EphemeralClient()))
_reconstructor = HwpxReconstructor()

# ---------------------------------------------------------------------------
# Mock edit result
# p_1 is the first paragraph in the fixture (child index 0 is heading h_0)
# ---------------------------------------------------------------------------

MOCK_RESULT = EditResult(
    patch=EditPatch(
        unit_id="p_1",
        field="text",
        value="수정된 텍스트입니다.",
        reasoning="더 간결하게 수정했습니다.",
    ),
    before="원본 텍스트",
    after="수정된 텍스트입니다.",
    valid=True,
    retry_count=0,
    error=None,
)

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def _deps():
    """Override FastAPI dependencies and clean up output after each test."""
    app.dependency_overrides[get_editor] = lambda: _editor
    app.dependency_overrides[get_reconstructor] = lambda: _reconstructor
    yield
    app.dependency_overrides.clear()
    if OUTPUT_PATH.exists():
        OUTPUT_PATH.unlink()


# ---------------------------------------------------------------------------
# E2E test
# ---------------------------------------------------------------------------


@pytest.mark.e2e
def test_e2e_upload_edit_approve_download():
    client = TestClient(app)

    # ------------------------------------------------------------------
    # Step 1: Upload
    # ------------------------------------------------------------------
    with open(FIXTURE, "rb") as f:
        resp = client.post(
            "/documents/upload",
            files={"file": ("사업계획서.hwpx", f, "application/octet-stream")},
        )

    assert resp.status_code == 200, f"Upload failed ({resp.status_code}): {resp.text}"
    upload_data = resp.json()

    assert "collection_name" in upload_data, f"Missing collection_name: {upload_data}"
    assert upload_data["unit_count"] > 0, "unit_count must be > 0"
    assert "summary" in upload_data

    collection_name = upload_data["collection_name"]
    print(
        f"\n  [upload] collection={collection_name!r}  "
        f"units={upload_data['unit_count']}  "
        f"summary={upload_data['summary']!r}"
    )

    # ------------------------------------------------------------------
    # Step 2: Edit  (DocumentEditor.edit mocked)
    # ------------------------------------------------------------------
    with patch.object(_editor, "edit", return_value=MOCK_RESULT):
        resp = client.post(
            f"/documents/{collection_name}/edit",
            json={"request": "첫 번째 단락을 간결하게 수정해줘"},
        )

    assert resp.status_code == 200, f"Edit failed ({resp.status_code}): {resp.text}"
    edit_data = resp.json()

    assert edit_data["valid"] is True
    assert edit_data["before"] == "원본 텍스트"
    assert edit_data["after"] == "수정된 텍스트입니다."
    assert edit_data["patch"] is not None
    assert edit_data["patch"]["unit_id"] == "p_1"
    assert edit_data["patch"]["field"] == "text"
    assert edit_data["error"] is None

    print(
        f"  [edit]   before={edit_data['before']!r}  "
        f"after={edit_data['after']!r}  "
        f"patch_unit={edit_data['patch']['unit_id']}"
    )

    # ------------------------------------------------------------------
    # Step 3: Approve  (real HwpxReconstructor)
    # ------------------------------------------------------------------
    resp = client.post(
        f"/documents/{collection_name}/approve",
        json={
            "patch": edit_data["patch"],
            "output_filename": "e2e_output.hwpx",
        },
    )

    assert resp.status_code == 200, f"Approve failed ({resp.status_code}): {resp.text}"
    approve_data = resp.json()

    assert "download_url" in approve_data
    expected_url = f"/documents/{collection_name}/download/e2e_output.hwpx"
    assert approve_data["download_url"] == expected_url

    print(f"  [approve] download_url={approve_data['download_url']!r}")

    # ------------------------------------------------------------------
    # Step 4: Download
    # ------------------------------------------------------------------
    resp = client.get(f"/documents/{collection_name}/download/e2e_output.hwpx")

    assert resp.status_code == 200, f"Download failed ({resp.status_code}): {resp.text}"
    content_type = resp.headers.get("content-type", "")
    assert "octet-stream" in content_type, f"Unexpected content-type: {content_type}"

    print(
        f"  [download] status=200  "
        f"content-type={content_type}  "
        f"size={len(resp.content)} bytes"
    )

    # ------------------------------------------------------------------
    # Step 5: Validate output is a valid HWPX (ZIP archive)
    # ------------------------------------------------------------------
    assert OUTPUT_PATH.exists(), f"Output file not found at {OUTPUT_PATH}"
    assert zipfile.is_zipfile(str(OUTPUT_PATH)), "Output file is not a valid ZIP/HWPX"

    with zipfile.ZipFile(str(OUTPUT_PATH)) as zf:
        names = zf.namelist()
        assert any("section" in n.lower() for n in names), (
            f"No section file found in ZIP entries: {names}"
        )
        print(f"  [zip]    entries={names}")
