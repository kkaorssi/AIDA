"""Table operations extracted from MCP server."""

from typing import Optional

from src.hwpx_engine import HwpxDocument, HP


def create_table(
    hwpx_path: str,
    output_path: str,
    headers: list[str],
    rows: list[list[str]],
    insert_after_text: Optional[str] = None,
    insert_at_index: Optional[int] = None,
    table_width_cm: float = 16.0,
    border_fill_id: str = '6',
    header_border_fill_id: str = '13',
    header_style: Optional[dict] = None,
    body_style: Optional[dict] = None,
) -> dict:
    """Create a new table in an HWPX document.

    Creates a properly formatted table with visible borders and optional
    header background color. Cell borders use borderFillIDRef on hp:tc element.

    Use analyze_template to find available borderFillIDRef values:
    - ID with solid borders for body cells
    - ID with solid borders + background color for header cells
    """
    doc = HwpxDocument(hwpx_path)
    doc.open()

    result = doc.create_table(
        headers=headers,
        rows=rows,
        insert_after_text=insert_after_text,
        insert_at_index=insert_at_index,
        table_width_cm=table_width_cm,
        border_fill_id=border_fill_id,
        header_border_fill_id=header_border_fill_id,
        header_style=header_style,
        body_style=body_style,
    )

    size = doc.save(output_path)
    return {
        'success': result,
        'output_path': output_path,
        'size': size,
        'table_info': {
            'columns': len(headers),
            'rows': 1 + len(rows),
        }
    }


def create_merged_table(
    hwpx_path: str,
    output_path: str,
    cell_data: list[dict],
    num_cols: int,
    insert_after_text: Optional[str] = None,
    insert_at_index: Optional[int] = None,
    table_width_cm: float = 16.0,
    border_fill_id: str = '6',
) -> dict:
    """Create a table with merged cells (colSpan/rowSpan).

    Cells covered by spans are automatically omitted.
    Only define the top-left cell of each merged area.

    cell_data: list of dicts with keys: row, col, text, colSpan, rowSpan,
               borderFillIDRef (optional), style (optional)
    """
    doc = HwpxDocument(hwpx_path)
    doc.open()

    result = doc.create_merged_table(
        cell_data=cell_data,
        num_cols=num_cols,
        insert_after_text=insert_after_text,
        insert_at_index=insert_at_index,
        table_width_cm=table_width_cm,
        border_fill_id=border_fill_id,
    )

    size = doc.save(output_path)
    return {
        'success': result,
        'output_path': output_path,
        'size': size,
    }


def create_border_fill(
    hwpx_path: str,
    output_path: str,
    border_type: str = 'SOLID',
    border_width: str = '0.12 mm',
    border_color: str = '#000000',
    fill_color: Optional[str] = None,
) -> dict:
    """Create a new borderFill definition in header.xml.

    Returns the new borderFillIDRef that can be used in create_table
    or create_merged_table for custom borders and background colors.
    """
    doc = HwpxDocument(hwpx_path)
    doc.open()

    new_id = doc.create_border_fill(
        border_type=border_type,
        border_width=border_width,
        border_color=border_color,
        fill_color=fill_color,
    )

    size = doc.save(output_path)
    return {
        'success': True,
        'border_fill_id': new_id,
        'output_path': output_path,
        'size': size,
    }


def add_caption(
    hwpx_path: str,
    output_path: str,
    number: int,
    caption_type: str = '표',
    text: str = '',
    insert_after_text: Optional[str] = None,
    insert_at_index: Optional[int] = None,
    paraPrIDRef: str = '0',
    charPrIDRef: str = '0',
    styleIDRef: str = '0',
) -> dict:
    """Add a numbered caption paragraph (e.g., '표 1. 성과지표', '그림 1. 개념도')."""
    doc = HwpxDocument(hwpx_path)
    doc.open()

    result = doc.add_caption(
        caption_type=caption_type,
        number=number,
        text=text,
        insert_after_text=insert_after_text,
        insert_at_index=insert_at_index,
        paraPrIDRef=paraPrIDRef,
        charPrIDRef=charPrIDRef,
        styleIDRef=styleIDRef,
    )

    size = doc.save(output_path)
    return {
        'success': result,
        'caption': f'{caption_type} {number}. {text}',
        'output_path': output_path,
        'size': size,
    }
