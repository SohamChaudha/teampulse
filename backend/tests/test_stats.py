"""Milestone 4.4 tests for cricket formulas, overs conversion, validation, and scorecard APIs."""

from datetime import datetime, timezone
import sqlite3
import uuid

from fastapi.testclient import TestClient
import pytest

from app.models.domain import UserRole
from app.repositories.sqlite_db import SqliteDatabase
from app.utils.cricket_stats import (
    aggregate_batting,
    aggregate_bowling,
    compute_batting_average,
    compute_bowling_average,
    compute_bowling_economy,
    compute_bowling_strike_rate,
    compute_strike_rate,
    deliveries_to_overs,
    overs_to_deliveries,
)
from tests.conftest import login_as


@pytest.mark.parametrize(
    ("overs", "expected_deliveries"),
    [("0", 0), ("3.4", 22), (4, 24), (10.0, 60), ("19.5", 119)],
)
def test_overs_and_deliveries_conversion(overs: str | int | float, expected_deliveries: int) -> None:
    assert overs_to_deliveries(overs) == expected_deliveries
    assert deliveries_to_overs(expected_deliveries) == (
        f"{int(str(overs).split('.')[0])}.{int(str(overs).split('.')[1]) if '.' in str(overs) else 0}"
    )


def test_invalid_overs_rejected() -> None:
    with pytest.raises(ValueError):
        overs_to_deliveries("3.6")
    with pytest.raises(ValueError):
        overs_to_deliveries("-1.0")


def test_cricket_formulas_zero_denominators_and_total_aggregation() -> None:
    assert compute_batting_average(50, 0) is None
    assert compute_strike_rate(0, 0) is None
    assert compute_bowling_economy(0, 0) is None
    assert compute_bowling_average(30, 0) is None
    assert compute_bowling_strike_rate(24, 0) is None

    assert compute_bowling_economy(22, 22) == 6.0  # 22 runs in 3.4 overs (22 balls) -> 6.0

    # Aggregate from underlying totals rather than averaging per-match strike rates:
    # Innings 1: 10 off 10 (SR 100.0); Innings 2: 90 off 30 (SR 300.0) -> Total 100 off 40 = SR 250.0 (not 200.0)
    records = [
        {
            "match_id": "m1",
            "batting_status": "batted",
            "runs_scored": 10,
            "balls_faced": 10,
            "fours": 1,
            "sixes": 0,
            "dismissal_status": "caught",
            "bowling_status": "bowled",
            "legal_deliveries": 12,
            "runs_conceded": 18,
            "wickets_taken": 1,
            "maidens": 0,
        },
        {
            "match_id": "m2",
            "batting_status": "batted",
            "runs_scored": 90,
            "balls_faced": 30,
            "fours": 10,
            "sixes": 4,
            "dismissal_status": "not_out",
            "bowling_status": "bowled",
            "legal_deliveries": 22,
            "runs_conceded": 20,
            "wickets_taken": 3,
            "maidens": 1,
        },
    ]
    bat = aggregate_batting(records)
    bowl = aggregate_bowling(records)
    assert bat["total_runs"] == 100
    assert bat["balls_faced"] == 40
    assert bat["strike_rate"] == 250.0
    assert bat["batting_average"] == 100.0
    assert bat["not_outs"] == 1
    assert bat["half_centuries"] == 1
    assert bat["total_boundaries"] == 15
    assert bowl["overs_bowled"] == "5.4"
    assert bowl["total_wickets"] == 4
    assert bowl["best_bowling"] == "3/20"


