"""Unit tests for TaxLookupService routing, cache, and validation."""
from unittest.mock import MagicMock, patch
from vn_tax_lookup import (
    TaxLookupService,
    normalize_tax_code,
    is_valid_tax_code,
    is_personal_code,
    STATUS_FOUND,
    STATUS_NOT_FOUND,
    HINT_LEGACY_PERSONAL,
)
from vn_tax_lookup.cache import MemoryCache


def test_normalize_tax_code():
    assert normalize_tax_code("0100-109-106") == "0100109106"
    assert normalize_tax_code(" 0101 245 486 ") == "0101245486"
    assert normalize_tax_code(None) == ""


def test_is_valid_tax_code():
    assert is_valid_tax_code("0100109106") is True   # 10 digits
    assert is_valid_tax_code("079000000001") is True # 12 digits
    assert is_valid_tax_code("0100112437001") is True # 13 digits
    assert is_valid_tax_code("123456") is False       # 6 digits
    assert is_valid_tax_code("abcdefghij") is False   # letters


def test_is_personal_code():
    assert is_personal_code("079000000001") is True
    assert is_personal_code("0100109106") is False


def test_lookup_invalid_format():
    service = TaxLookupService()
    res = service.lookup("123")
    assert res.status == STATUS_NOT_FOUND
    assert "10, 12 hoặc 13" in res.hint


def test_lookup_business_vietqr_hit():
    cache = MemoryCache()
    service = TaxLookupService(cache_store=cache)

    mock_vietqr_res = {
        'company_name': 'TẬP ĐOÀN VIỄN THÔNG QUÂN ĐỘI (VIETTEL)',
        'address': 'TP Hà Nội',
        'representative': '',
    }

    with patch('vn_tax_lookup.service.lookup_vietqr', return_value=mock_vietqr_res):
        res = service.lookup("0100109106")
        assert res.status == STATUS_FOUND
        assert res.source == 'vietqr'
        assert res.company_name == 'TẬP ĐOÀN VIỄN THÔNG QUÂN ĐỘI (VIETTEL)'

    # Second lookup should hit cache
    cached_res = service.lookup("0100109106")
    assert cached_res.status == STATUS_FOUND
    assert cached_res.company_name == 'TẬP ĐOÀN VIỄN THÔNG QUÂN ĐỘI (VIETTEL)'


def test_lookup_personal_gdt_public_hit():
    cache = MemoryCache()
    service = TaxLookupService(cache_store=cache)

    mock_public_res = {
        'company_name': 'NGUYỄN VĂN A',
        'address': 'Hà Nội',
        'representative': '',
        'lnnt': '03',
        'tthai': '00',
        'is_personal': True,
    }

    with patch('vn_tax_lookup.service.lookup_gdt_public', return_value=mock_public_res):
        res = service.lookup("079000000001", allow_personal=True)
        assert res.status == STATUS_FOUND
        assert res.source == 'gdt_public'
        assert res.personal_data is True
        assert res.company_name == 'NGUYỄN VĂN A'
