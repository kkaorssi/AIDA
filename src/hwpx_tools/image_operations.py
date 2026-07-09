"""Image operations extracted from MCP server."""

from typing import Optional

from src.hwpx_engine import HwpxDocument, HP


def insert_image(
    hwpx_path: str,
    output_path: str,
    image_path: str,
    insert_after_text: Optional[str] = None,
    insert_at_index: Optional[int] = None,
    width_cm: float = 15.0,
    height_cm: Optional[float] = None,
    image_id: Optional[str] = None,
) -> dict:
    """Insert an image into an HWPX document.

    The image is embedded directly into the hwpx file (BinData/, header.xml,
    content.hpf, section0.xml all updated). Supports PNG, JPG, BMP.

    Use insert_after_text to place the image after a specific paragraph,
    or insert_at_index for precise positioning.
    """
    doc = HwpxDocument(hwpx_path)
    doc.open()

    img_id = doc.insert_image(
        image_path=image_path,
        insert_after_text=insert_after_text,
        insert_at_index=insert_at_index,
        width_cm=width_cm,
        height_cm=height_cm,
        image_id=image_id,
    )

    size = doc.save(output_path)
    return {
        'success': True,
        'image_id': img_id,
        'output_path': output_path,
        'size': size,
    }
