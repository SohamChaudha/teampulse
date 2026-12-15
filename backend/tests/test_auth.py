"""Authentication, password hashing, token expiration, rotation, and logout tests."""

from datetime import timedelta

from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.security import create_access_token
from app.models.domain import UserRole
from app.repositories.sqlite_db import SqliteDatabase
from app.repositories.user_repository import SqliteUserRepository
from tests.conftest import csrf_headers, login_as


def test_register_success_defaults_to_player_and_hides_hash(
    client: TestClient, test_db: SqliteDatabase
) -> None:
    resp = client.post(
        "/api/v1/auth/register",
        json={
            "full_name": "Aarav Sharma",
            "email": "Aarav@TeamPulse.example.com",
            "password": "StrongPassword123!",
        },
    )
    assert resp.status_code == 201
    data = resp.json()
    assert data["email"] == "aarav@teampulse.example.com"
    assert data["role"] == "player"
    assert "password" not in data
    assert "password_hash" not in data

    stored = SqliteUserRepository(test_db).get_by_email("aarav@teampulse.example.com")
    assert stored is not None
    assert stored.password_hash.startswith("$argon2id$")
    assert stored.password_hash != "StrongPassword123!"


def test_register_duplicate_email_returns_409(client: TestClient) -> None:
    payload = {
        "full_name": "Player One",
        "email": "dup@teampulse.example.com",
        "password": "StrongPassword123!",
    }
    first = client.post("/api/v1/auth/register", json=payload)
    assert first.status_code == 201

    second = client.post("/api/v1/auth/register", json=payload)
    assert second.status_code == 409


def test_register_rejects_invalid_data_and_role_escalation(client: TestClient) -> None:
    bad_pw = client.post(
        "/api/v1/auth/register",
        json={"full_name": "A", "email": "not-an-email", "password": "short"},
    )
    assert bad_pw.status_code == 422

    role_escalation = client.post(
        "/api/v1/auth/register",
        json={
            "full_name": "Attacker",
            "email": "attacker@teampulse.example.com",
            "password": "StrongPassword123!",
            "role": "admin",
        },
    )
    assert role_escalation.status_code == 422


def test_login_sets_cookies_and_rejects_bad_credentials(client: TestClient, create_user) -> None:
    create_user(email="player1@teampulse.example.com", role=UserRole.PLAYER)

    bad = client.post(
        "/api/v1/auth/login",
        json={"email": "player1@teampulse.example.com", "password": "WrongPassword!"},
    )
    assert bad.status_code == 401

    ok = client.post(
        "/api/v1/auth/login",
        json={"email": "player1@teampulse.example.com", "password": "StrongPass123!"},
    )
    assert ok.status_code == 200
    assert ok.json()["user"]["email"] == "player1@teampulse.example.com"
    assert "access_token" in ok.cookies
    assert "refresh_token" in ok.cookies
    assert "csrf_token" in ok.cookies

    set_cookie_headers = ok.headers.get_list("set-cookie")
    access_header = next(h for h in set_cookie_headers if h.startswith("access_token="))
    refresh_header = next(h for h in set_cookie_headers if h.startswith("refresh_token="))
    assert "HttpOnly" in access_header
    assert "HttpOnly" in refresh_header

    me = client.get("/api/v1/auth/me")
    assert me.status_code == 200
    assert me.json()["role"] == "player"


def test_expired_access_token_rejected(
    client: TestClient, create_user, test_settings: Settings
) -> None:
    user = create_user(email="expired@teampulse.example.com", role=UserRole.PLAYER)
    expired = create_access_token(
        user_id=user.user_id,
        role=str(user.role),
        settings=test_settings,
        expires_delta=timedelta(seconds=-10),
    )
    client.cookies.set("access_token", expired, path="/api")
    resp = client.get("/api/v1/auth/me")
    assert resp.status_code == 401


def _replace_cookie(client: TestClient, name: str, value: str, path: str) -> None:
    for cookie in list(client.cookies.jar):
        if cookie.name == name:
            client.cookies.jar.clear(cookie.domain, cookie.path, cookie.name)
    client.cookies.set(name, value, path=path)


def test_refresh_rotation_reuse_detection_and_logout_revocation(
    client: TestClient, create_user
) -> None:
    create_user(email="rot@teampulse.example.com", role=UserRole.MANAGER)
    headers = login_as(client, email="rot@teampulse.example.com")
    old_refresh = client.cookies.get("refresh_token")

    refreshed = client.post("/api/v1/auth/refresh", headers=headers)
    assert refreshed.status_code == 200
    new_refresh = client.cookies.get("refresh_token")
    assert new_refresh and new_refresh != old_refresh

    # Reusing the old rotated refresh token must fail and revoke active sessions.
    _replace_cookie(client, "refresh_token", old_refresh, "/api/v1/auth")
    reused = client.post("/api/v1/auth/refresh", headers=csrf_headers(client))
    assert reused.status_code == 401

    # Even the previously valid new refresh token is now revoked due to reuse detection.
    _replace_cookie(client, "refresh_token", new_refresh, "/api/v1/auth")
    after_revoke = client.post("/api/v1/auth/refresh", headers=csrf_headers(client))
    assert after_revoke.status_code == 401

    # Fresh login followed by logout revokes session cleanly.
    client.cookies.clear()
    headers2 = login_as(client, email="rot@teampulse.example.com")
    saved_refresh = client.cookies.get("refresh_token")
    logout_resp = client.post("/api/v1/auth/logout", headers=headers2)
    assert logout_resp.status_code == 200

    _replace_cookie(client, "refresh_token", saved_refresh, "/api/v1/auth")
    _replace_cookie(client, "csrf_token", headers2["X-CSRF-Token"], "/")
    post_logout_refresh = client.post("/api/v1/auth/refresh", headers=headers2)
    assert post_logout_refresh.status_code == 401
