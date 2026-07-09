"""Layout and formatting functions extracted from MCP server."""

from typing import Optional

from src.hwpx_engine import HwpxDocument, HP


def add_page_break(
    hwpx_path: str,
    output_path: str,
    after_text: Optional[str] = None,
    at_index: Optional[int] = None,
) -> dict:
    """Add a page break in the document."""
    doc = HwpxDocument(hwpx_path)
    doc.open()

    result = doc.add_page_break(
        after_text=after_text,
        at_index=at_index,
    )

    size = doc.save(output_path)
    return {
        'success': result,
        'output_path': output_path,
        'size': size,
    }


def set_page_number(
    hwpx_path: str,
    output_path: str,
    position: str = 'BOTTOM_CENTER',
    start_number: int = 1,
    show_on_first: bool = True,
) -> dict:
    """Configure page number display settings."""
    doc = HwpxDocument(hwpx_path)
    doc.open()

    result = doc.set_page_number(
        position=position,
        start_number=start_number,
        show_on_first=show_on_first,
    )

    size = doc.save(output_path)
    return {
        'success': result,
        'output_path': output_path,
        'size': size,
    }


def generate_toc(
    hwpx_path: str,
    output_path: str,
    insert_at_index: int = 2,
    title: str = '목  차',
    max_depth: int = 3,
    title_paraPr: str = '0',
    title_charPr: str = '0',
    entry_paraPr: str = '0',
    entry_charPr: str = '0',
) -> dict:
    """Generate a static table of contents from document headings.

    Scans for section headings (Ⅰ, Ⅱ, 1., 2., 1-1., etc.) and creates
    a formatted TOC at the specified position.
    """
    doc = HwpxDocument(hwpx_path)
    doc.open()

    count = doc.generate_toc(
        insert_at_index=insert_at_index,
        title=title,
        max_depth=max_depth,
        title_paraPr=title_paraPr,
        title_charPr=title_charPr,
        entry_paraPr=entry_paraPr,
        entry_charPr=entry_charPr,
    )

    size = doc.save(output_path)
    return {
        'success': count > 0,
        'toc_entries': count,
        'output_path': output_path,
        'size': size,
    }


def set_header_footer(
    hwpx_path: str,
    output_path: str,
    header_text: Optional[str] = None,
    footer_text: Optional[str] = None,
) -> dict:
    """Set header and/or footer text for the document."""
    doc = HwpxDocument(hwpx_path)
    doc.open()
    result = doc.set_header_footer(
        header_text=header_text,
        footer_text=footer_text,
    )
    size = doc.save(output_path)
    return {'success': result, 'output_path': output_path, 'size': size}


def add_footnote(
    hwpx_path: str,
    output_path: str,
    after_text: str,
    note_text: str,
    note_type: str = 'footnote',
) -> dict:
    """Add a footnote/endnote marker and content."""
    doc = HwpxDocument(hwpx_path)
    doc.open()
    result = doc.add_footnote(
        after_text=after_text,
        note_text=note_text,
        note_type=note_type,
    )
    size = doc.save(output_path)
    return {'success': result, 'output_path': output_path, 'size': size}


def add_list(
    hwpx_path: str,
    output_path: str,
    items: list[str],
    list_type: str = 'bullet',
    insert_after_text: Optional[str] = None,
    insert_at_index: Optional[int] = None,
) -> dict:
    """Add a bullet or numbered list."""
    doc = HwpxDocument(hwpx_path)
    doc.open()
    count = doc.add_list(
        items=items,
        list_type=list_type,
        insert_after_text=insert_after_text,
        insert_at_index=insert_at_index,
    )
    size = doc.save(output_path)
    return {'success': count > 0, 'items_added': count, 'output_path': output_path, 'size': size}


def set_columns(
    hwpx_path: str,
    output_path: str,
    col_count: int = 2,
    gap: int = 1134,
    after_text: Optional[str] = None,
    at_index: Optional[int] = None,
) -> dict:
    """Set column layout (다단 편집)."""
    doc = HwpxDocument(hwpx_path)
    doc.open()
    result = doc.set_columns(
        col_count=col_count,
        gap=gap,
        after_text=after_text,
        at_index=at_index,
    )
    size = doc.save(output_path)
    return {'success': result, 'output_path': output_path, 'size': size}


def add_watermark(
    hwpx_path: str,
    output_path: str,
    text: str = 'DRAFT',
) -> dict:
    """Add a text watermark to the document."""
    doc = HwpxDocument(hwpx_path)
    doc.open()
    result = doc.add_watermark(text=text)
    size = doc.save(output_path)
    return {'success': result, 'output_path': output_path, 'size': size}
