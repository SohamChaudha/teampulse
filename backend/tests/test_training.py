"""Milestone 4.5 tests for training sessions, conflict checks, attendance, and privacy."""

from fastapi.testclient import TestClient

from app.models.domain import UserRole
from tests.conftest import login_as


def test_training_scheduling_conflicts_attendance_and_player_privacy(
    client: TestClient, create_user
) -> None:
    mgr = create_user(email="tr_mgr@example.com", role=UserRole.MANAGER)
    coach = create_user(email="tr_coach@example.com", role=UserRole.COACH)
    p1_user = create_user(email="tr_p1@example.com", role=UserRole.PLAYER)
    p2_user = create_user(email="tr_p2@example.com", role=UserRole.PLAYER)
    other_mgr = create_user(email="tr_other@example.com", role=UserRole.MANAGER)

    other_hdr = login_as(client, email=other_mgr.email)
    other_team = client.post("/api/v1/teams", json={"name": "Other XI"}, headers=other_hdr).json()["team_id"]
    other_player = client.post(
        f"/api/v1/teams/{other_team}/players",
        json={"full_name": "Other Player", "playing_role": "batsman"},
        headers=other_hdr,
    ).json()["player_id"]

    hdr = login_as(client, email=mgr.email)
    team_id = client.post("/api/v1/teams", json={"name": "Training XI"}, headers=hdr).json()["team_id"]
    client.put(f"/api/v1/teams/{team_id}", json={"coach_user_ids": [coach.user_id]}, headers=hdr)

    p1 = client.post(
        f"/api/v1/teams/{team_id}/players",
        json={"full_name": "Player One", "jersey_number": 1, "playing_role": "batsman", "linked_user_id": p1_user.user_id},
        headers=hdr,
    ).json()["player_id"]
    p2 = client.post(
        f"/api/v1/teams/{team_id}/players",
        json={"full_name": "Player Two", "jersey_number": 2, "playing_role": "bowler", "linked_user_id": p2_user.user_id},
        headers=hdr,
    ).json()["player_id"]

    # Coach schedules a session with p1 and p2 as scheduled participants
    coach_hdr = login_as(client, email=coach.email)
    s1 = client.post(
        f"/api/v1/teams/{team_id}/training/sessions",
        json={
            "title": "Powerplay Batting",
            "training_type": "batting",
            "coach_user_id": coach.user_id,
            "venue": "Academy Nets",
            "start_time": "2026-12-20T09:00:00Z",
            "end_time": "2026-12-20T11:00:00Z",
            "participant_player_ids": [p1, p2],
        },
        headers=coach_hdr,
    )
    assert s1.status_code == 201
    s1_id = s1.json()["session_id"]
    assert set(s1.json()["scheduled_player_ids"]) == {p1, p2}

    # Overlapping training session rejected (409); adjacent 11:00-13:00 allowed (201)
    assert (
        client.post(
            f"/api/v1/teams/{team_id}/training/sessions",
            json={
                "title": "Overlap",
                "training_type": "fitness",
                "venue": "Gym",
                "start_time": "2026-12-20T10:00:00Z",
                "end_time": "2026-12-20T12:00:00Z",
            },
            headers=coach_hdr,
        ).status_code
        == 409
    )
    s2 = client.post(
        f"/api/v1/teams/{team_id}/training/sessions",
        json={
            "title": "Fielding Drills",
            "training_type": "fielding",
            "venue": "Academy Nets",
            "start_time": "2026-12-20T11:00:00Z",
            "end_time": "2026-12-20T13:00:00Z",
        },
        headers=coach_hdr,
    )
    assert s2.status_code == 201
    s2_id = s2.json()["session_id"]

    # Self-update training session works without self-conflict
    assert (
        client.put(
            f"/api/v1/training/sessions/{s1_id}",
            json={"title": "Powerplay Batting Intensive", "status": "completed"},
            headers=coach_hdr,
        ).status_code
        == 200
    )

    # Duplicate player in attendance payload rejected (422); cross-team player rejected (403)
    assert (
        client.put(
            f"/api/v1/training/sessions/{s1_id}/attendance",
            json={
                "records": [
                    {"player_id": p1, "status": "present"},
                    {"player_id": p1, "status": "absent"},
                ]
            },
            headers=coach_hdr,
        ).status_code
        == 422
    )
    assert (
        client.put(
            f"/api/v1/training/sessions/{s1_id}/attendance",
            json={"records": [{"player_id": other_player, "status": "present"}]},
            headers=coach_hdr,
        ).status_code
        == 403
    )

    # Mark s1 attendance (p1 present, p2 excused) and s2 attendance (p1 absent, p2 present)
    att1 = client.put(
        f"/api/v1/training/sessions/{s1_id}/attendance",
        json={
            "records": [
                {"player_id": p1, "status": "present"},
                {"player_id": p2, "status": "excused", "remarks": "Exam"},
            ]
        },
        headers=coach_hdr,
    )
    assert att1.status_code == 200
    assert (
        client.put(
            f"/api/v1/training/sessions/{s2_id}/attendance",
            json={
                "records": [
                    {"player_id": p1, "status": "absent"},
                    {"player_id": p2, "status": "present"},
                ]
            },
            headers=coach_hdr,
        ).status_code
        == 200
    )

    # Cancel s3 -> excluded from player attendance percentage
    s3_id = client.post(
        f"/api/v1/teams/{team_id}/training/sessions",
        json={
            "title": "Cancelled Rain Session",
            "training_type": "general_practice",
            "venue": "Outer Field",
            "start_time": "2026-12-21T10:00:00Z",
            "end_time": "2026-12-21T12:00:00Z",
            "participant_player_ids": [p1],
        },
        headers=coach_hdr,
    ).json()["session_id"]
    assert client.put(f"/api/v1/training/sessions/{s3_id}", json={"status": "cancelled"}, headers=coach_hdr).status_code == 200
    assert (
        client.put(
            f"/api/v1/training/sessions/{s3_id}/attendance",
            json={"records": [{"player_id": p1, "status": "present"}]},
            headers=coach_hdr,
        ).status_code
        == 422
    )

    # p1 has 1 present + 1 absent = 50.0%; p2 has 1 present + 1 excused (excused excluded) = 100.0%
    p1_att = client.get(f"/api/v1/players/{p1}/attendance").json()
    p2_att = client.get(f"/api/v1/players/{p2}/attendance").json()
    assert p1_att["summary"]["attendance_percentage"] == 50.0
    assert p2_att["summary"]["attendance_percentage"] == 100.0

    # Player privacy: p1_user can view own attendance (200) and CANNOT view p2 attendance (403)
    p1_hdr = login_as(client, email=p1_user.email)
    assert client.get(f"/api/v1/players/{p1}/attendance").status_code == 200
    assert client.get(f"/api/v1/players/{p2}/attendance").status_code == 403
    assert (
        client.put(
            f"/api/v1/training/sessions/{s1_id}/attendance",
            json={"records": [{"player_id": p1, "status": "present"}]},
            headers=p1_hdr,
        ).status_code
        == 403
    )
