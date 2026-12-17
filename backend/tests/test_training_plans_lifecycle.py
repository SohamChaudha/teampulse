"""Milestone 6.6 tests for training plan persistence, revisions, approvals, scheduling, and confirmation."""

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
import uuid

from fastapi.testclient import TestClient
import pytest

from app.agents.context import AgentExecutionContext, bind_execution_context
from app.agents.security import before_tool_security_guard
from app.agents.tools.coaching_tools import (
    propose_approve_training_plan,
    propose_schedule_training_plan,
    propose_training_plan,
)
from app.core.config import Settings
from app.models.domain import AiConversationRecord, UserRole
from app.repositories.ai_repository import SqliteAiRepository
from app.repositories.sqlite_db import SqliteDatabase
from app.repositories.team_repository import SqliteTeamRepository
from app.repositories.user_repository import SqliteUserRepository
from app.services.ai_confirmation_service import AiConfirmationService
from tests.conftest import login_as


def _create_team_with_players(client: TestClient, create_user):
    mgr = create_user(email=f"m66-mgr-{uuid.uuid4().hex[:6]}@example.com", role=UserRole.MANAGER)
    coach = create_user(email=f"m66-coach-{uuid.uuid4().hex[:6]}@example.com", role=UserRole.COACH)
    p1_user = create_user(email=f"m66-p1-{uuid.uuid4().hex[:6]}@example.com", role=UserRole.PLAYER)
    p2_user = create_user(email=f"m66-p2-{uuid.uuid4().hex[:6]}@example.com", role=UserRole.PLAYER)

    mgr_hdr = login_as(client, email=mgr.email)
    team_id = client.post(
        "/api/v1/teams",
        json={"name": "Plans XI", "coach_user_ids": [coach.user_id]},
        headers=mgr_hdr,
    ).json()["team_id"]
    p1_id = client.post(
        f"/api/v1/teams/{team_id}/players",
        json={"full_name": "Batter Alpha", "playing_role": "batsman", "linked_user_id": p1_user.user_id},
        headers=mgr_hdr,
    ).json()["player_id"]
    p2_id = client.post(
        f"/api/v1/teams/{team_id}/players",
        json={"full_name": "Bowler Beta", "playing_role": "bowler", "linked_user_id": p2_user.user_id},
        headers=mgr_hdr,
    ).json()["player_id"]
    return mgr, coach, p1_user, p2_user, team_id, p1_id, p2_id, mgr_hdr


def _create_owned_conversation(ai_repo: SqliteAiRepository, *, user_id: str, team_id: str) -> str:
    conv_id = str(uuid.uuid4())
    now = datetime.now(timezone.utc)
    ai_repo.create_conversation(
        AiConversationRecord(
            conversation_id=conv_id,
            user_id=user_id,
            team_id=team_id,
            title="Training Plan Review",
            timezone="UTC",
            created_at=now.isoformat(),
            updated_at=now.isoformat(),
            expires_at=(now + timedelta(days=7)).isoformat(),
        )
    )
    return conv_id


