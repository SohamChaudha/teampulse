"""Milestone 6.3 tests for evidence-based strength/weakness assessment and safety guards."""

from datetime import datetime, timedelta, timezone
import json
from types import SimpleNamespace

from fastapi.testclient import TestClient
import pytest

from app.core.config import Settings
from app.models.domain import EvidenceSufficiency, UserRole
from app.repositories.performance_repository import SqlitePerformanceRepository
from app.repositories.player_repository import SqlitePlayerRepository
from app.repositories.sqlite_db import SqliteDatabase
from app.repositories.team_repository import SqliteTeamRepository
from app.repositories.training_repository import SqliteTrainingRepository
from app.repositories.user_repository import SqliteUserRepository
from app.services.analysis_engine import AnalysisEngineService
from app.services.strength_weakness_service import StrengthWeaknessService
from tests.conftest import login_as


def _build_services(db: SqliteDatabase, settings: Settings | None = None):
    perf_repo = SqlitePerformanceRepository(db)
    engine = AnalysisEngineService(
        perf_repo=perf_repo,
        player_repo=SqlitePlayerRepository(db),
        team_repo=SqliteTeamRepository(db),
        training_repo=SqliteTrainingRepository(db),
    )
    assessor = StrengthWeaknessService(
        analysis_engine=engine, perf_repo=perf_repo, settings=settings
    )
    return assessor


def _add_match(client: TestClient, team_id: str, hdr: dict[str, str], day: int) -> str:
    start = datetime(2026, 9, 1, 10, 0, tzinfo=timezone.utc) + timedelta(days=day)
    end = start + timedelta(hours=4)
    m = client.post(
        f"/api/v1/teams/{team_id}/matches",
        json={
            "opponent_name": f"Rivals {day}",
            "format": "T20",
            "venue": "Oval",
            "start_time": start.isoformat(),
            "end_time": end.isoformat(),
        },
        headers=hdr,
    ).json()
    client.put(
        f"/api/v1/matches/{m['match_id']}",
        json={
            "status": "completed",
            "result_type": "win",
            "team_score": 165,
            "team_wickets": 6,
            "team_balls": 120,
            "opponent_score": 150,
            "opponent_wickets": 8,
            "opponent_balls": 120,
        },
        headers=hdr,
    )
    return m["match_id"]


def test_insufficient_data_returns_explicit_reason_and_zero_findings(
    client: TestClient, test_db: SqliteDatabase, create_user
) -> None:
    mgr = create_user(email="sw-insuff@example.com", role=UserRole.MANAGER)
    hdr = login_as(client, email=mgr.email)
    team_id = client.post("/api/v1/teams", json={"name": "SW Empty XI"}, headers=hdr).json()["team_id"]
    p_id = client.post(
        f"/api/v1/teams/{team_id}/players",
        json={"full_name": "New WK", "playing_role": "wicket_keeper"},
        headers=hdr,
    ).json()["player_id"]

    assessor = _build_services(test_db)
    mgr_rec = SqliteUserRepository(test_db).get_by_id(mgr.user_id)
    report = assessor.assess_player(p_id, current_user=mgr_rec)

    assert report.insufficient_data is True
    assert report.overall_sufficiency == EvidenceSufficiency.INSUFFICIENT
    assert "fewer than" in (report.insufficient_data_reason or "").lower()
    assert report.strengths == []
    assert report.weaknesses == []


