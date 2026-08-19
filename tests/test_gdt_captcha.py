"""Unit tests for GDT captcha client parser and representative ID masking."""
from vn_tax_lookup.clients.gdt_captcha import (
    _sanitize_representative,
    _parse_column_table,
    _parse_label_table,
    parse_result,
)
from bs4 import BeautifulSoup


def test_sanitize_representative():
    # 12-digit ID masking
    assert _sanitize_representative("079000000001") == "079***0001"
    # 9-digit ID masking
    assert _sanitize_representative("025123456") == "025***3456"
    # Name with ID
    assert _sanitize_representative("NGUYỄN VĂN A - 079000000001") == "NGUYỄN VĂN A - 079***0001"
    # Empty string
    assert _sanitize_representative("") == ""


def test_parse_column_table_with_masked_rep():
    html = """
    <table>
        <tr>
            <th>STT</th>
            <th>Mã số thuế</th>
            <th>Tên người nộp thuế</th>
            <th>Địa chỉ</th>
            <th>Số CMT / Căn cước</th>
        </tr>
        <tr>
            <td>1</td>
            <td>0100109106</td>
            <td>TẬP ĐOÀN VIỄN THÔNG QUÂN ĐỘI</td>
            <td>Lô D26 Cầu Giấy, Hà Nội</td>
            <td>079000000001</td>
        </tr>
    </table>
    """
    soup = BeautifulSoup(html, 'html.parser')
    rows = soup.find('table').select('tr')
    parsed = _parse_column_table(rows)

    assert parsed is not None
    assert parsed['company_name'] == "TẬP ĐOÀN VIỄN THÔNG QUÂN ĐỘI"
    assert parsed['address'] == "Lô D26 Cầu Giấy, Hà Nội"
    assert parsed['representative'] == "079***0001"


def test_parse_label_table_with_masked_rep():
    html = """
    <table>
        <tr>
            <td>Tên người nộp thuế</td>
            <td>CÔNG TY DEMO</td>
        </tr>
        <tr>
            <td>Địa chỉ trụ sở</td>
            <td>Quận 1, TP Hồ Chí Minh</td>
        </tr>
        <tr>
            <td>Người đại diện pháp luật</td>
            <td>Trần Văn B (025123456)</td>
        </tr>
    </table>
    """
    soup = BeautifulSoup(html, 'html.parser')
    rows = soup.find('table').select('tr')
    parsed = _parse_label_table(rows)

    assert parsed is not None
    assert parsed['company_name'] == "CÔNG TY DEMO"
    assert parsed['address'] == "Quận 1, TP Hồ Chí Minh"
    assert parsed['representative'] == "Trần Văn B (025***3456)"


def test_parse_result_integration():
    html = """
    <html>
    <body>
        <table>
            <tr>
                <th>Tên người nộp thuế</th>
                <th>Địa chỉ</th>
                <th>Số CMT</th>
            </tr>
            <tr>
                <td>CÔNG TY CỔ PHẦN ABC</td>
                <td>Hà Nội</td>
                <td>012345678901</td>
            </tr>
        </table>
    </body>
    </html>
    """
    parsed = parse_result(html)
    assert parsed is not None
    assert parsed['company_name'] == "CÔNG TY CỔ PHẦN ABC"
    assert parsed['representative'] == "012***8901"


def test_solve_captcha_mock():
    import io
    from PIL import Image
    from unittest.mock import patch, MagicMock
    from vn_tax_lookup.clients.gdt_captcha import solve_captcha

    # Create dummy RGBA image
    img = Image.new('RGBA', (100, 40), (255, 255, 255, 255))
    buf = io.BytesIO()
    img.save(buf, format='PNG')
    png_bytes = buf.getvalue()

    mock_ocr = MagicMock()
    mock_ocr.classification.return_value = "abcd"

    with patch('vn_tax_lookup.clients.gdt_captcha._get_ocr', return_value=mock_ocr):
        code = solve_captcha(png_bytes)
        assert code == "abcd"


def test_get_ocr_missing_ddddocr():
    import pytest
    from unittest.mock import patch
    import vn_tax_lookup.clients.gdt_captcha as gc
    from vn_tax_lookup.exceptions import ProviderUnavailable

    with patch.object(gc, '_ocr_engine', None), \
         patch.dict('sys.modules', {'ddddocr': None}):
        with pytest.raises(ProviderUnavailable):
            gc._get_ocr()