def test_ai_plan_save_confirmation_revision_approval_and_scheduling_lifecycle(
    client: TestClient,
    test_db: SqliteDatabase,
    test_settings: Settings,
    create_user,
) -> None:
    mgr, coach, p1_user, _p2_user, team_id, p1_id, _p2_id, _mgr_hdr = _create_team_with_players(
        client, create_user
    )
    user_repo = SqliteUserRepository(test_db)
    team_repo = SqliteTeamRepository(test_db)
    ai_repo = SqliteAiRepository(test_db)
    conf_svc = AiConfirmationService(
        db=test_db, ai_repo=ai_repo, team_repo=team_repo, settings=test_settings
    )
    coach_rec = user_repo.get_by_id(coach.user_id)
    conv_id = _create_owned_conversation(ai_repo, user_id=coach.user_id, team_id=team_id)

    ctx = AgentExecutionContext.from_db(
        test_db,
        current_user=coach_rec,
        team_id=team_id,
        conversation_id=conv_id,
        settings=test_settings,
    )
    ctx.proposal_recorder = conf_svc.build_proposal_recorder(
        conversation_id=conv_id, current_user=coach_rec, team_id=team_id
    )

    with bind_execution_context(ctx):
        proposed = propose_training_plan(
            player_id=p1_id,
            plan_scope="weekly",
            coach_objectives="Improve middle-overs strike rotation",
        )
    assert proposed["status"] == "pending_confirmation"
    action_id = proposed["action_id"]

    # Plan is NOT saved before human confirmation
    coach_hdr = login_as(client, email=coach.email)
    assert client.get(f"/api/v1/teams/{team_id}/training-plans", headers=coach_hdr).json() == []

    # Confirming via authenticated API saves draft plan
    confirm_resp = client.post(f"/api/v1/ai/actions/{action_id}/confirm", headers=coach_hdr)
    assert confirm_resp.status_code == 200
    saved_plan = confirm_resp.json()["action"]["result"]
    plan_id = saved_plan["plan_id"]
    assert saved_plan["status"] == "draft"
    assert saved_plan["source"] == "ai_generated"
    assert saved_plan["version"] == 1

    # Duplicate confirmation rejected (idempotency)
    assert client.post(f"/api/v1/ai/actions/{action_id}/confirm", headers=coach_hdr).status_code == 409

    # Scheduling blocked while in draft
    slot_start = datetime.now(timezone.utc) + timedelta(days=3)
    assert (
        client.post(
            f"/api/v1/training-plans/{plan_id}/schedule",
            json={"activity_index": 0, "venue": "Academy Nets", "start_time": slot_start.isoformat()},
            headers=coach_hdr,
        ).status_code
        == 422
    )

    # Approve draft plan
    appr_resp = client.post(f"/api/v1/training-plans/{plan_id}/approve", headers=coach_hdr)
    assert appr_resp.status_code == 200
    assert appr_resp.json()["status"] == "approved"
    assert appr_resp.json()["approved_by"] == coach.user_id

    # Revising an approved plan increments version and resets status back to draft
    rev_resp = client.put(
        f"/api/v1/training-plans/{plan_id}",
        json={"objectives": "Updated: add targeted powerplay strike rotation drills"},
        headers=coach_hdr,
    )
    assert rev_resp.status_code == 200
    assert rev_resp.json()["version"] == 2
    assert rev_resp.json()["status"] == "draft"
    assert rev_resp.json()["approved_by"] is None

    # Re-approve then schedule into a real training session
    assert client.post(f"/api/v1/training-plans/{plan_id}/approve", headers=coach_hdr).status_code == 200
    sched_resp = client.post(
        f"/api/v1/training-plans/{plan_id}/schedule",
        json={
            "activity_index": 0,
            "venue": "Main Academy Nets",
            "coach_user_id": coach.user_id,
            "start_time": slot_start.isoformat(),
        },
        headers=coach_hdr,
    )
    assert sched_resp.status_code == 201
    sched_body = sched_resp.json()
    assert sched_body["plan"]["status"] == "active"
    assert len(sched_body["plan"]["linked_session_ids"]) == 1
    session_id = sched_body["session"]["session_id"]
    assert sched_body["plan"]["linked_sessions"][0]["session_id"] == session_id
    assert p1_id in sched_body["session"]["scheduled_player_ids"]

    # Complete plan and verify terminal state locks edits/cancellations
    comp_resp = client.post(f"/api/v1/training-plans/{plan_id}/complete", headers=coach_hdr)
    assert comp_resp.status_code == 200
    assert comp_resp.json()["status"] == "completed"
    assert (
        client.post(f"/api/v1/training-plans/{plan_id}/cancel", headers=coach_hdr).status_code == 422
    )


