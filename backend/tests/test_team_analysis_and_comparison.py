"""Milestone 6.5 tests for team performance analysis, AI team insights, player comparison, and ADK tools."""

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from fastapi.testclient import TestClient
import pytest

from app.agents.context import AgentExecutionContext, bind_execution_context
from app.agents.security import before_tool_security_guard
from app.agents.tools.coaching_tools import (
    analyze_team_performance,
    compare_team_players,
)
from app.core.config import Settings
from app.core.rate_limiter import rate_limiter
from app.models.domain import UserRole
from app.repositories.sqlite_db import SqliteDatabase
from app.repositories.user_repository import SqliteUserRepository
from tests.conftest import login_as


def _seed_team_dataset(client: TestClient, team_id: str, hdr: dict[str, str], p_user_id: str) -> tuple[str, str]:
    batsman_id = client.post(
        f"/api/v1/teams/{team_id}/players",
        json={"full_name": "Batsman One", "playing_role": "batsman", "linked_user_id": p_user_id},
        headers=hdr,
    ).json()["player_id"]
    bowler_id = client.post(
        f"/api/v1/teams/{team_id}/players",
        json={"full_name": "Bowler Two", "playing_role": "bowler"},
        headers=hdr,
    ).json()["player_id"]

    # Seed 4 completed T20 matches (3 wins, 1 loss) + 1 completed ODI + 1 cancelled T20
    match_specs = [
        ("T20", "completed", "win", 175, 4, 150, 8, (80, 50, False), (24, 24, 2)),
        ("T20", "completed", "win", 168, 5, 140, 9, (72, 45, True), None),
        ("T20", "completed", "win", 182, 3, 160, 7, (65, 40, False), None),
        ("T20", "completed", "loss", 130, 8, 134, 4, (28, 25, False), None),
        ("ODI", "completed", "win", 260, 6, 220, 10, (90, 85, False), (60, 45, 3)),
        ("T20", "cancelled", None, None, None, None, None, None, None),
    ]
    base_time = datetime.now(timezone.utc) - timedelta(days=35)
    for idx, (fmt, st, res, ts, tw, os_, ow, bat_row, bowl_row) in enumerate(match_specs):
        start = base_time + timedelta(days=idx * 4)
        m = client.post(
            f"/api/v1/teams/{team_id}/matches",
            json={
                "opponent_name": f"Opponent {idx}",
                "format": fmt,
                "venue": "Central Ground",
                "start_time": start.isoformat(),
                "end_time": (start + timedelta(hours=3)).isoformat(),
            },
            headers=hdr,
        ).json()
        if st == "cancelled":
            assert (
                client.put(
                    f"/api/v1/matches/{m['match_id']}",
                    json={"status": "cancelled"},
                    headers=hdr,
                ).status_code
                == 200
            )
            continue

        client.put(
            f"/api/v1/matches/{m['match_id']}",
            json={
                "status": "completed",
                "result_type": res,
                "team_score": ts,
                "team_wickets": tw,
                "team_balls": 120 if fmt == "T20" else 300,
                "opponent_score": os_,
                "opponent_wickets": ow,
                "opponent_balls": 120 if fmt == "T20" else 280,
            },
            headers=hdr,
        )
        if bat_row is not None:
            runs, balls, not_out = bat_row
            assert (
                client.put(
                    f"/api/v1/matches/{m['match_id']}/stats/{batsman_id}",
                    json={
                        "batting_status": "batted",
                        "runs_scored": runs,
                        "balls_faced": balls,
                        "fours": 4,
                        "sixes": 1,
                        "dismissal_status": "not_out" if not_out else "caught",
                        "catches": 1,
                    },
                    headers=hdr,
                ).status_code
                == 200
            )
        if bowl_row is not None:
            deliv, rconc, wkts = bowl_row
            assert (
                client.put(
                    f"/api/v1/matches/{m['match_id']}/stats/{bowler_id}",
                    json={
                        "batting_status": "batted",
                        "runs_scored": 8,
                        "balls_faced": 10,
                        "dismissal_status": "caught",
                        "bowling_status": "bowled",
                        "legal_deliveries": deliv,
                        "runs_conceded": rconc,
                        "wickets_taken": wkts,
                    },
                    headers=hdr,
                ).status_code
                == 200
            )

    # Seed baseline (>30d ago, 100% present) and recent (<30d ago, 0% present) training attendance
    old_start = datetime.now(timezone.utc) - timedelta(days=45)
    old_s = client.post(
        f"/api/v1/teams/{team_id}/training/sessions",
        json={
            "title": "Preseason Fitness",
            "training_type": "fitness",
            "venue": "Academy",
            "start_time": old_start.isoformat(),
            "end_time": (old_start + timedelta(hours=2)).isoformat(),
        },
        headers=hdr,
    ).json()
    client.put(
        f"/api/v1/training/sessions/{old_s['session_id']}/attendance",
        json={
            "records": [
                {"player_id": batsman_id, "status": "present"},
                {"player_id": bowler_id, "status": "present"},
            ]
        },
        headers=hdr,
    )

    recent_start = datetime.now(timezone.utc) - timedelta(days=5)
    rec_s = client.post(
        f"/api/v1/teams/{team_id}/training/sessions",
        json={
            "title": "Recent Tactical Nets",
            "training_type": "batting",
            "venue": "Academy",
            "start_time": recent_start.isoformat(),
            "end_time": (recent_start + timedelta(hours=2)).isoformat(),
        },
        headers=hdr,
    ).json()
    client.put(
        f"/api/v1/training/sessions/{rec_s['session_id']}/attendance",
        json={
            "records": [
                {"player_id": batsman_id, "status": "absent"},
                {"player_id": bowler_id, "status": "absent"},
            ]
        },
        headers=hdr,
    )
    return batsman_id, bowler_id


