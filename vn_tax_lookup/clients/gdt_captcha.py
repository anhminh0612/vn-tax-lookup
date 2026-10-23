"""GDT form client with OCR captcha solving (tracuunnt.gdt.gov.vn).

Parses HTML form results from `mstdn.jsp` (Organisations) and `mstcn.jsp` (Individuals/Households).
The registry accepts the form POST from the OS curl client and answers the
Python HTTP client with HTTP 429, so the form session goes through curl when
it is on PATH.
"""
import html as html_lib
import io
import logging
import os
import re
import shutil
import subprocess
import tempfile
import uuid
from typing import Optional, Dict, Any
from urllib.parse import urlencode

import requests
from vn_tax_lookup.exceptions import GdtBlockedError, ProviderUnavailable
from vn_tax_lookup.cache import MemoryCache

logger = logging.getLogger(__name__)

GDT_BASE = 'https://tracuunnt.gdt.gov.vn'
BUSINESS_FORM = 'mstdn.jsp'
PERSONAL_FORM = 'mstcn.jsp'

BLOCKED_CACHE_KEY = 'gdt_blocked'
BLOCKED_TTL = 1800

_CERT_DIR = os.path.join(os.path.dirname(__file__), '..', 'certs')
INTERMEDIATE_CERT = os.path.abspath(
    os.path.join(_CERT_DIR, 'globalsign-rsa-ov-ssl-ca-2018.pem')
)
_ca_bundle_path: Optional[str] = None

CAPTCHA_MIN_LEN = 4
MAX_ATTEMPTS = 3
CAPTCHA_REJECTED_MARKER = 'nhập đúng mã xác nhận'
USER_AGENT = (
    'Mozilla/5.0 (Windows NT 10.0; Win64; x64) '
    'AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36'
)


def _sanitize_representative(val: str) -> str:
    """Mask citizen ID numbers (9 or 12 digits) in representative field for privacy."""
    if not val:
        return ''
    def _mask(match):
        s = match.group(0)
        return f'{s[:3]}***{s[-4:]}'
    return re.sub(r'\b\d{9}\b|\b\d{12}\b', _mask, val)


def _digits(value: str) -> str:
    return re.sub(r'\D', '', value or '')


def captcha_rejected(html: str) -> bool:
    """True when the form echoes the wrong-captcha banner.

    The live page writes that sentence with HTML entities, so a raw substring
    check never sees the marker and the next attempt is skipped.
    """
    if not html:
        return False
    return CAPTCHA_REJECTED_MARKER in html_lib.unescape(html).lower()


def ca_bundle() -> str:
    """Build or locate CA bundle including GDT intermediate certificate."""
    global _ca_bundle_path
    if _ca_bundle_path and os.path.exists(_ca_bundle_path):
        return _ca_bundle_path

    import certifi

    if not os.path.exists(INTERMEDIATE_CERT):
        logger.warning('GDT intermediate certificate missing at %s', INTERMEDIATE_CERT)
        _ca_bundle_path = certifi.where()
        return _ca_bundle_path

    fd, path = tempfile.mkstemp(prefix='gdt-ca-', suffix='.pem')
    with os.fdopen(fd, 'w', encoding='utf-8') as out:
        with open(certifi.where(), 'r', encoding='utf-8') as base:
            out.write(base.read())
        out.write('\n')
        with open(INTERMEDIATE_CERT, 'r', encoding='utf-8') as extra:
            out.write(extra.read())
    _ca_bundle_path = path
    return path


_ocr_engine = None


def _get_ocr():
    global _ocr_engine
    if _ocr_engine is None:
        try:
            import ddddocr
        except ImportError as exc:
            logger.warning('ddddocr unavailable, GDT captcha fallback skipped: %s', exc)
            raise ProviderUnavailable('ddddocr is not installed; OCR CAPTCHA fallback unavailable') from exc
        _ocr_engine = ddddocr.DdddOcr(show_ad=False)
    return _ocr_engine


def solve_captcha(png_bytes: bytes) -> str:
    """OCR CAPTCHA by flattening RGBA glyphs onto white canvas first."""
    ocr = _get_ocr()
    from PIL import Image

    image = Image.open(io.BytesIO(png_bytes))
    if image.mode in ('RGBA', 'LA', 'P'):
        image = image.convert('RGBA')
        canvas = Image.new('RGB', image.size, (255, 255, 255))
        canvas.paste(image, mask=image.split()[-1])
        image = canvas
    buffer = io.BytesIO()
    image.convert('RGB').save(buffer, 'PNG')

    return ocr.classification(buffer.getvalue()) or ''


