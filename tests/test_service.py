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
        'tax_status': 'NNT đang hoạt động',
    }

    with patch('vn_tax_lookup.service.lookup_vietqr', return_value=mock_vietqr_res):
        res = service.lookup("0100109106")
        assert res.status == STATUS_FOUND
        assert res.source == 'vietqr'
        assert res.company_name == 'TẬP ĐOÀN VIỄN THÔNG QUÂN ĐỘI (VIETTEL)'
        assert res.tax_status == 'NNT đang hoạt động'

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


def test_lookup_business_gdt_public_fallback():
    cache = MemoryCache()
    service = TaxLookupService(cache_store=cache)

    mock_public_biz = {
        'company_name': 'CHI NHÁNH CÔNG TY ABC',
        'address': 'TP Hồ Chí Minh',
        'representative': '',
        'lnnt': '01',
        'tthai': '00',
        'is_personal': False,
    }

    with patch('vn_tax_lookup.service.lookup_vietqr', return_value=None), \
         patch('vn_tax_lookup.service.lookup_esgoo', return_value=None), \
         patch('vn_tax_lookup.service.lookup_gdt_public', return_value=mock_public_biz):
        res = service.lookup("0100112437001", allow_personal=False)
        assert res.status == STATUS_FOUND
        assert res.source == 'gdt_public'
        assert res.personal_data is False
        assert res.company_name == 'CHI NHÁNH CÔNG TY ABC'


def test_cache_isolation_and_permission_safety():
    cache = MemoryCache()
    service = TaxLookupService(cache_store=cache)

    mock_personal_10digit = {
        'company_name': 'HỘ KINH DOANH NGUYỄN VĂN B',
        'address': 'Hà Nội',
        'representative': 'Nguyễn Văn B',
        'lnnt': '03',
        'tthai': '00',
        'is_personal': True,
    }

    # 1. Lookup with allow_personal=False -> not found in business, cached as not_found (personal_register_queried=False)
    with patch('vn_tax_lookup.service.lookup_vietqr', return_value=None), \
         patch('vn_tax_lookup.service.lookup_esgoo', return_value=None), \
         patch('vn_tax_lookup.service.lookup_gdt_public', return_value=mock_personal_10digit), \
         patch('vn_tax_lookup.service.lookup_gdt_captcha', return_value=None):
        res1 = service.lookup("0109999999", allow_personal=False)
        assert res1.status == STATUS_NOT_FOUND
        assert res1.personal_register_queried is False

    # 2. Lookup with allow_personal=True -> cache miss (because previous not_found didn't query personal), queries personal, finds HKD
    with patch('vn_tax_lookup.service.lookup_vietqr', return_value=None), \
         patch('vn_tax_lookup.service.lookup_esgoo', return_value=None), \
         patch('vn_tax_lookup.service.lookup_gdt_public', return_value=mock_personal_10digit), \
         patch('vn_tax_lookup.service.lookup_gdt_captcha', return_value=None):
        res2 = service.lookup("0109999999", allow_personal=True)
        assert res2.status == STATUS_FOUND
        assert res2.personal_data is True
        assert res2.company_name == 'HỘ KINH DOANH NGUYỄN VĂN B'

    # 3. Lookup with allow_personal=False again -> must NOT return cached personal data!
    res3 = service.lookup("0109999999", allow_personal=False)
    assert res3.status == STATUS_NOT_FOUND

    # 4. Lookup with allow_personal=True again -> cache hit, returns personal data
    res4 = service.lookup("0109999999", allow_personal=True)
    assert res4.status == STATUS_FOUND
    assert res4.company_name == 'HỘ KINH DOANH NGUYỄN VĂN B'


def test_lookup_personal_refused_when_disallowed():
    service = TaxLookupService()
    res = service.lookup("079000000001", allow_personal=False)
    assert res.status == STATUS_NOT_FOUND
    assert res.personal_data is False


def test_lookup_all_providers_unavailable():
    from vn_tax_lookup.exceptions import ProviderUnavailable
    from vn_tax_lookup.models import STATUS_PROVIDER_ERROR

    service = TaxLookupService(cache_store=MemoryCache())
    with patch('vn_tax_lookup.service.lookup_vietqr', side_effect=ProviderUnavailable('down')), \
         patch('vn_tax_lookup.service.lookup_esgoo', side_effect=ProviderUnavailable('down')), \
         patch('vn_tax_lookup.service.lookup_gdt_public', side_effect=ProviderUnavailable('down')), \
         patch('vn_tax_lookup.service.lookup_gdt_captcha', side_effect=ProviderUnavailable('down')):
        res = service.lookup("0100109106", allow_personal=False)
        assert res.status == STATUS_PROVIDER_ERROR


def test_memory_cache_operations():
    import time
    cache = MemoryCache()
    cache.set('key1', {'foo': 'bar'}, ttl=1)
    assert cache.get('key1') == {'foo': 'bar'}
    assert cache.get('non_existent') is None

    cache.delete('key1')
    assert cache.get('key1') == None

    cache.set('key2', 'val2', ttl=1)
    cache.clear()
    assert cache.get('key2') is None

    cache.set('expired_key', 'val', ttl=0)
    time.sleep(0.01)
    assert cache.get('expired_key') is None

