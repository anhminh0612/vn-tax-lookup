"""Regression tests: false negatives, privacy leaks and platform issues."""
import io
import logging
import subprocess
import sys
from unittest.mock import MagicMock, patch

import pytest
import requests

import vn_tax_lookup.clients.gdt_captcha as gc
from vn_tax_lookup import STATUS_FOUND, STATUS_NOT_FOUND, STATUS_PROVIDER_ERROR, TaxLookupService
from vn_tax_lookup.cache import MemoryCache
from vn_tax_lookup.clients.gdt_public import assemble_address
from vn_tax_lookup.clients.vietqr import lookup_vietqr
from vn_tax_lookup.exceptions import GdtBlockedError, ProviderUnavailable

CITIZEN_ID = '079000000001'
REJECTED = '<p>Vui l&#242;ng nh&#7853;p &#273;&#250;ng m&#227; x&#225;c nh&#7853;n!</p>'
HOUSEHOLD = {
    'company_name': 'HỘ KINH DOANH B', 'address': 'Hà Nội', 'representative': '',
    'lnnt': '03', 'tthai': '00', 'is_personal': True,
}


class _Transport(gc.FormTransport):
    def __init__(self, page=(200, b'form'), captcha=(200, b'png'), post=(200, REJECTED)):
        self.page, self.captcha, self.post_result = page, captcha, post

    def get(self, url, referer=None):
        return self.captcha if 'captcha.png' in url else self.page

    def post(self, url, data, referer=None):
        return self.post_result


def _form_lookup(transport, cache=None):
    with patch.object(gc, '_ensure_ocr_installed'), \
         patch.object(gc, 'solve_captcha', return_value='ab12'):
        return gc.lookup_gdt_captcha(CITIZEN_ID, cache_store=cache, transport=transport)


def _providers(vietqr=None, esgoo=None, public=None, form=None):
    def mock(value):
        if isinstance(value, Exception) or callable(value):
            return MagicMock(side_effect=value)
        return MagicMock(return_value=value)

    return patch.multiple(
        'vn_tax_lookup.service',
        lookup_vietqr=mock(vietqr), lookup_esgoo=mock(esgoo),
        lookup_gdt_public=mock(public), lookup_gdt_captcha=mock(form),
    )


# --- The GDT form must not report "not found" when it never answered ---

@pytest.mark.parametrize('transport', [
    _Transport(post=(200, REJECTED)),
    _Transport(captcha=(500, b'')),
    _Transport(page=(503, b'')),
    _Transport(post=(502, 'bad gateway')),
])
def test_form_without_an_answer_is_an_outage(transport):
    with pytest.raises(ProviderUnavailable):
        _form_lookup(transport)


NOT_FOUND_PAGE = (
    '<table class="ta_border"><tr><th>STT</th><th>MST</th><th>Tên người nộp thuế</th></tr>'
    '<tr><td colspan="3">Không tìm thấy người nộp thuế nào phù hợp.</td></tr></table>'
)


def test_form_not_found_page_is_definitive():
    transport = _Transport(post=(200, NOT_FOUND_PAGE))
    with patch.object(transport, 'post', wraps=transport.post) as post:
        assert _form_lookup(transport) is None
    assert post.call_count == 1


def test_form_unrecognised_page_is_an_outage():
    with pytest.raises(ProviderUnavailable):
        _form_lookup(_Transport(post=(200, '<html>Request Rejected</html>')))


class _BalancedTransport(gc.FormTransport):
    """Site with several servers: only the one that drew the captcha accepts it."""

    def __init__(self, landings, captcha_ok=True):
        self.landings, self.captcha_ok = list(landings), captcha_ok
        self.cookie, self.captchas, self.posts = '', 0, 0

    def session_id(self):
        return self.cookie

    save_session = session_id

    def restore_session(self, saved):
        self.cookie = saved

    def get(self, url, referer=None):
        if 'captcha.png' in url:
            self.captchas += 1
            self.cookie = 'server-a'
        return 200, b'x'

    def post(self, url, data, referer=None):
        self.posts += 1
        server = self.landings.pop(0) if self.landings else 'server-a'
        if server == self.cookie == 'server-a' and self.captcha_ok:
            return 200, NOT_FOUND_PAGE
        self.cookie = server
        return 200, REJECTED


