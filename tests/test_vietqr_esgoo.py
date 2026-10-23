"""Unit tests for VietQR and Esgoo API clients."""
from unittest.mock import MagicMock
from vn_tax_lookup.clients.vietqr import lookup_vietqr
from vn_tax_lookup.clients.esgoo import lookup_esgoo


def test_vietqr_success():
    session = MagicMock()
    resp = MagicMock()
    resp.status_code = 200
    resp.json.return_value = {
        'code': '00',
        'data': {
            'name': 'CÔNG TY A',
            'address': 'Địa chỉ A',
        }
    }
    session.get.return_value = resp

    res = lookup_vietqr(session, '0100109106')
    assert res is not None
    assert res['company_name'] == 'CÔNG TY A'
    assert res['address'] == 'Địa chỉ A'
    assert res['tax_status'] == ''
    session.get.assert_called_once()
    assert session.get.call_args.args[0] == 'https://api.vietqr.io/v2/business/0100109106'


def test_vietqr_branch_uses_dash_and_status():
    session = MagicMock()
    resp = MagicMock()
    resp.status_code = 200
    resp.json.return_value = {
        'code': '00',
        'data': {
            'name': 'CHI NHÁNH A',
            'address': 'TP Hồ Chí Minh',
            'status': 'NNT đang hoạt động',
        },
    }
    session.get.return_value = resp

    res = lookup_vietqr(session, '0100109106001')
    assert res['company_name'] == 'CHI NHÁNH A'
    assert res['tax_status'] == 'NNT đang hoạt động'
    assert session.get.call_args.args[0] == 'https://api.vietqr.io/v2/business/0100109106-001'


def test_vietqr_not_found():
    session = MagicMock()
    resp = MagicMock()
    resp.status_code = 200
    resp.json.return_value = {'code': '51', 'desc': 'not found', 'data': None}
    session.get.return_value = resp
    res = lookup_vietqr(session, '0100109106')
    assert res is None


def test_vietqr_server_error():
    import pytest
    from vn_tax_lookup.exceptions import ProviderUnavailable
    session = MagicMock()
    resp = MagicMock()
    resp.status_code = 500
    session.get.return_value = resp
    with pytest.raises(ProviderUnavailable):
        lookup_vietqr(session, '0100109106')


def test_esgoo_not_found():
    session = MagicMock()
    resp = MagicMock()
    resp.status_code = 200
    resp.json.return_value = {'error': 1, 'data': None}
    session.get.return_value = resp
    res = lookup_esgoo(session, '0100109106')
    assert res is None


def test_esgoo_server_error():
    import pytest
    from vn_tax_lookup.exceptions import ProviderUnavailable
    session = MagicMock()
    resp = MagicMock()
    resp.status_code = 502
    session.get.return_value = resp
    with pytest.raises(ProviderUnavailable):
        lookup_esgoo(session, '0100109106')


def test_esgoo_success():
    session = MagicMock()
    resp = MagicMock()
    resp.status_code = 200
    resp.json.return_value = {
        'error': 0,
        'data': {
            'ten': 'CÔNG TY B',
            'dc': 'Địa chỉ B',
            'daidien': 'Ông B',
        }
    }
    session.get.return_value = resp

    res = lookup_esgoo(session, '0100109106')
    assert res is not None
    assert res['company_name'] == 'CÔNG TY B'
    assert res['address'] == 'Địa chỉ B'
    assert res['representative'] == 'Ông B'
    assert res['tax_status'] == ''
    assert session.get.call_args.args[0] == 'https://esgoo.net/api-mst/0100109106.htm'


def test_esgoo_branch_uses_dash_and_status():
    session = MagicMock()
    resp = MagicMock()
    resp.status_code = 200
    resp.json.return_value = {
        'error': 0,
        'data': {
            'ten': 'CHI NHÁNH B',
            'dc': 'Hà Nội',
            'daidien': 'Bà B',
            'tinhtrang': 'Đang hoạt động',
        },
    }
    session.get.return_value = resp

    res = lookup_esgoo(session, '0100109106-001')
    assert res['tax_status'] == 'Đang hoạt động'
    assert res['representative'] == 'Bà B'
    assert session.get.call_args.args[0] == 'https://esgoo.net/api-mst/0100109106-001.htm'
