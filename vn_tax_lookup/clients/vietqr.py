"""VietQR API client (free, no CAPTCHA)."""
import requests
from typing import Optional, Dict, Any
from vn_tax_lookup.exceptions import ProviderUnavailable


VIETQR_URL = 'https://api.vietqr.io/v2/business/{tax_code}'


def lookup_vietqr(session: requests.Session, tax_code: str, timeout: int = 10) -> Optional[Dict[str, Any]]:
    """Query VietQR API for tax code."""
    try:
        resp = session.get(VIETQR_URL.format(tax_code=tax_code), timeout=timeout)
    except requests.RequestException as exc:
        raise ProviderUnavailable(f'VietQR request failed: {exc}') from exc

    if resp.status_code != 200:
        raise ProviderUnavailable(f'VietQR returned HTTP {resp.status_code}')

    try:
        data = resp.json()
    except ValueError as exc:
        raise ProviderUnavailable('VietQR returned invalid JSON') from exc

    if data.get('code') != '00' or not data.get('data'):
        return None

    biz = data['data']
    name = (biz.get('name') or '').strip()
    if not name:
        return None

    return {
        'company_name': name,
        'address': (biz.get('address') or '').strip(),
        'representative': '',
    }
