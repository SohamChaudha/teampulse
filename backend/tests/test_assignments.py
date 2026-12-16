"""Tests for user directory lookup, team manager/coach assignments, and player-user linking."""

from fastapi.testclient import TestClient

from app.models.domain import UserRole
from tests.conftest import login_as


def test_user_directory_rbac_and_role_filtering(client: TestClient, create_user) -> None:
    admin = create_user(email="dir-admin@example.com", full_name="Dir Admin", role=UserRole.ADMIN)
    mgr = create_user(email="dir-mgr@example.com", full_name="Dir Manager", role=UserRole.MANAGER)
    coach = create_user(email="dir-coach@example.com", full_name="Dir Coach", role=UserRole.COACH)
    player = create_user(email="dir-player@example.com", full_name="Dir Player", role=UserRole.PLAYER)

    # Admin can list all or filter by role; password_hash is never returned
    login_as(client, email=admin.email)
    all_resp = client.get("/api/v1/users")
    assert all_resp.status_code == 200
    items = all_resp.json()
    assert len(items) == 4
    assert all("password_hash" not in item for item in items)

    coaches_resp = client.get("/api/v1/users?role=coach")
    assert coaches_resp.status_code == 200
    assert [u["user_id"] for u in coaches_resp.json()] == [coach.user_id]

    # Manager may query coach or player accounts only
    login_as(client, email=mgr.email)
    assert client.get("/api/v1/users?role=coach").status_code == 200
    assert [u["user_id"] for u in client.get("/api/v1/users?role=player").json()] == [player.user_id]
    assert client.get("/api/v1/users").status_code == 403
    assert client.get("/api/v1/users?role=admin").status_code == 403
    assert client.get("/api/v1/users?role=manager").status_code == 403

    # Coach and Player cannot access user directory
    login_as(client, email=coach.email)
    assert client.get("/api/v1/users?role=player").status_code == 403

    login_as(client, email=player.email)
    assert client.get("/api/v1/users?role=player").status_code == 403


def test_admin_assigns_and_removes_team_manager_and_coaches(client: TestClient, create_user) -> None:
    admin = create_user(email="assign-admin@example.com", role=UserRole.ADMIN)
    mgr1 = create_user(email="assign-mgr1@example.com", role=UserRole.MANAGER)
    mgr2 = create_user(email="assign-mgr2@example.com", role=UserRole.MANAGER)
    coach1 = create_user(email="assign-coach1@example.com", role=UserRole.COACH)
    coach2 = create_user(email="assign-coach2@example.com", role=UserRole.COACH)
    player_user = create_user(email="assign-player@example.com", role=UserRole.PLAYER)
    inactive_coach = create_user(
        email="assign-inactive@example.com", role=UserRole.COACH, is_active=False
    )

    hdr_admin = login_as(client, email=admin.email)
    create_resp = client.post(
        "/api/v1/teams",
        json={
            "name": "Assignment XI",
            "manager_user_id": mgr1.user_id,
            "coach_user_ids": [coach1.user_id],
        },
        headers=hdr_admin,
    )
    assert create_resp.status_code == 201
    team = create_resp.json()
    team_id = team["team_id"]
    assert team["manager_user_id"] == mgr1.user_id
    assert team["coach_user_ids"] == [coach1.user_id]

    # Validation checks: player role, inactive user, or manager listed as coach
    assert (
        client.put(
            f"/api/v1/teams/{team_id}",
            json={"manager_user_id": player_user.user_id},
            headers=hdr_admin,
        ).status_code
        == 422
    )
    assert (
        client.put(
            f"/api/v1/teams/{team_id}",
            json={"coach_user_ids": [inactive_coach.user_id]},
            headers=hdr_admin,
        ).status_code
        == 422
    )
    assert (
        client.put(
            f"/api/v1/teams/{team_id}",
            json={"manager_user_id": mgr1.user_id, "coach_user_ids": [mgr1.user_id]},
            headers=hdr_admin,
        ).status_code
        == 422
    )

    # Assigned mgr1 and coach1 have access; mgr2 and coach2 do not yet
    hdr_mgr1 = login_as(client, email=mgr1.email)
    assert client.post(
        f"/api/v1/teams/{team_id}/players",
        json={"full_name": "Squad Player", "playing_role": "batsman"},
        headers=hdr_mgr1,
    ).status_code == 201

    login_as(client, email=coach1.email)
    assert client.get(f"/api/v1/teams/{team_id}/players").status_code == 200

    login_as(client, email=mgr2.email)
    assert client.get(f"/api/v1/teams/{team_id}").status_code == 403
    login_as(client, email=coach2.email)
    assert client.get(f"/api/v1/teams/{team_id}").status_code == 403

    # Admin reassigns manager to mgr2 and swaps coach1 -> coach2
    hdr_admin = login_as(client, email=admin.email)
    reassign_resp = client.put(
        f"/api/v1/teams/{team_id}",
        json={"manager_user_id": mgr2.user_id, "coach_user_ids": [coach2.user_id]},
        headers=hdr_admin,
    )
    assert reassign_resp.status_code == 200
    assert reassign_resp.json()["manager_user_id"] == mgr2.user_id
    assert reassign_resp.json()["coach_user_ids"] == [coach2.user_id]

    # mgr1 and coach1 immediately lose access; mgr2 and coach2 gain access
    hdr_mgr1 = login_as(client, email=mgr1.email)
    assert client.get(f"/api/v1/teams/{team_id}").status_code == 403
    assert client.put(f"/api/v1/teams/{team_id}", json={"season": "2028"}, headers=hdr_mgr1).status_code == 403

    login_as(client, email=coach1.email)
    assert client.get(f"/api/v1/teams/{team_id}").status_code == 403

    hdr_mgr2 = login_as(client, email=mgr2.email)
    assert client.put(f"/api/v1/teams/{team_id}", json={"season": "2028"}, headers=hdr_mgr2).status_code == 200

    hdr_coach2 = login_as(client, email=coach2.email)
    assert client.get(f"/api/v1/teams/{team_id}/players").status_code == 200
    assert (
        client.post(
            f"/api/v1/teams/{team_id}/training/sessions",
            json={
                "title": "Fielding Drills",
                "training_type": "fielding",
                "coach_user_id": coach2.user_id,
                "venue": "Main Oval",
                "start_time": "2026-12-20T09:00:00Z",
                "end_time": "2026-12-20T11:00:00Z",
            },
            headers=hdr_coach2,
        ).status_code
        == 201
    )


