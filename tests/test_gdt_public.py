"""Unit tests for GDT Public JSON client (gdt_public.py)."""
from unittest.mock import MagicMock
from vn_tax_lookup.clients.gdt_public import (
    format_mst_for_request,
    assemble_address,
    lookup_gdt_public,
)


def test_format_mst_for_request():
    assert format_mst_for_request("0100109106") == "0100109106"
    assert format_mst_for_request("079000000001") == "079000000001"
    assert format_mst_for_request("0100112437001") == "0100112437-001"


def test_assemble_address_deduplication():
    data = {
        'dctsdchi': 'Số 191 Bà Triệu, Phường Nguyễn Du, Quận Hai Bà Trưng, Thành phố Hà Nội',
        'dctsxaten': 'Phường Nguyễn Du',
        'dctstinhten': 'Thành phố Hà Nội',
    }
    # Should not duplicate ward and province
    addr = assemble_address(data)
    assert addr == 'Số 191 Bà Triệu, Phường Nguyễn Du, Quận Hai Bà Trưng, Thành phố Hà Nội'


def test_lookup_gdt_public_mock_response():
    mock_session = MagicMock()
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {
        'mst': '0100109106',
        'tennnt': 'TẬP ĐOÀN VIỄN THÔNG QUÂN ĐỘI (VIETTEL)',
        'dctsdchi': 'TP. Hà Nội',
        'dctsxaten': '',
        'dctstinhten': '',
        'tthai': '00',
        'lnnt': '01',
    }
    mock_session.get.return_value = mock_resp

    res = lookup_gdt_public(mock_session, "0100109106")
    assert res is not None
    assert res['company_name'] == 'TẬP ĐOÀN VIỄN THÔNG QUÂN ĐỘI (VIETTEL)'
    assert res['address'] == 'TP. Hà Nội'
    assert res['is_personal'] is False
