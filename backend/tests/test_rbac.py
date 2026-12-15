"""Four-role RBAC, cross-team isolation, and privilege escalation tests."""

from fastapi.testclient import TestClient

from app.models.domain import UserRole
from tests.conftest import login_as


def test_four_role_rbac_and_cross_team_isolation(client: TestClient, create_user) -> None:
    admin = create_user(email="admin@example.com", role=UserRole.ADMIN)
    mgr_a = create_user(email="mgra@example.com", role=UserRole.MANAGER)
    mgr_b = create_user(email="mgrb@example.com", role=UserRole.MANAGER)
    coach_a = create_user(email="coacha@example.com", role=UserRole.COACH)
    player_a = create_user(email="playera@example.com", role=UserRole.PLAYER)

    # Manager A creates Team A
    hdr_a = login_as(client, email=mgr_a.email)
    team_a_resp = client.post("/api/v1/teams", json={"name": "Team Alpha"}, headers=hdr_a)
    assert team_a_resp.status_code == 201
    team_a_id = team_a_resp.json()["team_id"]

    # Manager A assigns Coach A to Team A and adds Player A
    upd_team = client.put(
        f"/api/v1/teams/{team_a_id}",
        json={"coach_user_ids": [coach_a.user_id]},
        headers=hdr_a,
    )
    assert upd_team.status_code == 200

    player_resp = client.post(
        f"/api/v1/teams/{team_a_id}/players",
        json={
            "full_name": "Player Alpha",
            "jersey_number": 10,
            "playing_role": "batsman",
            "linked_user_id": player_a.user_id,
        },
        headers=hdr_a,
    )
    assert player_resp.status_code == 201
    player_id = player_resp.json()["player_id"]

    # Manager B creates Team B and must NOT access Team A or its players
    hdr_b = login_as(client, email=mgr_b.email)
    team_b_resp = client.post("/api/v1/teams", json={"name": "Team Beta"}, headers=hdr_b)
    assert team_b_resp.status_code == 201

    assert client.get(f"/api/v1/teams/{team_a_id}").status_code == 403
    assert client.get(f"/api/v1/teams/{team_a_id}/players").status_code == 403
    assert client.get(f"/api/v1/players/{player_id}").status_code == 403
    assert (
        client.put(
            f"/api/v1/players/{player_id}",
            json={"status": "injured"},
            headers=hdr_b,
        ).status_code
        == 403
    )
    assert client.delete(f"/api/v1/players/{player_id}", headers=hdr_b).status_code == 403

    # Coach A can view Team A, update player status, NOT edit profile fields or create/archive players
    hdr_coach = login_as(client, email=coach_a.email)
    assert client.post("/api/v1/teams", json={"name": "Coach Team"}, headers=hdr_coach).status_code == 403
    assert (
        client.post(
            f"/api/v1/teams/{team_a_id}/players",
            json={"full_name": "Unauthorized", "playing_role": "bowler"},
            headers=hdr_coach,
        ).status_code
        == 403
    )
    assert (
        client.put(
            f"/api/v1/players/{player_id}",
            json={"full_name": "Renamed By Coach"},
            headers=hdr_coach,
        ).status_code
        == 403
    )
    assert (
        client.put(
            f"/api/v1/players/{player_id}",
            json={"status": "injured"},
            headers=hdr_coach,
        ).status_code
        == 200
    )
    assert client.delete(f"/api/v1/players/{player_id}", headers=hdr_coach).status_code == 403

    # Player A can view Team A and players, but cannot mutate anything
    hdr_player = login_as(client, email=player_a.email)
    assert client.get(f"/api/v1/teams/{team_a_id}/players").status_code == 200
    assert (
        client.put(
            f"/api/v1/players/{player_id}",
            json={"status": "active"},
            headers=hdr_player,
        ).status_code
        == 403
    )
    assert client.post("/api/v1/teams", json={"name": "Player Team"}, headers=hdr_player).status_code == 403

    # Admin can see all teams and manage Team A
    login_as(client, email=admin.email)
    all_teams = client.get("/api/v1/teams")
    assert all_teams.status_code == 200
    assert len(all_teams.json()) == 2
