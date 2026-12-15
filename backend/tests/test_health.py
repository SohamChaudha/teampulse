"""Phase 1 smoke tests for the FastAPI application."""

from fastapi.testclient import TestClient

from app.main import app


def test_health_check() -> None:
    """Verify the /health endpoint responds with HTTP 200 and expected fields."""
    client = TestClient(app)
    response = client.get("/health")
    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "ok"
    assert payload["app"] == "TeamPulse"
