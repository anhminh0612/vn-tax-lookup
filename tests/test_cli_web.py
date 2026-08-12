"""Unit tests for FastAPI endpoints."""
from fastapi.testclient import TestClient
from vn_tax_lookup.web.app import app

client = TestClient(app)


def test_health_endpoint():
    response = client.get("/api/v1/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_lookup_endpoint_get():
    response = client.get("/api/v1/lookup/0100109106")
    assert response.status_code == 200
    data = response.json()
    assert "tax_code" in data
    assert "status" in data


def test_lookup_endpoint_post():
    response = client.post("/api/v1/lookup", json={"tax_code": "0100109106"})
    assert response.status_code == 200
    data = response.json()
    assert data["tax_code"] == "0100109106"


def test_lookup_endpoint_get_personal_blocked():
    # 12-digit personal code over GET should return 400 Bad Request
    response = client.get("/api/v1/lookup/079000000001")
    assert response.status_code == 400
    assert "không được phép sử dụng GET" in response.json()["detail"]