def test_match_performance_entry_validation_rbac_and_archival_history(
    client: TestClient, create_user, test_db: SqliteDatabase
) -> None:
    mgr = create_user(email="perf_mgr@example.com", role=UserRole.MANAGER)
    coach = create_user(email="perf_coach@example.com", role=UserRole.COACH)
    player_user = create_user(email="perf_player@example.com", role=UserRole.PLAYER)
    other_mgr = create_user(email="perf_other@example.com", role=UserRole.MANAGER)

    other_hdr = login_as(client, email=other_mgr.email)
    other_team = client.post("/api/v1/teams", json={"name": "Other XI"}, headers=other_hdr).json()["team_id"]
    other_player = client.post(
        f"/api/v1/teams/{other_team}/players",
        json={"full_name": "Other Batter", "playing_role": "batsman"},
        headers=other_hdr,
    ).json()["player_id"]

    hdr = login_as(client, email=mgr.email)
    team_id = client.post("/api/v1/teams", json={"name": "Perf XI"}, headers=hdr).json()["team_id"]
    client.put(f"/api/v1/teams/{team_id}", json={"coach_user_ids": [coach.user_id]}, headers=hdr)

    p1 = client.post(
        f"/api/v1/teams/{team_id}/players",
        json={"full_name": "Opener One", "jersey_number": 1, "playing_role": "batsman", "linked_user_id": player_user.user_id},
        headers=hdr,
    ).json()["player_id"]
    p2 = client.post(
        f"/api/v1/teams/{team_id}/players",
        json={"full_name": "Bench Player", "jersey_number": 2, "playing_role": "bowler"},
        headers=hdr,
    ).json()["player_id"]

    # T10 match (max 60 legal balls) + Test match
    t10_id = client.post(
        f"/api/v1/teams/{team_id}/matches",
        json={
            "opponent_name": "T10 Rivals",
            "format": "T10",
            "venue": "Ground A",
            "start_time": "2026-12-20T10:00:00Z",
            "end_time": "2026-12-20T12:00:00Z",
        },
        headers=hdr,
    ).json()["match_id"]
    test_id = client.post(
        f"/api/v1/teams/{team_id}/matches",
        json={
            "opponent_name": "Test Rivals",
            "format": "Test",
            "venue": "Ground B",
            "start_time": "2026-12-21T09:00:00Z",
            "end_time": "2026-12-21T17:00:00Z",
        },
        headers=hdr,
    ).json()["match_id"]

    # Select only p1 in squad for t10_id
    client.put(f"/api/v1/matches/{t10_id}/squad", json={"members": [{"player_id": p1}]}, headers=hdr)

    # Cannot record stats while match is 'scheduled' (422)
    assert (
        client.put(
            f"/api/v1/matches/{t10_id}/stats/{p1}",
            json={"batting_status": "batted", "runs_scored": 20, "balls_faced": 10, "dismissal_status": "not_out"},
            headers=hdr,
        ).status_code
        == 422
    )

    # Move t10_id -> completed & test_id -> in_progress
    client.put(f"/api/v1/matches/{t10_id}", json={"status": "completed", "result_type": "win"}, headers=hdr)
    client.put(f"/api/v1/matches/{test_id}", json={"status": "in_progress"}, headers=hdr)

    # Coach records valid stats for p1
    coach_hdr = login_as(client, email=coach.email)
    ok = client.put(
        f"/api/v1/matches/{t10_id}/stats/{p1}",
        json={
            "batting_status": "batted",
            "runs_scored": 54,
            "balls_faced": 27,
            "fours": 6,
            "sixes": 3,
            "dismissal_status": "caught",
            "bowling_status": "bowled",
            "legal_deliveries": 12,
            "runs_conceded": 10,
            "wickets_taken": 2,
            "maidens": 0,
            "catches": 1,
        },
        headers=coach_hdr,
    )
    assert ok.status_code == 200
    body = ok.json()
    assert body["strike_rate"] == 200.0
    assert body["overs_bowled"] == "2.0"
    assert body["economy_rate"] == 5.0

    # Validation rejections (422)
    invalid_payloads = [
        {"batting_status": "batted", "runs_scored": -1, "balls_faced": 5, "dismissal_status": "not_out"},
        {"batting_status": "batted", "runs_scored": 10, "balls_faced": 5, "fours": 3, "dismissal_status": "not_out"},
        {"batting_status": "batted", "runs_scored": 10, "balls_faced": 0, "dismissal_status": "not_out"},
        {"batting_status": "not_batted", "runs_scored": 5},
        {"bowling_status": "did_not_bowl", "legal_deliveries": 6},
        {"bowling_status": "bowled", "legal_deliveries": 0},
        {"bowling_status": "bowled", "legal_deliveries": 66, "runs_conceded": 30},  # > T10 max 60
        {"innings_number": 2},
    ]
    for bad in invalid_payloads:
        assert client.put(f"/api/v1/matches/{t10_id}/stats/{p1}", json=bad, headers=coach_hdr).status_code == 422

    # Non-squad player p2 rejected when squad exists; Test format rejected; cross-team player rejected
    assert (
        client.put(f"/api/v1/matches/{t10_id}/stats/{p2}", json={"batting_status": "dnb"}, headers=coach_hdr).status_code
        == 422
    )
    assert (
        client.put(f"/api/v1/matches/{test_id}/stats/{p1}", json={"batting_status": "dnb"}, headers=coach_hdr).status_code
        == 422
    )
    assert (
        client.put(f"/api/v1/matches/{t10_id}/stats/{other_player}", json={"batting_status": "dnb"}, headers=coach_hdr).status_code
        == 403
    )

    # Player role cannot write stats (403) but can read team match scorecard (200)
    player_hdr = login_as(client, email=player_user.email)
    assert (
        client.put(f"/api/v1/matches/{t10_id}/stats/{p1}", json={"batting_status": "dnb"}, headers=player_hdr).status_code
        == 403
    )
    assert client.get(f"/api/v1/matches/{t10_id}/stats").status_code == 200

    # Cross-team manager cannot read scorecard (403)
    login_as(client, email=other_mgr.email)
    assert client.get(f"/api/v1/matches/{t10_id}/stats").status_code == 403

    # Duplicate DB row blocked by UNIQUE (match_id, player_id, innings_number)
    now = datetime.now(timezone.utc).isoformat()
    with pytest.raises(sqlite3.IntegrityError):
        with test_db.connect() as conn:
            conn.execute(
                """
                INSERT INTO match_performances (
                    performance_id, match_id, player_id, team_id, innings_number,
                    batting_status, runs_scored, balls_faced, fours, sixes, dismissal_status,
                    bowling_status, legal_deliveries, runs_conceded, wickets_taken, maidens,
                    catches, run_outs, stumpings, created_at, updated_at
                ) VALUES (?, ?, ?, ?, 1, 'not_batted', 0, 0, 0, 0, NULL, 'did_not_bowl', 0, 0, 0, 0, 0, 0, 0, ?, ?)
                """,
                (str(uuid.uuid4()), t10_id, p1, team_id, now, now),
            )

    # Archive player p1 -> historical scorecard remains intact
    hdr = login_as(client, email=mgr.email)
    assert client.delete(f"/api/v1/players/{p1}", headers=hdr).status_code == 200
    scorecard = client.get(f"/api/v1/matches/{t10_id}/stats")
    assert scorecard.status_code == 200
    assert len(scorecard.json()) == 1
    assert scorecard.json()[0]["runs_scored"] == 54
