"""Tax Lookup Service — Multi-provider Vietnamese MST lookup engine."""
import logging
import re
from typing import Optional, Tuple

import requests
from vn_tax_lookup.models import (
    TaxLookupResult,
    STATUS_FOUND,
    STATUS_NOT_FOUND,
    STATUS_PROVIDER_ERROR,
    HINT_LEGACY_PERSONAL,
)
from vn_tax_lookup.exceptions import ProviderUnavailable, GdtBlockedError
from vn_tax_lookup.cache import MemoryCache
from vn_tax_lookup.clients.vietqr import lookup_vietqr
from vn_tax_lookup.clients.esgoo import lookup_esgoo
from vn_tax_lookup.clients.gdt_public import lookup_gdt_public
from vn_tax_lookup.clients.gdt_captcha import lookup_gdt_captcha, BUSINESS_FORM, PERSONAL_FORM

logger = logging.getLogger(__name__)

BUSINESS_CACHE_TTL = 86400  # 24h
PERSONAL_CACHE_TTL = 14400  # 4h
NOT_FOUND_CACHE_TTL = 900   # 15m

BUSINESS_CODE = re.compile(r'\A[0-9]{10}\Z|\A[0-9]{13}\Z')
PERSONAL_CODE = re.compile(r'\A[0-9]{12}\Z')


def normalize_tax_code(raw: str) -> str:
    """Strip spaces and dashes from input tax code."""
    return re.sub(r'[\s-]', '', raw or '')


def is_personal_code(tax_code: str) -> bool:
    """Return True if code has 12 digits (citizen ID under TT86/2024)."""
    return bool(PERSONAL_CODE.match(tax_code))


def is_valid_tax_code(tax_code: str) -> bool:
    """Check if tax code is valid 10, 12, or 13 digits."""
    return bool(BUSINESS_CODE.match(tax_code) or PERSONAL_CODE.match(tax_code))


def loggable(tax_code: str) -> str:
    """Mask 12-digit citizen IDs for log compliance (e.g. ***6845)."""
    if is_personal_code(tax_code):
        return f'***{tax_code[-4:]}'
    return tax_code


