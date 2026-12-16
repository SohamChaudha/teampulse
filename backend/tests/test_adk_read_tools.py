"""Milestone 5.2 unit, empty-data, bounds, privacy, and RBAC tests for read-only ADK tools."""

from fastapi.testclient import TestClient

from app.agents.agent_factory import create_teampulse_agent
from app.agents.context import AgentExecutionContext, bind_execution_context
from app.agents.tools import ALL_AGENT_TOOLS, execute_confirmed_schedule_action
from app.agents.tools.read_tools import (
    get_player_details_and_stats,
    get_team_overview,
    list_or_get_matches,
    list_team_players,
    list_training_and_attendance,
)
from app.core.config import Settings
from app.models.domain import UserRole
from app.repositories.sqlite_db import SqliteDatabase
from app.repositories.user_repository import SqliteUserRepository
from tests.conftest import login_as


def test_agent_factory_registers_read_only_tools_by_default(test_settings: Settings) -> None:
    agent = create_teampulse_agent(test_settings)
    assert agent.model == test_settings.gemini_model
    assert len(agent.tools) == len(ALL_AGENT_TOOLS)
    assert execute_confirmed_schedule_action not in agent.tools


def test_read_tools_require_bound_context_and_handle_empty_team(
    client: TestClient, test_db: SqliteDatabase, create_user
) -> None:
    # Unbound execution context must return safe forbidden payload
    unbound = get_team_overview()
    assert unbound["status"] == "error"
    assert unbound["error_type"] == "forbidden"

    mgr = create_user(email="ai-empty-mgr@example.com", role=UserRole.MANAGER)
    hdr_mgr = login_as(client, email=mgr.email)
    team_id = client.post("/api/v1/teams", json={"name": "Empty XI"}, headers=hdr_mgr).json()["team_id"]

    fresh_mgr = SqliteUserRepository(test_db).get_by_id(mgr.user_id)
    assert fresh_mgr is not None
    ctx = AgentExecutionContext.from_db(test_db, current_user=fresh_mgr, team_id=team_id)

    with bind_execution_context(ctx):
        overview = get_team_overview()
        assert overview["status"] == "ok"
        assert overview["data"]["team"]["name"] == "Empty XI"
        assert overview["data"]["matches_played"] == 0
        assert overview["data"]["top_run_scorers"] == []

        roster = list_team_players(limit=500)
        assert roster["status"] == "ok"
        assert roster["total"] == 0
        assert roster["players"] == []

        matches = list_or_get_matches()
        assert matches["status"] == "ok"
        assert matches["matches"] == []

        sessions = list_training_and_attendance()
        assert sessions["status"] == "ok"
        assert sessions["sessions"] == []