def test_post_is_replayed_until_it_reaches_the_captcha_server():
    transport = _BalancedTransport(['server-b', 'server-c', 'server-a'])
    assert _form_lookup(transport) is None
    assert (transport.captchas, transport.posts) == (1, 3)


def test_wrong_captcha_is_not_replayed():
    transport = _BalancedTransport([], captcha_ok=False)
    with pytest.raises(ProviderUnavailable):
        _form_lookup(transport)
    assert (transport.captchas, transport.posts) == (gc.MAX_ATTEMPTS, gc.MAX_ATTEMPTS)


def test_transports_restore_their_session(tmp_path):
    curl = gc.CurlTransport('curl', str(tmp_path))
    curl.restore_session('#HttpOnly_x\tFALSE\t/\tTRUE\t0\tJSESSIONID\tabc:1\n')
    assert curl.session_id() == 'abc:1'

    fallback = gc.RequestsTransport()
    fallback.session.cookies.set('JSESSIONID', 'first')
    saved = fallback.save_session()
    fallback.session.cookies.set('JSESSIONID', 'second')
    fallback.restore_session(saved)
    assert fallback.session_id() == 'first'
    fallback.close()


@pytest.mark.parametrize('transport', [
    _Transport(page=(403, b'')),
    _Transport(captcha=(403, b'')),
    _Transport(post=(403, 'blocked')),
])
def test_form_403_opens_the_circuit(transport):
    cache = MemoryCache()
    with pytest.raises(GdtBlockedError):
        _form_lookup(transport, cache)
    assert cache.get(gc.BLOCKED_CACHE_KEY) is True


def test_parse_result_picks_the_row_with_the_requested_code():
    html = (
        '<table><tr><th>STT</th><th>MST</th><th>Tên người nộp thuế</th></tr>'
        '<tr><td>1</td><td>0100109106-001</td><td>CHI NHÁNH</td></tr>'
        '<tr><td>2</td><td>0100109106</td><td>CÔNG TY MẸ</td></tr></table>'
    )
    assert gc.parse_result(html, tax_code='0100109106')['company_name'] == 'CÔNG TY MẸ'


# --- curl transport ---

def _run_curl(tmp_path, returncode=0, os_name='posix'):
    def fake_run(cmd, **kwargs):
        with open(cmd[cmd.index('-o') + 1], 'wb') as handle:
            handle.write(b'partial')
        return subprocess.CompletedProcess(cmd, returncode, stdout=b'200', stderr=b'')

    with patch.object(gc.subprocess, 'run', side_effect=fake_run) as run, \
         patch.object(gc, '_IS_WINDOWS', os_name == 'nt'):
        gc.CurlTransport('curl', str(tmp_path)).post('https://example.test', {'mst': CITIZEN_ID})
    return run


def test_curl_keeps_the_tax_code_out_of_the_process_list(tmp_path):
    run = _run_curl(tmp_path)
    assert not any(CITIZEN_ID in arg for arg in run.call_args.args[0])
    assert CITIZEN_ID.encode() in run.call_args.kwargs['input']


def test_curl_gets_the_gdt_intermediate_except_on_windows(tmp_path):
    cmd = _run_curl(tmp_path).call_args.args[0]
    assert cmd[cmd.index('--cacert') + 1] == gc.ca_bundle()
    assert '--cacert' not in _run_curl(tmp_path, os_name='nt').call_args.args[0]


@pytest.mark.parametrize('returncode', [18, 28])
def test_curl_truncated_body_is_an_outage(tmp_path, returncode):
    with pytest.raises(GdtBlockedError):
        _run_curl(tmp_path, returncode=returncode)


# --- Providers ---

def test_vietqr_error_code_without_data_is_an_outage():
    session = MagicMock()
    session.get.return_value = MagicMock(status_code=200)
    session.get.return_value.json.return_value = {'code': '99', 'desc': 'limit', 'data': None}
    with pytest.raises(ProviderUnavailable):
        lookup_vietqr(session, '0100109106')


