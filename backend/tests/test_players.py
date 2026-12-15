"""Player management CRUD, search/filter/pagination, validation, and archival tests."""

from fastapi.testclient import TestClient

from app.models.domain import UserRole
from tests.conftest import login_as


def test_player_crud_filtering_validation_and_soft_archive(
    client: TestClient, create_user
) -> None:
    mgr = create_user(email="playermgr@example.com", role=UserRole.MANAGER)
    headers = login_as(client, email=mgr.email)

    team_id = client.post("/api/v1/teams", json={"name": "Squad XI"}, headers=headers).json()["team_id"]

    # Create two players
    p1 = client.post(
        f"/api/v1/teams/{team_id}/players",
        json={
            "full_name": "Virat Test",
            "jersey_number": 18,
            "playing_role": "batsman",
            "batting_style": "Right-hand bat",
        },
        headers=headers,
    )
    assert p1.status_code == 201
    p1_id = p1.json()["player_id"]

    p2 = client.post(
        f"/api/v1/teams/{team_id}/players",
        json={
            "full_name": "Jasprit Test",
            "jersey_number": 93,
            "playing_role": "bowler",
            "bowling_style": "Right-arm fast",
        },
        headers=headers,
    )
    assert p2.status_code == 201

    # Duplicate jersey number rejected
    dup_jersey = client.post(
        f"/api/v1/teams/{team_id}/players",
        json={"full_name": "Duplicate Jersey", "jersey_number": 18, "playing_role": "batsman"},
        headers=headers,
    )
    assert dup_jersey.status_code == 409

    # Invalid role or jersey rejected
    bad_data = client.post(
        f"/api/v1/teams/{team_id}/players",
        json={"full_name": "Bad", "jersey_number": 1500, "playing_role": "striker"},
        headers=headers,
    )
    assert bad_data.status_code == 422

    # Search, filter, and pagination
    filtered = client.get(
        f"/api/v1/teams/{team_id}/players?search=jasprit&playing_role=bowler&limit=10&offset=0"
    )
    assert filtered.status_code == 200
    assert filtered.json()["total"] == 1
    assert filtered.json()["items"][0]["full_name"] == "Jasprit Test"

    # Update player profile
    upd = client.put(
        f"/api/v1/players/{p1_id}",
        json={"status": "injured", "batting_style": "Right-hand aggressive"},
        headers=headers,
    )
    assert upd.status_code == 200
    assert upd.json()["status"] == "injured"

    # Soft-archive player via DELETE
    archived = client.delete(f"/api/v1/players/{p1_id}", headers=headers)
    assert archived.status_code == 200
    assert archived.json()["status"] == "inactive"

    # Archived player excluded from active squad and direct GET returns 404
    after_list = client.get(f"/api/v1/teams/{team_id}/players")
    assert after_list.status_code == 200
    assert after_list.json()["total"] == 1
    assert client.get(f"/api/v1/players/{p1_id}").status_code == 404
    assert client.get("/api/v1/players/does-not-exist").status_code == 404
    assert client.get("/api/v1/teams/does-not-exist/players").status_code == 404