def test_read_tools_stats_ambiguity_privacy_and_team_isolation(
    client: TestClient, test_db: SqliteDatabase, create_user
) -> None:
    mgr_a = create_user(email="ai-mgr-a@example.com", role=UserRole.MANAGER)
    mgr_b = create_user(email="ai-mgr-b@example.com", role=UserRole.MANAGER)
    p1_user = create_user(email="ai-p1@example.com", full_name="Rohit One", role=UserRole.PLAYER)
    outsider = create_user(email="ai-outsider@example.com", role=UserRole.MANAGER)

    hdr_a = login_as(client, email=mgr_a.email)
    team_a = client.post("/api/v1/teams", json={"name": "Alpha XI"}, headers=hdr_a).json()["team_id"]

    p1 = client.post(
        f"/api/v1/teams/{team_a}/players",
        json={"full_name": "Rohit Sharma", "playing_role": "batsman", "linked_user_id": p1_user.user_id},
        headers=hdr_a,
    ).json()
    p2 = client.post(
        f"/api/v1/teams/{team_a}/players",
        json={"full_name": "Rohit Verma", "playing_role": "bowler"},
        headers=hdr_a,
    ).json()

    # Completed match + scorecard
    match = client.post(
        f"/api/v1/teams/{team_a}/matches",
        json={
            "opponent_name": "City XI",
            "format": "T20",
            "venue": "Central Oval",
            "start_time": "2026-12-01T10:00:00Z",
            "end_time": "2026-12-01T14:00:00Z",
        },
        headers=hdr_a,
    ).json()
    upd_match = client.put(
        f"/api/v1/matches/{match['match_id']}",
        json={
            "status": "completed",
            "result_type": "win",
            "team_score": 165,
            "team_wickets": 4,
            "team_balls": 120,
            "opponent_score": 150,
            "opponent_wickets": 8,
            "opponent_balls": 120,
            "winning_margin": "15 runs",
        },
        headers=hdr_a,
    )
    assert upd_match.status_code == 200
    perf_resp = client.put(
        f"/api/v1/matches/{match['match_id']}/stats/{p1['player_id']}",
        json={
            "batting_status": "batted",
            "runs_scored": 72,
            "balls_faced": 45,
            "fours": 8,
            "sixes": 3,
            "dismissal_status": "caught",
        },
        headers=hdr_a,
    )
    assert perf_resp.status_code == 200

    # Training session + attendance for both players
    session = client.post(
        f"/api/v1/teams/{team_a}/training/sessions",
        json={
            "title": "Powerplay Nets",
            "training_type": "batting",
            "venue": "Academy Nets",
            "start_time": "2026-12-03T09:00:00Z",
            "end_time": "2026-12-03T11:00:00Z",
            "participant_player_ids": [p1["player_id"], p2["player_id"]],
        },
        headers=hdr_a,
    ).json()
    client.put(
        f"/api/v1/training/sessions/{session['session_id']}/attendance",
        json={
            "records": [
                {"player_id": p1["player_id"], "status": "present"},
                {"player_id": p2["player_id"], "status": "absent"},
            ]
        },
        headers=hdr_a,
    )

    # Team B + match owned by mgr_b (must stay isolated from Alpha XI session)
    hdr_b = login_as(client, email=mgr_b.email)
    team_b = client.post("/api/v1/teams", json={"name": "Beta XI"}, headers=hdr_b).json()["team_id"]
    match_b = client.post(
        f"/api/v1/teams/{team_b}/matches",
        json={
            "opponent_name": "Gamma XI",
            "format": "T20",
            "venue": "North Ground",
            "start_time": "2026-12-08T10:00:00Z",
            "end_time": "2026-12-08T14:00:00Z",
        },
        headers=hdr_b,
    ).json()

    user_repo = SqliteUserRepository(test_db)
    ctx_mgr_a = AgentExecutionContext.from_db(
        test_db, current_user=user_repo.get_by_id(mgr_a.user_id), team_id=team_a
    )
    with bind_execution_context(ctx_mgr_a):
        # Overview includes real run scorer
        ov = get_team_overview()
        assert ov["status"] == "ok"
        assert ov["data"]["top_run_scorers"][0]["runs"] == 72

        # Ambiguous name returns candidates rather than guessing
        amb = get_player_details_and_stats(player_name="Rohit")
        assert amb["status"] == "ambiguous"
        assert len(amb["candidates"]) == 2

        # Exact player stats
        p1_stats = get_player_details_and_stats(player_id=p1["player_id"])
        assert p1_stats["status"] == "ok"
        assert p1_stats["analytics"]["batting"]["total_runs"] == 72
        assert p1_stats["attendance"]["summary"]["present"] == 1

        # Match detail + scorecard
        md = list_or_get_matches(match_id=match["match_id"])
        assert md["status"] == "ok"
        assert md["scorecard"][0]["runs_scored"] == 72

        # Cross-team match lookup rejected
        cross = list_or_get_matches(match_id=match_b["match_id"])
        assert cross["status"] == "error"
        assert cross["error_type"] == "forbidden"

        # Manager sees both players' attendance for session
        tr = list_training_and_attendance(session_id=session["session_id"])
        assert tr["status"] == "ok"
        assert len(tr["attendance"]) == 2

    # Player p1_user: can view own stats & own session attendance, blocked from p2 stats
    ctx_p1 = AgentExecutionContext.from_db(
        test_db, current_user=user_repo.get_by_id(p1_user.user_id), team_id=team_a
    )
    with bind_execution_context(ctx_p1):
        self_stats = get_player_details_and_stats()
        assert self_stats["status"] == "ok"
        assert self_stats["player"]["player_id"] == p1["player_id"]

        other_stats = get_player_details_and_stats(player_id=p2["player_id"])
        assert other_stats["status"] == "error"
        assert other_stats["error_type"] == "forbidden"

        own_att = list_training_and_attendance(session_id=session["session_id"])
        assert own_att["status"] == "ok"
        assert [row["player_id"] for row in own_att["attendance"]] == [p1["player_id"]]

    # Unrelated outsider manager cannot access Team A
    ctx_out = AgentExecutionContext.from_db(
        test_db, current_user=user_repo.get_by_id(outsider.user_id), team_id=team_a
    )
    with bind_execution_context(ctx_out):
        denied = get_team_overview()
        assert denied["status"] == "error"
        assert denied["error_type"] == "forbidden"
