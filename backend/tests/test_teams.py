"""Team management CRUD and validation tests."""

from fastapi.testclient import TestClient

from app.models.domain import UserRole
from tests.conftest import login_as


def test_team_crud_and_manager_assignment(client: TestClient, create_user) -> None:
    admin = create_user(email="teamadmin@example.com", role=UserRole.ADMIN)
    mgr = create_user(email="teammgr@example.com", role=UserRole.MANAGER)
    coach = create_user(email="teamcoach@example.com", role=UserRole.COACH)

    hdr_admin = login_as(client, email=admin.email)
    create_resp = client.post(
        "/api/v1/teams",
        json={
            "name": "Pulse Strikers XI",
            "club_or_academy": "Metro Academy",
            "age_group_or_division": "U-23",
            "season": "2026-27",
            "manager_user_id": mgr.user_id,
        },
        headers=hdr_admin,
    )
    assert create_resp.status_code == 201
    team = create_resp.json()
    assert team["sport_type"] == "cricket"
    assert team["manager_user_id"] == mgr.user_id

    team_id = team["team_id"]
    hdr_mgr = login_as(client, email=mgr.email)
    list_resp = client.get("/api/v1/teams")
    assert list_resp.status_code == 200
    assert len(list_resp.json()) == 1

    get_resp = client.get(f"/api/v1/teams/{team_id}")
    assert get_resp.status_code == 200
    assert get_resp.json()["name"] == "Pulse Strikers XI"

    update_resp = client.put(
        f"/api/v1/teams/{team_id}",
        json={"season": "2027", "coach_user_ids": [coach.user_id]},
        headers=hdr_mgr,
    )
    assert update_resp.status_code == 200
    assert update_resp.json()["season"] == "2027"
    assert update_resp.json()["coach_user_ids"] == [coach.user_id]

    assert client.get("/api/v1/teams/nonexistent-team").status_code == 404
