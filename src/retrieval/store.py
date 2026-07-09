"""ChromaDB-backed vector store for IR units."""

from __future__ import annotations

import hashlib
import json
import os
import re
from typing import Any, Optional

import chromadb
from chromadb.utils import embedding_functions

_DOC_SUMMARY_ID = "__doc_summary__"
_VALID_RE = re.compile(r"[^a-zA-Z0-9._-]")
_EDGE_RE = re.compile(r"^[^a-zA-Z0-9]+|[^a-zA-Z0-9]+$")


def _synthesize_cell_embedding(
    cell: dict,
    cell_text_map: dict[tuple[int, int], str],
    caption: str,
    heading_title: str,
) -> str:
    """Build a synthetic embedding string for a blank table cell.

    Uses available structural labels in enrichment-priority order:
      1. parent heading title
      2. table caption
      3. column header text  (cell at row=0, same column — only when row > 0)
      4. row header text     (cell at same row, col=0  — only when col > 0)
      5. row/col coordinate  (always appended as unique fallback)

    Args:
        cell:          The blank IR table cell dict.
        cell_text_map: Pre-built ``{(row, col): text}`` map for all non-empty
                       cells in the same table.
        caption:       Table caption string (may be empty).
        heading_title: Title of the most recent preceding heading (may be empty).

    Returns:
        A non-empty string suitable for ChromaDB embedding.
    """
    row, col = cell.get("row", 0), cell.get("col", 0)
    parts: list[str] = []

    if heading_title:
        parts.append(heading_title)
    if caption:
        parts.append(caption)

    # Column header: the cell in the same column on the header row.
    # Skip when this cell itself is on the header row (row == 0) to avoid
    # circular self-reference.
    if row > 0:
        col_header = cell_text_map.get((0, col), "")
        if col_header:
            parts.append(col_header)

    # Row header: the label cell on the same row.
    # In a standard 2-column [label, value] layout col 0 is the label.
    # In a 4-column [label, value, label, value] layout the immediate left
    # neighbour (col-1) is the label for this value column — prefer it over
    # col 0 so that, e.g., "사업책임자" at (row, 2) is captured for the blank
    # value cell at (row, 3) instead of the unrelated cell at (row, 0).
    if col > 0:
        near_left = cell_text_map.get((row, col - 1), "") if col > 1 else ""
        row_header = near_left or cell_text_map.get((row, 0), "")
        if row_header:
            parts.append(row_header)

    # Coordinate fallback — always appended so the result is never empty and
    # so cells that share the same header labels remain distinguishable.
    parts.append(f"빈 칸 {row + 1}행 {col + 1}열")
    return " ".join(parts)


def _sanitize_collection_name(name: str) -> str:
    sanitized = _VALID_RE.sub("-", name)
    sanitized = _EDGE_RE.sub("", sanitized)
    if len(sanitized) < 3:
        h = hashlib.md5(name.encode("utf-8")).hexdigest()[:12]
        sanitized = f"doc-{h}"
    return sanitized[:512]


