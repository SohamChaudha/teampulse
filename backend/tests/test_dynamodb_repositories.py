"""Comprehensive unit tests for all 8 DynamoDB repositories, sagas, locks, and utils."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any
import uuid

from boto3.dynamodb.conditions import Key
import pytest

from app.core.exceptions import ConflictError
from app.models.domain import (
    AiConversationRecord,
    AiMessageRecord,
    AiPendingActionRecord,
    AttendanceStatus,
    BattingStatus,
    BowlingStatus,
    DismissalStatus,
    MatchFormat,
    MatchPerformanceRecord,
    MatchRecord,
    MatchSquadRecord,
    MatchStatus,
    PendingActionStatus,
    PlayerRecord,
    PlayerStatus,
    PlayingRole,
    RefreshSessionRecord,
    ResultType,
    SessionStatus,
    TeamRecord,
    TrainingAttendanceRecord,
    TrainingPlanRecord,
    TrainingPlanScope,
    TrainingPlanStatus,
    TrainingSessionRecord,
    TrainingType,
    UserRecord,
    UserRole,
)
from app.repositories.dynamodb_utils import (
    batch_get_all,
    from_dynamo_value,
    query_all,
    to_dynamo_item,
)
from app.repositories.factory import build_dynamo_bundle
from tests.conftest_dynamodb import InMemoryDynamoManager, InMemoryDynamoStore


def _now_iso(offset_minutes: int = 0) -> str:
    return (datetime.now(timezone.utc) + timedelta(minutes=offset_minutes)).isoformat()


def _make_bundle() -> tuple[InMemoryDynamoManager, InMemoryDynamoStore, Any]:
    store = InMemoryDynamoStore()
    mgr = InMemoryDynamoManager(store)
    return mgr, store, build_dynamo_bundle(mgr)


def test_dynamo_utils_decimal_sparse_pagination_and_unprocessed_retry() -> None:
    mgr, store, bundle = _make_bundle()

    raw = to_dynamo_item({"pk": "X", "sk": "Y", "empty": None, "ratio": 1.25, "nested": [{"v": 2.5, "n": None}]})
    assert "empty" not in raw
    assert isinstance(raw["ratio"], Decimal)
    decoded = from_dynamo_value(raw)
    assert decoded["ratio"] == 1.25
    assert decoded["nested"] == [{"v": 2.5}]

    # Seed 5 users and force page_size=2 to test LastEvaluatedKey loop
    for idx in range(5):
        bundle.user_repo.create_user(
            UserRecord(
                user_id=f"u-{idx}",
                email=f"User{idx}@Example.com",
                full_name=f"User {idx}",
                password_hash="hash",
                role=UserRole.PLAYER,
                created_at=_now_iso(idx),
                updated_at=_now_iso(idx),
            )
        )
    store.default_query_page_size = 2
    listed = bundle.user_repo.list_users()
    assert len(listed) == 5

    # Verify batch_get_all retries UnprocessedKeys cleanly
    store.inject_unprocessed_keys_once = 2
    keys = [{"pk": f"USER#u-{idx}", "sk": "META"} for idx in range(5)]
    fetched = batch_get_all(mgr, "users", keys, consistent_read=True)
    assert len(fetched) == 5


def test_dynamo_user_uniqueness_token_version_and_session_revocation() -> None:
    _, _, bundle = _make_bundle()
    u1 = UserRecord(
        user_id="user-1",
        email="Coach@Example.com",
        full_name="Head Coach",
        password_hash="hash1",
        role=UserRole.COACH,
        created_at=_now_iso(),
        updated_at=_now_iso(),
    )
    bundle.user_repo.create_user(u1)

    with pytest.raises(ConflictError):
        bundle.user_repo.create_user(
            UserRecord(
                user_id="user-2",
                email="  coach@example.com ",
                full_name="Duplicate",
                password_hash="hash2",
                role=UserRole.PLAYER,
                created_at=_now_iso(),
                updated_at=_now_iso(),
            )
        )

    assert bundle.user_repo.get_by_email("COACH@example.com") is not None

    # Save refresh session with token_version=1, then change role -> token_version becomes 2
    bundle.user_repo.save_refresh_session(
        RefreshSessionRecord(
            jti="jti-1",
            user_id="user-1",
            expires_at=int((datetime.now(timezone.utc) + timedelta(days=7)).timestamp()),
            token_version=1,
            created_at=_now_iso(),
        )
    )
    assert bundle.user_repo.get_refresh_session("jti-1") is not None
    promoted = bundle.user_repo.update_role_and_status("user-1", role="manager", is_active=True)
    assert promoted is not None and promoted.token_version == 2
    revoked_via_bump = bundle.user_repo.get_refresh_session("jti-1")
    assert revoked_via_bump is not None and revoked_via_bump.revoked is True

    # New session at token_version=2 works until revoke_all_user_refresh_sessions
    bundle.user_repo.save_refresh_session(
        RefreshSessionRecord(
            jti="jti-2",
            user_id="user-1",
            expires_at=int((datetime.now(timezone.utc) + timedelta(days=7)).timestamp()),
            token_version=2,
            created_at=_now_iso(),
        )
    )
    bundle.user_repo.revoke_all_user_refresh_sessions("user-1")
    assert bundle.user_repo.get_refresh_session("jti-2").revoked is True  # type: ignore[union-attr]


def test_dynamo_team_membership_and_player_jersey_userlink_archival() -> None:
    _, _, bundle = _make_bundle()
    for uid, role in [("mgr-1", UserRole.MANAGER), ("coach-1", UserRole.COACH), ("usr-p1", UserRole.PLAYER)]:
        bundle.user_repo.create_user(
            UserRecord(
                user_id=uid,
                email=f"{uid}@tp.test",
                full_name=uid,
                password_hash="h",
                role=role,
                created_at=_now_iso(),
                updated_at=_now_iso(),
            )
        )

    team = TeamRecord(
        team_id="team-1",
        name="Strikers",
        club_or_academy="City Club",
        sport_type="cricket",
        age_group_or_division="U19",
        manager_user_id="mgr-1",
        coach_user_ids=["coach-1"],
        season="2026",
        created_at=_now_iso(),
        updated_at=_now_iso(),
    )
    bundle.team_repo.create_team(team)
    assert len(bundle.team_repo.list_for_user("coach-1")) == 1
    assert bundle.team_repo.is_user_team_member("team-1", "coach-1") is True

    p1 = PlayerRecord(
        player_id="pl-1",
        team_id="team-1",
        linked_user_id="usr-p1",
        full_name="Virat Test",
        jersey_number=18,
        playing_role=PlayingRole.BATSMAN,
        status=PlayerStatus.ACTIVE,
        created_at=_now_iso(),
        updated_at=_now_iso(),
    )
    bundle.player_repo.create_player(p1)
    bundle.user_repo.link_player_profile("usr-p1", player_id="pl-1", team_id="team-1")

    # Duplicate active jersey #18 fails
    with pytest.raises(ConflictError):
        bundle.player_repo.create_player(
            PlayerRecord(
                player_id="pl-dup-j",
                team_id="team-1",
                full_name="Other",
                jersey_number=18,
                playing_role=PlayingRole.BOWLER,
                created_at=_now_iso(),
                updated_at=_now_iso(),
            )
        )

    # Duplicate user link to another player fails via USERLINK# sentinel
    with pytest.raises(ConflictError):
        bundle.user_repo.link_player_profile("usr-p1", player_id="pl-other", team_id="team-1")

    # Archiving releases jersey 18, and unlinking releases USERLINK#
    archived = bundle.player_repo.archive_player("pl-1", archived_at=_now_iso())
    assert archived is not None and archived.is_archived is True
    bundle.user_repo.unlink_player_profile("usr-p1", team_id="team-1")

    p2 = bundle.player_repo.create_player(
        PlayerRecord(
            player_id="pl-2",
            team_id="team-1",
            linked_user_id="usr-p1",
            full_name="Reused Jersey",
            jersey_number=18,
            playing_role=PlayingRole.ALL_ROUNDER,
            created_at=_now_iso(),
            updated_at=_now_iso(),
        )
    )
    bundle.user_repo.link_player_profile("usr-p1", player_id="pl-2", team_id="team-1")
    assert p2.jersey_number == 18


def test_dynamo_match_conflicts_adjacent_windows_and_performance_denorm_sync() -> None:
    _, _, bundle = _make_bundle()
    m1 = MatchRecord(
        match_id="m-1",
        team_id="team-1",
        opponent_name="Rivals",
        format=MatchFormat.T20,
        venue="Sydney Oval",
        start_time="2026-12-20T10:00:00+00:00",
        end_time="2026-12-20T13:00:00+00:00",
        status=MatchStatus.SCHEDULED,
        created_at=_now_iso(),
        updated_at=_now_iso(),
    )
    bundle.match_repo.create_match_checked(m1)

    # Overlapping venue blocked even for different team
    with pytest.raises(ConflictError):
        bundle.match_repo.create_match_checked(
            MatchRecord(
                match_id="m-overlap",
                team_id="team-2",
                opponent_name="Bears",
                format=MatchFormat.T20,
                venue="  sydney   oval ",
                start_time="2026-12-20T12:00:00+00:00",
                end_time="2026-12-20T15:00:00+00:00",
                status=MatchStatus.SCHEDULED,
                created_at=_now_iso(),
                updated_at=_now_iso(),
            )
        )

    # Adjacent boundary allowed (end == next_start)
    m2 = MatchRecord(
        match_id="m-adj",
        team_id="team-1",
        opponent_name="Lions",
        format=MatchFormat.T20,
        venue="Sydney Oval",
        start_time="2026-12-20T13:00:00+00:00",
        end_time="2026-12-20T16:00:00+00:00",
        status=MatchStatus.SCHEDULED,
        created_at=_now_iso(),
        updated_at=_now_iso(),
    )
    bundle.match_repo.create_match_checked(m2)

    # Performance created before completion then synced on match completion
    bundle.player_repo.create_player(
        PlayerRecord(
            player_id="pl-1",
            team_id="team-1",
            full_name="Open Bat",
            playing_role=PlayingRole.BATSMAN,
            created_at=_now_iso(),
            updated_at=_now_iso(),
        )
    )
    bundle.match_repo.replace_squad_checked(
        "m-1",
        [MatchSquadRecord(match_id="m-1", player_id="pl-1", is_playing_xi=True, created_at=_now_iso())],
        start_time=m1.start_time,
        end_time=m1.end_time,
    )
    bundle.performance_repo.upsert_performance(
        MatchPerformanceRecord(
            performance_id="perf-1",
            match_id="m-1",
            player_id="pl-1",
            team_id="team-1",
            batting_status=BattingStatus.BATTED,
            runs_scored=55,
            balls_faced=34,
            fours=6,
            sixes=2,
            dismissal_status=DismissalStatus.CAUGHT,
            bowling_status=BowlingStatus.DID_NOT_BOWL,
            created_at=_now_iso(),
            updated_at=_now_iso(),
        )
    )
    assert bundle.performance_repo.list_eligible_for_player("pl-1") == []

    bundle.match_repo.update_match(
        "m-1",
        {
            "status": MatchStatus.COMPLETED,
            "result_type": ResultType.WIN,
            "team_score": 180,
            "team_wickets": 5,
            "team_balls": 120,
            "opponent_score": 165,
            "opponent_wickets": 8,
            "opponent_balls": 120,
        },
    )
    eligible = bundle.performance_repo.list_eligible_for_player("pl-1")
    assert len(eligible) == 1
    assert eligible[0]["runs_scored"] == 55
    assert eligible[0]["match_status"] == "completed"


def test_dynamo_training_large_saga_and_compensating_rollback() -> None:
    _, store, bundle = _make_bundle()

    # 30 participants exceeds single-txn 20 limit -> Two-Phase Reservation Saga
    large_roster = [f"pl-{i:02d}" for i in range(30)]
    s1 = TrainingSessionRecord(
        session_id="sess-big",
        team_id="team-1",
        title="Full Squad Conditioning",
        training_type=TrainingType.FITNESS,
        venue="Oval A",
        start_time="2026-12-21T08:00:00+00:00",
        end_time="2026-12-21T10:00:00+00:00",
        created_at=_now_iso(),
        updated_at=_now_iso(),
    )
    bundle.training_repo.create_session_checked(s1, participant_player_ids=large_roster)
    assert len(bundle.training_repo.get_scheduled_player_ids("sess-big")) == 30

    # Schedule conflicting session on team-2 overlapping ONLY pl-27 (in batch 2 of >25 saga!)
    s_conflict_holder = TrainingSessionRecord(
        session_id="sess-p27",
        team_id="team-2",
        title="Private Drills",
        training_type=TrainingType.BATTING,
        venue="Net 4",
        start_time="2026-12-22T08:00:00+00:00",
        end_time="2026-12-22T10:00:00+00:00",
        created_at=_now_iso(),
        updated_at=_now_iso(),
    )
    bundle.training_repo.create_session_checked(
        s_conflict_holder, participant_player_ids=["pl-27"]
    )

    s_fail = TrainingSessionRecord(
        session_id="sess-should-rollback",
        team_id="team-3",
        title="Failing Saga",
        training_type=TrainingType.BOWLING,
        venue="Oval B",
        start_time="2026-12-22T08:30:00+00:00",
        end_time="2026-12-22T09:30:00+00:00",
        created_at=_now_iso(),
        updated_at=_now_iso(),
    )
    with pytest.raises(ConflictError):
        bundle.training_repo.create_session_checked(s_fail, participant_player_ids=large_roster)

    # Confirm zero leftover artifacts for failed saga
    assert bundle.training_repo.get_by_id("sess-should-rollback") is None
    assert bundle.training_repo.get_scheduled_player_ids("sess-should-rollback") == []
    assert store.tables["teampulse_schedules"].get(("TEAM#team-3", "EVT#2026-12-22T08:30:00+00:00#training#sess-should-rollback")) is None


def test_dynamo_concurrent_booking_prevents_double_slot() -> None:
    _, _, bundle = _make_bundle()

    def _book(idx: int) -> str:
        try:
            bundle.match_repo.create_match_checked(
                MatchRecord(
                    match_id=f"race-{idx}",
                    team_id="team-race",
                    opponent_name=f"Opp {idx}",
                    format=MatchFormat.T20,
                    venue="Main Ground",
                    start_time="2026-12-25T10:00:00+00:00",
                    end_time="2026-12-25T13:00:00+00:00",
                    created_at=_now_iso(),
                    updated_at=_now_iso(),
                )
            )
            return "ok"
        except ConflictError:
            return "conflict"

    with ThreadPoolExecutor(max_workers=4) as pool:
        outcomes = list(pool.map(_book, range(4)))

    assert outcomes.count("ok") == 1
    assert outcomes.count("conflict") == 3


def test_dynamo_ai_idempotency_action_lock_and_soft_delete() -> None:
    mgr, _, bundle = _make_bundle()
    conv = AiConversationRecord(
        conversation_id="conv-1",
        user_id="user-1",
        team_id="team-1",
        title="Schedule Chat",
        timezone="UTC",
        created_at=_now_iso(),
        updated_at=_now_iso(),
        expires_at=_now_iso(120),
    )
    bundle.ai_repo.create_conversation(conv)

    # Action with linked message ensures linked_action_id does not collide in action-id-index
    act = AiPendingActionRecord(
        action_id="act-1",
        conversation_id="conv-1",
        user_id="user-1",
        team_id="team-1",
        action_type="schedule_match",
        summary="Schedule T20 vs Eagles",
        payload={"opponent_name": "Eagles"},
        status=PendingActionStatus.PENDING,
        idempotency_key=str(uuid.uuid4()),
        created_at=_now_iso(),
        expires_at=_now_iso(15),
    )
    bundle.ai_repo.create_pending_action(act)
    bundle.ai_repo.add_message(
        AiMessageRecord(
            message_id="msg-1",
            conversation_id="conv-1",
            role="assistant",
            content="Please confirm",
            action_id="act-1",
            created_at=_now_iso(),
        )
    )

    assert len(query_all(mgr.table("ai_conversations"), IndexName="action-id-index", KeyConditionExpression=Key("action_id").eq("act-1"))) == 1
    assert bundle.ai_repo.get_pending_action("act-1") is not None

    # Concurrent claim: only one wins
    s1, _ = bundle.ai_repo.claim_pending_action_for_execution(
        "act-1", user_id="user-1", now_iso=_now_iso()
    )
    s2, rec2 = bundle.ai_repo.claim_pending_action_for_execution(
        "act-1", user_id="user-1", now_iso=_now_iso()
    )
    assert s1 == "claimed"
    assert s2 == "already_executing"
    assert rec2 is not None and rec2.status == PendingActionStatus.EXECUTING

    # Second pending action expired by soft_delete_conversation
    act2 = AiPendingActionRecord(
        action_id="act-2",
        conversation_id="conv-1",
        user_id="user-1",
        team_id="team-1",
        action_type="schedule_training",
        summary="Net practice",
        payload={},
        status=PendingActionStatus.PENDING,
        idempotency_key=str(uuid.uuid4()),
        created_at=_now_iso(),
        expires_at=_now_iso(15),
    )
    bundle.ai_repo.create_pending_action(act2)
    assert bundle.ai_repo.soft_delete_conversation("conv-1", now_iso=_now_iso()) is True
    assert bundle.ai_repo.get_conversation("conv-1") is None
    assert bundle.ai_repo.get_pending_action("act-2").status == PendingActionStatus.EXPIRED  # type: ignore[union-attr]


def test_dynamo_training_plan_atomic_scheduling_and_live_status_links() -> None:
    _, _, bundle = _make_bundle()
    plan = TrainingPlanRecord(
        plan_id="plan-1",
        team_id="team-1",
        target_type="player",
        player_id="pl-1",
        title="Death Bowling Plan",
        plan_scope=TrainingPlanScope.SINGLE_SESSION,
        duration_days=7,
        objectives="Improve yorker accuracy",
        created_by="coach-1",
        status=TrainingPlanStatus.APPROVED,
        approved_by="coach-1",
        approved_at=_now_iso(),
        created_at=_now_iso(),
        updated_at=_now_iso(),
    )
    bundle.training_plan_repo.create(plan)

    sess = TrainingSessionRecord(
        session_id="sess-from-plan",
        team_id="team-1",
        title="Yorker Target Session",
        training_type=TrainingType.BOWLING,
        venue="Practice Strip 2",
        start_time="2026-12-26T09:00:00+00:00",
        end_time="2026-12-26T10:30:00+00:00",
        created_at=_now_iso(),
        updated_at=_now_iso(),
    )
    updated_plan, created_sess = bundle.training_plan_repo.schedule_session_checked(
        "plan-1", sess, activity_index=0, participant_player_ids=["pl-1"]
    )
    assert updated_plan.status == TrainingPlanStatus.ACTIVE
    assert updated_plan.linked_session_ids == ["sess-from-plan"]
    assert created_sess.session_id == "sess-from-plan"

    # Completing the session reflects in live list_linked_session_links without duplicating data
    bundle.training_repo.update_session("sess-from-plan", {"status": SessionStatus.COMPLETED})
    links = bundle.training_plan_repo.list_linked_session_links("plan-1")
    assert len(links) == 1
    assert links[0]["session_status"] == "completed"