def test_role_based_patterns_declining_batting_bowling_and_gemini_claim_guard(
    client: TestClient,
    test_db: SqliteDatabase,
    test_settings: Settings,
    create_user,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    mgr = create_user(email="sw-mgr@example.com", role=UserRole.MANAGER)
    hdr = login_as(client, email=mgr.email)
    team_id = client.post("/api/v1/teams", json={"name": "Pattern XI"}, headers=hdr).json()["team_id"]
    batter_id = client.post(
        f"/api/v1/teams/{team_id}/players",
        json={"full_name": "Top Order", "playing_role": "batsman"},
        headers=hdr,
    ).json()["player_id"]
    bowler_id = client.post(
        f"/api/v1/teams/{team_id}/players",
        json={"full_name": "Strike Seamer", "playing_role": "bowler"},
        headers=hdr,
    ).json()["player_id"]

    # Batter: strong early baseline (avg ~60, SR ~145) -> recent decline (avg ~14, SR ~82) + low attendance
    batter_rows = [
        (65, 45, "caught"),
        (55, 38, "bowled"),
        (60, 40, "lbw"),
        (2, 5, "caught"),
        (14, 18, "bowled"),
        (4, 6, "lbw"),
    ]
    # Bowler: early frugal wicket-taker -> recent higher economy & wicketless spells
    bowler_rows = [
        (24, 18, 2),
        (24, 20, 2),
        (24, 19, 1),
        (24, 34, 0),
        (24, 36, 0),
        (24, 38, 0),
    ]
    for i in range(6):
        mid = _add_match(client, team_id, hdr, i * 2)
        runs, balls, dism = batter_rows[i]
        assert (
            client.put(
                f"/api/v1/matches/{mid}/stats/{batter_id}",
                json={
                    "batting_status": "batted",
                    "runs_scored": runs,
                    "balls_faced": balls,
                    "fours": 0 if runs < 4 else (1 if runs < 20 else 6),
                    "sixes": 0,
                    "dismissal_status": dism,
                },
                headers=hdr,
            ).status_code
            == 200
        )
        deliv, rconc, wkts = bowler_rows[i]
        assert (
            client.put(
                f"/api/v1/matches/{mid}/stats/{bowler_id}",
                json={
                    "bowling_status": "bowled",
                    "legal_deliveries": deliv,
                    "runs_conceded": rconc,
                    "wickets_taken": wkts,
                },
                headers=hdr,
            ).status_code
            == 200
        )

    # Seed 4 training sessions with low attendance for batter (25%)
    for i in range(4):
        s_start = datetime(2026, 12, 1, 9, 0, tzinfo=timezone.utc) + timedelta(days=i)
        sess = client.post(
            f"/api/v1/teams/{team_id}/training/sessions",
            json={
                "title": f"Drill {i}",
                "training_type": "batting",
                "venue": "Academy",
                "start_time": s_start.isoformat(),
                "end_time": (s_start + timedelta(hours=2)).isoformat(),
                "participant_player_ids": [batter_id],
            },
            headers=hdr,
        ).json()
        client.put(
            f"/api/v1/training/sessions/{sess['session_id']}/attendance",
            json={"records": [{"player_id": batter_id, "status": "present" if i == 0 else "absent"}]},
            headers=hdr,
        )

    assessor = _build_services(test_db, settings=test_settings)
    mgr_rec = SqliteUserRepository(test_db).get_by_id(mgr.user_id)

    bat_report = assessor.assess_player(batter_id, current_user=mgr_rec, recent_matches=3)
    bat_ids = {f.finding_id for f in bat_report.weaknesses}
    obs_ids = {f.finding_id for f in bat_report.observations}
    assert "bat_declining_average" in bat_ids
    assert "bat_declining_strike_rate" in bat_ids
    assert "bat_inconsistent_scoring" in bat_ids
    assert "train_low_attendance" in obs_ids
    for f in bat_report.weaknesses + bat_report.observations:
        assert f.sample_size > 0
        assert f.measured_facts and f.possible_explanation and f.suggested_improvement_area

    bowl_report = assessor.assess_player(bowler_id, current_user=mgr_rec, recent_matches=3)
    bowl_ids = {f.finding_id for f in bowl_report.weaknesses}
    assert "bowl_increasing_economy" in bowl_ids
    assert "bowl_wicketless_run" in bowl_ids

    # Guarded Gemini explainer rejects banned causal/medical phrases and falls back safely
    class _UnsafeClient:
        def __init__(self, **_kwargs):
            self.models = SimpleNamespace(
                generate_content=lambda **_kw: SimpleNamespace(
                    text=json.dumps(
                        {
                            "coaching_narrative": "This proves weakness against spin bowling and a torn ligament."
                        }
                    )
                )
            )

    monkeypatch.setattr("app.services.strength_weakness_service.genai.Client", _UnsafeClient)
    unsafe_fallback = assessor.assess_player(
        batter_id, current_user=mgr_rec, recent_matches=3, use_llm_explanation=True
    )
    assert unsafe_fallback.narrative_source == "deterministic"
    assert "weakness against spin" not in unsafe_fallback.coaching_narrative.lower()

    # Valid Gemini JSON response accepted cleanly
    class _SafeClient:
        def __init__(self, **_kwargs):
            self.models = SimpleNamespace(
                generate_content=lambda **_kw: SimpleNamespace(
                    text=json.dumps(
                        {
                            "coaching_narrative": "Recent batting average (6.67) and strike rate (68.97) declined across the last 3 innings; focus on early-innings strike rotation."
                        }
                    )
                )
            )

    monkeypatch.setattr("app.services.strength_weakness_service.genai.Client", _SafeClient)
    safe_gemini = assessor.assess_player(
        batter_id, current_user=mgr_rec, recent_matches=3, use_llm_explanation=True
    )
    assert safe_gemini.narrative_source == "gemini"
    assert "strike rotation" in safe_gemini.coaching_narrative.lower()
