"""Milestone 4.2 tests for match scheduling, lifecycle transitions, and conflict detection."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import uuid

from fastapi.testclient import TestClient

from app.core.config import Settings, get_settings
from app.core.exceptions import ConflictError
from app.main import create_app
from app.models.domain import (
    MatchSquadRecord,
    PlayingRole,
    PlayerRecord,
    SessionStatus,
    TrainingSessionRecord,
    TrainingType,
    UserRole,
    default_career_summary,
)
from app.repositories.match_repository import SqliteMatchRepository
from app.repositories.player_repository import SqlitePlayerRepository
from app.repositories.sqlite_db import SqliteDatabase
from app.repositories.training_repository import SqliteTrainingRepository
from app.services.scheduling_service import SchedulingService
from tests.conftest import login_as


def _create_team(client: TestClient, headers: dict[str, str], name: str) -> str:
    resp = client.post("/api/v1/teams", json={"name": name}, headers=headers)
    assert resp.status_code == 201
    return resp.json()["team_id"]


def test_match_scheduling_validation_adjacent_and_updates(
    client: TestClient, create_user
) -> None:
    mgr = create_user(email="schedmgr@example.com", role=UserRole.MANAGER)
    coach = create_user(email="schedcoach@example.com", role=UserRole.COACH)
    headers = login_as(client, email=mgr.email)
    team_id = _create_team(client, headers, "Alpha XI")

    # Assign coach to team; coach must not schedule/update/cancel matches (403)
    client.put(
        f"/api/v1/teams/{team_id}", json={"coach_user_ids": [coach.user_id]}, headers=headers
    )

    # Valid T20 match creation
    m1 = client.post(
        f"/api/v1/teams/{team_id}/matches",
        json={
            "opponent_name": "Metro Club",
            "format": "T20",
            "venue": "Central Oval",
            "start_time": "2026-12-20T10:00:00Z",
            "end_time": "2026-12-20T14:00:00Z",
        },
        headers=headers,
    )
    assert m1.status_code == 201
    m1_id = m1.json()["match_id"]
    assert m1.json()["status"] == "scheduled"

    # Adjacent event ending/starting exactly at 14:00:00Z is non-overlapping
    m2 = client.post(
        f"/api/v1/teams/{team_id}/matches",
        json={
            "opponent_name": "Evening XI",
            "format": "Custom",
            "custom_overs": 15,
            "venue": "Central Oval",
            "start_time": "2026-12-20T14:00:00Z",
            "end_time": "2026-12-20T17:00:00Z",
        },
        headers=headers,
    )
    assert m2.status_code == 201

    # Self-update without self-conflict succeeds
    upd = client.put(
        f"/api/v1/matches/{m1_id}",
        json={"venue": "Central Oval Ground 1", "status": "in_progress"},
        headers=headers,
    )
    assert upd.status_code == 200
    assert upd.json()["status"] == "in_progress"

    # Invalid datetimes, missing custom_overs, and self-opponent rejected (422)
    assert (
        client.post(
            f"/api/v1/teams/{team_id}/matches",
            json={
                "opponent_name": "Bad Time",
                "format": "T10",
                "venue": "Ground B",
                "start_time": "2026-12-21T12:00:00Z",
                "end_time": "2026-12-21T10:00:00Z",
            },
            headers=headers,
        ).status_code
        == 422
    )
    assert (
        client.post(
            f"/api/v1/teams/{team_id}/matches",
            json={
                "opponent_name": "Naive Time",
                "format": "T10",
                "venue": "Ground B",
                "start_time": "2026-12-21T10:00:00",
                "end_time": "2026-12-21T12:00:00",
            },
            headers=headers,
        ).status_code
        == 422
    )
    assert (
        client.post(
            f"/api/v1/teams/{team_id}/matches",
            json={
                "opponent_name": "Custom Missing Overs",
                "format": "Custom",
                "venue": "Ground B",
                "start_time": "2026-12-21T10:00:00Z",
                "end_time": "2026-12-21T12:00:00Z",
            },
            headers=headers,
        ).status_code
        == 422
    )
    assert (
        client.post(
            f"/api/v1/teams/{team_id}/matches",
            json={
                "opponent_name": "Self Match",
                "opponent_team_id": team_id,
                "format": "T20",
                "venue": "Ground B",
                "start_time": "2026-12-21T10:00:00Z",
                "end_time": "2026-12-21T12:00:00Z",
            },
            headers=headers,
        ).status_code
        == 422
    )

    # Complete m1 -> cannot revert to scheduled or cancel once completed
    comp = client.put(
        f"/api/v1/matches/{m1_id}",
        json={"status": "completed", "result_type": "win"},
        headers=headers,
    )
    assert comp.status_code == 200
    assert (
        client.put(f"/api/v1/matches/{m1_id}", json={"status": "scheduled"}, headers=headers).status_code
        == 422
    )
    assert client.delete(f"/api/v1/matches/{m1_id}", headers=headers).status_code == 422

    # Coach blocked from mutating matches
    coach_hdr = login_as(client, email=coach.email)
    assert client.get(f"/api/v1/teams/{team_id}/matches").status_code == 200
    assert (
        client.post(
            f"/api/v1/teams/{team_id}/matches",
            json={
                "opponent_name": "Coach Attempt",
                "format": "T20",
                "venue": "Ground C",
                "start_time": "2026-12-23T10:00:00Z",
                "end_time": "2026-12-23T13:00:00Z",
            },
            headers=coach_hdr,
        ).status_code
        == 403
    )


def test_conflicts_team_venue_opponent_training_player_and_cancelled(
    client: TestClient, create_user, test_db: SqliteDatabase
) -> None:
    admin = create_user(email="confadmin@example.com", role=UserRole.ADMIN)
    mgr_a = create_user(email="confmgra@example.com", role=UserRole.MANAGER)
    mgr_b = create_user(email="confmgrb@example.com", role=UserRole.MANAGER)

    hdr_a = login_as(client, email=mgr_a.email)
    team_a = _create_team(client, hdr_a, "Secret Private Warriors")

    hdr_b = login_as(client, email=mgr_b.email)
    team_b = _create_team(client, hdr_b, "Beta Strikers")

    # Manager A books Central Park 10:00-14:00
    hdr_a = login_as(client, email=mgr_a.email)
    m_a = client.post(
        f"/api/v1/teams/{team_a}/matches",
        json={
            "opponent_name": "External XI",
            "format": "T20",
            "venue": "Central Park",
            "start_time": "2026-12-25T10:00:00Z",
            "end_time": "2026-12-25T14:00:00Z",
        },
        headers=hdr_a,
    )
    assert m_a.status_code == 201
    m_a_id = m_a.json()["match_id"]

    # Team conflict for Team A at another venue
    team_conf = client.post(
        f"/api/v1/teams/{team_a}/matches",
        json={
            "opponent_name": "Other XI",
            "format": "T20",
            "venue": "East Ground",
            "start_time": "2026-12-25T12:00:00Z",
            "end_time": "2026-12-25T15:00:00Z",
        },
        headers=hdr_a,
    )
    assert team_conf.status_code == 409

    # Manager A cannot book Manager B's team as internal opponent (403)
    unauth_opp = client.post(
        f"/api/v1/teams/{team_a}/matches",
        json={
            "opponent_name": "Beta Strikers",
            "opponent_team_id": team_b,
            "format": "T20",
            "venue": "East Ground",
            "start_time": "2026-12-26T10:00:00Z",
            "end_time": "2026-12-26T13:00:00Z",
        },
        headers=hdr_a,
    )
    assert unauth_opp.status_code == 403

    # Venue conflict for Team B at " central park " (normalized); message must not leak Team A's name
    hdr_b = login_as(client, email=mgr_b.email)
    venue_conf = client.post(
        f"/api/v1/teams/{team_b}/matches",
        json={
            "opponent_name": "Outside XI",
            "format": "T20",
            "venue": "  central park ",
            "start_time": "2026-12-25T11:00:00Z",
            "end_time": "2026-12-25T13:00:00Z",
        },
        headers=hdr_b,
    )
    assert venue_conf.status_code == 409
    assert "Secret Private Warriors" not in venue_conf.json()["detail"]

    # Manager A cancels Team A's match -> Team B can now book Central Park cleanly
    hdr_a = login_as(client, email=mgr_a.email)
    assert client.delete(f"/api/v1/matches/{m_a_id}", headers=hdr_a).status_code == 200

    hdr_b = login_as(client, email=mgr_b.email)
    after_cancel = client.post(
        f"/api/v1/teams/{team_b}/matches",
        json={
            "opponent_name": "Outside XI",
            "format": "T20",
            "venue": "Central Park",
            "start_time": "2026-12-25T11:00:00Z",
            "end_time": "2026-12-25T13:00:00Z",
        },
        headers=hdr_b,
    )
    assert after_cancel.status_code == 201

    # Admin booking Team A vs Team B fails with 409 when Team B already has an active match at 11:00-13:00
    hdr_admin = login_as(client, email=admin.email)
    opp_conf = client.post(
        f"/api/v1/teams/{team_a}/matches",
        json={
            "opponent_name": "Beta Strikers",
            "opponent_team_id": team_b,
            "format": "T20",
            "venue": "North Ground",
            "start_time": "2026-12-25T12:00:00+00:00",
            "end_time": "2026-12-25T14:00:00+00:00",
        },
        headers=hdr_admin,
    )
    assert opp_conf.status_code == 409

    # Training session & player conflict check via SchedulingService
    now = datetime.now(timezone.utc).isoformat()
    player_id = str(uuid.uuid4())
    SqlitePlayerRepository(test_db).create_player(
        PlayerRecord(
            player_id=player_id,
            team_id=team_a,
            full_name="Busy Player",
            playing_role=PlayingRole.ALL_ROUNDER,
            career_summary=default_career_summary(),
            created_at=now,
            updated_at=now,
        )
    )
    SqliteTrainingRepository(test_db).create_session(
        TrainingSessionRecord(
            session_id=str(uuid.uuid4()),
            team_id=team_a,
            title="Nets",
            training_type=TrainingType.BATTING,
            venue="Academy Nets",
            start_time="2026-12-28T09:00:00+00:00",
            end_time="2026-12-28T11:00:00+00:00",
            status=SessionStatus.SCHEDULED,
            created_at=now,
            updated_at=now,
        ),
        participant_player_ids=[player_id],
    )
    # Match overlapping Team A's training session fails (409)
    train_conf = client.post(
        f"/api/v1/teams/{team_a}/matches",
        json={
            "opponent_name": "Morning XI",
            "format": "T10",
            "venue": "Main Pitch",
            "start_time": "2026-12-28T10:00:00Z",
            "end_time": "2026-12-28T12:00:00Z",
        },
        headers=hdr_admin,
    )
    assert train_conf.status_code == 409

    # Direct player conflict check against scheduled training participation
    with test_db.connect() as conn:
        try:
            SchedulingService().assert_no_conflicts(
                conn,
                team_ids=[],
                venue="Independent Ground",
                start_time="2026-12-28T10:00:00+00:00",
                end_time="2026-12-28T12:00:00+00:00",
                player_ids=[player_id],
            )
            assert False, "Expected ConflictError for scheduled player"
        except ConflictError:
            pass

    # Match squad conflict check
    SqliteMatchRepository(test_db).replace_squad(
        after_cancel.json()["match_id"],
        [MatchSquadRecord(match_id=after_cancel.json()["match_id"], player_id=player_id, created_at=now)],
    )
    with test_db.connect() as conn:
        try:
            SchedulingService().assert_no_conflicts(
                conn,
                team_ids=[],
                venue="Independent Ground",
                start_time="2026-12-25T12:00:00+00:00",
                end_time="2026-12-25T14:00:00+00:00",
                player_ids=[player_id],
            )
            assert False, "Expected ConflictError for player in match_squads"
        except ConflictError:
            pass


def test_concurrent_scheduling_requests_prevent_double_booking(
    test_settings: Settings, test_db: SqliteDatabase, create_user
) -> None:
    mgr = create_user(email="concmgr@example.com", role=UserRole.MANAGER)
    app = create_app()
    app.dependency_overrides[get_settings] = lambda: test_settings

    with TestClient(app) as setup_client:
        headers = login_as(setup_client, email=mgr.email)
        team_id = _create_team(setup_client, headers, "Concurrent XI")
        cookies = dict(setup_client.cookies)

    def _submit_match() -> int:
        with TestClient(app) as c:
            c.cookies.update(cookies)
            resp = c.post(
                f"/api/v1/teams/{team_id}/matches",
                json={
                    "opponent_name": "Race Opponent",
                    "format": "T20",
                    "venue": "Race Ground",
                    "start_time": "2026-12-30T10:00:00Z",
                    "end_time": "2026-12-30T14:00:00Z",
                },
                headers=headers,
            )
            return resp.status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = sorted(list(pool.map(lambda _: _submit_match(), range(2))))

    app.dependency_overrides.clear()
    assert statuses == [201, 409]
