"""End-to-end API contract parity tests (SQLite vs DynamoDB) + opt-in live AWS verification."""

from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
from typing import Any
import uuid

from fastapi.testclient import TestClient
import pytest

from app.core.config import Settings, get_settings
from app.core.rate_limiter import rate_limiter
from app.dependencies.repositories import _get_sqlite_db, get_repository_bundle
from app.main import create_app
from app.models.domain import (
    AiConversationRecord,
    MatchFormat,
    MatchRecord,
    MatchStatus,
    SessionStatus,
    TeamRecord,
    TrainingSessionRecord,
    TrainingType,
    UserRecord,
    UserRole,
)
from app.repositories.dynamodb_client import DynamoDbClientManager
from app.repositories.factory import (
    RepositoryBundle,
    build_dynamo_bundle,
    build_sqlite_bundle,
)
from app.repositories.sqlite_db import SqliteDatabase
from tests.conftest import TEST_JWT_SECRET, csrf_headers, login_as
from tests.conftest_dynamodb import InMemoryDynamoManager, InMemoryDynamoStore


def _build_contract_env(
    db_backend: str, tmp_path: Path
) -> tuple[TestClient, RepositoryBundle, Settings]:
    rate_limiter.reset()
    _get_sqlite_db.cache_clear()

    settings = Settings(
        _env_file=None,
        app_env="test",
        app_debug=False,
        backend_cors_origins="http://localhost:5173",
        jwt_secret_key=TEST_JWT_SECRET,
        jwt_algorithm="HS256",
        access_token_expire_minutes=15,
        refresh_token_expire_days=7,
        cookie_secure=False,
        cookie_samesite="lax",
        database_backend=db_backend,  # type: ignore[arg-type]
        local_db_path=str(tmp_path / "contract_teampulse.db"),
        ai_sessions_db_path=str(tmp_path / "contract_adk.db"),
        google_api_key="test-key-isolated-unit",
        gemini_model="gemini-3.8-flash",
        dynamodb_verify_on_startup=False,
        rate_limit_login_max_attempts=50,
        rate_limit_register_max_attempts=50,
        rate_limit_ai_max_attempts=50,
    )

    if db_backend == "sqlite":
        db = SqliteDatabase(settings.resolved_db_path)
        db.initialize()
        bundle = build_sqlite_bundle(db)
    else:
        store = InMemoryDynamoStore()
        mgr = InMemoryDynamoManager(store)
        bundle = build_dynamo_bundle(mgr)

    app = create_app()
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_repository_bundle] = lambda: bundle
    client = TestClient(app)
    return client, bundle, settings


