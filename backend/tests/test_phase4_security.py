"""Phase 4 security tests: cross-team isolation, player privacy, CSRF, ID tampering, extra fields."""

from fastapi.testclient import TestClient

from app.models.domain import UserRole
from tests.conftest import login_as


def test_phase4_security_cross_team_privacy_csrf_and_tampered_ids(
    client: TestClient, create_user
) -> None:
    mgr_a = create_user(email="sec4_mgra@example.com", role=UserRole.MANAGER)
    mgr_b = create_user(email="sec4_mgrb@example.com", role=UserRole.MANAGER)
    p1_user = create_user(email="sec4_p1@example.com", role=UserRole.PLAYER)
    p2_user = create_user(email="sec4_p2@example.com", role=UserRole.PLAYER)

    hdr_a = login_as(client, email=mgr_a.email)
    team_a = client.post("/api/v1/teams", json={"name": "Sec Team A"}, headers=hdr_a).json()["team_id"]
    p1 = client.post(
        f"/api/v1/teams/{team_a}/players",
        json={"full_name": "P1", "jersey_number": 1, "playing_role": "batsman", "linked_user_id": p1_user.user_id},
        headers=hdr_a,
    ).json()["player_id"]
    p2 = client.post(
        f"/api/v1/teams/{team_a}/players",
        json={"full_name": "P2", "jersey_number": 2, "playing_role": "bowler", "linked_user_id": p2_user.user_id},
        headers=hdr_a,
    ).json()["player_id"]

    match_id = client.post(
        f"/api/v1/teams/{team_a}/matches",
        json={
            "opponent_name": "Opp",
            "format": "T20",
            "venue": "Ground",
            "start_time": "2026-12-20T10:00:00Z",
            "end_time": "2026-12-20T14:00:00Z",
        },
        headers=hdr_a,
    ).json()["match_id"]
    session_id = client.post(
        f"/api/v1/teams/{team_a}/training/sessions",
        json={
            "title": "Nets",
            "training_type": "batting",
            "venue": "Nets",
            "start_time": "2026-12-21T10:00:00Z",
            "end_time": "2026-12-21T12:00:00Z",
        },
        headers=hdr_a,
    ).json()["session_id"]

    # Unexpected extra/privileged fields rejected (422)
    assert (
        client.post(
            f"/api/v1/teams/{team_a}/matches",
            json={
                "opponent_name": "Extra",
                "format": "T20",
                "venue": "G",
                "start_time": "2026-12-22T10:00:00Z",
                "end_time": "2026-12-22T13:00:00Z",
                "team_id": "forged-team",
            },
            headers=hdr_a,
        ).status_code
        == 422
    )
    assert (
        client.put(
            f"/api/v1/matches/{match_id}/stats/{p1}",
            json={"batting_status": "dnb", "strike_rate": 999.0},
            headers=hdr_a,
        ).status_code
        == 422
    )

    # CSRF missing rejected on Phase 4 mutating routes (403)
    assert client.put(f"/api/v1/matches/{match_id}/squad", json={"members": [{"player_id": p1}]}).status_code == 403
    assert client.put(f"/api/v1/training/sessions/{session_id}/attendance", json={"records": [{"player_id": p1, "status": "present"}]}).status_code == 403

    # Manipulated nonexistent resource IDs return 404
    assert client.get("/api/v1/matches/fake-match-id").status_code == 404
    assert client.get("/api/v1/matches/fake-match-id/squad").status_code == 404
    assert client.get("/api/v1/matches/fake-match-id/stats").status_code == 404
    assert client.get("/api/v1/training/sessions/fake-session-id/attendance").status_code == 404

    # Cross-team isolation (Manager B blocked with 403 across all Phase 4 endpoints)
    hdr_b = login_as(client, email=mgr_b.email)
    assert client.get(f"/api/v1/teams/{team_a}/matches").status_code == 403
    assert client.get(f"/api/v1/matches/{match_id}").status_code == 403
    assert client.get(f"/api/v1/matches/{match_id}/squad").status_code == 403
    assert client.put(f"/api/v1/matches/{match_id}/squad", json={"members": [{"player_id": p1}]}, headers=hdr_b).status_code == 403
    assert client.get(f"/api/v1/teams/{team_a}/training/sessions").status_code == 403
    assert client.get(f"/api/v1/training/sessions/{session_id}/attendance").status_code == 403
    assert client.get(f"/api/v1/teams/{team_a}/analytics").status_code == 403
    assert client.get(f"/api/v1/players/{p1}/stats").status_code == 403
    assert client.get(f"/api/v1/players/{p1}/attendance").status_code == 403

    # Player privacy: p1_user cannot read p2's private stats or attendance (403)
    login_as(client, email=p1_user.email)
    assert client.get(f"/api/v1/players/{p1}/stats").status_code == 200
    assert client.get(f"/api/v1/players/{p1}/attendance").status_code == 200
    assert client.get(f"/api/v1/players/{p2}/stats").status_code == 403
    assert client.get(f"/api/v1/players/{p2}/attendance").status_code == 403

    # Unauthenticated requests return 401
    client.cookies.clear()
    assert client.get(f"/api/v1/matches/{match_id}").status_code == 401
    assert client.get(f"/api/v1/teams/{team_a}/analytics").status_code == 401
