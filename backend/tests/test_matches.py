"""Milestone 4.3 tests for match squad selection and match result recording."""

from datetime import datetime, timezone
import uuid

from fastapi.testclient import TestClient

from app.models.domain import (
    SessionStatus,
    TrainingSessionRecord,
    TrainingType,
    UserRole,
)
from app.repositories.sqlite_db import SqliteDatabase
from app.repositories.training_repository import SqliteTrainingRepository
from tests.conftest import login_as


def _setup_team_and_players(client: TestClient, headers: dict[str, str], name: str, count: int = 2) -> tuple[str, list[str]]:
    team_id = client.post("/api/v1/teams", json={"name": name}, headers=headers).json()["team_id"]
    player_ids = []
    for i in range(count):
        resp = client.post(
            f"/api/v1/teams/{team_id}/players",
            json={
                "full_name": f"{name} Player {i + 1}",
                "jersey_number": i + 1,
                "playing_role": "batsman" if i % 2 == 0 else "bowler",
            },
            headers=headers,
        )
        assert resp.status_code == 201
        player_ids.append(resp.json()["player_id"])
    return team_id, player_ids


def test_squad_selection_validation_and_player_conflicts(
    client: TestClient, create_user, test_db: SqliteDatabase
) -> None:
    mgr = create_user(email="squadmgr@example.com", role=UserRole.MANAGER)
    other_mgr = create_user(email="squadother@example.com", role=UserRole.MANAGER)
    coach = create_user(email="squadcoach@example.com", role=UserRole.COACH)

    other_hdr = login_as(client, email=other_mgr.email)
    _other_team, other_players = _setup_team_and_players(client, other_hdr, "Other", count=1)

    hdr = login_as(client, email=mgr.email)
    team_id, players = _setup_team_and_players(client, hdr, "Home", count=3)
    client.put(f"/api/v1/teams/{team_id}", json={"coach_user_ids": [coach.user_id]}, headers=hdr)

    # Mark player[2] injured -> ineligible for squad selection
    client.put(f"/api/v1/players/{players[2]}", json={"status": "injured"}, headers=hdr)

    match_id = client.post(
        f"/api/v1/teams/{team_id}/matches",
        json={
            "opponent_name": "City XI",
            "format": "T20",
            "venue": "Main Oval",
            "start_time": "2026-12-22T10:00:00Z",
            "end_time": "2026-12-22T14:00:00Z",
        },
        headers=hdr,
    ).json()["match_id"]

    # Valid squad selection
    ok = client.put(
        f"/api/v1/matches/{match_id}/squad",
        json={
            "members": [
                {"player_id": players[0], "is_playing_xi": True, "selection_role": "Captain"},
                {"player_id": players[1], "is_playing_xi": True},
            ]
        },
        headers=hdr,
    )
    assert ok.status_code == 200
    assert len(ok.json()) == 2
    assert len(client.get(f"/api/v1/matches/{match_id}/squad").json()) == 2

    # Duplicate player rejected (422)
    dup = client.put(
        f"/api/v1/matches/{match_id}/squad",
        json={"members": [{"player_id": players[0]}, {"player_id": players[0]}]},
        headers=hdr,
    )
    assert dup.status_code == 422

    # Injured player rejected (422)
    inj = client.put(
        f"/api/v1/matches/{match_id}/squad",
        json={"members": [{"player_id": players[2]}]},
        headers=hdr,
    )
    assert inj.status_code == 422

    # Cross-team player rejected (403)
    cross = client.put(
        f"/api/v1/matches/{match_id}/squad",
        json={"members": [{"player_id": other_players[0]}]},
        headers=hdr,
    )
    assert cross.status_code == 403

    # Coach cannot modify squad (403), but can view
    coach_hdr = login_as(client, email=coach.email)
    assert client.get(f"/api/v1/matches/{match_id}/squad").status_code == 200
    assert (
        client.put(
            f"/api/v1/matches/{match_id}/squad",
            json={"members": [{"player_id": players[0]}]},
            headers=coach_hdr,
        ).status_code
        == 403
    )

    # Player conflict when player[0] is already scheduled in another team's training session
    now = datetime.now(timezone.utc).isoformat()
    SqliteTrainingRepository(test_db).create_session(
        TrainingSessionRecord(
            session_id=str(uuid.uuid4()),
            team_id=_other_team,
            title="Conflicting Rehab",
            training_type=TrainingType.FITNESS,
            venue="Side Ground",
            start_time="2026-12-22T11:00:00+00:00",
            end_time="2026-12-22T13:00:00+00:00",
            status=SessionStatus.SCHEDULED,
            created_at=now,
            updated_at=now,
        ),
        participant_player_ids=[players[0]],
    )
    hdr = login_as(client, email=mgr.email)
    conflict = client.put(
        f"/api/v1/matches/{match_id}/squad",
        json={"members": [{"player_id": players[0]}]},
        headers=hdr,
    )
    assert conflict.status_code == 409


