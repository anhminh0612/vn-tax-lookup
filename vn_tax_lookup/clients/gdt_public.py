"""Low-level GDT public taxpayer-registry client (hoadondientu.gdt.gov.vn).

Exposes public JSON endpoint without CAPTCHA. Answers organisations,
branches, household-businesses, and individual citizen tax codes.
"""
import logging
import re
import unicodedata
from typing import Optional, Dict, Any

import requests
from vn_tax_lookup.exceptions import GdtPublicBlockedError
from vn_tax_lookup.cache import MemoryCache

logger = logging.getLogger(__name__)

BASE_URL = 'https://hoadondientu.gdt.gov.vn/api/category/public/dsdkts/{mst}/manager'
TIMEOUT = 10

BLOCKED_CACHE_KEY = 'gdt_public_blocked'
BLOCKED_TTL = 1800

PERSONAL_LNNT_PREFIXES = ('03', '09')

USER_AGENT = (
    'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
    '(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36'
)

CANONICAL_MST_RE = re.compile(r'\A[0-9]{10}(?:[0-9]{2}|[0-9]{3})?\Z')
KNOWN_RESPONSE_KEYS = frozenset({
    'mst', 'tennnt', 'dctsdchi', 'dctsxaten', 'dctstinhten', 'tthai', 'lnnt',
})


def format_mst_for_request(mst: str) -> str:
    """Return endpoint wire form (13 digits gets dash: xxxxxxxxxx-xxx)."""
    clean_mst = re.sub(r'[\s-]', '', mst or '')
    if not CANONICAL_MST_RE.fullmatch(clean_mst):
        raise ValueError('MST must be a canonical 10, 12 or 13 digit value')
    if len(clean_mst) == 13:
        return f'{clean_mst[:10]}-{clean_mst[10:]}'
    return clean_mst


def _validate_response_schema(data) -> dict:
    if not isinstance(data, dict):
        raise GdtPublicBlockedError('GDT public endpoint returned a non-object schema')
    if data and not any(k in data for k in ('mst', 'tennnt', 'tthai', 'lnnt', 'dctsdchi')):
        raise GdtPublicBlockedError('GDT public endpoint returned an unexpected schema')
    return data


def _validate_response_tax_code(data: dict, requested_mst: str) -> None:
    raw_mst = data.get('mst')
    if raw_mst in (None, ''):
        return
    clean_requested = re.sub(r'[-\s]', '', requested_mst or '')
    response_mst = re.sub(r'[-\s]', '', str(raw_mst))
    if not CANONICAL_MST_RE.fullmatch(response_mst) or response_mst != clean_requested:
        raise GdtPublicBlockedError('GDT public endpoint returned a mismatched taxpayer identifier')


def is_personal_taxpayer(lnnt: Optional[str]) -> bool:
    return bool(lnnt) and lnnt.startswith(PERSONAL_LNNT_PREFIXES)


_ADMIN_PREFIXES = (
    'thanh pho', 'tp', 'tinh', 'quan', 'huyen', 'thi xa', 'thi tran',
    'phuong', 'xa', 'tt',
)
_ADMIN_RE = re.compile(
    r'\b(' + '|'.join(_ADMIN_PREFIXES) + r')\b', re.IGNORECASE
)


def _norm(text: str) -> str:
    stripped = ''.join(
        c for c in unicodedata.normalize('NFD', text)
        if unicodedata.category(c) != 'Mn'
    )
    return re.sub(r'\s+', ' ', stripped).strip().lower()


def _norm_place(text: str) -> str:
    return re.sub(r'\s+', ' ', _ADMIN_RE.sub(' ', _norm(text))).strip()


def _place_in(value: str, address: str) -> bool:
    """True when ``address`` already names the ward/province ``value``."""
    place = _norm_place(value)
    haystack = _norm_place(address)
    if place.isdigit():
        # "Phường 1" reduces to "1", which also matches house numbers.
        place, haystack = _norm(value), _norm(address)
    return bool(place) and re.search(rf'(?<!\w){re.escape(place)}(?!\w)', haystack) is not None


def assemble_address(data: dict) -> str:
    raw = ('(Hết hiệu lực)', '(hết hiệu lực)')
    parts = []
    for key in ('dctsdchi', 'dctsxaten', 'dctstinhten'):
        value = (data.get(key) or '').strip()
        for suffix in raw:
            if value.endswith(suffix):
                value = value[: -len(suffix)].strip().rstrip(',').strip()
        if not value:
            continue
        if _place_in(value, ', '.join(parts)):
            continue
        parts.append(value)
    return ', '.join(parts)


def lookup_gdt_public(
    session: requests.Session,
    mst: str,
    cache_store: Optional[MemoryCache] = None,
) -> Optional[Dict[str, Any]]:
    """Query GDT public registry API."""
    if cache_store is not None and cache_store.get(BLOCKED_CACHE_KEY):
        raise GdtPublicBlockedError('GDT public endpoint recently rate-limited us')

    wire_mst = format_mst_for_request(mst)
    headers = {'User-Agent': USER_AGENT, 'Accept': 'application/json'}
    try:
        resp = session.get(BASE_URL.format(mst=wire_mst), headers=headers, timeout=TIMEOUT)
    except requests.RequestException as exc:
        raise GdtPublicBlockedError(f'GDT public endpoint request failed: {exc}') from exc

    if resp.status_code in (403, 429):
        if cache_store is not None:
            cache_store.set(BLOCKED_CACHE_KEY, True, BLOCKED_TTL)
        logger.warning(
            'GDT public endpoint returned HTTP %s; backing off %ds',
            resp.status_code,
            BLOCKED_TTL,
        )
        raise GdtPublicBlockedError(
            f'GDT public endpoint blocked the lookup (HTTP {resp.status_code})'
        )

    if resp.status_code != 200:
        raise GdtPublicBlockedError(f'GDT public endpoint returned HTTP {resp.status_code}')

    try:
        data = resp.json()
    except ValueError as exc:
        raise GdtPublicBlockedError('GDT public endpoint returned non-JSON') from exc

    if isinstance(data, dict) and data.get('status') in (403, 429):
        if cache_store is not None:
            cache_store.set(BLOCKED_CACHE_KEY, True, BLOCKED_TTL)
        raise GdtPublicBlockedError('GDT public endpoint blocked the lookup')

    data = _validate_response_schema(data)
    _validate_response_tax_code(data, mst)

    name = (data.get('tennnt') or '').strip()
    if not name:
        return None

    lnnt = data.get('lnnt')
    return {
        'company_name': name,
        'address': assemble_address(data),
        'representative': '',
        'lnnt': lnnt,
        'tthai': data.get('tthai'),
        'is_personal': is_personal_taxpayer(lnnt),
    }
