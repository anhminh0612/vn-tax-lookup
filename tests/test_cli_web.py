"""Unit tests for FastAPI endpoints."""
from fastapi.testclient import TestClient
from vn_tax_lookup.web.app import app

client = TestClient(app)


def test_health_endpoint():
    response = client.get("/api/v1/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_lookup_endpoint_get():
    from unittest.mock import patch
    from vn_tax_lookup.models import TaxLookupResult, STATUS_FOUND

    mock_res = TaxLookupResult(
        tax_code="0100109106",
        company_name="VIETTEL",
        address="Hà Nội",
        status=STATUS_FOUND,
        source="vietqr",
    )
    with patch("vn_tax_lookup.web.app.lookup_tax_code", return_value=mock_res):
        response = client.get("/api/v1/lookup/0100109106")
        assert response.status_code == 200
        data = response.json()
        assert data["tax_code"] == "0100109106"
        assert data["status"] == "found"
        assert data["company_name"] == "VIETTEL"


def test_lookup_endpoint_post():
    from unittest.mock import patch
    from vn_tax_lookup.models import TaxLookupResult, STATUS_FOUND

    mock_res = TaxLookupResult(
        tax_code="0100109106",
        company_name="VIETTEL",
        address="Hà Nội",
        status=STATUS_FOUND,
        source="vietqr",
    )
    with patch("vn_tax_lookup.web.app.lookup_tax_code", return_value=mock_res):
        response = client.post("/api/v1/lookup", json={"tax_code": "0100109106"})
        assert response.status_code == 200
        data = response.json()
        assert data["tax_code"] == "0100109106"
        assert data["company_name"] == "VIETTEL"


def test_lookup_endpoint_get_personal_blocked():
    # 12-digit personal code over GET should return 400 Bad Request
    response = client.get("/api/v1/lookup/079000000001")
    assert response.status_code == 400
    assert "không được phép sử dụng GET" in response.json()["detail"]


def test_lookup_endpoint_get_personal_with_dashes_blocked():
    # 12-digit code with dashes/spaces must also be blocked on GET
    response = client.get("/api/v1/lookup/079-000-000-001")
    assert response.status_code == 400
    assert "không được phép sử dụng GET" in response.json()["detail"]


def test_index_page_endpoint():
    response = client.get("/")
    assert response.status_code == 200
    assert "text/html" in response.headers.get("content-type", "")


def test_cli_print_result(capsys):
    from vn_tax_lookup.models import TaxLookupResult, STATUS_FOUND
    from vn_tax_lookup.cli import print_result_table

    result = TaxLookupResult(
        tax_code="0100109106",
        company_name="VIETTEL",
        address="Hà Nội",
        representative="Nguyễn Văn A",
        status=STATUS_FOUND,
        source="vietqr",
    )
    print_result_table(result)
    captured = capsys.readouterr()
    assert "VIETTEL" in captured.out
    assert "0100109106" in captured.out