def test_match_result_recording_and_test_format_restriction(
    client: TestClient, create_user
) -> None:
    mgr = create_user(email="resmgr@example.com", role=UserRole.MANAGER)
    hdr = login_as(client, email=mgr.email)
    team_id, _ = _setup_team_and_players(client, hdr, "Result XI", count=1)

    t20_id = client.post(
        f"/api/v1/teams/{team_id}/matches",
        json={
            "opponent_name": "Rivals",
            "format": "T20",
            "venue": "Oval",
            "start_time": "2026-12-23T10:00:00Z",
            "end_time": "2026-12-23T14:00:00Z",
        },
        headers=hdr,
    ).json()["match_id"]

    # Reject result when not completed (422)
    assert (
        client.put(
            f"/api/v1/matches/{t20_id}",
            json={"status": "in_progress", "result_type": "win"},
            headers=hdr,
        ).status_code
        == 422
    )

    # Reject completing without result_type (422)
    assert (
        client.put(f"/api/v1/matches/{t20_id}", json={"status": "completed"}, headers=hdr).status_code
        == 422
    )

    # Reject contradictory score vs result_type (422)
    assert (
        client.put(
            f"/api/v1/matches/{t20_id}",
            json={
                "status": "completed",
                "result_type": "win",
                "team_score": 140,
                "opponent_score": 160,
            },
            headers=hdr,
        ).status_code
        == 422
    )

    # Reject balls exceeding T20 max (120)
    assert (
        client.put(
            f"/api/v1/matches/{t20_id}",
            json={
                "status": "completed",
                "result_type": "win",
                "team_score": 180,
                "team_balls": 130,
                "opponent_score": 160,
            },
            headers=hdr,
        ).status_code
        == 422
    )

    # Valid T20 result
    ok = client.put(
        f"/api/v1/matches/{t20_id}",
        json={
            "status": "completed",
            "result_type": "win",
            "team_score": 176,
            "team_wickets": 4,
            "team_balls": 120,
            "opponent_score": 162,
            "opponent_wickets": 8,
            "opponent_balls": 120,
            "winning_margin": "14 runs",
        },
        headers=hdr,
    )
    assert ok.status_code == 200
    assert ok.json()["result_type"] == "win"
    assert ok.json()["winning_margin"] == "14 runs"

    # Test format allows scheduling & result_type, but restricts multi-innings numeric scoring
    test_id = client.post(
        f"/api/v1/teams/{team_id}/matches",
        json={
            "opponent_name": "County XI",
            "format": "Test",
            "venue": "Lord Ground",
            "start_time": "2026-12-26T09:00:00Z",
            "end_time": "2026-12-26T17:00:00Z",
        },
        headers=hdr,
    ).json()["match_id"]

    test_scores = client.put(
        f"/api/v1/matches/{test_id}",
        json={
            "status": "completed",
            "result_type": "draw",
            "team_score": 350,
        },
        headers=hdr,
    )
    assert test_scores.status_code == 422

    test_ok = client.put(
        f"/api/v1/matches/{test_id}",
        json={"status": "completed", "result_type": "draw", "notes": "Match drawn"},
        headers=hdr,
    )
    assert test_ok.status_code == 200
    assert test_ok.json()["result_type"] == "draw"