def test_player_account_linking_unlinking_and_privacy(client: TestClient, create_user) -> None:
    mgr = create_user(email="link-mgr@example.com", role=UserRole.MANAGER)
    coach = create_user(email="link-coach@example.com", role=UserRole.COACH)
    p_user1 = create_user(email="link-p1@example.com", role=UserRole.PLAYER)
    p_user2 = create_user(email="link-p2@example.com", role=UserRole.PLAYER)

    hdr_mgr = login_as(client, email=mgr.email)
    team_id = client.post("/api/v1/teams", json={"name": "Linking XI"}, headers=hdr_mgr).json()["team_id"]

    # Reject linking non-player role account
    bad_role = client.post(
        f"/api/v1/teams/{team_id}/players",
        json={"full_name": "Invalid Link", "playing_role": "batsman", "linked_user_id": coach.user_id},
        headers=hdr_mgr,
    )
    assert bad_role.status_code == 422

    # Link p_user1 to p1
    p1 = client.post(
        f"/api/v1/teams/{team_id}/players",
        json={"full_name": "Player One", "playing_role": "batsman", "linked_user_id": p_user1.user_id},
        headers=hdr_mgr,
    )
    assert p1.status_code == 201
    p1_id = p1.json()["player_id"]

    p2 = client.post(
        f"/api/v1/teams/{team_id}/players",
        json={"full_name": "Player Two", "playing_role": "bowler"},
        headers=hdr_mgr,
    )
    assert p2.status_code == 201
    p2_id = p2.json()["player_id"]

    # Reject linking p_user1 to a second player profile
    dup_link = client.put(
        f"/api/v1/players/{p2_id}",
        json={"linked_user_id": p_user1.user_id},
        headers=hdr_mgr,
    )
    assert dup_link.status_code == 409

    # p_user1 gains team & own stats/attendance access, blocked from p2 private stats
    login_as(client, email=p_user1.email)
    me1 = client.get("/api/v1/auth/me").json()
    assert me1["player_id"] == p1_id
    assert team_id in me1["team_ids"]
    assert client.get(f"/api/v1/players/{p1_id}/stats").status_code == 200
    assert client.get(f"/api/v1/players/{p1_id}/attendance").status_code == 200
    assert client.get(f"/api/v1/players/{p2_id}/stats").status_code == 403

    # Reassign p1 from p_user1 to p_user2
    hdr_mgr = login_as(client, email=mgr.email)
    relink = client.put(
        f"/api/v1/players/{p1_id}",
        json={"linked_user_id": p_user2.user_id},
        headers=hdr_mgr,
    )
    assert relink.status_code == 200
    assert relink.json()["linked_user_id"] == p_user2.user_id

    # p_user1 loses access; p_user2 gains access
    login_as(client, email=p_user1.email)
    assert client.get("/api/v1/auth/me").json()["player_id"] is None
    assert client.get(f"/api/v1/players/{p1_id}/stats").status_code == 403

    login_as(client, email=p_user2.email)
    assert client.get("/api/v1/auth/me").json()["player_id"] == p1_id
    assert client.get(f"/api/v1/players/{p1_id}/stats").status_code == 200

    # Unlink p_user2 completely
    hdr_mgr = login_as(client, email=mgr.email)
    unlink = client.put(
        f"/api/v1/players/{p1_id}",
        json={"linked_user_id": None},
        headers=hdr_mgr,
    )
    assert unlink.status_code == 200
    assert unlink.json()["linked_user_id"] is None

    login_as(client, email=p_user2.email)
    me2_after = client.get("/api/v1/auth/me").json()
    assert me2_after["player_id"] is None
    assert team_id not in me2_after["team_ids"]
    assert client.get(f"/api/v1/players/{p1_id}/stats").status_code == 403