@pytest.mark.parametrize("db_backend", ["sqlite", "dynamodb"])
def test_full_api_contract_parity_across_backends(db_backend: str, tmp_path: Path) -> None:
    """Exercise auth, teams, players, scheduling, stats, training, plans, and AI across backends."""
    client, bundle, _ = _build_contract_env(db_backend, tmp_path)

    with client:
        # 1. Public registration rejects unexpected privileged role & defaults strictly to player
        bad_reg = client.post(
            "/api/v1/auth/register",
            json={
                "email": "mgr@example.com",
                "full_name": "Team Manager",
                "password": "StrongPassword123!",
                "role": "admin",
            },
        )
        assert bad_reg.status_code == 422

        for email, name in [
            ("mgr@example.com", "Team Manager"),
            ("coach@example.com", "Head Coach"),
            ("p1@example.com", "Star Batter"),
        ]:
            reg = client.post(
                "/api/v1/auth/register",
                json={
                    "email": email,
                    "full_name": name,
                    "password": "StrongPassword123!",
                },
            )
            assert reg.status_code == 201, reg.text
            assert reg.json()["role"] == "player"

        # Promote manager and coach cleanly via repository (simulating bootstrap_admin)
        mgr_user = bundle.user_repo.get_by_email("mgr@example.com")
        coach_user = bundle.user_repo.get_by_email("coach@example.com")
        player_user = bundle.user_repo.get_by_email("p1@example.com")
        assert mgr_user and coach_user and player_user

        bundle.user_repo.update_role_and_status(mgr_user.user_id, role="manager", is_active=True)
        bundle.user_repo.update_role_and_status(coach_user.user_id, role="coach", is_active=True)

        # 2. Manager logs in, creates team, assigns coach
        headers = login_as(client, email="mgr@example.com", password="StrongPassword123!")
        team_resp = client.post(
            "/api/v1/teams",
            headers=headers,
            json={
                "name": "Contract XI",
                "club_or_academy": "Test Academy",
                "age_group_or_division": "Senior",
                "season": "2026",
            },
        )
        assert team_resp.status_code == 201, team_resp.text
        team_id = team_resp.json()["team_id"]

        assign_resp = client.put(
            f"/api/v1/teams/{team_id}",
            headers=headers,
            json={"coach_user_ids": [coach_user.user_id]},
        )
        assert assign_resp.status_code == 200, assign_resp.text
        assert assign_resp.json()["coach_user_ids"] == [coach_user.user_id]

        # 3. Create players including linked user & duplicate jersey guard
        p1_resp = client.post(
            f"/api/v1/teams/{team_id}/players",
            headers=headers,
            json={
                "full_name": "Star Batter",
                "jersey_number": 7,
                "playing_role": "batsman",
                "linked_user_id": player_user.user_id,
            },
        )
        assert p1_resp.status_code == 201, p1_resp.text
        p1_id = p1_resp.json()["player_id"]

        dup_jersey = client.post(
            f"/api/v1/teams/{team_id}/players",
            headers=headers,
            json={
                "full_name": "Duplicate Jersey",
                "jersey_number": 7,
                "playing_role": "bowler",
            },
        )
        assert dup_jersey.status_code == 409

        p2_resp = client.post(
            f"/api/v1/teams/{team_id}/players",
            headers=headers,
            json={
                "full_name": "Strike Bowler",
                "jersey_number": 11,
                "playing_role": "bowler",
            },
        )
        assert p2_resp.status_code == 201
        p2_id = p2_resp.json()["player_id"]

        # 4. Schedule match, verify 409 overlap rejection, assign squad, complete match, record stats
        m_resp = client.post(
            f"/api/v1/teams/{team_id}/matches",
            headers=headers,
            json={
                "opponent_name": "Tigers",
                "format": "T20",
                "venue": "Central Park",
                "start_time": "2026-12-28T10:00:00Z",
                "end_time": "2026-12-28T13:00:00Z",
            },
        )
        assert m_resp.status_code == 201, m_resp.text
        match_id = m_resp.json()["match_id"]

        overlap_resp = client.post(
            f"/api/v1/teams/{team_id}/matches",
            headers=headers,
            json={
                "opponent_name": "Lions",
                "format": "T20",
                "venue": "Central Park",
                "start_time": "2026-12-28T12:00:00Z",
                "end_time": "2026-12-28T15:00:00Z",
            },
        )
        assert overlap_resp.status_code == 409

        sq_resp = client.put(
            f"/api/v1/matches/{match_id}/squad",
            headers=headers,
            json={
                "members": [
                    {"player_id": p1_id, "is_playing_xi": True, "selection_role": "opener"},
                    {"player_id": p2_id, "is_playing_xi": True, "selection_role": "bowler"},
                ]
            },
        )
        assert sq_resp.status_code == 200, sq_resp.text

        res_resp = client.put(
            f"/api/v1/matches/{match_id}",
            headers=headers,
            json={
                "status": "completed",
                "result_type": "win",
                "team_score": 175,
                "team_wickets": 4,
                "team_balls": 120,
                "opponent_score": 160,
                "opponent_wickets": 8,
                "opponent_balls": 120,
            },
        )
        assert res_resp.status_code == 200, res_resp.text

        perf_resp = client.put(
            f"/api/v1/matches/{match_id}/stats/{p1_id}",
            headers=headers,
            json={
                "innings_number": 1,
                "batting_status": "batted",
                "runs_scored": 82,
                "balls_faced": 49,
                "fours": 9,
                "sixes": 3,
                "dismissal_status": "not_out",
                "bowling_status": "did_not_bowl",
                "catches": 1,
            },
        )
        assert perf_resp.status_code == 200, perf_resp.text

        stats_resp = client.get(f"/api/v1/players/{p1_id}/stats")
        assert stats_resp.status_code == 200, stats_resp.text
        assert stats_resp.json()["batting"]["total_runs"] == 82

        team_analytics = client.get(f"/api/v1/teams/{team_id}/analytics")
        assert team_analytics.status_code == 200, team_analytics.text
        assert team_analytics.json()["matches_won"] == 1

        # 5. Coach schedules training, marks attendance, creates + approves + schedules training plan
        coach_headers = login_as(client, email="coach@example.com", password="StrongPassword123!")
        sess_resp = client.post(
            f"/api/v1/teams/{team_id}/training/sessions",
            headers=coach_headers,
            json={
                "title": "Powerplay Batting",
                "training_type": "batting",
                "venue": "Indoor Nets",
                "start_time": "2026-12-29T09:00:00Z",
                "end_time": "2026-12-29T10:30:00Z",
                "participant_player_ids": [p1_id],
            },
        )
        assert sess_resp.status_code == 201, sess_resp.text
        sess_id = sess_resp.json()["session_id"]

        att_resp = client.put(
            f"/api/v1/training/sessions/{sess_id}/attendance",
            headers=coach_headers,
            json={
                "records": [{"player_id": p1_id, "status": "present", "remarks": "Sharp footwork"}]
            },
        )
        assert att_resp.status_code == 200, att_resp.text
        assert att_resp.json()[0]["status"] == "present"

        plan_resp = client.post(
            f"/api/v1/teams/{team_id}/training-plans",
            headers=coach_headers,
            json={
                "target_type": "player",
                "player_id": p1_id,
                "title": "Boundary Hitting Block",
                "plan_scope": "weekly",
                "duration_days": 7,
                "objectives": "Maintain strike rotation in middle overs",
                "activities": [
                    {
                        "training_objective": "Improve boundary strike rate in middle overs",
                        "training_type": "batting",
                        "drill_name": "Target Hitting Drill",
                        "drill_description": "Scenario batting with fielders placed inside the ring.",
                        "duration_minutes": 60,
                        "intensity": "moderate",
                        "reason_for_recommendation": "Strike rate below target against spin",
                        "supporting_evidence": "82 runs off 49 balls in completed T20 match",
                        "measurable_improvement_target": "Achieve 135+ SR in two net simulations",
                        "recovery_notes": "Dynamic stretching and cooldown post session",
                    }
                ],
            },
        )
        assert plan_resp.status_code == 201, plan_resp.text
        plan_id = plan_resp.json()["plan_id"]

        app_resp = client.post(f"/api/v1/training-plans/{plan_id}/approve", headers=coach_headers)
        assert app_resp.status_code == 200, app_resp.text
        assert app_resp.json()["status"] == "approved"

        sched_plan = client.post(
            f"/api/v1/training-plans/{plan_id}/schedule",
            headers=coach_headers,
            json={
                "activity_index": 0,
                "venue": "Main Strip",
                "start_time": "2026-12-30T09:00:00Z",
                "end_time": "2026-12-30T10:00:00Z",
                "participant_player_ids": [p1_id],
            },
        )
        assert sched_plan.status_code == 201, sched_plan.text
        assert sched_plan.json()["plan"]["status"] == "active"

        prog_resp = client.get(f"/api/v1/training-plans/{plan_id}/progress")
        assert prog_resp.status_code == 200, prog_resp.text
        assert prog_resp.json()["player_progress"][0]["training_execution"]["linked_sessions_total"] == 1

        # 6. AI Conversation create/list/delete + Token refresh/logout cycle
        conv_resp = client.post(
            "/api/v1/ai/conversations",
            headers=coach_headers,
            json={"team_id": team_id, "title": "Match Prep", "timezone": "UTC"},
        )
        assert conv_resp.status_code == 201, conv_resp.text
        conv_id = conv_resp.json()["conversation_id"]

        del_conv = client.delete(f"/api/v1/ai/conversations/{conv_id}", headers=coach_headers)
        assert del_conv.status_code == 200

        ref_resp = client.post("/api/v1/auth/refresh", headers=csrf_headers(client))
        assert ref_resp.status_code == 200
        captured_refresh = client.cookies.get("refresh_token")
        captured_csrf = client.cookies.get("csrf_token")
        assert captured_refresh and captured_csrf

        out_resp = client.post("/api/v1/auth/logout", headers=csrf_headers(client))
        assert out_resp.status_code == 200
        assert client.get("/api/v1/auth/me").status_code == 401

        # Replaying captured refresh_token after logout must fail 401 (server-side revocation)
        client.cookies.set("refresh_token", captured_refresh)
        client.cookies.set("csrf_token", captured_csrf)
        replay = client.post(
            "/api/v1/auth/refresh",
            headers={"X-CSRF-Token": captured_csrf},
        )
        assert replay.status_code == 401


