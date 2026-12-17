"""Milestone 6.4 tests for personalized AI training recommendations, injury guards, and draft tools."""

from datetime import datetime, timedelta, timezone
import json
from types import SimpleNamespace
import uuid

from fastapi.testclient import TestClient
import pytest

from app.agents.context import AgentExecutionContext, bind_execution_context
from app.agents.security import before_tool_security_guard
from app.agents.tools.coaching_tools import (
    analyze_player_performance,
    propose_training_plan,
)
from app.core.config import Settings
from app.core.exceptions import AuthorizationError, ValidationDomainError
from app.models.domain import AiConversationRecord, UserRole
from app.repositories.ai_repository import SqliteAiRepository
from app.repositories.sqlite_db import SqliteDatabase
from app.repositories.team_repository import SqliteTeamRepository
from app.repositories.training_repository import SqliteTrainingRepository
from app.repositories.user_repository import SqliteUserRepository
from app.services.ai_confirmation_service import AiConfirmationService
from tests.conftest import login_as


def _seed_bowler_history(
    client: TestClient, team_id: str, player_id: str, hdr: dict[str, str]
) -> None:
    # 6 completed T20 matches: early econ ~4.5 -> recent econ ~9.0 & higher SR
    rows = [
        (24, 18, 2),
        (24, 19, 2),
        (24, 18, 2),
        (24, 34, 0),
        (24, 36, 0),
        (24, 38, 0),
    ]
    for idx, (deliv, rconc, wkts) in enumerate(rows):
        start = datetime(2026, 9, 10, 10, 0, tzinfo=timezone.utc) + timedelta(days=idx * 2)
        m = client.post(
            f"/api/v1/teams/{team_id}/matches",
            json={
                "opponent_name": f"Bowler Opp {idx}",
                "format": "T20",
                "venue": "Oval",
                "start_time": start.isoformat(),
                "end_time": (start + timedelta(hours=4)).isoformat(),
            },
            headers=hdr,
        ).json()
        client.put(
            f"/api/v1/matches/{m['match_id']}",
            json={
                "status": "completed",
                "result_type": "win",
                "team_score": 160,
                "team_wickets": 6,
                "team_balls": 120,
                "opponent_score": 150,
                "opponent_wickets": 8,
                "opponent_balls": 120,
            },
            headers=hdr,
        )
        assert (
            client.put(
                f"/api/v1/matches/{m['match_id']}/stats/{player_id}",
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


def test_personalized_recommendations_scopes_injury_safety_and_invalid_gemini_fallback(
    client: TestClient,
    test_db: SqliteDatabase,
    test_settings: Settings,
    create_user,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    mgr = create_user(email="coach64-mgr@example.com", role=UserRole.MANAGER)
    coach = create_user(email="coach64-coach@example.com", role=UserRole.COACH)
    p_user = create_user(email="coach64-player@example.com", role=UserRole.PLAYER)

    hdr = login_as(client, email=mgr.email)
    team_id = client.post(
        "/api/v1/teams",
        json={"name": "Coaching XI", "coach_user_ids": [coach.user_id]},
        headers=hdr,
    ).json()["team_id"]
    bowler_id = client.post(
        f"/api/v1/teams/{team_id}/players",
        json={"full_name": "Pace Bowler", "playing_role": "bowler", "linked_user_id": p_user.user_id},
        headers=hdr,
    ).json()["player_id"]
    rookie_id = client.post(
        f"/api/v1/teams/{team_id}/players",
        json={"full_name": "Injured Batter", "playing_role": "batsman", "status": "injured"},
        headers=hdr,
    ).json()["player_id"]

    _seed_bowler_history(client, team_id, bowler_id, hdr)

    # Existing upcoming session recorded for team context
    future_start = datetime.now(timezone.utc) + timedelta(days=2)
    client.post(
        f"/api/v1/teams/{team_id}/training/sessions",
        json={
            "title": "Existing Team Nets",
            "training_type": "general_practice",
            "venue": "Main Oval",
            "start_time": future_start.isoformat(),
            "end_time": (future_start + timedelta(hours=2)).isoformat(),
        },
        headers=hdr,
    )

    user_repo = SqliteUserRepository(test_db)
    coach_rec = user_repo.get_by_id(coach.user_id)
    player_rec = user_repo.get_by_id(p_user.user_id)

    ctx_coach = AgentExecutionContext.from_db(
        test_db, current_user=coach_rec, team_id=team_id, settings=test_settings
    )
    with bind_execution_context(ctx_coach):
        # 1. Bowler weekly plan targets increasing economy / wicketless run with valid duration
        weekly = ctx_coach.coaching_service.generate_player_recommendation(
            bowler_id,
            current_user=coach_rec,
            plan_scope="weekly",
            coach_objectives="Tighten death-overs bowling lines",
        )
        assert weekly.status == "draft"
        assert weekly.duration_days == 7
        assert weekly.injury_caution is False
        assert weekly.existing_upcoming_sessions_count == 1
        assert len(weekly.activities) == 3
        assert any(a.training_type == "bowling" for a in weekly.activities)
        assert "Tighten death-overs" in weekly.objectives

        # 2. Custom duration out of bounds rejected
        with pytest.raises(ValidationDomainError):
            ctx_coach.coaching_service.generate_player_recommendation(
                bowler_id,
                current_user=coach_rec,
                plan_scope="custom",
                duration_days=90,
            )

        # 3. Injured player receives low-intensity clearance-gated activities only
        injured_plan = ctx_coach.coaching_service.generate_player_recommendation(
            rookie_id,
            current_user=coach_rec,
            plan_scope="single_session",
        )
        assert injured_plan.injury_caution is True
        assert injured_plan.clearance_required is True
        assert injured_plan.exploratory_only is True
        assert all(a.intensity == "low" for a in injured_plan.activities)
        assert all(a.training_type == "general_practice" for a in injured_plan.activities)

        # 4. Gemini returning strenuous/scientific-guarantee plan for injured player is rejected -> fallback
        class _UnsafeGemini:
            def __init__(self, **_kwargs):
                self.models = SimpleNamespace(
                    generate_content=lambda **_kw: SimpleNamespace(
                        text=json.dumps(
                            {
                                "title": "Intense Sprint & Pace Overload",
                                "objectives": "100% guarantee return in 3 days with high load.",
                                "activities": [
                                    {
                                        "training_objective": "Maximal speed sprint",
                                        "training_type": "fitness",
                                        "drill_name": "Heavy Sprints",
                                        "drill_description": "Run maximal sprints for 60 minutes.",
                                        "duration_minutes": 60,
                                        "intensity": "high",
                                        "reason_for_recommendation": "Scientifically proven recovery.",
                                        "supporting_evidence": "Coach request",
                                        "measurable_improvement_target": "Guaranteed improvement",
                                        "recovery_notes": "None",
                                    }
                                ],
                            }
                        )
                    )
                )

        monkeypatch.setattr("app.services.coaching_service.genai.Client", _UnsafeGemini)
        guarded = ctx_coach.coaching_service.generate_player_recommendation(
            rookie_id,
            current_user=coach_rec,
            plan_scope="single_session",
            use_llm=True,
        )
        assert guarded.generation_source == "deterministic"
        assert all(a.intensity == "low" for a in guarded.activities)

    # 5. Player cannot generate team coaching recommendations directly
    ctx_player = AgentExecutionContext.from_db(
        test_db, current_user=player_rec, team_id=team_id, settings=test_settings
    )
    with bind_execution_context(ctx_player):
        with pytest.raises(AuthorizationError):
            ctx_player.coaching_service.generate_player_recommendation(
                bowler_id, current_user=player_rec
            )
        # Blocked at ADK before_tool_callback as well
        blocked = before_tool_security_guard(
            SimpleNamespace(name="propose_training_plan"),
            {"player_id": bowler_id},
            SimpleNamespace(
                session=SimpleNamespace(user_id=player_rec.user_id),
                state={"team_id": team_id},
            ),
        )
        assert blocked["error_type"] == "forbidden"


def test_coaching_adk_tools_draft_only_until_confirmed(
    client: TestClient, test_db: SqliteDatabase, test_settings: Settings, create_user
) -> None:
    mgr = create_user(email="tool64-mgr@example.com", role=UserRole.MANAGER)
    hdr = login_as(client, email=mgr.email)
    team_id = client.post("/api/v1/teams", json={"name": "Tool64 XI"}, headers=hdr).json()["team_id"]
    p_id = client.post(
        f"/api/v1/teams/{team_id}/players",
        json={"full_name": "Shubman Draft", "playing_role": "batsman"},
        headers=hdr,
    ).json()["player_id"]

    user_repo = SqliteUserRepository(test_db)
    team_repo = SqliteTeamRepository(test_db)
    ai_repo = SqliteAiRepository(test_db)
    conf_svc = AiConfirmationService(
        db=test_db, ai_repo=ai_repo, team_repo=team_repo, settings=test_settings
    )

    mgr_rec = user_repo.get_by_id(mgr.user_id)
    conv_id = str(uuid.uuid4())
    now = datetime.now(timezone.utc)
    ai_repo.create_conversation(
        AiConversationRecord(
            conversation_id=conv_id,
            user_id=mgr.user_id,
            team_id=team_id,
            title="Plan Chat",
            timezone="UTC",
            created_at=now.isoformat(),
            updated_at=now.isoformat(),
            expires_at=(now + timedelta(days=7)).isoformat(),
        )
    )

    ctx = AgentExecutionContext.from_db(
        test_db,
        current_user=mgr_rec,
        team_id=team_id,
        conversation_id=conv_id,
        settings=test_settings,
    )
    ctx.proposal_recorder = conf_svc.build_proposal_recorder(
        conversation_id=conv_id, current_user=mgr_rec, team_id=team_id
    )

    with bind_execution_context(ctx):
        analyzed = analyze_player_performance(player_name="Shubman Draft")
        assert analyzed["status"] == "ok"
        assert analyzed["report"]["insufficient_data"] is True

        proposed = propose_training_plan(
            player_name="Shubman Draft", plan_scope="custom", duration_days=10
        )
        assert proposed["status"] == "pending_confirmation"
        assert proposed["action_type"] == "save_training_plan"
        assert proposed["proposal"]["duration_days"] == 10

    # Zero plans saved in training_plans before explicit confirmation in Milestone 6.6
    with test_db.connect() as conn:
        cnt = conn.execute("SELECT COUNT(*) AS c FROM training_plans").fetchone()["c"]
        assert cnt == 0
