"""Style management functions extracted from MCP server."""

from src.hwpx_engine import HwpxDocument, HP


def setup_styles_from_template(hwpx_path: str, output_path: str) -> dict:
    """Analyze actual text formatting in template and create proper named styles.

    Scans how text is ACTUALLY formatted (not just styleIDRef) to detect:
    - 대목차(Ⅰ,Ⅱ), 중목차(1.,2.), 소목차(1-1.) heading formats
    - ㅇ/-/* body text formats
    - 표헤더/표내용 cell formats

    Creates named styles (개요1/2/3, ㅇ주요, -하위, *세부) using the
    template's EXISTING charPr/paraPr IDs. No new charPr created.

    Should be called ONCE on the template BEFORE fill_template.
    """
    doc = HwpxDocument(hwpx_path)
    doc.open()

    style_map = doc.setup_styles_from_template()

    size = doc.save(output_path)
    return {
        'success': True,
        'styles_created': style_map,
        'output_path': output_path,
        'size': size,
    }


def apply_heading_styles(hwpx_path: str, output_path: str, body_style_id: str = '1') -> dict:
    """Apply proper 개요/본문 styles to headings and body text.

    한글 문서의 올바른 스타일 계층:
    - 대목차 (Ⅰ, Ⅱ, Ⅲ): 개요1 (styleIDRef=2)
    - 중목차 (1., 2., 3.): 개요2 (styleIDRef=3)
    - 소목차 (1-1., 3-2.): 개요3 (styleIDRef=4)
    - 본문: 본문 (styleIDRef=1)

    This should be called AFTER fill_template to fix styles on all content.
    """
    doc = HwpxDocument(hwpx_path)
    doc.open()

    counts = doc.apply_heading_styles(body_style_id=body_style_id)

    size = doc.save(output_path)
    return {
        'success': True,
        'headings': counts['headings'],
        'body_paragraphs': counts['body'],
        'output_path': output_path,
        'size': size,
    }


def normalize_styles(hwpx_path: str, output_path: str, min_pt: float = 9.0,
                     target_charpr: str = '27', root_only: bool = True) -> dict:
    """Normalize font styles in an existing HWPX file.

    Finds all text runs with font size below min_pt and replaces
    their charPrIDRef with the target value. Useful for post-processing.
    """
    doc = HwpxDocument(hwpx_path)
    doc.open()

    min_height = int(min_pt * 100)
    fixed = doc.normalize_fonts(
        min_height=min_height,
        target_charpr=target_charpr,
        root_only=root_only,
    )

    size = doc.save(output_path)
    return {
        'success': True,
        'fixed_runs': fixed,
        'output_path': output_path,
        'size': size,
    }
