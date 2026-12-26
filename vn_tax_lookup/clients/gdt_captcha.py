"""GDT form client with OCR captcha solving (tracuunnt.gdt.gov.vn).

Parses HTML form results from `mstdn.jsp` (Organisations) and `mstcn.jsp` (Individuals/Households).
The registry accepts the form POST from the OS curl client and answers the
Python HTTP client with HTTP 429, so the form session goes through curl when
it is on PATH.

The site balances every request over several servers, and a captcha is only
known to the server that drew it. A POST that lands elsewhere is answered with
the wrong-captcha banner and a new JSESSIONID, so the same POST is replayed with
the captcha's own session until it reaches the right server.
"""
import atexit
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
# curl.exe on Windows validates through Schannel, which fetches missing
# intermediates itself. OpenSSL builds of curl do not.
_IS_WINDOWS = os.name == 'nt'
# curl exit codes that leave an incomplete body behind an HTTP 200.
CURL_TRUNCATED_EXITS = frozenset({18, 28})
BLOCKED_STATUSES = frozenset({403, 429})

CAPTCHA_MIN_LEN = 4
MAX_ATTEMPTS = 3
# Four servers were seen in 12/2026: six tries reach the right one 82% of the time.
MAX_POSTS_PER_CAPTCHA = 6
SESSION_COOKIE = 'JSESSIONID'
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


def _base_ca_file() -> str:
    """CA file configured for this host (corporate proxy), else certifi."""
    import certifi

    for name in ('REQUESTS_CA_BUNDLE', 'CURL_CA_BUNDLE', 'SSL_CERT_FILE'):
        path = os.environ.get(name)
        if path and os.path.isfile(path):
            return path
    return certifi.where()


def _remove_file(path: str) -> None:
    try:
        os.remove(path)
    except OSError:
        pass


def ca_bundle() -> str:
    """Build or locate CA bundle including GDT intermediate certificate."""
    global _ca_bundle_path
    if _ca_bundle_path and os.path.exists(_ca_bundle_path):
        return _ca_bundle_path

    base_ca = _base_ca_file()
    if not os.path.exists(INTERMEDIATE_CERT):
        logger.warning('GDT intermediate certificate missing at %s', INTERMEDIATE_CERT)
        _ca_bundle_path = base_ca
        return _ca_bundle_path

    fd, path = tempfile.mkstemp(prefix='gdt-ca-', suffix='.pem')
    atexit.register(_remove_file, path)
    with os.fdopen(fd, 'w', encoding='utf-8') as out:
        with open(base_ca, 'r', encoding='utf-8') as base:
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
        parsed = _parse_column_table(rows, expected) or _parse_label_table(rows)
        if not parsed or not parsed.get('company_name'):
            continue
        found = _digits(parsed.pop('response_tax_code', ''))
        if expected and found and found != expected:
            continue
        return parsed
    return None


def has_result_table(html: str) -> bool:
    """True when the form ran the search, whether or not it found a record."""
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html, 'html.parser')
    return any(
        _is_result_header([text.lower() for text in _cells(row)])
        for row in soup.select('table tr:first-child')
    )


def _is_result_header(header: list) -> bool:
    return len(header) >= 3 and any(
        'tên người nộp thuế' in text or 'tên tổ chức' in text for text in header
    )


def _cells(row) -> list:
    return [cell.get_text(' ', strip=True) for cell in row.find_all(['td', 'th'])]


def _parse_column_table(rows, expected: str = '') -> Optional[Dict[str, str]]:
    """Return the first named row, or the one for ``expected`` when given."""
    header = [text.lower() for text in _cells(rows[0])]
    if not _is_result_header(header):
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
        row_tax_code = (
            cells[tax_at].strip()
            if tax_at is not None and tax_at < len(cells) else ''
        )
        if expected and _digits(row_tax_code) not in ('', expected):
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
            'response_tax_code': row_tax_code,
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
    cacert: Optional[str] = None,
    has_body: bool = False,
) -> list:
    """Build the curl argument list.

    The form body goes through stdin: arguments are visible to every user of
    the host in the process list, and the body carries a citizen ID.
    """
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
    if cacert:
        cmd.extend(('--cacert', cacert))
    if has_body:
        cmd.extend(('--data', '@-'))
    cmd.append(url)
    return cmd


class FormTransport:
    """Form session. Subclasses add ``get`` and ``post``."""

    def session_id(self) -> str:
        """Current server session, empty when the transport cannot tell."""
        return ''

    def save_session(self):
        """Return the cookies as they are now."""
        return None

    def restore_session(self, saved) -> None:
        """Put back cookies returned by :meth:`save_session`."""


