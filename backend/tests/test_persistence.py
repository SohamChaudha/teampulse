"""Local SQLite persistence tests across simulated backend restarts."""

from fastapi.testclient import TestClient

from app.core.config import Settings, get_settings
from app.dependencies.repositories import _get_sqlite_db
from app.main import create_app
from app.models.domain import UserRole
from app.repositories.sqlite_db import SqliteDatabase
from tests.conftest import login_as


def test_data_persists_across_app_restart(
    test_settings: Settings, test_db: SqliteDatabase, create_user
) -> None:
    mgr = create_user(email="persist@example.com", role=UserRole.MANAGER)

    # First simulated app instance creates team and player
    app1 = create_app()
    app1.dependency_overrides[get_settings] = lambda: test_settings
    with TestClient(app1) as client1:
        headers1 = login_as(client1, email=mgr.email)
        team_id = client1.post(
            "/api/v1/teams", json={"name": "Persistent XI"}, headers=headers1
        ).json()["team_id"]
        player_id = client1.post(
            f"/api/v1/teams/{team_id}/players",
            json={"full_name": "Persistent Player", "playing_role": "all_rounder"},
            headers=headers1,
        ).json()["player_id"]

    # Clear cached DB wrapper and spin up a brand new FastAPI app instance
    _get_sqlite_db.cache_clear()
    app2 = create_app()
    app2.dependency_overrides[get_settings] = lambda: test_settings
    with TestClient(app2) as client2:
        login_as(client2, email=mgr.email)
        team_resp = client2.get(f"/api/v1/teams/{team_id}")
        assert team_resp.status_code == 200
        assert team_resp.json()["name"] == "Persistent XI"

        player_resp = client2.get(f"/api/v1/players/{player_id}")
        assert player_resp.status_code == 200
        assert player_resp.json()["full_name"] == "Persistent Player"
    _get_sqlite_db.cache_clear()
