"""Milestone 6.2 unit tests for deterministic batting, bowling, fielding, and training analysis."""

from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient
import pytest

from app.core.exceptions import AuthorizationError
from app.models.domain import EvidenceSufficiency, UserRole
from app.repositories.performance_repository import SqlitePerformanceRepository
from app.repositories.player_repository import SqlitePlayerRepository
from app.repositories.sqlite_db import SqliteDatabase
from app.repositories.team_repository import SqliteTeamRepository
from app.repositories.training_repository import SqliteTrainingRepository
from app.repositories.user_repository import SqliteUserRepository
from app.services.analysis_engine import AnalysisEngineService
from tests.conftest import login_as


def _build_engine(db: SqliteDatabase) -> AnalysisEngineService:
    return AnalysisEngineService(
        perf_repo=SqlitePerformanceRepository(db),
        player_repo=SqlitePlayerRepository(db),
        team_repo=SqliteTeamRepository(db),
        training_repo=SqliteTrainingRepository(db),
    )


def _record_completed_match(
    client: TestClient,
    *,
    team_id: str,
    headers: dict[str, str],
    day_offset: int,
    match_format: str = "T20",
    venue: str = "Main Oval",
) -> str:
    start = datetime(2026, 10, 1, 10, 0, tzinfo=timezone.utc) + timedelta(days=day_offset)
    end = start + timedelta(hours=4)
    m = client.post(
        f"/api/v1/teams/{team_id}/matches",
        json={
            "opponent_name": f"Opp {day_offset}",
            "format": match_format,
            "venue": venue,
            "start_time": start.isoformat(),
            "end_time": end.isoformat(),
        },
        headers=headers,
    ).json()
    max_balls = 60 if match_format == "T10" else 120
    assert (
        client.put(
            f"/api/v1/matches/{m['match_id']}",
            json={
                "status": "completed",
                "result_type": "win",
                "team_score": 160,
                "team_wickets": 5,
                "team_balls": max_balls,
                "opponent_score": 145,
                "opponent_wickets": 8,
                "opponent_balls": max_balls,
            },
            headers=headers,
        ).status_code
        == 200
    )
    return m["match_id"]


def test_empty_and_zero_denominator_analysis_reports_insufficient_data(
    client: TestClient, test_db: SqliteDatabase, create_user
) -> None:
    mgr = create_user(email="ae-empty-mgr@example.com", role=UserRole.MANAGER)
    p_u = create_user(email="ae-empty-p@example.com", role=UserRole.PLAYER)
    other_u = create_user(email="ae-empty-other@example.com", role=UserRole.PLAYER)

    hdr = login_as(client, email=mgr.email)
    team_id = client.post("/api/v1/teams", json={"name": "Zero XI"}, headers=hdr).json()["team_id"]
    p1_id = client.post(
        f"/api/v1/teams/{team_id}/players",
        json={"full_name": "Rookie Batter", "playing_role": "batsman", "linked_user_id": p_u.user_id},
        headers=hdr,
    ).json()["player_id"]
    p2_id = client.post(
        f"/api/v1/teams/{team_id}/players",
        json={"full_name": "Teammate Two", "playing_role": "bowler", "linked_user_id": other_u.user_id},
        headers=hdr,
    ).json()["player_id"]

    engine = _build_engine(test_db)
    user_repo = SqliteUserRepository(test_db)

    res = engine.analyze_player(p1_id, current_user=user_repo.get_by_id(mgr.user_id))
    assert res.insufficient_data is True
    assert res.overall_sufficiency == EvidenceSufficiency.INSUFFICIENT
    assert res.batting.batting_average is None
    assert res.batting.strike_rate is None
    assert res.batting.boundary_percentage is None
    assert res.batting.trends["available"] is False
    assert res.bowling.economy_rate is None
    assert res.bowling.bowling_average is None
    assert res.bowling.bowling_strike_rate is None
    assert res.fielding.dismissals_per_match is None
    assert "dropped-catch" in res.fielding.note.lower()
    assert res.training.overall_summary["attendance_percentage"] is None
    assert "does not directly measure training effectiveness" in res.training.note.lower()

    # Player privacy enforced: p_u may view p1_id, blocked from p2_id
    p_user_rec = user_repo.get_by_id(p_u.user_id)
    assert engine.analyze_player(p1_id, current_user=p_user_rec).player_id == p1_id
    with pytest.raises(AuthorizationError):
        engine.analyze_player(p2_id, current_user=p_user_rec)


