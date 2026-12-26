"""VietQR API client (free, no CAPTCHA)."""
import requests
from typing import Optional, Dict, Any
from vn_tax_lookup.exceptions import ProviderUnavailable
from vn_tax_lookup.clients.gdt_public import format_mst_for_request


VIETQR_URL = 'https://api.vietqr.io/v2/business/{tax_code}'
NOT_FOUND_CODES = frozenset({'51', '52'})


def lookup_vietqr(session: requests.Session, tax_code: str, timeout: int = 10) -> Optional[Dict[str, Any]]:
    """Query VietQR API for tax code.

    A 13-digit branch code is sent as ``xxxxxxxxxx-xxx``. VietQR rejects the
    same digits without the separator as an invalid tax code.
    """
    wire_code = format_mst_for_request(tax_code)
    try:
        resp = session.get(VIETQR_URL.format(tax_code=wire_code), timeout=timeout)
    except requests.RequestException as exc:
        raise ProviderUnavailable(f'VietQR request failed: {exc}') from exc

    if resp.status_code != 200:
        raise ProviderUnavailable(f'VietQR returned HTTP {resp.status_code}')

    try:
        data = resp.json()
    except ValueError as exc:
        raise ProviderUnavailable('VietQR returned invalid JSON') from exc

    code = str(data.get('code') or '')
    if code in NOT_FOUND_CODES:
        return None
    if code != '00':
        raise ProviderUnavailable(f'VietQR returned code {code}')
    if not data.get('data'):
        return None

    biz = data['data']
    if not isinstance(biz, dict):
        return None
    name = (biz.get('name') or '').strip()
    if not name:
        return None

    return {
        'company_name': name,
        'address': (biz.get('address') or '').strip(),
        'representative': '',
        'tax_status': (biz.get('status') or '').strip(),
    }