class TaxLookupService:
    """Main Orchestrator Service for Vietnamese Tax Lookup."""

    def __init__(self, cache_store: Optional[MemoryCache] = None):
        self.cache = cache_store or MemoryCache()
        self.session = requests.Session()
        self.session.headers.update({
            'User-Agent': (
                'Mozilla/5.0 (Windows NT 10.0; Win64; x64) '
                'AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36'
            )
        })

    def lookup(self, tax_code: str, allow_personal: bool = False) -> TaxLookupResult:
        """Lookup taxpayer information by MST.

        :param tax_code: Raw input MST (10, 12, or 13 digits).
        :param allow_personal: Gate allowing 12-digit citizen ID queries.
        :return: TaxLookupResult instance.
        """
        clean_code = normalize_tax_code(tax_code)
        if not is_valid_tax_code(clean_code):
            return TaxLookupResult(
                tax_code=clean_code,
                status=STATUS_NOT_FOUND,
                hint='Mã số thuế phải gồm 10, 12 hoặc 13 chữ số',
            )

        personal = is_personal_code(clean_code)
        if personal and not allow_personal:
            logger.warning('Refused personal tax lookup for disallowed request')
            return self._miss(clean_code, nobody_answered=True, personal=True)

        cache_key = self._cache_key(clean_code, personal)
        cached_dict = self.cache.get(cache_key)
        if cached_dict:
            logger.debug('Tax lookup cache hit for %s', loggable(clean_code))
            return TaxLookupResult(**cached_dict)

        result = self._run_chain(clean_code, personal, allow_personal)

        if result.status == STATUS_FOUND:
            is_personal_data = personal or result.personal_data
            ttl = PERSONAL_CACHE_TTL if is_personal_data else BUSINESS_CACHE_TTL
            self.cache.set(cache_key, result.to_dict(), ttl)
        elif result.status == STATUS_NOT_FOUND:
            self.cache.set(cache_key, result.to_dict(), NOT_FOUND_CACHE_TTL)

        return result

    def _cache_key(self, tax_code: str, personal: bool) -> str:
        kind = 'personal' if personal else 'business'
        return f'tax_lookup:{kind}:{tax_code}'

    def _run_chain(self, tax_code: str, personal: bool, allow_personal: bool) -> TaxLookupResult:
        providers = self._personal_providers() if personal else self._business_providers()
        answered = 0

        for source, provider_fn in providers:
            try:
                result = provider_fn(tax_code)
            except ProviderUnavailable as exc:
                logger.warning('Tax lookup via %s unavailable: %s', source, exc)
                continue
            except Exception as exc:
                logger.warning('Tax lookup via %s failed for %s: %s', source, loggable(tax_code), exc)
                continue

            answered += 1
            if result and result.status == STATUS_FOUND:
                result.personal_register_queried = personal
                return result

        asked_personal = personal
        if allow_personal and not personal and len(tax_code) == 10:
            legacy, queried_indiv = self._lookup_legacy_personal(tax_code)
            asked_personal = queried_indiv
            if legacy:
                legacy.personal_register_queried = queried_indiv or legacy.personal_data
                return legacy

        miss = self._miss(tax_code, answered == 0, personal)
        miss.personal_register_queried = asked_personal
        return miss

    def _business_providers(self):
        return (
            ('vietqr', self._lookup_vietqr),
            ('esgoo', self._lookup_esgoo),
            ('gdt', self._lookup_gdt_business),
        )

    def _personal_providers(self):
        return (
            ('gdt_public', lambda code: self._lookup_gdt_public(code, allow_personal=True)),
            ('gdt_personal', self._lookup_gdt_personal),
        )

    def _lookup_vietqr(self, tax_code: str) -> Optional[TaxLookupResult]:
        res = lookup_vietqr(self.session, tax_code)
        if not res:
            return None
        return TaxLookupResult(
            tax_code=tax_code,
            company_name=res['company_name'],
            address=res['address'],
            status=STATUS_FOUND,
            source='vietqr',
        )

    def _lookup_esgoo(self, tax_code: str) -> Optional[TaxLookupResult]:
        res = lookup_esgoo(self.session, tax_code)
        if not res:
            return None
        return TaxLookupResult(
            tax_code=tax_code,
            company_name=res['company_name'],
            address=res['address'],
            representative=res.get('representative', ''),
            status=STATUS_FOUND,
            source='esgoo',
        )

    def _lookup_gdt_public(self, tax_code: str, allow_personal: bool = True) -> Optional[TaxLookupResult]:
        res = lookup_gdt_public(self.session, tax_code, cache_store=self.cache)
        if not res:
            return None
        if res['is_personal'] and not allow_personal:
            return None
        return TaxLookupResult(
            tax_code=tax_code,
            company_name=res['company_name'],
            address=res['address'],
            representative=res.get('representative', ''),
            status=STATUS_FOUND,
            source='gdt_public',
            personal_data=res['is_personal'],
        )

    def _lookup_gdt_business(self, tax_code: str) -> Optional[TaxLookupResult]:
        res = lookup_gdt_captcha(tax_code, form_page=BUSINESS_FORM, cache_store=self.cache)
        if not res:
            return None
        return TaxLookupResult(
            tax_code=tax_code,
            company_name=res['company_name'],
            address=res.get('address', ''),
            representative=res.get('representative', ''),
            status=STATUS_FOUND,
            source='gdt',
        )

    def _lookup_gdt_personal(self, tax_code: str) -> Optional[TaxLookupResult]:
        res = lookup_gdt_captcha(tax_code, form_page=PERSONAL_FORM, cache_store=self.cache)
        if not res:
            return None
        return TaxLookupResult(
            tax_code=tax_code,
            company_name=res['company_name'],
            address=res.get('address', ''),
            representative=res.get('representative', ''),
            status=STATUS_FOUND,
            source='gdt_personal',
            personal_data=True,
        )

    def _lookup_legacy_personal(self, tax_code: str) -> Tuple[Optional[TaxLookupResult], bool]:
        queried_indiv = False
        for source, provider_fn in self._personal_providers():
            if source == 'gdt_personal':
                queried_indiv = True
            try:
                result = provider_fn(tax_code)
            except Exception as exc:
                logger.warning('Legacy personal retry via %s failed for %s: %s', source, loggable(tax_code), exc)
                continue
            if result and result.status == STATUS_FOUND:
                return result, queried_indiv or result.personal_data
        return None, queried_indiv

    def _miss(self, tax_code: str, nobody_answered: bool, personal: bool) -> TaxLookupResult:
        return TaxLookupResult(
            tax_code=tax_code,
            company_name='',
            address='',
            status=STATUS_PROVIDER_ERROR if nobody_answered else STATUS_NOT_FOUND,
            source='',
            hint=(
                HINT_LEGACY_PERSONAL
                if not personal and len(tax_code) == 10 and not nobody_answered
                else ''
            ),
        )


_service_instance = None


def get_tax_lookup_service() -> TaxLookupService:
    """Get singleton TaxLookupService instance."""
    global _service_instance
    if _service_instance is None:
        _service_instance = TaxLookupService()
    return _service_instance
