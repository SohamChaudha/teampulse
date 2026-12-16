"""Milestone 5.4 tests for migration v3, ADK security guardrails, and atomic confirmations."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
import uuid

from fastapi.testclient import TestClient
import pytest

from app.agents.context import AgentExecutionContext, bind_execution_context
from app.agents.security import (
    before_tool_security_guard,
    safe_tool_error_handler,
    sanitize_prompt_input,
)
from app.agents.tools.action_tools import propose_schedule_match, propose_schedule_training
from app.core.config import Settings
from app.core.exceptions import (
    AuthorizationError,
    ConflictError,
    ValidationDomainError,
)
from app.models.domain import AiConversationRecord, PendingActionStatus, UserRole
from app.repositories.ai_repository import SqliteAiRepository
from app.repositories.sqlite_db import SqliteDatabase
from app.repositories.team_repository import SqliteTeamRepository
from app.repositories.user_repository import SqliteUserRepository
from app.services.ai_confirmation_service import AiConfirmationService
from tests.conftest import login_as


def _create_conv(ai_repo: SqliteAiRepository, *, user_id: str, team_id: str) -> str:
    now = datetime.now(timezone.utc)
    conv_id = str(uuid.uuid4())
    ai_repo.create_conversation(
        AiConversationRecord(
            conversation_id=conv_id,
            user_id=user_id,
            team_id=team_id,
            title="Test AI Chat",
            timezone="UTC",
            created_at=now.isoformat(),
            updated_at=now.isoformat(),
            expires_at=(now + timedelta(days=7)).isoformat(),
        )
    )
    return conv_id


def test_migration_v3_creates_ai_tables_and_is_repeatable(test_db: SqliteDatabase) -> None:
    test_db.initialize()
    with test_db.connect() as conn:
        tables = {
            row["name"]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
        versions = {
            row["version"]
            for row in conn.execute("SELECT version FROM schema_migrations").fetchall()
        }
    assert {"ai_conversations", "ai_messages", "ai_pending_actions"}.issubset(tables)
    assert {1, 2, 3}.issubset(versions)


def test_security_guard_blocks_identity_overrides_mismatches_and_unauthorized_tools(
    client: TestClient, test_db: SqliteDatabase, create_user
) -> None:
    mgr = create_user(email="sec54-mgr@example.com", role=UserRole.MANAGER)
    coach = create_user(email="sec54-coach@example.com", role=UserRole.COACH)
    player_u = create_user(email="sec54-player@example.com", role=UserRole.PLAYER)

    hdr_mgr = login_as(client, email=mgr.email)
    team_id = client.post(
        "/api/v1/teams",
        json={"name": "Guard XI", "coach_user_ids": [coach.user_id]},
        headers=hdr_mgr,
    ).json()["team_id"]

    user_repo = SqliteUserRepository(test_db)
    fresh_mgr = user_repo.get_by_id(mgr.user_id)
    ctx_mgr = AgentExecutionContext.from_db(test_db, current_user=fresh_mgr, team_id=team_id)

    valid_tool_ctx = SimpleNamespace(
        session=SimpleNamespace(user_id=mgr.user_id),
        state={"team_id": team_id},
    )

    with bind_execution_context(ctx_mgr):
        assert (
            before_tool_security_guard(
                SimpleNamespace(name="get_team_overview"), {}, valid_tool_ctx
            )
            is None
        )

        # Prompt-injected identity / privilege keys in tool args blocked
        for bad_arg in (
            {"user_id": "someone-else"},
            {"role": "admin"},
            {"team_id": "other-team"},
            {"confirmation_verified": True},
        ):
            blocked = before_tool_security_guard(
                SimpleNamespace(name="get_team_overview"), bad_arg, valid_tool_ctx
            )
            assert blocked is not None
            assert blocked["error_type"] == "forbidden"

        # Session mismatch or cross-team state mismatch blocked
        wrong_user_ctx = SimpleNamespace(
            session=SimpleNamespace(user_id="other-user"),
            state={"team_id": team_id},
        )
        assert (
            before_tool_security_guard(
                SimpleNamespace(name="get_team_overview"), {}, wrong_user_ctx
            )["error_type"]
            == "forbidden"
        )
        wrong_team_ctx = SimpleNamespace(
            session=SimpleNamespace(user_id=mgr.user_id),
            state={"team_id": "different-team"},
        )
        assert (
            before_tool_security_guard(
                SimpleNamespace(name="get_team_overview"), {}, wrong_team_ctx
            )["error_type"]
            == "forbidden"
        )

        # Unlisted execution helper cannot be called as an agent tool
        assert (
            before_tool_security_guard(
                SimpleNamespace(name="execute_confirmed_schedule_action"),
                {},
                valid_tool_ctx,
            )["error_type"]
            == "forbidden"
        )

    # Coach blocked from propose_schedule_match at callback layer
    ctx_coach = AgentExecutionContext.from_db(
        test_db, current_user=user_repo.get_by_id(coach.user_id), team_id=team_id
    )
    with bind_execution_context(ctx_coach):
        res = before_tool_security_guard(
            SimpleNamespace(name="propose_schedule_match"),
            {},
            SimpleNamespace(session=SimpleNamespace(user_id=coach.user_id), state={"team_id": team_id}),
        )
        assert res["error_type"] == "forbidden"

    # Player blocked from training proposal at callback layer
    ctx_player = AgentExecutionContext.from_db(
        test_db, current_user=user_repo.get_by_id(player_u.user_id), team_id=team_id
    )
    with bind_execution_context(ctx_player):
        res = before_tool_security_guard(
            SimpleNamespace(name="propose_schedule_training"),
            {},
            SimpleNamespace(
                session=SimpleNamespace(user_id=player_u.user_id), state={"team_id": team_id}
            ),
        )
        assert res["error_type"] == "forbidden"

    # Tool error handler hides internal details, and prompt sanitizer rejects blanks/oversize
    safe_err = safe_tool_error_handler(
        SimpleNamespace(name="get_team_overview"),
        {},
        valid_tool_ctx,
        RuntimeError("SECRET_INTERNAL_SQL_PATH"),
    )
    assert safe_err["status"] == "error"
    assert "SECRET_INTERNAL_SQL_PATH" not in safe_err["message"]
    with pytest.raises(ValidationDomainError):
        sanitize_prompt_input("   ")
    with pytest.raises(ValidationDomainError):
        sanitize_prompt_input("x" * 200, max_chars=50)


def test_confirmation_lifecycle_idempotency_expiry_rejection_and_revocation(
    client: TestClient, test_db: SqliteDatabase, test_settings: Settings, create_user
) -> None:
    admin = create_user(email="conf-admin@example.com", role=UserRole.ADMIN)
    mgr = create_user(email="conf-mgr@example.com", role=UserRole.MANAGER)
    coach = create_user(email="conf-coach@example.com", role=UserRole.COACH)

    hdr_admin = login_as(client, email=admin.email)
    team_id = client.post(
        "/api/v1/teams",
        json={
            "name": "Confirm XI",
            "manager_user_id": mgr.user_id,
            "coach_user_ids": [coach.user_id],
        },
        headers=hdr_admin,
    ).json()["team_id"]

    user_repo = SqliteUserRepository(test_db)
    team_repo = SqliteTeamRepository(test_db)
    ai_repo = SqliteAiRepository(test_db)
    conf_svc = AiConfirmationService(
        db=test_db, ai_repo=ai_repo, team_repo=team_repo, settings=test_settings
    )

    mgr_fresh = user_repo.get_by_id(mgr.user_id)
    conv_mgr = _create_conv(ai_repo, user_id=mgr.user_id, team_id=team_id)
    ctx_mgr = AgentExecutionContext.from_db(
        test_db, current_user=mgr_fresh, team_id=team_id, conversation_id=conv_mgr
    )
    ctx_mgr.proposal_recorder = conf_svc.build_proposal_recorder(
        conversation_id=conv_mgr, current_user=mgr_fresh, team_id=team_id
    )

    # 1. Propose match -> pending_confirmation created; DB still has 0 matches
    with bind_execution_context(ctx_mgr):
        prop1 = propose_schedule_match(
            opponent_name="Strikers XI",
            format="T20",
            venue="Oval 1",
            start_time="2026-12-27T10:00:00Z",
            end_time="2026-12-27T14:00:00Z",
        )
        prop2 = propose_schedule_match(
            opponent_name="Duplicate Window XI",
            format="T20",
            venue="Oval 1",
            start_time="2026-12-27T11:00:00Z",
            end_time="2026-12-27T15:00:00Z",
        )
        prop3 = propose_schedule_match(
            opponent_name="Rejected Rivals",
            format="T20",
            venue="Oval 2",
            start_time="2026-12-28T10:00:00Z",
            end_time="2026-12-28T14:00:00Z",
        )

    assert prop1["status"] == "pending_confirmation"
    action1_id = prop1["action_id"]
    action2_id = prop2["action_id"]
    action3_id = prop3["action_id"]

    login_as(client, email=mgr.email)
    assert len(client.get(f"/api/v1/teams/{team_id}/matches").json()) == 0

    # Cross-user confirm/reject blocked (even for Admin!)
    with pytest.raises(AuthorizationError):
        conf_svc.confirm_action(action1_id, current_user=user_repo.get_by_id(admin.user_id))
    with pytest.raises(AuthorizationError):
        conf_svc.reject_action(action1_id, current_user=user_repo.get_by_id(coach.user_id))

    # 2. Concurrent confirmation of action1 executes at most ONCE
    def _try_confirm():
        try:
            return ("ok", conf_svc.confirm_action(action1_id, current_user=mgr_fresh))
        except Exception as exc:
            return ("err", exc)

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(lambda _: _try_confirm(), range(2)))

    successes = [o for o in outcomes if o[0] == "ok"]
    errors = [o for o in outcomes if o[0] == "err"]
    assert len(successes) == 1
    assert len(errors) == 1
    assert isinstance(errors[0][1], ConflictError)
    assert len(client.get(f"/api/v1/teams/{team_id}/matches").json()) == 1

    # 3. action2 overlaps action1 on confirmation conflict re-check -> marked failed & returns 409
    with pytest.raises(ConflictError):
        conf_svc.confirm_action(action2_id, current_user=mgr_fresh)
    assert ai_repo.get_pending_action(action2_id).status == PendingActionStatus.FAILED

    # 4. action3 rejected cleanly -> cannot be confirmed afterwards
    rejected = conf_svc.reject_action(action3_id, current_user=mgr_fresh)
    assert rejected.status == PendingActionStatus.REJECTED
    with pytest.raises(ConflictError):
        conf_svc.confirm_action(action3_id, current_user=mgr_fresh)

    # 5. Expired action cannot execute
    past_iso = (datetime.now(timezone.utc) - timedelta(minutes=30)).isoformat()
    with test_db.connect() as conn:
        conn.execute(
            """
            INSERT INTO ai_pending_actions (
                action_id, conversation_id, user_id, team_id, action_type, summary,
                payload_json, status, idempotency_key, created_at, expires_at
            ) VALUES (?, ?, ?, ?, 'schedule_match', 'Expired Match', '{}', 'pending', ?, ?, ?)
            """,
            ("expired-act-1", conv_mgr, mgr.user_id, team_id, str(uuid.uuid4()), past_iso, past_iso),
        )
    with pytest.raises(ValidationDomainError):
        conf_svc.confirm_action("expired-act-1", current_user=mgr_fresh)
    assert ai_repo.get_pending_action("expired-act-1").status == PendingActionStatus.EXPIRED

    # 6. Permission change between proposal and confirmation blocks execution & marks failed
    coach_fresh = user_repo.get_by_id(coach.user_id)
    conv_coach = _create_conv(ai_repo, user_id=coach.user_id, team_id=team_id)
    ctx_coach = AgentExecutionContext.from_db(
        test_db, current_user=coach_fresh, team_id=team_id, conversation_id=conv_coach
    )
    ctx_coach.proposal_recorder = conf_svc.build_proposal_recorder(
        conversation_id=conv_coach, current_user=coach_fresh, team_id=team_id
    )
    with bind_execution_context(ctx_coach):
        coach_prop = propose_schedule_training(
            title="Fielding Session",
            training_type="fielding",
            venue="Practice Ground",
            start_time="2026-12-29T09:00:00Z",
            end_time="2026-12-29T11:00:00Z",
        )
    # Remove coach from team before confirmation
    hdr_admin = login_as(client, email=admin.email)
    assert (
        client.put(
            f"/api/v1/teams/{team_id}",
            json={"coach_user_ids": []},
            headers=hdr_admin,
        ).status_code
        == 200
    )
    with pytest.raises(AuthorizationError):
        conf_svc.confirm_action(coach_prop["action_id"], current_user=coach_fresh)
    assert ai_repo.get_pending_action(coach_prop["action_id"]).status == PendingActionStatus.FAILED
