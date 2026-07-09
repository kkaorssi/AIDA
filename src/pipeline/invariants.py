"""InvariantExtractor — builds DocumentInvariants from a raw IR dict.

Called once inside DocumentEditor.load_document() after IR conversion.
The result is cached and passed to AnalyseStep on every edit call so the
LLM has full document structure without repeating extraction each request.

Stage A: ``extract()`` runs ``classify_ir_units()`` for slot classification.
Stage G: ``extract_scaffold()`` derives reusable Template Scaffold.
"""

from __future__ import annotations

from src.pipeline.agent import DocumentInvariants, SectionInvariant
from src.pipeline.slot_classifier import classify_ir_units
from src.pipeline.template_scaffold import TemplateScaffold, extract_template_scaffold


class InvariantExtractor:
    """Stateless structural extractor — pure IR traversal, no LLM calls."""

    @staticmethod
    def extract(ir: dict, collection_name: str) -> DocumentInvariants:
        """Build DocumentInvariants from a raw IR dict.

        Also runs slot classification on all units in-place, setting
        ``unit["slot_class"]`` on every heading, paragraph, table, table_cell,
        and image unit.

        Args:
            ir:              Raw IR dict (output of HwpxToIR.convert().to_dict()).
            collection_name: Collection key; used as document_id.

        Returns:
            DocumentInvariants with summary and section_index populated.
            style_rules and global_forbidden are empty (Phase 2 placeholders).
        """
        classify_ir_units(ir)

        summary = ir.get("summary", "")

        units = ir.get("units", [])
        heading_units = sorted(
            [u for u in units if u.get("$type") == "heading"],
            key=lambda u: u.get("position", 0),
        )

        section_index: list[SectionInvariant] = [
            SectionInvariant(
                section_id=h.get("id", ""),
                heading_title=h.get("title", ""),
                role="",
                depth=int(h.get("depth", 1)),
            )
            for h in heading_units
        ]

        return DocumentInvariants(
            document_id=collection_name,
            summary=summary,
            section_index=section_index,
            style_rules=[],
            global_forbidden=[],
        )

    @staticmethod
    def extract_scaffold(ir: dict) -> TemplateScaffold:
        """Extract a reusable Template Scaffold from a classified IR.

        Must be called after ``extract()`` (which runs slot classification).
        """
        return extract_template_scaffold(ir)