class IRVectorStore:
    def __init__(self, chroma_path: Optional[str] = None, _client: Optional[Any] = None) -> None:
        if _client is not None:
            self._client = _client
        else:
            path = chroma_path or os.environ.get("CHROMA_PATH", "./data/chroma")
            self._client = chromadb.PersistentClient(path=path)
        self._ef = embedding_functions.DefaultEmbeddingFunction()

    @staticmethod
    def _sanitize_collection_name(name: str) -> str:
        return _sanitize_collection_name(name)

    def _get_or_create(self, collection_name: str):
        return self._client.get_or_create_collection(
            name=_sanitize_collection_name(collection_name),
            embedding_function=self._ef,
            metadata={"hnsw:space": "cosine"},
        )

    def _get_existing(self, collection_name: str):
        return self._client.get_collection(
            name=_sanitize_collection_name(collection_name),
            embedding_function=self._ef,
        )

    def ingest(self, ir: dict, collection_name: str) -> None:
        col = self._get_or_create(collection_name)
        summary = (ir.get("summary") or "").strip()
        doc_meta = {k: v for k, v in ir.items() if k not in ("units", "style_registry")}
        col.upsert(ids=[_DOC_SUMMARY_ID], documents=[summary or " "],
                   metadatas=[{"unit_type": "document", "summary": summary,
                                "unit_json": json.dumps(doc_meta, ensure_ascii=False)}])
        ids, documents, metadatas = [], [], []
        last_heading_title: str = ""
        for unit in ir.get("units", []):
            # Track the most recent heading so table cells can inherit its label.
            if unit.get("$type") == "heading":
                last_heading_title = (unit.get("title") or "").strip()

            et = (unit.get("embedding_text") or "").strip()
            if not et:
                continue
            ids.append(unit["id"])
            documents.append(et)
            metadatas.append({"unit_type": unit["$type"],
                               "unit_json": json.dumps(unit, ensure_ascii=False)})
            if unit["$type"] == "table":
                caption = (unit.get("caption") or "").strip()
                # Pre-build a (row, col) → text map so column/row header lookup
                # is O(1) per cell instead of O(n) per cell.
                cell_text_map: dict[tuple[int, int], str] = {
                    (c.get("row", 0), c.get("col", 0)): (c.get("text") or "").strip()
                    for c in unit.get("cells", [])
                    if (c.get("text") or "").strip()
                }
                for cell in unit.get("cells", []):
                    ct = (cell.get("embedding_text") or "").strip()
                    if not ct:
                        ct = _synthesize_cell_embedding(
                            cell, cell_text_map, caption, last_heading_title
                        )
                    ids.append(cell["id"])
                    documents.append(ct)
                    metadatas.append({"unit_type": "table_cell",
                                      "unit_json": json.dumps(cell, ensure_ascii=False)})
        if ids:
            col.upsert(ids=ids, documents=documents, metadatas=metadatas)

    def search(self, collection_name: str, query: str, n_results: int = 5) -> list[dict]:
        col = self._get_existing(collection_name)
        content_count = max(0, col.count() - 1)
        if content_count == 0:
            return []
        actual_n = min(n_results, content_count)
        results = col.query(query_texts=[query], n_results=actual_n,
                            where={"unit_type": {"$ne": "document"}})
        output = []
        for uid, meta, distance in zip(results["ids"][0], results["metadatas"][0],
                                       results["distances"][0]):
            output.append({"unit_id": uid, "unit_type": meta["unit_type"],
                            "score": round(max(0.0, 1.0 - distance), 4),
                            "unit_dict": json.loads(meta["unit_json"])})
        return output

    def get_document_summary(self, collection_name: str) -> str:
        try:
            col = self._get_existing(collection_name)
        except Exception:
            return ""
        result = col.get(ids=[_DOC_SUMMARY_ID])
        metadatas = result.get("metadatas") or []
        return metadatas[0].get("summary", "") if metadatas else ""

    def delete_collection(self, collection_name: str) -> None:
        try:
            self._client.delete_collection(name=_sanitize_collection_name(collection_name))
        except Exception:
            pass

    def replace_collection(self, collection_name: str, ir: dict) -> None:
        """Delete the existing collection and re-ingest from *ir*.

        Used for session continuity: after an approved edit the reconstructed
        document replaces the original in the vector store so subsequent edits
        operate on the updated content.
        """
        self.delete_collection(collection_name)
        self.ingest(ir, collection_name)

    def get_units_by_section(self, collection_name: str, heading_id: str) -> list[dict]:
        """Return all top-level units that belong to the section opened by *heading_id*.

        A section spans from the heading identified by *heading_id* (exclusive)
        to the next heading at an equal or shallower depth (exclusive), ordered
        by document position.  Table cells are excluded — their parent table unit
        represents the section content.

        heading_id is not stored as a dedicated metadata field, so all
        non-document units are fetched from ChromaDB and filtered in Python.

        Returns a list of unit dicts sorted by position, or [] on any error.
        """
        try:
            col = self._get_existing(collection_name)
        except Exception:
            return []

        try:
            result = col.get(
                where={"unit_type": {"$ne": "document"}},
                include=["metadatas"],
            )
        except Exception:
            return []

        metadatas = result.get("metadatas") or []
        if not metadatas:
            return []

        # Parse unit dicts; skip table cells (sub-units covered by their parent table)
        units: list[dict] = []
        for meta in metadatas:
            if meta.get("unit_type") == "table_cell":
                continue
            try:
                u = json.loads(meta["unit_json"])
                if "position" in u:
                    units.append(u)
            except Exception:
                continue

        if not units:
            return []

        units.sort(key=lambda u: u["position"])

        # Locate the target heading
        heading_idx = next(
            (i for i, u in enumerate(units) if u.get("id") == heading_id), None
        )
        if heading_idx is None:
            return []

        heading_depth = units[heading_idx].get("depth", 1)

        # Find the closing boundary: next heading at same or shallower depth
        end_idx = len(units)
        for i in range(heading_idx + 1, len(units)):
            u = units[i]
            if u.get("$type") == "heading" and u.get("depth", 99) <= heading_depth:
                end_idx = i
                break

        return units[heading_idx + 1 : end_idx]
