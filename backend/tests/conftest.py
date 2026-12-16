"""Isolated pytest fixtures for Phase 3 backend tests."""

from datetime import datetime, timezone
import os
from pathlib import Path
from typing import Callable, Iterator
import uuid

from fastapi.testclient import TestClient
import pytest

from app.core.config import Settings, get_settings
from app.core.rate_limiter import rate_limiter
from app.core.security import hash_password
from app.dependencies.repositories import _get_sqlite_db
from app.main import create_app
from app.models.domain import UserRecord, UserRole
from app.repositories.sqlite_db import SqliteDatabase
from app.repositories.user_repository import SqliteUserRepository

TEST_JWT_SECRET = "test-only-jwt-secret-key-at-least-32-chars-long"


@pytest.fixture
def test_settings(tmp_path: Path) -> Iterator[Settings]:
    """Create isolated per-test settings pointing to a temporary SQLite DB."""
    prev_google_key = os.environ.get("GOOGLE_API_KEY")
    db_file = tmp_path / "test_teampulse.db"
    yield Settings(
        app_env="test",
        app_debug=False,
        backend_cors_origins="http://localhost:5173",
        jwt_secret_key=TEST_JWT_SECRET,
        jwt_algorithm="HS256",
        access_token_expire_minutes=15,
        refresh_token_expire_days=7,
        cookie_secure=False,
        cookie_samesite="lax",
        local_db_path=str(db_file),
        ai_sessions_db_path=str(tmp_path / "test_adk_sessions.db"),
        google_api_key="test-key-isolated-unit",
        gemini_model="gemini-3.8-flash",
        rate_limit_login_max_attempts=5,
        rate_limit_login_window_seconds=300,
        rate_limit_register_max_attempts=10,
        rate_limit_register_window_seconds=300,
    )
    if prev_google_key is None:
        os.environ.pop("GOOGLE_API_KEY", None)
    else:
        os.environ["GOOGLE_API_KEY"] = prev_google_key


@pytest.fixture
def test_db(test_settings: Settings) -> SqliteDatabase:
    """Initialize an isolated SQLite database for the current test."""
    _get_sqlite_db.cache_clear()
    db = SqliteDatabase(test_settings.resolved_db_path)
    db.initialize()
    return db


@pytest.fixture
def client(test_settings: Settings, test_db: SqliteDatabase) -> TestClient:
    """Provide a FastAPI TestClient wired to isolated settings and database."""
    rate_limiter.reset()
    app = create_app()
    app.dependency_overrides[get_settings] = lambda: test_settings
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()
    _get_sqlite_db.cache_clear()
    rate_limiter.reset()


@pytest.fixture
def create_user(test_db: SqliteDatabase) -> Callable[..., UserRecord]:
    """Create a user directly in the test DB with any role."""
    repo = SqliteUserRepository(test_db)

    def _create(
        *,
        email: str,
        full_name: str = "Test User",
        password: str = "StrongPass123!",
        role: UserRole = UserRole.PLAYER,
        is_active: bool = True,
    ) -> UserRecord:
        now = datetime.now(timezone.utc).isoformat()
        user = UserRecord(
            user_id=str(uuid.uuid4()),
            email=email.strip().lower(),
            full_name=full_name,
            password_hash=hash_password(password),
            role=role,
            team_ids=[],
            player_id=None,
            is_active=is_active,
            created_at=now,
            updated_at=now,
        )
        return repo.create_user(user)

    return _create


def csrf_headers(test_client: TestClient) -> dict[str, str]:
    """Build X-CSRF-Token header from the client's csrf_token cookie."""
    token = test_client.cookies.get("csrf_token", "")
    return {"X-CSRF-Token": token}


def login_as(test_client: TestClient, *, email: str, password: str = "StrongPass123!") -> dict[str, str]:
    """Log into the TestClient and return CSRF headers for subsequent mutations."""
    resp = test_client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    return csrf_headers(test_client)