def parse_result(html: str, tax_code: str = '') -> Optional[Dict[str, str]]:
    """Parse taxpayer fields out of GDT HTML result page.

    When ``tax_code`` is set, a row whose MST column is a different number is
    ignored so a mismatched record is not cached.
    """
    from bs4 import BeautifulSoup

    expected = _digits(tax_code)
    soup = BeautifulSoup(html, 'html.parser')
    for table in soup.find_all('table'):
        rows = table.select('tr')
        if len(rows) < 2:
            continue
        parsed = _parse_column_table(rows) or _parse_label_table(rows)
        if not parsed or not parsed.get('company_name'):
            continue
        found = _digits(parsed.pop('response_tax_code', ''))
        if expected and found and found != expected:
            continue
        return parsed
    return None


def _cells(row) -> list:
    return [cell.get_text(' ', strip=True) for cell in row.find_all(['td', 'th'])]


def _parse_column_table(rows) -> Optional[Dict[str, str]]:
    header = [text.lower() for text in _cells(rows[0])]
    if len(header) < 3:
        return None
    if not any('tên người nộp thuế' in h or 'tên tổ chức' in h for h in header):
        return None

    def column_for(*needles):
        for index, text in enumerate(header):
            if any(needle in text for needle in needles):
                return index
        return None

    name_at = column_for('tên người nộp thuế', 'tên tổ chức')
    address_at = column_for('địa chỉ')
    rep_at = column_for('số cmt', 'chứng minh thư', 'căn cước')
    tax_at = next(
        (
            index for index, text in enumerate(header)
            if text == 'mst' or text.startswith('mã số thuế')
        ),
        None,
    )
    status_at = column_for('trạng thái')
    for row in rows[1:]:
        cells = _cells(row)
        if name_at is None or name_at >= len(cells):
            continue
        name = cells[name_at].strip()
        if not name:
            continue
        raw_rep = (
            cells[rep_at].strip()
            if rep_at is not None and rep_at < len(cells) else ''
        )
        return {
            'company_name': name,
            'address': (
                cells[address_at].strip()
                if address_at is not None and address_at < len(cells) else ''
            ),
            'representative': _sanitize_representative(raw_rep),
            'tax_status': (
                cells[status_at].strip()
                if status_at is not None and status_at < len(cells) else ''
            ),
            'response_tax_code': (
                cells[tax_at].strip()
                if tax_at is not None and tax_at < len(cells) else ''
            ),
        }
    return None


def _parse_label_table(rows) -> Optional[Dict[str, str]]:
    found = {
        'company_name': '',
        'address': '',
        'representative': '',
        'tax_status': '',
        'response_tax_code': '',
    }
    for row in rows:
        cells = _cells(row)
        if len(cells) < 2:
            continue
        label, value = cells[0].lower(), cells[1].strip()
        if not value:
            continue
        if 'mã số thuế' in label or label.strip() == 'mst':
            found['response_tax_code'] = found['response_tax_code'] or value
            continue
        if 'trạng thái' in label:
            found['tax_status'] = found['tax_status'] or value
            continue
        if 'tên' in label:
            found['company_name'] = found['company_name'] or value
        elif 'địa chỉ' in label:
            found['address'] = found['address'] or value
        elif 'đại diện' in label:
            found['representative'] = found['representative'] or _sanitize_representative(value)
    return found if found['company_name'] else None


def _ensure_ocr_installed() -> None:
    """Fail before any GDT request when the captcha solver cannot load."""
    try:
        import ddddocr  # noqa: F401
    except ImportError as exc:
        raise ProviderUnavailable(
            'ddddocr is not installed; OCR CAPTCHA fallback unavailable'
        ) from exc


def _which_curl() -> Optional[str]:
    for name in ('curl.exe', 'curl'):
        found = shutil.which(name)
        if found:
            return found
    return None


def _curl_command(
    curl: str,
    *,
    url: str,
    cookie: str,
    dest: str,
    referer: Optional[str] = None,
    data: Optional[Dict[str, str]] = None,
) -> list:
    cmd = [
        curl, '-sS', '--http1.1',
        '--max-redirs', '2',
        '-c', cookie,
        '-b', cookie,
        '-A', USER_AGENT,
        '-H', 'Accept: text/html,application/xhtml+xml,application/xml;q=0.9,image/png,*/*;q=0.8',
        '-H', 'Accept-Language: vi-VN,vi;q=0.9,en;q=0.8',
        '-m', '15',
        '-o', dest,
        '-w', '%{http_code}',
    ]
    if referer:
        cmd.extend(('-e', referer, '-H', f'Origin: {GDT_BASE}'))
    if data is not None:
        cmd.extend(('--data', urlencode(data)))
    cmd.append(url)
    return cmd


