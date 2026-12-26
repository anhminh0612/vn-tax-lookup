"""Tra cứu Mã Số Thuế (MST) Việt Nam - Multi-provider (VietQR, Esgoo, GDT Public, GDT Captcha).

Basic Usage:
    >>> from vn_tax_lookup import lookup_tax_code
    >>> result = lookup_tax_code('0100109106')
    >>> print(result.company_name)
    'TẬP ĐOÀN VIỄN THÔNG QUÂN ĐỘI (VIETTEL)'
"""

from vn_tax_lookup.models import (
    TaxLookupResult,
    STATUS_FOUND,
    STATUS_NOT_FOUND,
    STATUS_PROVIDER_ERROR,
    HINT_LEGACY_PERSONAL,
)
from vn_tax_lookup.service import (
    TaxLookupService,
    get_tax_lookup_service,
    normalize_tax_code,
    is_valid_tax_code,
    is_personal_code,
)
from vn_tax_lookup.exceptions import (
    TaxLookupError,
    ProviderUnavailable,
    GdtBlockedError,
    GdtPublicBlockedError,
)

__version__ = '1.1.2'


def lookup_tax_code(tax_code: str, allow_personal: bool = False) -> TaxLookupResult:
    """Helper function to perform tax lookup using default service instance.

    :param tax_code: MST string (10, 12 or 13 digits)
    :param allow_personal: Allow 12-digit citizen ID lookups
    :return: TaxLookupResult object
    """
    return get_tax_lookup_service().lookup(tax_code, allow_personal=allow_personal)


__all__ = [
    'lookup_tax_code',
    'TaxLookupService',
    'get_tax_lookup_service',
    'TaxLookupResult',
    'normalize_tax_code',
    'is_valid_tax_code',
    'is_personal_code',
    'STATUS_FOUND',
    'STATUS_NOT_FOUND',
    'STATUS_PROVIDER_ERROR',
    'HINT_LEGACY_PERSONAL',
    'TaxLookupError',
    'ProviderUnavailable',
    'GdtBlockedError',
    'GdtPublicBlockedError',
]
