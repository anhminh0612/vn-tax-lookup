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


PERSONAL_RESULT_HTML = """
<table class="ta_border">
  <tr>
    <th>STT</th>
    <th>MST</th>
    <th>T&#234;n ng&#432;&#7901;i n&#7897;p thu&#7871;</th>
    <th>Cơ quan thuế quản lý</th>
    <th>Trạng thái MST</th>
  </tr>
  <tr>
    <td>1</td>
    <td>012345678901</td>
    <td><div><b>NGUYỄN VĂN A</b></div></td>
    <td>Thuế Thành phố Hồ Chí Minh</td>
    <td>NNT đang hoạt động</td>
  </tr>
</table>
"""


def test_parse_personal_result_table_with_html_entities():
    parsed = parse_result(PERSONAL_RESULT_HTML, tax_code='012345678901')
    assert parsed is not None
    assert parsed['company_name'] == 'NGUYỄN VĂN A'
    assert parsed['address'] == ''
    assert parsed['tax_status'] == 'NNT đang hoạt động'
    assert 'response_tax_code' not in parsed


def test_parse_result_rejects_different_tax_code():
    assert parse_result(PERSONAL_RESULT_HTML, tax_code='099999999999') is None


def test_captcha_rejected_reads_html_entities():
    from vn_tax_lookup.clients.gdt_captcha import (
        CAPTCHA_REJECTED_MARKER,
        captcha_rejected,
    )

    html = '<p style=\'color:red;\'>Vui l&#242;ng nh&#7853;p &#273;&#250;ng m&#227; x&#225;c nh&#7853;n!</p>'
    assert CAPTCHA_REJECTED_MARKER not in html.lower()
    assert captcha_rejected(html)


def test_curl_command_is_an_argument_list():
    from vn_tax_lookup.clients.gdt_captcha import _curl_command

    cmd = _curl_command(
        'curl',
        url='https://example.test/tcnnt/mstcn.jsp',
        cookie='cookies.txt',
        dest='body.bin',
        referer='https://example.test/tcnnt/mstcn.jsp',
        data={
            'cm': 'cm',
            'mst': '012345678901',
            'fullname': '',
            'address': '',
            'cmt': '',
            'captcha': 'abcd',
        },
    )
    assert isinstance(cmd, list)
    assert cmd[0] == 'curl'
    assert '--http1.1' in cmd
    payload = cmd[cmd.index('--data') + 1]
    assert 'mst=012345678901' in payload
    assert 'cmt=' in payload
    assert 'captcha=abcd' in payload


class _ScriptedTransport:
    def __init__(self, steps):
        self.steps = list(steps)
        self.posts = []

    def get(self, url, referer=None):
        kind, payload = self.steps.pop(0)
        assert kind == 'get'
        return payload

    def post(self, url, data, referer=None):
        kind, payload = self.steps.pop(0)
        assert kind == 'post'
        self.posts.append(data)
        return payload


def test_lookup_retries_entity_encoded_captcha_then_parses_name():
    from unittest.mock import patch
    from vn_tax_lookup.clients.gdt_captcha import PERSONAL_FORM, lookup_gdt_captcha

    rejected = (
        200,
        "<p>Vui l&#242;ng nh&#7853;p &#273;&#250;ng m&#227; x&#225;c nh&#7853;n!</p>",
    )
    transport = _ScriptedTransport([
        ('get', (200, b'form')),
        ('get', (200, b'png')),
        ('post', rejected),
        ('get', (200, b'form')),
        ('get', (200, b'png')),
        ('post', (200, PERSONAL_RESULT_HTML)),
    ])
    with patch('vn_tax_lookup.clients.gdt_captcha._ensure_ocr_installed'), \
         patch('vn_tax_lookup.clients.gdt_captcha.solve_captcha', return_value='ab12'):
        parsed = lookup_gdt_captcha(
            '012345678901',
            form_page=PERSONAL_FORM,
            transport=transport,
        )
    assert parsed['company_name'] == 'NGUYỄN VĂN A'
    assert parsed['tax_status'] == 'NNT đang hoạt động'
    assert transport.posts[0]['mst'] == '012345678901'
    assert transport.posts[0]['cmt'] == ''
    assert transport.posts[0]['captcha'] == 'ab12'


def test_lookup_opens_circuit_on_post_429():
    from unittest.mock import patch
    from vn_tax_lookup.cache import MemoryCache
    from vn_tax_lookup.clients.gdt_captcha import (
        BLOCKED_CACHE_KEY,
        lookup_gdt_captcha,
    )
    from vn_tax_lookup.exceptions import GdtBlockedError
    import pytest

    cache = MemoryCache()
    transport = _ScriptedTransport([
        ('get', (200, b'form')),
        ('get', (200, b'png')),
        ('post', (429, 'Too Many Requests')),
    ])
    with patch('vn_tax_lookup.clients.gdt_captcha._ensure_ocr_installed'), \
         patch('vn_tax_lookup.clients.gdt_captcha.solve_captcha', return_value='ab12'):
        with pytest.raises(GdtBlockedError):
            lookup_gdt_captcha('012345678901', cache_store=cache, transport=transport)
    assert cache.get(BLOCKED_CACHE_KEY) is True