@pytest.mark.skipif(
    os.getenv("RUN_LIVE_DYNAMODB_TESTS") != "1",
    reason="Set RUN_LIVE_DYNAMODB_TESTS=1 to run isolated synthetic verification against AWS Sydney.",
)
def test_live_aws_dynamodb_isolated_synthetic_roundtrip() -> None:
    """
    Isolated AWS Sydney (`ap-southeast-2`, profile `teampulse`) verification using synthetic `test-` IDs
    with deterministic cleanup so no test records remain on AWS.
    """
    manager = DynamoDbClientManager(
        region="ap-southeast-2",
        table_prefix="teampulse_",
        aws_profile="teampulse",
    )
    bundle = build_dynamo_bundle(manager)
    suffix = uuid.uuid4().hex[:10]
    uid = f"test-user-{suffix}"
    email = f"test-contract-{suffix}@example.com"
    tid = f"test-team-{suffix}"
    mid = f"test-match-{suffix}"
    sid = f"test-sess-{suffix}"
    cid = f"test-conv-{suffix}"
    now_iso = datetime.now(timezone.utc).isoformat()
    start_m = "2030-01-10T10:00:00+00:00"
    end_m = "2030-01-10T13:00:00+00:00"
    start_s = "2030-01-11T09:00:00+00:00"
    end_s = "2030-01-11T10:30:00+00:00"
    venue_m = f"Test-Venue-{suffix}"

    try:
        user = UserRecord(
            user_id=uid,
            email=email,
            full_name="Synthetic Live Tester",
            password_hash="not-used-in-test",
            role=UserRole.MANAGER,
            created_at=now_iso,
            updated_at=now_iso,
        )
        bundle.user_repo.create_user(user)
        assert bundle.user_repo.get_by_email(email) is not None

        team = TeamRecord(
            team_id=tid,
            name=f"Test Team {suffix}",
            club_or_academy="Live Verification",
            sport_type="cricket",
            age_group_or_division="Test",
            manager_user_id=uid,
            created_at=now_iso,
            updated_at=now_iso,
        )
        bundle.team_repo.create_team(team)
        assert any(t.team_id == tid for t in bundle.team_repo.list_for_user(uid))

        match = MatchRecord(
            match_id=mid,
            team_id=tid,
            opponent_name="Synthetic XI",
            format=MatchFormat.T20,
            venue=venue_m,
            start_time=start_m,
            end_time=end_m,
            status=MatchStatus.SCHEDULED,
            created_at=now_iso,
            updated_at=now_iso,
        )
        bundle.match_repo.create_match_checked(match)
        assert bundle.match_repo.get_by_id(mid) is not None

        sess = TrainingSessionRecord(
            session_id=sid,
            team_id=tid,
            title="Synthetic Training",
            training_type=TrainingType.FITNESS,
            venue=venue_m,
            start_time=start_s,
            end_time=end_s,
            status=SessionStatus.SCHEDULED,
            created_at=now_iso,
            updated_at=now_iso,
        )
        bundle.training_repo.create_session_checked(sess, participant_player_ids=[])
        assert bundle.training_repo.get_by_id(sid) is not None

        conv = AiConversationRecord(
            conversation_id=cid,
            user_id=uid,
            team_id=tid,
            title="Synthetic Chat",
            created_at=now_iso,
            updated_at=now_iso,
            expires_at=(datetime.now(timezone.utc) + timedelta(minutes=30)).isoformat(),
        )
        bundle.ai_repo.create_conversation(conv)
        assert bundle.ai_repo.get_conversation(cid) is not None
    finally:
        # Clean up synthetic test-* items only
        from app.repositories.dynamodb_schedule_manager import (
            event_sk,
            team_schedule_pk,
            venue_schedule_pk,
        )

        manager.table("ai_conversations").delete_item(Key={"pk": f"CONV#{cid}", "sk": "META"})
        manager.table("training_sessions").delete_item(Key={"pk": f"SESSION#{sid}", "sk": "META"})
        manager.table("matches").delete_item(Key={"pk": f"MATCH#{mid}", "sk": "META"})
        sched = manager.table("schedules")
        sched.delete_item(Key={"pk": team_schedule_pk(tid), "sk": "HEADER"})
        sched.delete_item(Key={"pk": team_schedule_pk(tid), "sk": event_sk(start_m, "match", mid)})
        sched.delete_item(Key={"pk": team_schedule_pk(tid), "sk": event_sk(start_s, "training", sid)})
        sched.delete_item(Key={"pk": venue_schedule_pk(venue_m), "sk": "HEADER"})
        sched.delete_item(Key={"pk": venue_schedule_pk(venue_m), "sk": event_sk(start_m, "match", mid)})
        sched.delete_item(Key={"pk": venue_schedule_pk(venue_m), "sk": event_sk(start_s, "training", sid)})
        manager.table("teams").delete_item(Key={"pk": f"TEAM#{tid}", "sk": f"MEMBER#{uid}"})
        manager.table("teams").delete_item(Key={"pk": f"TEAM#{tid}", "sk": "META"})
        manager.table("users").delete_item(Key={"pk": f"EMAIL#{email}", "sk": "META"})
        manager.table("users").delete_item(Key={"pk": f"USER#{uid}", "sk": "META"})
        manager.close()
