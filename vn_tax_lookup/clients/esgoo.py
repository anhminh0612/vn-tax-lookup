"""Esgoo API client (free, no CAPTCHA)."""
import requests
from typing import Optional, Dict, Any
from vn_tax_lookup.exceptions import ProviderUnavailable


ESGOO_URL = 'https://esgoo.net/api-mst/{tax_code}.htm'


def lookup_esgoo(session: requests.Session, tax_code: str, timeout: int = 10) -> Optional[Dict[str, Any]]:
    """Query Esgoo API for tax code."""
    try:
        resp = session.get(ESGOO_URL.format(tax_code=tax_code), timeout=timeout)
    except requests.RequestException as exc:
        raise ProviderUnavailable(f'Esgoo request failed: {exc}') from exc

    if resp.status_code != 200:
        raise ProviderUnavailable(f'Esgoo returned HTTP {resp.status_code}')

    try:
        data = resp.json()
    except ValueError as exc:
        raise ProviderUnavailable('Esgoo returned invalid JSON') from exc

    if data.get('error') != 0 or not data.get('data'):
        return None

    biz = data['data']
    name = (biz.get('ten') or '').strip()
    if not name:
        return None

    return {
        'company_name': name,
        'address': (biz.get('dc') or '').strip(),
        'representative': (biz.get('daidien') or '').strip(),
    }