class CurlTransport(FormTransport):
    """Form session through the OS curl binary (one cookie jar)."""

    def __init__(self, curl: str, workdir: str):
        self.curl = curl
        self.workdir = workdir
        self.cookie = os.path.join(workdir, 'cookies.txt')
        self._seq = 0
        open(self.cookie, 'a', encoding='utf-8').close()

    def session_id(self) -> str:
        for line in self.save_session().splitlines():
            fields = line.split('\t')
            if len(fields) >= 7 and fields[5] == SESSION_COOKIE:
                return fields[6]
        return ''

    def save_session(self) -> str:
        with open(self.cookie, 'r', encoding='utf-8') as handle:
            return handle.read()

    def restore_session(self, saved: str) -> None:
        with open(self.cookie, 'w', encoding='utf-8') as handle:
            handle.write(saved)

    def get(self, url: str, referer: Optional[str] = None):
        return self._exchange(url, referer=referer)

    def post(self, url: str, data: Dict[str, str], referer: Optional[str] = None):
        status, body = self._exchange(url, referer=referer, data=data)
        return status, body.decode('utf-8', errors='replace')

    def _exchange(self, url: str, referer: Optional[str] = None, data: Optional[Dict[str, str]] = None):
        self._seq += 1
        dest = os.path.join(self.workdir, f'body-{self._seq}.bin')
        cmd = _curl_command(
            self.curl, url=url, cookie=self.cookie, dest=dest, referer=referer,
            cacert=None if _IS_WINDOWS else ca_bundle(),
            has_body=data is not None,
        )
        body_in = urlencode(data).encode('ascii') if data is not None else b''
        try:
            proc = subprocess.run(
                cmd, input=body_in, capture_output=True, timeout=20, check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            raise GdtBlockedError('GDT connection failed') from None
        code_raw = proc.stdout.decode('ascii', errors='ignore').strip()
        status = int(code_raw) if code_raw.isdigit() else 0
        if proc.returncode in CURL_TRUNCATED_EXITS or (proc.returncode != 0 and status == 0):
            raise GdtBlockedError('GDT connection failed')
        try:
            with open(dest, 'rb') as handle:
                body = handle.read()
        except OSError:
            raise GdtBlockedError('GDT connection failed') from None
        return status, body


class RequestsTransport(FormTransport):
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

    def session_id(self) -> str:
        return next((c.value for c in self.session.cookies if c.name == SESSION_COOKIE), '')

    def save_session(self):
        return self.session.cookies.copy()

    def restore_session(self, saved) -> None:
        self.session.cookies = saved.copy()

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
    if cache_store is not None:
        cache_store.set(BLOCKED_CACHE_KEY, True, BLOCKED_TTL)


def _check_blocked(status: int, what: str, cache_store: Optional[MemoryCache]) -> None:
    if status in BLOCKED_STATUSES:
        _remember_block(cache_store)
        raise GdtBlockedError(f'GDT rate-limited the {what} (HTTP {status})')


def _submit_form(
    transport, url: str, data: Dict[str, str], cache_store: Optional[MemoryCache],
) -> Optional[str]:
    """POST the form until the server that drew the captcha answers it.

    Returns the accepted page, or None when the captcha itself was wrong.
    """
    captcha_session = transport.session_id()
    saved = transport.save_session()
    for _ in range(MAX_POSTS_PER_CAPTCHA):
        transport.restore_session(saved)
        status, text = transport.post(url, data, referer=url)
        _check_blocked(status, 'lookup', cache_store)
        if status != 200:
            return None
        if not captcha_rejected(text):
            return text
        if transport.session_id() == captcha_session:
            return None
    return None


def _attempt_form(transport, tax_code: str, form_page: str, cache_store: Optional[MemoryCache]):
    url = f'{GDT_BASE}/tcnnt/{form_page}'
    page_status, _page = transport.get(url)
    _check_blocked(page_status, 'lookup', cache_store)
    if page_status != 200:
        raise ProviderUnavailable(f'GDT form returned HTTP {page_status}')

    for _attempt in range(MAX_ATTEMPTS):
        captcha_status, captcha_body = transport.get(
            f'{GDT_BASE}/tcnnt/captcha.png?uid={uuid.uuid4()}',
            referer=url,
        )
        _check_blocked(captcha_status, 'CAPTCHA request', cache_store)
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

        page = _submit_form(
            transport,
            url,
            {
                'cm': 'cm',
                'mst': tax_code,
                'fullname': '',
                'address': '',
                'cmt': '',
                'captcha': captcha,
            },
            cache_store,
        )
        if page is None:
            continue
        parsed = parse_result(page, tax_code=tax_code)
        if parsed or has_result_table(page):
            return parsed
    raise ProviderUnavailable(f'GDT form gave no answer in {MAX_ATTEMPTS} attempts')


def lookup_gdt_captcha(
    tax_code: str,
    form_page: str = BUSINESS_FORM,
    cache_store: Optional[MemoryCache] = None,
    transport=None,
) -> Optional[Dict[str, str]]:
    """Query GDT HTML form with OCR captcha solving."""
    _ensure_ocr_installed()
    if cache_store is not None and cache_store.get(BLOCKED_CACHE_KEY):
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
