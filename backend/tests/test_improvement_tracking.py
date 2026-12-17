"""Milestone 6.7 tests for baseline vs post-plan metric tracking, execution summary, privacy, and ADK tool."""

from datetime import datetime, timedelta, timezone
import uuid

from fastapi.testclient import TestClient

from app.agents.context import AgentExecutionContext, bind_execution_context
from app.agents.tools.coaching_tools import track_training_progress
from app.core.config import Settings
from app.models.domain import UserRole
from app.repositories.sqlite_db import SqliteDatabase
from app.repositories.user_repository import SqliteUserRepository
from tests.conftest import login_as


def _record_completed_t20_innings(
    client: TestClient,
    *,
    team_id: str,
    player_id: str,
    hdr: dict[str, str],
    start_time: datetime,
    runs: int,
    balls: int,
    idx: int,
) -> None:
    m = client.post(
        f"/api/v1/teams/{team_id}/matches",
        json={
            "opponent_name": f"Track Opp {idx}",
            "format": "T20",
            "venue": f"Ground {idx}",
            "start_time": start_time.isoformat(),
            "end_time": (start_time + timedelta(hours=3)).isoformat(),
        },
        headers=hdr,
    )
    assert m.status_code == 201
    match_id = m.json()["match_id"]
    assert (
        client.put(
            f"/api/v1/matches/{match_id}",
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
        ).status_code
        == 200
    )
    assert (
        client.put(
            f"/api/v1/matches/{match_id}/stats/{player_id}",
            json={
                "batting_status": "batted",
                "runs_scored": runs,
                "balls_faced": balls,
                "fours": 2,
                "sixes": 0,
                "dismissal_status": "caught",
            },
            headers=hdr,
        ).status_code
        == 200
    )


