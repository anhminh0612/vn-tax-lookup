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
