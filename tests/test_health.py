from fastapi.testclient import TestClient

from app.main import app


def test_health() -> None:
    client = TestClient(app)
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_interior_requires_session() -> None:
    client = TestClient(app)
    response = client.get("/interior/")
    assert response.status_code == 401


def test_camara_he_requires_session() -> None:
    client = TestClient(app)
    response = client.get("/camara-he/")
    assert response.status_code == 401
