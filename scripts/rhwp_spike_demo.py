#!/usr/bin/env python3
"""Phase 5-B spike demonstration.

Shows two things concretely:

1. The ``DocumentEngine`` seam is truly engine-agnostic — a patch stream
   produced by AIDA's draft pipeline can be applied to a backend that knows
   nothing about HWPX.  We demonstrate this with ``MemoryEngine``.

2. The ``RhwpAdapter`` stub refuses cleanly when rhwp is not available and
   reports *why* in a single ``status()`` call.

Run with::

    python scripts/rhwp_spike_demo.py

The script does not touch the default draft flow and does not require any
HWPX fixture.
"""

from __future__ import annotations

from src.doc_engine import (
    DocumentEngine,
    MemoryEngine,
    RhwpAdapter,
)
from src.pipeline.patch_contract import (
    KIND_HEADING,
    KIND_PARAGRAPH,
    KIND_TABLE_CELL,
    OP_SET_CELL_LINES,
    OP_SET_TEXT,
    OP_SET_TITLE,
    Patch,
    PatchSource,
    PatchTarget,
    PatchValue,
)


def demo_memory_engine() -> None:
    """Apply a realistic patch stream to MemoryEngine and print the snapshot."""
    print("── Demo 1: MemoryEngine (seam validation) ─────────────────")
    ir = {
        "$type": "document",
        "summary": "",
        "units": [
            {"$type": "heading", "id": "h_0"},
            {"$type": "paragraph", "id": "p_1"},
            {
                "$type": "table", "id": "t_2",
                "cells": [
                    {"$type": "table_cell", "id": "tc_2_0_0"},
                    {"$type": "table_cell", "id": "tc_2_0_1"},
                ],
            },
        ],
    }
    engine: DocumentEngine = MemoryEngine()
    engine.open("/tmp/demo.hwpx", ir)

    patches = [
        Patch(
            patch_id="h_0", op=OP_SET_TITLE,
            target=PatchTarget(unit_id="h_0", kind=KIND_HEADING),
            value=PatchValue(text="사업 개요"),
            shape="heading",
            source=PatchSource(fill_mode="llm_generate", reasoning="heading"),
        ),
        Patch(
            patch_id="p_1", op=OP_SET_TEXT,
            target=PatchTarget(unit_id="p_1", kind=KIND_PARAGRAPH),
            value=PatchValue(text="본 사업은 AI 기반 문서 자동 작성을 목표로 합니다."),
            shape="paragraph",
            source=PatchSource(fill_mode="llm_generate", reasoning="body"),
        ),
        Patch(
            patch_id="tc_2_0_0", op=OP_SET_TEXT,
            target=PatchTarget(unit_id="tc_2_0_0", kind=KIND_TABLE_CELL),
            value=PatchValue(text="AIDA"),
            shape="cell_text",
            source=PatchSource(
                fill_mode="direct_fill",
                brief_bucket="product_or_service_name",
                reasoning="Direct fill",
            ),
        ),
        Patch(
            patch_id="tc_2_0_1", op=OP_SET_CELL_LINES,
            target=PatchTarget(unit_id="tc_2_0_1", kind=KIND_TABLE_CELL),
            value=PatchValue(lines=("NLP", "RAG", "Document Automation")),
            shape="cell_multiline",
            source=PatchSource(fill_mode="template_fill"),
        ),
    ]
    for p in patches:
        engine.apply(p)

    # MemoryEngine is a DocumentEngine even though it touches no HWPX.
    assert isinstance(engine, DocumentEngine)
    snapshot = engine.snapshot()
    print(f"  applied ops: {len(snapshot['applied_ops'])}")
    print(f"  titles:      {snapshot['titles']}")
    print(f"  texts:       {snapshot['texts']}")
    print(f"  cell_lines:  {snapshot['cell_lines']}")
    print()


def demo_rhwp_adapter() -> None:
    """Show the RhwpAdapter reports status cleanly when rhwp isn't present."""
    print("── Demo 2: RhwpAdapter status (no rhwp installed) ─────────")
    adapter = RhwpAdapter()
    print(f"  isinstance(DocumentEngine): {isinstance(adapter, DocumentEngine)}")
    print(f"  is_available():             {adapter.is_available()}")
    print("  status():")
    for k, v in adapter.status().items():
        print(f"    {k}: {v}")
    print()

    print("── Demo 2b: RhwpAdapter.open raises cleanly ───────────────")
    try:
        adapter.open("/tmp/fake.hwpx", {"units": []})
    except Exception as exc:
        print(f"  {type(exc).__name__}: {exc}")
    print()


def main() -> None:
    demo_memory_engine()
    demo_rhwp_adapter()


if __name__ == "__main__":
    main()