def test_training_plan_progress_baseline_insufficient_then_improved_and_non_causal(
    client: TestClient,
    create_user,
) -> None:
    mgr = create_user(email=f"m67-mgr-{uuid.uuid4().hex[:6]}@example.com", role=UserRole.MANAGER)
    coach = create_user(email=f"m67-coach-{uuid.uuid4().hex[:6]}@example.com", role=UserRole.COACH)
    p1_user = create_user(email=f"m67-p1-{uuid.uuid4().hex[:6]}@example.com", role=UserRole.PLAYER)

    mgr_hdr = login_as(client, email=mgr.email)
    team_id = client.post(
        "/api/v1/teams",
        json={"name": "Progress XI", "coach_user_ids": [coach.user_id]},
        headers=mgr_hdr,
    ).json()["team_id"]
    p1_id = client.post(
        f"/api/v1/teams/{team_id}/players",
        json={"full_name": "Tracker One", "playing_role": "batsman", "linked_user_id": p1_user.user_id},
        headers=mgr_hdr,
    ).json()["player_id"]

    # Seed 3 baseline T20 matches strictly in the past (avg=20.0, SR=100.0)
    base = datetime.now(timezone.utc) - timedelta(days=30)
    for i in range(3):
        _record_completed_t20_innings(
            client,
            team_id=team_id,
            player_id=p1_id,
            hdr=mgr_hdr,
            start_time=base + timedelta(days=i * 2),
            runs=20,
            balls=20,
            idx=i,
        )

    coach_hdr = login_as(client, email=coach.email)
    plan_resp = client.post(
        f"/api/v1/teams/{team_id}/training-plans",
        json={
            "target_type": "player",
            "player_id": p1_id,
            "title": "Powerplay & Strike Rotation Plan",
            "plan_scope": "weekly",
            "duration_days": 7,
            "match_format": "T20",
            "objectives": "Target higher boundary conversion and strike rotation",
            "baseline_metrics": {
                "evaluated_format": "T20",
                "matches_played": 3,
                "batting_average": 20.0,
                "strike_rate": 100.0,
                "attendance_percentage": 50.0,
            },
            "activities": [
                {
                    "training_objective": "Rotate strike efficiently",
                    "training_type": "batting",
                    "drill_name": "Strike Rotation Nets",
                    "drill_description": "Target singles into gaps against varied pace.",
                    "duration_minutes": 60,
                    "intensity": "moderate",
                    "reason_for_recommendation": "Baseline SR 100.0 in T20",
                    "supporting_evidence": "3 baseline matches",
                    "measurable_improvement_target": "Raise strike rate cleanly",
                    "recovery_notes": "Warm down after nets.",
                }
            ],
        },
        headers=coach_hdr,
    )
    assert plan_resp.status_code == 201
    plan_id = plan_resp.json()["plan_id"]
    assert client.post(f"/api/v1/training-plans/{plan_id}/approve", headers=coach_hdr).status_code == 200

    # 1. Before post-plan matches: strictly insufficient post-plan data
    prog_before = client.get(f"/api/v1/training-plans/{plan_id}/progress", headers=coach_hdr)
    assert prog_before.status_code == 200
    before_body = prog_before.json()
    assert before_body["overall_insufficient_data"] is True
    assert before_body["player_progress"][0]["post_plan_matches"] == 0
    assert all(
        d["direction"] == "insufficient_data" for d in before_body["player_progress"][0]["metric_deltas"]
    )
    assert any("cannot be attributed solely" in disc for disc in before_body["disclaimers"])

    # 2. Schedule & complete linked training session with present attendance -> match metrics stay insufficient
    sess_start = datetime.now(timezone.utc) + timedelta(minutes=30)
    sched = client.post(
        f"/api/v1/training-plans/{plan_id}/schedule",
        json={"activity_index": 0, "venue": "Academy Nets", "start_time": sess_start.isoformat()},
        headers=coach_hdr,
    )
    assert sched.status_code == 201
    session_id = sched.json()["session"]["session_id"]
    assert (
        client.put(
            f"/api/v1/training/sessions/{session_id}/attendance",
            json={"records": [{"player_id": p1_id, "status": "present"}]},
            headers=coach_hdr,
        ).status_code
        == 200
    )
    assert (
        client.put(
            f"/api/v1/training/sessions/{session_id}",
            json={"status": "completed"},
            headers=coach_hdr,
        ).status_code
        == 200
    )

    prog_att_only = client.get(f"/api/v1/training-plans/{plan_id}/progress", headers=coach_hdr).json()
    assert prog_att_only["overall_insufficient_data"] is True
    p_entry = prog_att_only["player_progress"][0]
    assert p_entry["training_execution"]["linked_sessions_completed"] == 1
    assert p_entry["training_execution"]["attendance_percentage"] == 100.0
    bat_delta = next(d for d in p_entry["metric_deltas"] if d["metric_name"] == "batting_average")
    assert bat_delta["direction"] == "insufficient_data"

    # 3. Seed 3 post-plan completed T20 matches strictly after approved_at (avg=60.0, SR=150.0)
    mgr_hdr = login_as(client, email=mgr.email)
    post_base = datetime.now(timezone.utc) + timedelta(days=2)
    for i in range(3):
        _record_completed_t20_innings(
            client,
            team_id=team_id,
            player_id=p1_id,
            hdr=mgr_hdr,
            start_time=post_base + timedelta(days=i * 2),
            runs=60,
            balls=40,
            idx=10 + i,
        )
    coach_hdr = login_as(client, email=coach.email)

    prog_after = client.get(f"/api/v1/training-plans/{plan_id}/progress", headers=coach_hdr)
    assert prog_after.status_code == 200
    after_body = prog_after.json()
    assert after_body["overall_insufficient_data"] is False
    entry = after_body["player_progress"][0]
    assert entry["post_plan_matches"] == 3
    assert entry["post_plan_snapshot"]["batting_average"] == 60.0
    assert entry["post_plan_snapshot"]["strike_rate"] == 150.0
    deltas_map = {d["metric_name"]: d for d in entry["metric_deltas"]}
    assert deltas_map["batting_average"]["direction"] == "improved"
    assert deltas_map["batting_average"]["delta"] == 40.0
    assert deltas_map["strike_rate"]["direction"] == "improved"
    assert deltas_map["strike_rate"]["delta"] == 50.0
    assert deltas_map["attendance_percentage"]["direction"] == "improved"
    assert deltas_map["attendance_percentage"]["delta"] == 50.0

    # 4. Player progress summary endpoint returns combined view
    p1_hdr = login_as(client, email=p1_user.email)
    player_prog = client.get(f"/api/v1/players/{p1_id}/progress?format=T20", headers=p1_hdr)
    assert player_prog.status_code == 200
    assert player_prog.json()["active_or_completed_plans_count"] == 1
    assert player_prog.json()["latest_plan_progress"]["plan_id"] == plan_id
    assert any("cannot be attributed solely" in disc for disc in player_prog.json()["disclaimers"])


