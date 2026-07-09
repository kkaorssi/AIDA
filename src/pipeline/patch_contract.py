"""Engine-agnostic Patch contract (Phase 4).

AIDA emits ``Patch`` objects that describe *what* to write, *where*, and in
*what shape*.  A document engine adapter (e.g. ``HwpxEngineAdapter``) resolves
the target locator and applies the op against its underlying document format.

Patches are a narrow, beta-oriented DSL.  Structural ops (insert_bullet,
replace_table, etc.) are intentionally deferred until the engine seam is
stable.
"""

from __future__ import annotations

from dataclasses import dataclass, field, asdict

from src.pipeline.models import EditPatch

# ---------------------------------------------------------------------------
# Op constants
# ---------------------------------------------------------------------------

OP_SET_TEXT = "set_text"           # paragraph or table_cell text (single line)
OP_SET_TITLE = "set_title"         # heading title
OP_SET_CELL_LINES = "set_cell_lines"  # multi-line table cell
OP_SKIP = "skip"                   # no-op (carries reasoning for audit)

# ---------------------------------------------------------------------------
# Target kinds
# ---------------------------------------------------------------------------

KIND_PARAGRAPH = "paragraph"
KIND_HEADING = "heading"
KIND_TABLE_CELL = "table_cell"
KIND_DOCUMENT = "document"


@dataclass(frozen=True)
class PatchTarget:
    """Where to apply the patch — engine-agnostic locator."""

    unit_id: str
    kind: str = ""
    table_id: str = ""
    row: int = 0
    col: int = 0
    # v2 additive field — block-level addressing inside a multi-paragraph cell.
    # None (default) preserves all existing Stage 9 behavior unchanged.
    # When set, _apply_cell writes only to the paragraph at this 0-based index
    # and leaves all other paragraphs in the cell untouched.
    # Must NOT be encoded into unit_id (see docs/V2_GLOBAL_PLAN_SCHEMA.md §3).
    block_index: int | None = None


@dataclass(frozen=True)
class PatchValue:
    """What to write."""

    text: str = ""
    lines: tuple[str, ...] = ()


@dataclass(frozen=True)
class PatchSource:
    """Traceability metadata — why this patch was produced."""

    fill_mode: str = ""
    brief_bucket: str = ""
    template_source: str = ""
    reasoning: str = ""
    # v2 additive traceability fields — None when no ContentPlan is active.
    # Populated from WritingSpec.v2_* when available; ignored by all engine adapters.
    v2_requirement_id: str | None = None
    v2_block_id: str | None = None
    v2_category: str | None = None


@dataclass(frozen=True)
class Patch:
    """Document-engine-agnostic patch.

    Supported ``op`` values for beta: ``set_text``, ``set_title``,
    ``set_cell_lines``, ``skip``.  Structural ops (insert/delete/replace)
    are deferred until the engine seam is stable.
    """

    patch_id: str
    op: str
    target: PatchTarget
    value: PatchValue = field(default_factory=PatchValue)
    shape: str = ""
    source: PatchSource = field(default_factory=PatchSource)

    def to_json_dict(self) -> dict:
        """Serialize for logging / transport / engine API."""
        return {
            "patch_id": self.patch_id,
            "op": self.op,
            "target": asdict(self.target),
            "value": {
                "text": self.value.text,
                "lines": list(self.value.lines),
            },
            "shape": self.shape,
            "source": asdict(self.source),
        }


def patch_from_edit_patch(
    edit_patch: EditPatch,
    unit: dict,
    *,
    fill_mode: str = "",
    brief_bucket: str = "",
    template_source: str = "",
    v2_requirement_id: str | None = None,
    v2_block_id: str | None = None,
    v2_category: str | None = None,
) -> Patch:
    """Convert a legacy ``EditPatch`` + IR unit into a ``Patch``.

    Used as a bridge while callers still produce ``EditPatch``.  The engine
    adapter consumes ``Patch`` objects directly.

    The optional ``v2_*`` kwargs populate :class:`PatchSource` traceability
    fields when a ContentPlan is active.  They are ignored by all engine
    adapters and do not affect reconstruction.
    """
    utype = unit.get("$type", "")
    source = PatchSource(
        fill_mode=fill_mode,
        brief_bucket=brief_bucket,
        template_source=template_source,
        reasoning=edit_patch.reasoning,
        v2_requirement_id=v2_requirement_id,
        v2_block_id=v2_block_id,
        v2_category=v2_category,
    )

    if utype == "paragraph":
        return Patch(
            patch_id=edit_patch.unit_id,
            op=OP_SET_TEXT,
            target=PatchTarget(unit_id=edit_patch.unit_id, kind=KIND_PARAGRAPH),
            value=PatchValue(text=edit_patch.value),
            shape="paragraph",
            source=source,
        )

    if utype == "heading":
        return Patch(
            patch_id=edit_patch.unit_id,
            op=OP_SET_TITLE,
            target=PatchTarget(unit_id=edit_patch.unit_id, kind=KIND_HEADING),
            value=PatchValue(text=edit_patch.value),
            shape="heading",
            source=source,
        )

    if utype == "table_cell":
        target = PatchTarget(
            unit_id=edit_patch.unit_id,
            kind=KIND_TABLE_CELL,
            table_id=unit.get("table_id", ""),
            row=unit.get("row", 0),
            col=unit.get("col", 0),
            block_index=edit_patch.block_index,  # v2 Step 3B: copy from EditPatch
        )
        if "\n" in edit_patch.value:
            lines = tuple(ln for ln in edit_patch.value.split("\n") if ln.strip())
            if lines:
                return Patch(
                    patch_id=edit_patch.unit_id,
                    op=OP_SET_CELL_LINES,
                    target=target,
                    value=PatchValue(lines=lines),
                    shape="cell_multiline",
                    source=source,
                )
        return Patch(
            patch_id=edit_patch.unit_id,
            op=OP_SET_TEXT,
            target=target,
            value=PatchValue(text=edit_patch.value),
            shape="cell_text",
            source=source,
        )

    if utype == "document":
        return Patch(
            patch_id=edit_patch.unit_id,
            op=OP_SET_TEXT,
            target=PatchTarget(unit_id=edit_patch.unit_id, kind=KIND_DOCUMENT),
            value=PatchValue(text=edit_patch.value),
            shape="document_summary",
            source=source,
        )

    return Patch(
        patch_id=edit_patch.unit_id,
        op=OP_SKIP,
        target=PatchTarget(unit_id=edit_patch.unit_id, kind=utype),
        value=PatchValue(text=edit_patch.value),
        source=source,
    )