def test_team_analysis_outcomes_trends_concentration_and_attendance(
    client: TestClient,
    create_user,
) -> None:
    rate_limiter.reset()
    mgr = create_user(email="m65-mgr@example.com", role=UserRole.MANAGER)
    coach = create_user(email="m65-coach@example.com", role=UserRole.COACH)
    p_user = create_user(email="m65-player@example.com", role=UserRole.PLAYER)

    mgr_hdr = login_as(client, email=mgr.email)
    team_id = client.post(
        "/api/v1/teams",
        json={"name": "Titans XI", "coach_user_ids": [coach.user_id]},
        headers=mgr_hdr,
    ).json()["team_id"]
    _seed_team_dataset(client, team_id, mgr_hdr, p_user.user_id)

    coach_hdr = login_as(client, email=coach.email)
    resp = client.post(
        f"/api/v1/ai/teams/{team_id}/insights",
        json={"question": "Summarize our recent T20 team form and attendance.", "match_format": "T20"},
        headers=coach_hdr,
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["generation_source"] == "deterministic"
    analysis = body["analysis"]
    assert analysis["evaluated_format"] == "T20"
    assert analysis["format_separated"] is True
    assert analysis["matches_analyzed"] == 4
    assert analysis["outcomes"]["won"] == 3
    assert analysis["outcomes"]["lost"] == 1
    assert analysis["outcomes"]["win_percentage"] == 75.0
    assert set(analysis["format_breakdown"].keys()) == {"T20", "ODI"}
    assert analysis["player_contributions"]["top2_run_share_pct"] == 100.0
    assert analysis["training_attendance_trends"]["attendance_delta_pct"] == -100.0
    assert analysis["team_strengths"]
    assert analysis["improvement_areas"]


def test_team_insights_gemini_safe_fallback_rbac_csrf_and_rate_limit(
    client: TestClient,
    test_settings: Settings,
    create_user,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rate_limiter.reset()
    mgr = create_user(email="m65-sec-mgr@example.com", role=UserRole.MANAGER)
    other_mgr = create_user(email="m65-other-mgr@example.com", role=UserRole.MANAGER)
    coach = create_user(email="m65-sec-coach@example.com", role=UserRole.COACH)
    unassigned_coach = create_user(email="m65-unassigned@example.com", role=UserRole.COACH)
    p_user = create_user(email="m65-sec-player@example.com", role=UserRole.PLAYER)

    mgr_hdr = login_as(client, email=mgr.email)
    team_id = client.post(
        "/api/v1/teams",
        json={"name": "Falcons XI", "coach_user_ids": [coach.user_id]},
        headers=mgr_hdr,
    ).json()["team_id"]
    _seed_team_dataset(client, team_id, mgr_hdr, p_user.user_id)

    # RBAC and CSRF checks
    player_hdr = login_as(client, email=p_user.email)
    assert (
        client.post(
            f"/api/v1/ai/teams/{team_id}/insights",
            json={"question": "How is our team doing?"},
            headers=player_hdr,
        ).status_code
        == 403
    )
    other_hdr = login_as(client, email=other_mgr.email)
    assert (
        client.post(
            f"/api/v1/ai/teams/{team_id}/insights",
            json={"question": "How is our team doing?"},
            headers=other_hdr,
        ).status_code
        == 403
    )
    unassigned_hdr = login_as(client, email=unassigned_coach.email)
    assert (
        client.post(
            f"/api/v1/ai/teams/{team_id}/insights",
            json={"question": "How is our team doing?"},
            headers=unassigned_hdr,
        ).status_code
        == 403
    )

    coach_hdr = login_as(client, email=coach.email)
    assert (
        client.post(
            f"/api/v1/ai/teams/{team_id}/insights",
            json={"question": "Missing CSRF"},
        ).status_code
        == 403
    )

    # Valid Gemini key + safe summary -> generation_source == "gemini"
    monkeypatch.setattr(test_settings, "google_api_key", "AIza-fake-test-key-123456")

    def _safe_gemini_client(*args, **kwargs):
        return SimpleNamespace(
            models=SimpleNamespace(
                generate_content=lambda **kw: SimpleNamespace(
                    text='{"summary": "Falcons XI won 3 of 4 T20 matches (75.0% win rate) with strong top-order runs."}'
                )
            )
        )

    monkeypatch.setattr("app.services.team_analysis_service.genai.Client", _safe_gemini_client)
    ok_resp = client.post(
        f"/api/v1/ai/teams/{team_id}/insights",
        json={"question": "Analyze T20 batting and wins.", "match_format": "T20"},
        headers=coach_hdr,
    )
    assert ok_resp.status_code == 200
    assert ok_resp.json()["generation_source"] == "gemini"

    # Unsafe causal / drop wording -> rejected and falls back to deterministic
    def _unsafe_gemini_client(*args, **kwargs):
        return SimpleNamespace(
            models=SimpleNamespace(
                generate_content=lambda **kw: SimpleNamespace(
                    text='{"summary": "This proves defeat was caused by Bowler Two and he must be dropped immediately."}'
                )
            )
        )

    monkeypatch.setattr("app.services.team_analysis_service.genai.Client", _unsafe_gemini_client)
    fallback_resp = client.post(
        f"/api/v1/ai/teams/{team_id}/insights",
        json={"question": "Why did we lose one game?", "match_format": "T20"},
        headers=coach_hdr,
    )
    assert fallback_resp.status_code == 200
    assert fallback_resp.json()["generation_source"] == "deterministic"
    assert "must be dropped" not in fallback_resp.json()["summary"].lower()

    # Rate limiting enforced on POST /ai/teams/{team_id}/insights
    monkeypatch.setattr(test_settings, "rate_limit_ai_max_attempts", 2)
    rate_limiter.reset()
    assert (
        client.post(
            f"/api/v1/ai/teams/{team_id}/insights",
            json={"question": "Call 1", "match_format": "T20"},
            headers=coach_hdr,
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"/api/v1/ai/teams/{team_id}/insights",
            json={"question": "Call 2", "match_format": "T20"},
            headers=coach_hdr,
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"/api/v1/ai/teams/{team_id}/insights",
            json={"question": "Call 3", "match_format": "T20"},
            headers=coach_hdr,
        ).status_code
        == 429
    )
    rate_limiter.reset()


def test_player_comparison_role_sample_mismatch_format_and_security(
    client: TestClient,
    create_user,
) -> None:
    mgr = create_user(email="m65-cmp-mgr@example.com", role=UserRole.MANAGER)
    coach = create_user(email="m65-cmp-coach@example.com", role=UserRole.COACH)
    other_mgr = create_user(email="m65-cmp-other@example.com", role=UserRole.MANAGER)
    p_user = create_user(email="m65-cmp-player@example.com", role=UserRole.PLAYER)

    mgr_hdr = login_as(client, email=mgr.email)
    team_id = client.post(
        "/api/v1/teams",
        json={"name": "Warriors XI", "coach_user_ids": [coach.user_id]},
        headers=mgr_hdr,
    ).json()["team_id"]
    batsman_id, bowler_id = _seed_team_dataset(client, team_id, mgr_hdr, p_user.user_id)

    other_hdr = login_as(client, email=other_mgr.email)
    other_team_id = client.post(
        "/api/v1/teams",
        json={"name": "Rivals XI"},
        headers=other_hdr,
    ).json()["team_id"]
    foreign_player_id = client.post(
        f"/api/v1/teams/{other_team_id}/players",
        json={"full_name": "Foreign Player", "playing_role": "batsman"},
        headers=other_hdr,
    ).json()["player_id"]

    coach_hdr = login_as(client, email=coach.email)
    auto_resp = client.post(
        f"/api/v1/teams/{team_id}/analytics/compare",
        json={"player_ids": [batsman_id, bowler_id]},
        headers=coach_hdr,
    )
    assert auto_resp.status_code == 200
    assert auto_resp.json()["evaluated_format"] in {"ODI", "T20"}
    assert auto_resp.json()["format_separated"] is True

    cmp_resp = client.post(
        f"/api/v1/teams/{team_id}/analytics/compare",
        json={"player_ids": [batsman_id, bowler_id], "match_format": "T20"},
        headers=coach_hdr,
    )
    assert cmp_resp.status_code == 200
    data = cmp_resp.json()
    assert data["evaluated_format"] == "T20"
    assert data["format_separated"] is True
    assert data["role_mismatch_warning"] is True
    assert data["sample_size_mismatch_warning"] is True
    assert len(data["players"]) == 2
    assert any("automatically rank, select, or remove" in c for c in data["caveats"])
    assert any("Insufficient sample warning" in n and "Bowler Two" in n for n in data["coaching_notes"])

    # Cross-team player rejected
    assert (
        client.post(
            f"/api/v1/teams/{team_id}/analytics/compare",
            json={"player_ids": [batsman_id, foreign_player_id], "match_format": "T20"},
            headers=coach_hdr,
        ).status_code
        == 403
    )

    # Fewer than 2 players rejected with 422
    assert (
        client.post(
            f"/api/v1/teams/{team_id}/analytics/compare",
            json={"player_ids": [batsman_id], "match_format": "T20"},
            headers=coach_hdr,
        ).status_code
        == 422
    )

    # Player role cannot run comparison
    player_hdr = login_as(client, email=p_user.email)
    assert (
        client.post(
            f"/api/v1/teams/{team_id}/analytics/compare",
            json={"player_ids": [batsman_id, bowler_id], "match_format": "T20"},
            headers=player_hdr,
        ).status_code
        == 403
    )


def test_adk_team_analysis_and_comparison_tools_and_security_guard(
    client: TestClient,
    test_db: SqliteDatabase,
    test_settings: Settings,
    create_user,
) -> None:
    mgr = create_user(email="m65-adk-mgr@example.com", role=UserRole.MANAGER)
    coach = create_user(email="m65-adk-coach@example.com", role=UserRole.COACH)
    p_user = create_user(email="m65-adk-player@example.com", role=UserRole.PLAYER)

    mgr_hdr = login_as(client, email=mgr.email)
    team_id = client.post(
        "/api/v1/teams",
        json={"name": "ADK XI", "coach_user_ids": [coach.user_id]},
        headers=mgr_hdr,
    ).json()["team_id"]
    batsman_id, bowler_id = _seed_team_dataset(client, team_id, mgr_hdr, p_user.user_id)

    user_repo = SqliteUserRepository(test_db)
    coach_rec = user_repo.get_by_id(coach.user_id)
    player_rec = user_repo.get_by_id(p_user.user_id)

    ctx_coach = AgentExecutionContext.from_db(
        test_db, current_user=coach_rec, team_id=team_id, settings=test_settings
    )
    with bind_execution_context(ctx_coach):
        team_res = analyze_team_performance(match_format="T20")
        assert team_res["status"] == "ok"
        assert team_res["report"]["matches_analyzed"] == 4
        assert team_res["report"]["outcomes"]["won"] == 3

        cmp_res = compare_team_players(
            player_names=["Batsman One", "Bowler Two"], match_format="T20"
        )
        assert cmp_res["status"] == "ok"
        assert cmp_res["report"]["role_mismatch_warning"] is True
        assert cmp_res["report"]["sample_size_mismatch_warning"] is True

    ctx_player = AgentExecutionContext.from_db(
        test_db, current_user=player_rec, team_id=team_id, settings=test_settings
    )
    with bind_execution_context(ctx_player):
        guard_res = before_tool_security_guard(
            tool=SimpleNamespace(name="compare_team_players"),
            args={"player_ids": [batsman_id, bowler_id]},
            tool_context=SimpleNamespace(),
        )
        assert guard_res is not None
        assert guard_res["status"] == "error"
        assert guard_res["error_type"] == "forbidden"
        assert guard_res["status_code"] == 403
        blocked_res = compare_team_players(player_ids=[batsman_id, bowler_id])
        assert blocked_res["status"] == "error"
        assert blocked_res["error_type"] == "forbidden"
        assert blocked_res["status_code"] == 403