def test_numbered_ward_is_kept_in_the_address():
    data = {
        'dctsdchi': '123 Lê Lợi', 'dctsxaten': 'Phường 1',
        'dctstinhten': 'Thành phố Hồ Chí Minh',
    }
    assert assemble_address(data) == '123 Lê Lợi, Phường 1, Thành phố Hồ Chí Minh'
    data['dctsdchi'] = '123 Lê Lợi, Phường 1'
    assert assemble_address(data) == '123 Lê Lợi, Phường 1, Thành phố Hồ Chí Minh'


# --- Service ---

def test_citizen_id_never_reaches_the_log(caplog):
    service = TaxLookupService()
    error = requests.ConnectionError(f'Max retries exceeded with url: /dsdkts/{CITIZEN_ID}/manager')
    with caplog.at_level(logging.DEBUG, logger='vn_tax_lookup'), \
         patch.object(service.session, 'get', side_effect=error), \
         patch('vn_tax_lookup.service.lookup_gdt_captcha', side_effect=RuntimeError(CITIZEN_ID)):
        assert service.lookup(CITIZEN_ID, allow_personal=True).status == STATUS_PROVIDER_ERROR
    assert caplog.records
    assert CITIZEN_ID not in caplog.text


def test_household_branch_found_when_personal_allowed():
    service = TaxLookupService()
    with _providers(public=HOUSEHOLD):
        assert service.lookup('0109999999001', allow_personal=False).status == STATUS_NOT_FOUND
        found = service.lookup('0109999999001', allow_personal=True)
        assert found.status == STATUS_FOUND
        assert found.personal_data is True
        assert service.lookup('0109999999001', allow_personal=False).status == STATUS_NOT_FOUND


def test_personal_outage_is_not_cached_as_a_miss():
    service = TaxLookupService()
    down = ProviderUnavailable('down')
    with _providers(public=down, form=down):
        miss = service.lookup('0109999999', allow_personal=True)
        assert miss.status == STATUS_NOT_FOUND
        assert miss.personal_register_queried is False
    with _providers(public=HOUSEHOLD):
        assert service.lookup('0109999999', allow_personal=True).status == STATUS_FOUND


def test_public_registry_is_asked_once_per_lookup():
    import vn_tax_lookup.service as service_module

    service = TaxLookupService()
    with _providers():
        service.lookup('0109999999', allow_personal=True)
        service.lookup('0109999999', allow_personal=True)  # served from cache
        assert service_module.lookup_gdt_public.call_count == 1


def test_empty_custom_cache_is_used():
    class SizedCache(MemoryCache):
        def __len__(self):
            return len(self._store)

    cache = SizedCache()
    assert TaxLookupService(cache_store=cache).cache is cache


def test_expired_entries_are_purged_without_being_read():
    cache = MemoryCache()
    with patch('vn_tax_lookup.cache.time.time', return_value=1000.0):
        cache.set('personal', 'x', ttl=10)
    with patch('vn_tax_lookup.cache.time.time', return_value=2000.0):
        cache.set('other', 'y', ttl=10)
    assert 'personal' not in cache._store


# --- CLI ---

def test_cli_output_survives_a_legacy_windows_code_page(monkeypatch):
    from vn_tax_lookup import cli
    from vn_tax_lookup.models import TaxLookupResult

    raw = io.BytesIO()
    monkeypatch.setattr(sys, 'stdout', io.TextIOWrapper(raw, encoding='cp1252'))
    monkeypatch.setattr(sys, 'argv', ['vn-tax-lookup', '0109999999'])
    monkeypatch.setattr(
        cli, 'lookup_tax_code',
        lambda *a, **k: TaxLookupResult(tax_code='0109999999', hint='legacy_possible'),
    )
    cli.main()
    sys.stdout.flush()
    text = raw.getvalue().decode('utf-8')
    assert 'KHÔNG TÌM THẤY' in text
    assert 'legacy_possible' not in text
    assert 'CCCD 12 số' in text