def test_progress_tracking_privacy_rbac_and_adk_tool(
    client: TestClient,
    test_db: SqliteDatabase,
    test_settings: Settings,
    create_user,
) -> None:
    mgr = create_user(email=f"m67-p-mgr-{uuid.uuid4().hex[:6]}@example.com", role=UserRole.MANAGER)
    outsider = create_user(email=f"m67-p-out-{uuid.uuid4().hex[:6]}@example.com", role=UserRole.MANAGER)
    p1_user = create_user(email=f"m67-p-u1-{uuid.uuid4().hex[:6]}@example.com", role=UserRole.PLAYER)
    p2_user = create_user(email=f"m67-p-u2-{uuid.uuid4().hex[:6]}@example.com", role=UserRole.PLAYER)

    mgr_hdr = login_as(client, email=mgr.email)
    team_id = client.post("/api/v1/teams", json={"name": "Privacy Track XI"}, headers=mgr_hdr).json()["team_id"]
    p1_id = client.post(
        f"/api/v1/teams/{team_id}/players",
        json={"full_name": "Self Player", "playing_role": "batsman", "linked_user_id": p1_user.user_id},
        headers=mgr_hdr,
    ).json()["player_id"]
    p2_id = client.post(
        f"/api/v1/teams/{team_id}/players",
        json={"full_name": "Other Player", "playing_role": "bowler", "linked_user_id": p2_user.user_id},
        headers=mgr_hdr,
    ).json()["player_id"]

    p2_plan = client.post(
        f"/api/v1/teams/{team_id}/training-plans",
        json={
            "target_type": "player",
            "player_id": p2_id,
            "title": "Private Bowler Plan",
            "plan_scope": "single_session",
            "duration_days": 1,
            "objectives": "Bowling rhythm",
            "activities": [
                {
                    "training_objective": "Control length",
                    "training_type": "bowling",
                    "drill_name": "Spot Bowling",
                    "drill_description": "Target good length zone.",
                    "duration_minutes": 45,
                    "intensity": "moderate",
                    "reason_for_recommendation": "Baseline control",
                    "supporting_evidence": "Coach check",
                    "measurable_improvement_target": "Consistent line",
                    "recovery_notes": "Stretch",
                }
            ],
        },
        headers=mgr_hdr,
    ).json()["plan_id"]

    p1_hdr = login_as(client, email=p1_user.email)
    assert client.get(f"/api/v1/training-plans/{p2_plan}/progress", headers=p1_hdr).status_code == 403
    assert client.get(f"/api/v1/players/{p2_id}/progress", headers=p1_hdr).status_code == 403

    out_hdr = login_as(client, email=outsider.email)
    assert client.get(f"/api/v1/training-plans/{p2_plan}/progress", headers=out_hdr).status_code == 403
    assert client.get(f"/api/v1/players/{p1_id}/progress", headers=out_hdr).status_code == 403

    user_repo = SqliteUserRepository(test_db)
    mgr_rec = user_repo.get_by_id(mgr.user_id)
    p1_rec = user_repo.get_by_id(p1_user.user_id)

    ctx_mgr = AgentExecutionContext.from_db(
        test_db, current_user=mgr_rec, team_id=team_id, settings=test_settings
    )
    with bind_execution_context(ctx_mgr):
        plan_tool = track_training_progress(plan_id=p2_plan)
        assert plan_tool["status"] == "ok"
        assert plan_tool["scope"] == "plan"

        player_tool = track_training_progress(player_name="Self Player")
        assert player_tool["status"] == "ok"
        assert player_tool["scope"] == "player"

    ctx_p1 = AgentExecutionContext.from_db(
        test_db, current_user=p1_rec, team_id=team_id, settings=test_settings
    )
    with bind_execution_context(ctx_p1):
        denied_plan = track_training_progress(plan_id=p2_plan)
        assert denied_plan["status"] == "error"
        assert denied_plan["status_code"] == 403

        denied_player = track_training_progress(player_id=p2_id)
        assert denied_player["status"] == "error"
        assert denied_player["status_code"] == 403