def test_adk_approve_schedule_proposals_conflict_revalidation_and_injury_safety(
    client: TestClient,
    test_db: SqliteDatabase,
    test_settings: Settings,
    create_user,
) -> None:
    mgr, coach, _p1_user, _p2_user, team_id, p1_id, p2_id, mgr_hdr = _create_team_with_players(
        client, create_user
    )
    # Create a manual draft plan for Bowler Beta
    plan_resp = client.post(
        f"/api/v1/teams/{team_id}/training-plans",
        json={
            "target_type": "player",
            "player_id": p2_id,
            "title": "Bowler Rhythm Block",
            "plan_scope": "single_session",
            "duration_days": 1,
            "objectives": "Maintain consistent yorker landing zone",
            "activities": [
                {
                    "training_objective": "Death bowling accuracy",
                    "training_type": "bowling",
                    "drill_name": "Target Spot Yorkers",
                    "drill_description": "Bowl 4 overs targeting blockhole cones.",
                    "duration_minutes": 60,
                    "intensity": "moderate",
                    "reason_for_recommendation": "Control scoring rate at death",
                    "supporting_evidence": "Coach review",
                    "measurable_improvement_target": "Hit target box on 60% of balls",
                    "recovery_notes": "Include shoulder cool-down stretches.",
                }
            ],
        },
        headers=mgr_hdr,
    )
    assert plan_resp.status_code == 201
    plan_id = plan_resp.json()["plan_id"]

    user_repo = SqliteUserRepository(test_db)
    team_repo = SqliteTeamRepository(test_db)
    ai_repo = SqliteAiRepository(test_db)
    conf_svc = AiConfirmationService(
        db=test_db, ai_repo=ai_repo, team_repo=team_repo, settings=test_settings
    )
    mgr_rec = user_repo.get_by_id(mgr.user_id)
    conv_id = _create_owned_conversation(ai_repo, user_id=mgr.user_id, team_id=team_id)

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
        appr_prop = propose_approve_training_plan(plan_id=plan_id)
        assert appr_prop["action_type"] == "approve_training_plan"

    # Confirm approval through AI endpoint
    assert (
        client.post(f"/api/v1/ai/actions/{appr_prop['action_id']}/confirm", headers=mgr_hdr).status_code
        == 200
    )

    slot_start = datetime.now(timezone.utc) + timedelta(days=5)
    with bind_execution_context(ctx):
        sched_prop = propose_schedule_training_plan(
            plan_id=plan_id,
            venue="Indoor Center",
            start_time=slot_start.isoformat(),
            coach_user_id=coach.user_id,
        )
        assert sched_prop["action_type"] == "schedule_training_plan"

    # Introduce a conflicting match in the same slot BEFORE confirmation
    client.post(
        f"/api/v1/teams/{team_id}/matches",
        json={
            "opponent_name": "Conflict XI",
            "format": "T20",
            "venue": "Indoor Center",
            "start_time": slot_start.isoformat(),
            "end_time": (slot_start + timedelta(hours=3)).isoformat(),
        },
        headers=mgr_hdr,
    )

    # Confirming stale proposal MUST fail with 409 Conflict instead of creating overlapping session
    conflict_confirm = client.post(
        f"/api/v1/ai/actions/{sched_prop['action_id']}/confirm", headers=mgr_hdr
    )
    assert conflict_confirm.status_code == 409
    assert client.get(f"/api/v1/training-plans/{plan_id}", headers=mgr_hdr).json()["linked_session_ids"] == []

    # Injury guard: marking Bowler Beta injured rejects moderate/high updates and scheduling
    client.put(
        f"/api/v1/players/{p2_id}",
        json={"status": "injured"},
        headers=mgr_hdr,
    )
    other_slot = slot_start + timedelta(days=2)
    assert (
        client.post(
            f"/api/v1/training-plans/{plan_id}/schedule",
            json={"activity_index": 0, "venue": "Indoor Center", "start_time": other_slot.isoformat()},
            headers=mgr_hdr,
        ).status_code
        == 422
    )
    # Updating existing moderate plan for now-injured Bowler Beta requires low-intensity non-fitness drills
    assert (
        client.put(
            f"/api/v1/training-plans/{plan_id}",
            json={"objectives": "Revise without lowering intensity"},
            headers=mgr_hdr,
        ).status_code
        == 422
    )