def test_deterministic_batting_bowling_fielding_training_trends_and_format_separation(
    client: TestClient, test_db: SqliteDatabase, create_user
) -> None:
    mgr = create_user(email="ae-mgr@example.com", role=UserRole.MANAGER)
    hdr = login_as(client, email=mgr.email)
    team_id = client.post("/api/v1/teams", json={"name": "Analysis XI"}, headers=hdr).json()["team_id"]
    player_id = client.post(
        f"/api/v1/teams/{team_id}/players",
        json={"full_name": "All Round Star", "playing_role": "all_rounder"},
        headers=hdr,
    ).json()["player_id"]

    # Seed 8 completed T20 matches: first 4 strong batting / higher econ, last 4 lower SR / tighter econ
    t20_stats = [
        # (runs, balls, fours, sixes, dismissal, deliv, runs_conc, wkts, catches, stumpings)
        (60, 40, 6, 2, "caught", 24, 36, 1, 1, 0),
        (45, 30, 5, 1, "not_out", 24, 34, 1, 0, 0),
        (55, 35, 6, 2, "bowled", 24, 32, 2, 1, 0),
        (40, 25, 4, 2, "lbw", 24, 30, 1, 0, 0),
        # Recent 4 matches
        (20, 25, 2, 0, "caught", 24, 18, 2, 2, 0),
        (15, 20, 1, 0, "bowled", 24, 20, 0, 1, 0),
        (25, 30, 2, 0, "retired_hurt", 24, 16, 2, 1, 1),
        (10, 15, 1, 0, "caught", 24, 18, 1, 0, 0),
    ]
    for idx, (runs, balls, fours, sixes, dism, deliv, rconc, wkts, cat, stmp) in enumerate(t20_stats):
        mid = _record_completed_match(
            client, team_id=team_id, headers=hdr, day_offset=idx * 2, match_format="T20"
        )
        assert (
            client.put(
                f"/api/v1/matches/{mid}/stats/{player_id}",
                json={
                    "batting_status": "batted",
                    "runs_scored": runs,
                    "balls_faced": balls,
                    "fours": fours,
                    "sixes": sixes,
                    "dismissal_status": dism,
                    "bowling_status": "bowled",
                    "legal_deliveries": deliv,
                    "runs_conceded": rconc,
                    "wickets_taken": wkts,
                    "catches": cat,
                    "stumpings": stmp,
                },
                headers=hdr,
            ).status_code
            == 200
        )

    # Also add 1 ODI match and 1 T10 match (while Test multi-innings scoring stays unsupported)
    odi_mid = _record_completed_match(
        client, team_id=team_id, headers=hdr, day_offset=30, match_format="ODI"
    )
    client.put(
        f"/api/v1/matches/{odi_mid}/stats/{player_id}",
        json={
            "batting_status": "batted",
            "runs_scored": 90,
            "balls_faced": 100,
            "fours": 8,
            "sixes": 1,
            "dismissal_status": "caught",
        },
        headers=hdr,
    )
    t10_mid = _record_completed_match(
        client, team_id=team_id, headers=hdr, day_offset=35, match_format="T10"
    )
    client.put(
        f"/api/v1/matches/{t10_mid}/stats/{player_id}",
        json={
            "batting_status": "batted",
            "runs_scored": 35,
            "balls_faced": 15,
            "fours": 4,
            "sixes": 2,
            "dismissal_status": "not_out",
        },
        headers=hdr,
    )

    # Seed training attendance (2 older sessions absent, 3 recent sessions present)
    now = datetime.now(timezone.utc)
    for i in range(5):
        s_start = now - timedelta(days=45 - i * 10)
        s_end = s_start + timedelta(hours=2)
        sess = client.post(
            f"/api/v1/teams/{team_id}/training/sessions",
            json={
                "title": f"Nets {i}",
                "training_type": "batting" if i % 2 == 0 else "bowling",
                "venue": f"Nets {i}",
                "start_time": s_start.isoformat(),
                "end_time": s_end.isoformat(),
                "participant_player_ids": [player_id],
            },
            headers=hdr,
        ).json()
        client.put(
            f"/api/v1/training/sessions/{sess['session_id']}/attendance",
            json={"records": [{"player_id": player_id, "status": "absent" if i < 2 else "present"}]},
            headers=hdr,
        )

    engine = _build_engine(test_db)
    mgr_rec = SqliteUserRepository(test_db).get_by_id(mgr.user_id)

    # Default call automatically isolates T20 (largest sample) rather than mixing ODI/Test
    t20_analysis = engine.analyze_player(
        player_id, current_user=mgr_rec, recent_matches=4
    )
    assert t20_analysis.analysis_period.evaluated_format == "T20"
    assert t20_analysis.analysis_period.format_separated is True
    assert set(t20_analysis.format_breakdown.keys()) == {"T20", "ODI", "T10"}
    assert t20_analysis.overall_sufficiency == EvidenceSufficiency.SUFFICIENT

    # Batting totals: 270 runs / 6 dismissals (1 not_out + 1 retired_hurt excluded) = 45.0 avg
    assert t20_analysis.batting.total_runs == 270
    assert t20_analysis.batting.dismissals == 6
    assert t20_analysis.batting.not_outs == 2
    assert t20_analysis.batting.batting_average == 45.0
    assert t20_analysis.batting.consistency["sufficient_sample"] is True
    assert t20_analysis.batting.consistency["runs_std_dev"] is not None
    assert t20_analysis.batting.consistency["runs_iqr"] is not None
    assert t20_analysis.batting.trends["available"] is True
    assert t20_analysis.batting.trends["average_delta"] < 0
    assert t20_analysis.batting.trends["strike_rate_delta"] < 0

    # Bowling totals: 192 deliveries (32.0 overs), 204 runs, 10 wickets
    assert t20_analysis.bowling.overs_bowled == "32.0"
    assert t20_analysis.bowling.total_wickets == 10
    assert t20_analysis.bowling.consistency["wicketless_spells"] == 1
    assert t20_analysis.bowling.trends["available"] is True
    assert t20_analysis.bowling.trends["economy_delta"] < 0  # economy improved from 8.25 to 4.50

    # Fielding & Training
    assert t20_analysis.fielding.catches == 6
    assert t20_analysis.fielding.stumpings == 1
    assert t20_analysis.fielding.dismissals_per_match == 0.88
    assert t20_analysis.training.overall_summary["attendance_percentage"] == 60.0
    assert t20_analysis.training.attendance_delta_pct == 100.0
    assert t20_analysis.training.participation_by_type["batting"]["total"] == 3

    # Test format carries single-innings limitation caveat
    test_analysis = engine.analyze_player(
        player_id, current_user=mgr_rec, match_format="Test"
    )
    assert test_analysis.insufficient_data is True
    assert any("single-innings" in c.lower() for c in test_analysis.analysis_period.caveats)

    # Explicit 'overall' raises mixed-format caveat
    overall_analysis = engine.analyze_player(
        player_id, current_user=mgr_rec, match_format="overall"
    )
    assert overall_analysis.analysis_period.format_separated is False
    assert any("cross-format" in c.lower() for c in overall_analysis.analysis_period.caveats)
