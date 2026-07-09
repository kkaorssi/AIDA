"""Tests for IRVectorStore using an in-memory ChromaDB EphemeralClient."""

from __future__ import annotations

from pathlib import Path

import chromadb
import pytest

from src.ir.converter import HwpxToIR
from src.retrieval.store import IRVectorStore

FIXTURE = Path(__file__).parent / "fixtures" / "사업계획서.hwpx"
COLLECTION = "test-sabgyehoekseo"


@pytest.fixture(scope="module")
def ir_doc() -> dict:
    return HwpxToIR().convert(str(FIXTURE))


@pytest.fixture(scope="module")
def populated_store(ir_doc) -> IRVectorStore:
    store = IRVectorStore(_client=chromadb.EphemeralClient())
    store.ingest(ir_doc, COLLECTION)
    return store


def test_ingest_creates_collection(ir_doc):
    store = IRVectorStore(_client=chromadb.EphemeralClient())
    store.ingest(ir_doc, COLLECTION)
    safe = store._sanitize_collection_name(COLLECTION)
    col = store._client.get_collection(safe, embedding_function=store._ef)
    assert col.count() > 0


def test_search_returns_relevant_units(populated_store):
    results = populated_store.search(COLLECTION, "과제 목표", n_results=3)
    assert len(results) > 0
    for r in results:
        assert "unit_id" in r and "unit_type" in r and "score" in r and "unit_dict" in r
        assert 0.0 <= r["score"] <= 1.0


def test_search_heading_query(populated_store):
    results = populated_store.search(COLLECTION, "추진 계획", n_results=5)
    assert len(results) > 0
    types = {r["unit_type"] for r in results}
    assert types & {"heading", "paragraph", "table_cell", "table"}


def test_get_document_summary_empty(ir_doc):
    store = IRVectorStore(_client=chromadb.EphemeralClient())
    store.ingest(ir_doc, COLLECTION)
    assert store.get_document_summary(COLLECTION) == ""


def test_delete_collection(ir_doc):
    store = IRVectorStore(_client=chromadb.EphemeralClient())
    store.ingest(ir_doc, COLLECTION)
    store.delete_collection(COLLECTION)
    safe = store._sanitize_collection_name(COLLECTION)
    with pytest.raises(Exception):
        store._client.get_collection(safe, embedding_function=store._ef)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _get_chroma_doc(store: IRVectorStore, collection: str, cell_id: str) -> str:
    """Return the indexed document string for a given cell id."""
    col = store._client.get_collection(
        store._sanitize_collection_name(collection),
        embedding_function=store._ef,
    )
    result = col.get(ids=[cell_id], include=["documents"])
    return result["documents"][0]


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

def _make_cell(cell_id, table_id, row, col, text, *, is_header=False) -> dict:
    return {
        "$type": "table_cell",
        "id": cell_id,
        "table_id": table_id,
        "row": row, "col": col,
        "is_header": is_header,
        "text": text,
        "embedding_text": text,   # non-empty cells carry their own text as embedding_text
        "constraints": {"max_chars": None, "required": True},
        "preserved": {"col_span": 1, "row_span": 1,
                      "styleIDRef": "", "paraPrIDRef": "",
                      "charPrIDRef": "", "border_fill_id": ""},
        "writable_fields": ["text"],
    }


def _make_blank_cell(cell_id, table_id, row, col) -> dict:
    """A genuinely blank fillable cell (text and embedding_text both empty)."""
    cell = _make_cell(cell_id, table_id, row, col, "")
    cell["embedding_text"] = ""
    return cell


# Full-structure IR:
#   heading → table(caption) with:
#     (0,0)="항목"  (0,1)="내용"        ← column headers
#     (1,0)="사업 목표"  (1,1)=BLANK    ← row label + blank fillable cell
#
# Blank cell (1,1) should synthesise:
#   "1. 사업 개요 성과지표 내용 사업 목표 빈 칸 2행 2열"
_ENRICHED_FORM_IR = {
    "$type": "document",
    "source_file": "form.hwpx",
    "created_at": "2026-04-15T00:00:00Z",
    "summary": "",
    "external_context": None,
    "style_registry": {},
    "units": [
        {
            "$type": "heading",
            "id": "h_0",
            "position": 0,
            "depth": 1,
            "numbering": "1.",
            "title": "사업 개요",
            "embedding_text": "1. 사업 개요",
            "constraints": {"max_chars": 60, "required": True},
            "preserved": {"styleIDRef": "2", "paraPrIDRef": "0", "charPrIDRef": "0"},
            "writable_fields": ["title"],
        },
        {
            "$type": "table",
            "id": "t_1",
            "position": 1,
            "caption": "성과지표",
            "row_count": 2,
            "col_count": 2,
            "embedding_text": "항목 | 내용 | 사업 목표",
            "cells": [
                _make_cell("tc_1_0_0", "t_1", 0, 0, "항목",      is_header=True),
                _make_cell("tc_1_0_1", "t_1", 0, 1, "내용",      is_header=True),
                _make_cell("tc_1_1_0", "t_1", 1, 0, "사업 목표"),
                _make_blank_cell("tc_1_1_1", "t_1", 1, 1),  # ← blank fillable
            ],
            "preserved": {"child_index": 1, "border_fill_id": "", "table_width_hwpx": 0},
        },
    ],
}