def test_training_plan_rbac_player_privacy_and_cross_team_isolation(
    client: TestClient,
    test_db: SqliteDatabase,
    test_settings: Settings,
    create_user,
) -> None:
    mgr, coach, p1_user, p2_user, team_id, p1_id, p2_id, mgr_hdr = _create_team_with_players(
        client, create_user
    )
    outsider = create_user(email=f"m66-outsider-{uuid.uuid4().hex[:6]}@example.com", role=UserRole.MANAGER)

    # Create a plan for Player 1 and a separate plan for Player 2
    def _post_plan(pid: str, title: str) -> str:
        r = client.post(
            f"/api/v1/teams/{team_id}/training-plans",
            json={
                "target_type": "player",
                "player_id": pid,
                "title": title,
                "plan_scope": "single_session",
                "duration_days": 1,
                "objectives": "Skill refinement",
                "activities": [
                    {
                        "training_objective": "Base technique",
                        "training_type": "general_practice",
                        "drill_name": "Drill A",
                        "drill_description": "Controlled drill.",
                        "duration_minutes": 45,
                        "intensity": "low",
                        "reason_for_recommendation": "Scheduled prep",
                        "supporting_evidence": "Coach observation",
                        "measurable_improvement_target": "Consistent execution",
                        "recovery_notes": "Stretch post session.",
                    }
                ],
            },
            headers=mgr_hdr,
        )
        assert r.status_code == 201
        return r.json()["plan_id"]

    plan_p1 = _post_plan(p1_id, "Plan For P1")
    plan_p2 = _post_plan(p2_id, "Plan For P2")

    p1_hdr = login_as(client, email=p1_user.email)
    # Player 1 sees ONLY their own plan in team list and cannot view Player 2's plan
    list_p1 = client.get(f"/api/v1/teams/{team_id}/training-plans", headers=p1_hdr)
    assert list_p1.status_code == 200
    assert [p["plan_id"] for p in list_p1.json()] == [plan_p1]
    assert client.get(f"/api/v1/training-plans/{plan_p2}", headers=p1_hdr).status_code == 403

    # Player cannot create, edit, approve, complete, cancel, or schedule plans
    assert (
        client.post(f"/api/v1/training-plans/{plan_p1}/approve", headers=p1_hdr).status_code == 403
    )
    assert (
        client.put(
            f"/api/v1/training-plans/{plan_p1}",
            json={"title": "Self Edited"},
            headers=p1_hdr,
        ).status_code
        == 403
    )

    # Outsider manager blocked across all plan routes
    out_hdr = login_as(client, email=outsider.email)
    assert client.get(f"/api/v1/teams/{team_id}/training-plans", headers=out_hdr).status_code == 403
    assert client.get(f"/api/v1/training-plans/{plan_p1}", headers=out_hdr).status_code == 403
    assert client.post(f"/api/v1/training-plans/{plan_p1}/approve", headers=out_hdr).status_code == 403

    # ADK before_tool_security_guard blocks Player from plan proposal tools
    user_repo = SqliteUserRepository(test_db)
    p1_rec = user_repo.get_by_id(p1_user.user_id)
    ctx_p1 = AgentExecutionContext.from_db(
        test_db, current_user=p1_rec, team_id=team_id, settings=test_settings
    )
    with bind_execution_context(ctx_p1):
        for tool_name in ("propose_approve_training_plan", "propose_schedule_training_plan"):
            blocked = before_tool_security_guard(
                tool=SimpleNamespace(name=tool_name),
                args={"plan_id": plan_p1},
                tool_context=SimpleNamespace(),
            )
            assert blocked is not None
            assert blocked["status"] == "error"
            assert blocked["status_code"] == 403
