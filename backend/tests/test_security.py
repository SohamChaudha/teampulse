"""Security controls: CSRF, unauthorized access, brute-force rate limit, audit redaction, CORS."""

from fastapi.testclient import TestClient

from app.core.logging import redact_dict
from app.models.domain import UserRole
from tests.conftest import login_as


def test_csrf_required_on_state_changing_routes(client: TestClient, create_user) -> None:
    mgr = create_user(email="csrfmgr@example.com", role=UserRole.MANAGER)
    login_as(client, email=mgr.email)

    # Missing X-CSRF-Token header must fail with 403
    no_csrf = client.post("/api/v1/teams", json={"name": "No CSRF Team"})
    assert no_csrf.status_code == 403

    # Mismatched X-CSRF-Token header must fail with 403
    bad_csrf = client.post(
        "/api/v1/teams",
        json={"name": "Bad CSRF Team"},
        headers={"X-CSRF-Token": "tampered-token"},
    )
    assert bad_csrf.status_code == 403

    # Logout without CSRF must fail with 403
    assert client.post("/api/v1/auth/logout").status_code == 403


def test_unauthenticated_requests_return_401(client: TestClient) -> None:
    assert client.get("/api/v1/auth/me").status_code == 401
    assert client.get("/api/v1/teams").status_code == 401


def test_login_rate_limiting_returns_429(client: TestClient, create_user) -> None:
    create_user(email="ratelimit@example.com", role=UserRole.PLAYER)

    for _ in range(5):
        resp = client.post(
            "/api/v1/auth/login",
            json={"email": "ratelimit@example.com", "password": "WrongPassword!"},
        )
        assert resp.status_code == 401

    blocked = client.post(
        "/api/v1/auth/login",
        json={"email": "ratelimit@example.com", "password": "WrongPassword!"},
    )
    assert blocked.status_code == 429
    assert "retry-after" in {k.lower() for k in blocked.headers.keys()}


def test_audit_log_redaction_and_unimplemented_future_routes(client: TestClient) -> None:
    redacted = redact_dict(
        {
            "user_id": "u-1",
            "password": "secret-password",
            "jwt_secret_key": "super-secret",
            "nested": {"access_token": "eyJabc.def.ghi"},
        }
    )
    assert redacted["password"] == "[REDACTED]"
    assert redacted["jwt_secret_key"] == "[REDACTED]"
    assert redacted["nested"]["access_token"] == "[REDACTED]"
    assert redacted["user_id"] == "u-1"

    # Phase 6 AI routes now require authentication; unimplemented future routes return FastAPI 404
    protected_ai_route = client.get("/api/v1/ai/players/p-1/recommendations")
    assert protected_ai_route.status_code == 401

    future_route = client.get("/api/v1/future-nonexistent-route")
    assert future_route.status_code == 404
    assert future_route.json() == {"detail": "Not Found"}


def test_cors_allows_configured_frontend_origin(client: TestClient) -> None:
    preflight = client.options(
        "/api/v1/auth/login",
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "Content-Type,X-CSRF-Token",
        },
    )
    assert preflight.status_code == 200
    assert preflight.headers.get("access-control-allow-origin") == "http://localhost:5173"
    assert preflight.headers.get("access-control-allow-credentials") == "true"