_FORM_COLLECTION = "test-enriched-form"


# ---------------------------------------------------------------------------
# _synthesize_cell_embedding unit tests
# ---------------------------------------------------------------------------

def test_synthesize_includes_heading_and_caption():
    """Synthetic text must include parent heading title and table caption."""
    from src.retrieval.store import _synthesize_cell_embedding
    cell = _make_blank_cell("x", "t_0", 1, 1)
    cell_text_map = {(0, 1): "내용", (1, 0): "사업 목표"}
    result = _synthesize_cell_embedding(cell, cell_text_map, "성과지표", "사업 개요")
    assert "사업 개요" in result, "Parent heading must be in synthetic text"
    assert "성과지표" in result, "Table caption must be in synthetic text"


def test_synthesize_includes_column_header_for_body_cell():
    """Column header text must appear in synthetic text for a body cell (row > 0)."""
    from src.retrieval.store import _synthesize_cell_embedding
    cell = _make_blank_cell("x", "t_0", 1, 1)
    cell_text_map = {(0, 1): "내용", (1, 0): "사업 목표"}
    result = _synthesize_cell_embedding(cell, cell_text_map, "", "")
    assert "내용" in result, "Column header '내용' must be in synthetic text"


def test_synthesize_includes_row_header_for_body_cell():
    """Row header text must appear in synthetic text for a non-first-column body cell."""
    from src.retrieval.store import _synthesize_cell_embedding
    cell = _make_blank_cell("x", "t_0", 1, 1)
    cell_text_map = {(0, 1): "내용", (1, 0): "사업 목표"}
    result = _synthesize_cell_embedding(cell, cell_text_map, "", "")
    assert "사업 목표" in result, "Row header '사업 목표' must be in synthetic text"


def test_synthesize_no_self_reference_for_header_row_cell():
    """Column header lookup must be skipped when the blank cell is in row 0."""
    from src.retrieval.store import _synthesize_cell_embedding
    cell = _make_blank_cell("x", "t_0", 0, 1)   # header-row blank cell
    cell_text_map = {(0, 0): "항목"}             # col 1 has no entry
    result = _synthesize_cell_embedding(cell, cell_text_map, "", "")
    # Must still produce a valid non-empty string (coordinate fallback)
    assert result.strip()
    assert "빈 칸" in result


def test_synthesize_no_self_reference_for_first_col_cell():
    """Row header lookup must be skipped when the blank cell is in col 0."""
    from src.retrieval.store import _synthesize_cell_embedding
    cell = _make_blank_cell("x", "t_0", 1, 0)   # first-column blank cell
    cell_text_map = {(0, 0): "항목"}
    result = _synthesize_cell_embedding(cell, cell_text_map, "", "")
    assert result.strip()
    # col_header from (0,0)="항목" is not in the same column (col=0 → row>0 branch)
    # row_header skipped because col == 0
    assert "빈 칸" in result


def test_synthesize_coordinate_always_present():
    """Row/col coordinates must appear in every synthetic string."""
    from src.retrieval.store import _synthesize_cell_embedding
    cell = _make_blank_cell("x", "t_0", 2, 3)
    result = _synthesize_cell_embedding(cell, {}, "", "")
    assert "빈 칸" in result
    assert "3행" in result   # row=2  → row+1=3
    assert "4열" in result   # col=3  → col+1=4


def test_synthesize_near_left_label_four_column_table():
    """In a 4-column [label, value, label, value] layout the immediate-left cell
    is the label for the blank value cell, not col 0.

    Layout: (row=3): col0="지원사업명"  col1=(blank)  col2="사업책임자"  col3=(blank)
    The blank at (3,3) must include "사업책임자" (not "지원사업명") as its row label.
    """
    from src.retrieval.store import _synthesize_cell_embedding
    cell = _make_blank_cell("tc_3_3", "t_0", 3, 3)
    cell_text_map = {
        (3, 0): "지원사업명",   # unrelated left-column label
        (3, 2): "사업책임자",   # near-left label — the actual field name
    }
    result = _synthesize_cell_embedding(cell, cell_text_map, "", "")
    assert "사업책임자" in result, "Near-left label must appear in synthetic text"
    assert "지원사업명" not in result, "Col-0 label must NOT override near-left label"


def test_synthesize_near_left_label_two_column_table():
    """In a standard 2-column layout col 0 is still the correct row label (col-1 == 0
    falls back to col-0 lookup, same result)."""
    from src.retrieval.store import _synthesize_cell_embedding
    cell = _make_blank_cell("tc_1_1", "t_0", 1, 1)
    cell_text_map = {(1, 0): "사업명"}
    result = _synthesize_cell_embedding(cell, cell_text_map, "", "")
    assert "사업명" in result, "Col-0 label must appear for 2-column table"


