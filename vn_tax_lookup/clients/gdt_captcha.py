"""GDT form client with OCR captcha solving (tracuunnt.gdt.gov.vn).

Parses HTML form results from `mstdn.jsp` (Organisations) and `mstcn.jsp` (Individuals/Households).
"""
import io
import logging
import os
import re
import tempfile
import uuid
from typing import Optional, Dict, Any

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
MAX_ATTEMPTS = 2
CAPTCHA_REJECTED_MARKER = 'nhập đúng mã xác nhận'


def _sanitize_representative(val: str) -> str:
    """Mask citizen ID numbers (9 or 12 digits) in representative field for privacy."""
    if not val:
        return ''
    def _mask(match):
        s = match.group(0)
        return f'{s[:3]}***{s[-4:]}'
    return re.sub(r'\b\d{9}\b|\b\d{12}\b', _mask, val)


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


def parse_result(html: str) -> Optional[Dict[str, str]]:
    """Parse taxpayer fields out of GDT HTML result page."""
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html, 'html.parser')
    for table in soup.find_all('table'):
        rows = table.select('tr')
        if len(rows) < 2:
            continue
        parsed = _parse_column_table(rows) or _parse_label_table(rows)
        if parsed and parsed.get('company_name'):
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
        }
    return None


def _parse_label_table(rows) -> Optional[Dict[str, str]]:
    found = {'company_name': '', 'address': '', 'representative': ''}
    for row in rows:
        cells = _cells(row)
        if len(cells) < 2:
            continue
        label, value = cells[0].lower(), cells[1].strip()
        if not value or 'mã số thuế' in label:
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


def lookup_gdt_captcha(
    tax_code: str,
    form_page: str = BUSINESS_FORM,
    cache_store: Optional[MemoryCache] = None,
) -> Optional[Dict[str, str]]:
    """Query GDT HTML form with OCR captcha solving."""
    _ensure_ocr_installed()
    if cache_store and cache_store.get(BLOCKED_CACHE_KEY):
        raise GdtBlockedError('GDT recently rate-limited this host')

    with requests.Session() as session:
        session.verify = ca_bundle()
        session.headers.update({
            'User-Agent': (
                'Mozilla/5.0 (Windows NT 10.0; Win64; x64) '
                'AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36'
            ),
            'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
            'Accept-Language': 'vi-VN,vi;q=0.9,en;q=0.8',
        })
        url = f'{GDT_BASE}/tcnnt/{form_page}'

        for attempt in range(MAX_ATTEMPTS):
            try:
                session.get(url, timeout=10)
                captcha_resp = session.get(
                    f'{GDT_BASE}/tcnnt/captcha.png?uid={uuid.uuid4()}',
                    timeout=10, headers={'Referer': url},
                )
            except requests.RequestException as exc:
                raise GdtBlockedError(f'GDT connection failed: {exc}') from exc

            if captcha_resp.status_code == 429:
                if cache_store:
                    cache_store.set(BLOCKED_CACHE_KEY, True, BLOCKED_TTL)
                raise GdtBlockedError('GDT rate-limited the CAPTCHA request')
            if captcha_resp.status_code != 200:
                continue

            try:
                captcha = solve_captcha(captcha_resp.content)
            except ProviderUnavailable:
                raise
            except Exception as exc:
                raise ProviderUnavailable(f'GDT OCR solver error: {exc}') from exc

            if len(captcha) < CAPTCHA_MIN_LEN:
                continue

            try:
                response = session.post(
                    url, timeout=10,
                    headers={
                        'Content-Type': 'application/x-www-form-urlencoded',
                        'Referer': url,
                        'Origin': GDT_BASE,
                    },
                    data={
                        'cm': 'cm',
                        'mst': tax_code,
                        'fullname': '',
                        'address': '',
                        'cmt': '',
                        'captcha': captcha,
                    },
                )
            except requests.RequestException as exc:
                raise GdtBlockedError(f'GDT form POST failed: {exc}') from exc

            if response.status_code == 429:
                if cache_store:
                    cache_store.set(BLOCKED_CACHE_KEY, True, BLOCKED_TTL)
                raise GdtBlockedError('GDT rate-limited the lookup')
            if response.status_code != 200:
                continue
            if CAPTCHA_REJECTED_MARKER in response.text.lower():
                continue
            return parse_result(response.text)

    return None