class CurlTransport:
    """Form session through the OS curl binary (one cookie jar)."""

    def __init__(self, curl: str, workdir: str):
        self.curl = curl
        self.workdir = workdir
        self.cookie = os.path.join(workdir, 'cookies.txt')
        self._seq = 0
        open(self.cookie, 'a', encoding='utf-8').close()

    def get(self, url: str, referer: Optional[str] = None):
        return self._exchange(url, referer=referer)

    def post(self, url: str, data: Dict[str, str], referer: Optional[str] = None):
        status, body = self._exchange(url, referer=referer, data=data)
        return status, body.decode('utf-8', errors='replace')

    def _exchange(self, url: str, referer: Optional[str] = None, data: Optional[Dict[str, str]] = None):
        self._seq += 1
        dest = os.path.join(self.workdir, f'body-{self._seq}.bin')
        cmd = _curl_command(
            self.curl, url=url, cookie=self.cookie, dest=dest, referer=referer, data=data,
        )
        try:
            proc = subprocess.run(cmd, capture_output=True, timeout=20, check=False)
        except (OSError, subprocess.TimeoutExpired):
            raise GdtBlockedError('GDT connection failed') from None
        code_raw = proc.stdout.decode('ascii', errors='ignore').strip()
        status = int(code_raw) if code_raw.isdigit() else 0
        if proc.returncode != 0 and status == 0:
            raise GdtBlockedError('GDT connection failed')
        try:
            with open(dest, 'rb') as handle:
                body = handle.read()
        except OSError:
            raise GdtBlockedError('GDT connection failed') from None
        return status, body


class RequestsTransport:
    """Fallback form session when curl is not installed."""

    def __init__(self):
        self.session = requests.Session()
        self.session.verify = ca_bundle()
        self.session.headers.update({
            'User-Agent': USER_AGENT,
            'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
            'Accept-Language': 'vi-VN,vi;q=0.9,en;q=0.8',
        })

    def close(self) -> None:
        self.session.close()

    def get(self, url: str, referer: Optional[str] = None):
        headers = {'Referer': referer} if referer else None
        try:
            response = self.session.get(url, timeout=10, headers=headers)
        except requests.RequestException:
            raise GdtBlockedError('GDT connection failed') from None
        return response.status_code, response.content

    def post(self, url: str, data: Dict[str, str], referer: Optional[str] = None):
        headers = {
            'Content-Type': 'application/x-www-form-urlencoded',
            'Origin': GDT_BASE,
        }
        if referer:
            headers['Referer'] = referer
        try:
            response = self.session.post(url, timeout=10, headers=headers, data=data)
        except requests.RequestException:
            raise GdtBlockedError('GDT form POST failed') from None
        return response.status_code, response.text


def _remember_block(cache_store: Optional[MemoryCache]) -> None:
    if cache_store:
        cache_store.set(BLOCKED_CACHE_KEY, True, BLOCKED_TTL)


def _attempt_form(transport, tax_code: str, form_page: str, cache_store: Optional[MemoryCache]):
    url = f'{GDT_BASE}/tcnnt/{form_page}'
    for _attempt in range(MAX_ATTEMPTS):
        page_status, _page = transport.get(url)
        if page_status == 429:
            _remember_block(cache_store)
            raise GdtBlockedError('GDT rate-limited the lookup')

        captcha_status, captcha_body = transport.get(
            f'{GDT_BASE}/tcnnt/captcha.png?uid={uuid.uuid4()}',
            referer=url,
        )
        if captcha_status == 429:
            _remember_block(cache_store)
            raise GdtBlockedError('GDT rate-limited the CAPTCHA request')
        if captcha_status != 200 or not captcha_body:
            continue

        try:
            captcha = re.sub(r'[^0-9A-Za-z]', '', solve_captcha(captcha_body))
        except ProviderUnavailable:
            raise
        except Exception as exc:
            raise ProviderUnavailable(f'GDT OCR solver error: {exc}') from exc
        if len(captcha) < CAPTCHA_MIN_LEN:
            continue

        post_status, post_text = transport.post(
            url,
            {
                'cm': 'cm',
                'mst': tax_code,
                'fullname': '',
                'address': '',
                'cmt': '',
                'captcha': captcha,
            },
            referer=url,
        )
        if post_status == 429:
            _remember_block(cache_store)
            raise GdtBlockedError('GDT rate-limited the lookup')
        if post_status != 200 or captcha_rejected(post_text):
            continue
        parsed = parse_result(post_text, tax_code=tax_code)
        if parsed:
            return parsed
    return None


def lookup_gdt_captcha(
    tax_code: str,
    form_page: str = BUSINESS_FORM,
    cache_store: Optional[MemoryCache] = None,
    transport=None,
) -> Optional[Dict[str, str]]:
    """Query GDT HTML form with OCR captcha solving."""
    _ensure_ocr_installed()
    if cache_store and cache_store.get(BLOCKED_CACHE_KEY):
        raise GdtBlockedError('GDT recently rate-limited this host')

    if transport is not None:
        return _attempt_form(transport, tax_code, form_page, cache_store)

    curl = _which_curl()
    if curl:
        with tempfile.TemporaryDirectory(prefix='gdt-form-') as workdir:
            return _attempt_form(CurlTransport(curl, workdir), tax_code, form_page, cache_store)

    fallback = RequestsTransport()
    try:
        return _attempt_form(fallback, tax_code, form_page, cache_store)
    finally:
        fallback.close()