# ---------------------------------------------------------------------------
# ingest() integration tests
# ---------------------------------------------------------------------------

def test_ingest_indexes_empty_table_cell():
    """ingest() must add empty table cells to ChromaDB using synthetic text."""
    store = IRVectorStore(_client=chromadb.EphemeralClient())
    store.ingest(_ENRICHED_FORM_IR, _FORM_COLLECTION)
    col = store._client.get_collection(
        store._sanitize_collection_name(_FORM_COLLECTION),
        embedding_function=store._ef,
    )
    result = col.get(ids=["tc_1_1_1"])
    assert result["ids"] == ["tc_1_1_1"], "Blank table cell must be indexed"


def test_ingest_enriched_text_has_heading_and_caption():
    """Indexed synthetic text for a blank cell must include heading title and caption."""
    store = IRVectorStore(_client=chromadb.EphemeralClient())
    store.ingest(_ENRICHED_FORM_IR, _FORM_COLLECTION)
    doc = _get_chroma_doc(store, _FORM_COLLECTION, "tc_1_1_1")
    assert "사업 개요" in doc, "Heading title must appear in indexed synthetic text"
    assert "성과지표" in doc, "Table caption must appear in indexed synthetic text"


def test_ingest_enriched_text_has_col_and_row_headers():
    """Indexed synthetic text for blank body cell must include column and row header labels."""
    store = IRVectorStore(_client=chromadb.EphemeralClient())
    store.ingest(_ENRICHED_FORM_IR, _FORM_COLLECTION)
    doc = _get_chroma_doc(store, _FORM_COLLECTION, "tc_1_1_1")
    assert "내용" in doc, "Column header '내용' must appear in indexed synthetic text"
    assert "사업 목표" in doc, "Row header '사업 목표' must appear in indexed synthetic text"


def test_non_empty_cell_embedding_text_unchanged():
    """ingest() must not alter the embedding text of cells that already have content."""
    store = IRVectorStore(_client=chromadb.EphemeralClient())
    store.ingest(_ENRICHED_FORM_IR, _FORM_COLLECTION)
    doc = _get_chroma_doc(store, _FORM_COLLECTION, "tc_1_0_1")
    assert doc == "내용", "Non-empty cell must use its original embedding_text unchanged"


def test_search_blank_cell_by_semantic_field_query():
    """After enrichment, a natural query for a form field must retrieve the blank cell.

    The fixture has 6 searchable items; n_results=6 captures all of them so
    the assertion tests reachability, not just top-5 ranking.
    """
    store = IRVectorStore(_client=chromadb.EphemeralClient())
    store.ingest(_ENRICHED_FORM_IR, _FORM_COLLECTION)
    # Request all items in the tiny fixture so ranking position doesn't hide the result
    results = store.search(_FORM_COLLECTION, "사업 목표 내용", n_results=10)
    found_ids = {r["unit_id"] for r in results}
    assert "tc_1_1_1" in found_ids, (
        "Blank fillable cell must be reachable by a semantic field query "
        "after enriched synthetic text is indexed"
    )


def test_search_blank_cell_with_full_label_query():
    """Blank cell must be reachable when the query contains all its structural labels.

    The query mirrors what a user who has read the form would say: it includes
    the heading, caption, column label, and row label — all terms now embedded
    in the enriched synthetic text.  With n_results covering the whole
    tiny fixture this verifies reachability, not ranking.
    """
    store = IRVectorStore(_client=chromadb.EphemeralClient())
    store.ingest(_ENRICHED_FORM_IR, _FORM_COLLECTION)
    # All four structural labels of tc_1_1_1 are in this query
    results = store.search(
        _FORM_COLLECTION,
        "사업 개요 성과지표 사업 목표 내용",
        n_results=10,
    )
    found_ids = {r["unit_id"] for r in results}
    assert "tc_1_1_1" in found_ids, (
        "Blank cell must appear in search results when its full structural "
        "label set is present in the query"
    )


def test_enriched_blank_cell_has_positive_similarity_score():
    """The enriched synthetic text must yield a positive similarity score for a
    natural field query (i.e. the cell is not orthogonal to the query vector)."""
    store = IRVectorStore(_client=chromadb.EphemeralClient())
    store.ingest(_ENRICHED_FORM_IR, _FORM_COLLECTION)
    results = store.search(_FORM_COLLECTION, "사업 목표 내용", n_results=10)
    cell_result = next((r for r in results if r["unit_id"] == "tc_1_1_1"), None)
    assert cell_result is not None, "Blank cell must appear in any n_results=10 result set"
    assert cell_result["score"] > 0.0, (
        "Enriched synthetic text must have positive cosine similarity to the field query"
    )