def test_player_analyze_and_recommendations_api_endpoints(
    client: TestClient,
    create_user,
) -> None:
    mgr = create_user(email=f"m68-mgr-{uuid.uuid4().hex[:6]}@example.com", role=UserRole.MANAGER)
    coach = create_user(email=f"m68-coach-{uuid.uuid4().hex[:6]}@example.com", role=UserRole.COACH)
    p1_user = create_user(email=f"m68-p1-{uuid.uuid4().hex[:6]}@example.com", role=UserRole.PLAYER)

    mgr_hdr = login_as(client, email=mgr.email)
    team_id = client.post(
        "/api/v1/teams",
        json={"name": "AI Endpoints XI", "coach_user_ids": [coach.user_id]},
        headers=mgr_hdr,
    ).json()["team_id"]
    p1_id = client.post(
        f"/api/v1/teams/{team_id}/players",
        json={"full_name": "End Point Batter", "playing_role": "batsman", "linked_user_id": p1_user.user_id},
        headers=mgr_hdr,
    ).json()["player_id"]

    coach_hdr = login_as(client, email=coach.email)
    analyze_resp = client.post(
        f"/api/v1/ai/players/{p1_id}/analyze",
        json={"plan_scope": "weekly"},
        headers=coach_hdr,
    )
    assert analyze_resp.status_code == 200
    body = analyze_resp.json()
    assert body["assessment"]["player_id"] == p1_id
    assert body["draft_recommendation"]["status"] == "draft"

    # Analyze preview does not auto-save to recommendations until user explicitly saves
    assert (
        client.get(f"/api/v1/ai/players/{p1_id}/recommendations", headers=coach_hdr).json()
        == []
    )

    draft = body["draft_recommendation"]
    save_resp = client.post(
        f"/api/v1/teams/{team_id}/training-plans",
        json={
            "target_type": "player",
            "player_id": p1_id,
            "target_player_ids": [p1_id],
            "title": draft["title"],
            "plan_scope": draft["plan_scope"],
            "duration_days": draft["duration_days"],
            "objectives": draft["objectives"],
            "evidence_snapshot": draft["evidence_snapshot"],
            "activities": draft["activities"],
            "baseline_metrics": draft["baseline_metrics"],
            "source": "ai_generated",
        },
        headers=coach_hdr,
    )
    assert save_resp.status_code == 201

    p1_hdr = login_as(client, email=p1_user.email)
    assert (
        client.post(f"/api/v1/ai/players/{p1_id}/analyze", json={}, headers=p1_hdr).status_code
        == 403
    )
    recs_for_player = client.get(f"/api/v1/ai/players/{p1_id}/recommendations", headers=p1_hdr)
    assert recs_for_player.status_code == 200
    assert len(recs_for_player.json()) == 1

