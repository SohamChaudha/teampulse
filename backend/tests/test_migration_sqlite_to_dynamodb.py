"""Unit & integration tests for SQLite backup, DynamoDB migration, resume, and rollback."""

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sqlite3
import uuid

from botocore.exceptions import ClientError
import pytest

from app.core.config import Settings
from app.core.exceptions import ConflictError, ValidationDomainError
from app.core.security import hash_password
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
    TrainingPlanRecord,
    TrainingPlanScope,
    TrainingPlanStatus,
    TrainingSessionRecord,
    TrainingType,
    UserRecord,
    UserRole,
)
from app.repositories.factory import build_dynamo_bundle, build_sqlite_bundle
from app.repositories.sqlite_db import SqliteDatabase
from app.scripts.migrate_sqlite_to_dynamodb import run_migration_cli
from app.services.analytics_service import AnalyticsService
from app.services.migration_service import (
    DynamoMigrationLoader,
    DynamoMigrationTransformer,
    MigrationVerifier,
    SqliteBackupManager,
    SqliteSnapshotReader,
)
from tests.conftest import TEST_JWT_SECRET
from tests.conftest_dynamodb import InMemoryDynamoManager, InMemoryDynamoStore


def _iso(minutes_offset: int = 0) -> str:
    return (datetime.now(timezone.utc) + timedelta(minutes=minutes_offset)).isoformat()


def _seed_full_sqlite(db_path: Path) -> dict[str, str]:
    db = SqliteDatabase(db_path)
    db.initialize()
    bundle = build_sqlite_bundle(db)

    now = _iso()
    mgr_id = str(uuid.uuid4())
    coach_id = str(uuid.uuid4())
    p_user_id = str(uuid.uuid4())
    team_id = str(uuid.uuid4())
    p1_id = str(uuid.uuid4())
    p2_id = str(uuid.uuid4())
    match_id = str(uuid.uuid4())
    sess_id = str(uuid.uuid4())
    conv_id = str(uuid.uuid4())
    plan_id = str(uuid.uuid4())

    for uid, email, name, role in [
        (mgr_id, "Manager@TeamPulse.test", "Club Manager", UserRole.MANAGER),
        (coach_id, "coach@teampulse.test", "Head Coach", UserRole.COACH),
        (p_user_id, "batter@teampulse.test", "Opening Batter", UserRole.PLAYER),
    ]:
        bundle.user_repo.create_user(
            UserRecord(
                user_id=uid,
                email=email,
                full_name=name,
                password_hash=hash_password("StrongPass123!"),
                role=role,
                created_at=now,
                updated_at=now,
            )
        )

    now_epoch = int(datetime.now(timezone.utc).timestamp())
    # 1 active unexpired token, 1 revoked unexpired token, 1 expired token
    bundle.user_repo.save_refresh_session(
        RefreshSessionRecord(
            jti="rt-active",
            user_id=mgr_id,
            expires_at=now_epoch + 3600,
            revoked=False,
            created_at=now,
        )
    )
    bundle.user_repo.save_refresh_session(
        RefreshSessionRecord(
            jti="rt-revoked",
            user_id=mgr_id,
            expires_at=now_epoch + 3600,
            revoked=True,
            created_at=now,
        )
    )
    bundle.user_repo.save_refresh_session(
        RefreshSessionRecord(
            jti="rt-expired",
            user_id=mgr_id,
            expires_at=now_epoch - 60,
            revoked=False,
            created_at=now,
        )
    )

    bundle.team_repo.create_team(
        TeamRecord(
            team_id=team_id,
            name="Thunderbolts XI",
            club_or_academy="Sydney Academy",
            sport_type="cricket",
            age_group_or_division="Senior",
            manager_user_id=mgr_id,
            coach_user_ids=[coach_id],
            season="2026",
            created_at=now,
            updated_at=now,
        )
    )

    bundle.player_repo.create_player(
        PlayerRecord(
            player_id=p1_id,
            team_id=team_id,
            linked_user_id=p_user_id,
            full_name="Opening Batter",
            jersey_number=18,
            playing_role=PlayingRole.BATSMAN,
            status=PlayerStatus.ACTIVE,
            created_at=now,
            updated_at=now,
        )
    )
    bundle.user_repo.link_player_profile(p_user_id, player_id=p1_id, team_id=team_id)

    bundle.player_repo.create_player(
        PlayerRecord(
            player_id=p2_id,
            team_id=team_id,
            full_name="Archived Spinner",
            jersey_number=18,  # Valid because archived; must NOT emit duplicate JERSEY# lock
            playing_role=PlayingRole.BOWLER,
            status=PlayerStatus.INACTIVE,
            is_archived=True,
            archived_at=now,
            created_at=now,
            updated_at=now,
        )
    )

    bundle.match_repo.create_match_checked(
        MatchRecord(
            match_id=match_id,
            team_id=team_id,
            opponent_name="Harbour XI",
            format=MatchFormat.T20,
            venue="Sydney Ground",
            start_time="2026-12-20T10:00:00+00:00",
            end_time="2026-12-20T13:00:00+00:00",
            status=MatchStatus.COMPLETED,
            result_type=ResultType.WIN,
            team_score=172,
            team_wickets=4,
            team_balls=120,
            opponent_score=158,
            opponent_wickets=8,
            opponent_balls=120,
            created_at=now,
            updated_at=now,
        )
    )
    bundle.match_repo.replace_squad_checked(
        match_id,
        [MatchSquadRecord(match_id=match_id, player_id=p1_id, is_playing_xi=True, created_at=now)],
        start_time="2026-12-20T10:00:00+00:00",
        end_time="2026-12-20T13:00:00+00:00",
    )
    bundle.performance_repo.upsert_performance(
        MatchPerformanceRecord(
            performance_id="perf-1",
            match_id=match_id,
            player_id=p1_id,
            team_id=team_id,
            batting_status=BattingStatus.BATTED,
            runs_scored=76,
            balls_faced=48,
            fours=8,
            sixes=2,
            dismissal_status=DismissalStatus.CAUGHT,
            bowling_status=BowlingStatus.DID_NOT_BOWL,
            catches=1,
            created_at=now,
            updated_at=now,
        )
    )

    bundle.training_repo.create_session_checked(
        TrainingSessionRecord(
            session_id=sess_id,
            team_id=team_id,
            title="Powerplay Net Drills",
            training_type=TrainingType.BATTING,
            coach_user_id=coach_id,
            venue="Indoor Nets",
            start_time="2026-12-21T08:00:00+00:00",
            end_time="2026-12-21T09:30:00+00:00",
            status=SessionStatus.COMPLETED,
            created_at=now,
            updated_at=now,
        ),
        participant_player_ids=[p1_id],
    )
    with db.connect(immediate=True) as conn:
        conn.execute(
            "UPDATE training_attendance SET status = ? WHERE session_id = ? AND player_id = ?",
            (AttendanceStatus.PRESENT.value, sess_id, p1_id),
        )

    bundle.ai_repo.create_conversation(
        AiConversationRecord(
            conversation_id=conv_id,
            user_id=coach_id,
            team_id=team_id,
            title="Coaching Strategy",
            created_at=now,
            updated_at=now,
            expires_at=_iso(180),
        )
    )
    bundle.ai_repo.add_message(
        AiMessageRecord(
            message_id="msg-1",
            conversation_id=conv_id,
            role="user",
            content="Analyze batter form",
            created_at=now,
        )
    )
    # 1 confirmed, 1 stale executing (must coerce to expired), 1 valid future pending
    bundle.ai_repo.create_pending_action(
        AiPendingActionRecord(
            action_id="act-confirmed",
            conversation_id=conv_id,
            user_id=coach_id,
            team_id=team_id,
            action_type="schedule_training",
            summary="Done",
            payload={"title": "Done"},
            status=PendingActionStatus.CONFIRMED,
            idempotency_key="idemp-confirmed",
            created_at=now,
            expires_at=_iso(15),
            resolved_at=now,
            result={"session_id": sess_id},
        )
    )
    bundle.ai_repo.create_pending_action(
        AiPendingActionRecord(
            action_id="act-executing",
            conversation_id=conv_id,
            user_id=coach_id,
            team_id=team_id,
            action_type="schedule_training",
            summary="Interrupted",
            payload={"title": "Interrupted"},
            status=PendingActionStatus.EXECUTING,
            idempotency_key="idemp-exec",
            created_at=now,
            expires_at=_iso(15),
        )
    )
    bundle.ai_repo.create_pending_action(
        AiPendingActionRecord(
            action_id="act-pending-ok",
            conversation_id=conv_id,
            user_id=coach_id,
            team_id=team_id,
            action_type="schedule_training",
            summary="Future pending",
            payload={"title": "Future"},
            status=PendingActionStatus.PENDING,
            idempotency_key="idemp-pend",
            created_at=now,
            expires_at=_iso(15),
        )
    )

    bundle.training_plan_repo.create(
        TrainingPlanRecord(
            plan_id=plan_id,
            team_id=team_id,
            target_type="player",
            player_id=p1_id,
            title="Middle Overs Rotation",
            plan_scope=TrainingPlanScope.WEEKLY,
            duration_days=7,
            objectives="Improve strike rotation",
            created_by=coach_id,
            status=TrainingPlanStatus.ACTIVE,
            approved_by=coach_id,
            approved_at=now,
            created_at=now,
            updated_at=now,
        )
    )
    bundle.training_plan_repo.link_session(plan_id, sess_id, activity_index=0, created_at=now)

    return {
        "mgr_id": mgr_id,
        "coach_id": coach_id,
        "p_user_id": p_user_id,
        "team_id": team_id,
        "p1_id": p1_id,
        "p2_id": p2_id,
        "match_id": match_id,
        "sess_id": sess_id,
        "conv_id": conv_id,
        "plan_id": plan_id,
    }


def test_backup_dry_run_execute_idempotent_verify_and_analytics_parity(tmp_path: Path) -> None:
    db_path = tmp_path / "source.db"
    ids = _seed_full_sqlite(db_path)

    store = InMemoryDynamoStore()
    mgr = InMemoryDynamoManager(store)
    settings = Settings(
        _env_file=None,
        jwt_secret_key=TEST_JWT_SECRET,
        local_db_path=str(db_path),
    )

    # 1. Dry-run writes 0 items to DynamoDB
    dry = run_migration_cli(
        sqlite_path=db_path,
        execute=False,
        resume=False,
        skip_verify_aws=True,
        backup_dir=tmp_path / "backups",
        checkpoint_path=tmp_path / "backups" / "ckpt.json",
        settings=settings,
        manager=mgr,
    )
    assert dry["mode"] == "dry_run"
    assert dry["execution"]["written_new_items"] == 0
    assert all(len(bucket) == 0 for bucket in store.tables.values())
    assert dry["execution"]["policy_adjustments"]["refresh_tokens_expired_skipped"] == 1
    assert dry["execution"]["policy_adjustments"]["ai_actions_coerced_expired"] == 1

    # 2. Execute creates verified SQLite backup + writes & verifies everything cleanly
    res = run_migration_cli(
        sqlite_path=db_path,
        execute=True,
        resume=False,
        skip_verify_aws=True,
        backup_dir=tmp_path / "backups",
        checkpoint_path=tmp_path / "backups" / "ckpt.json",
        settings=settings,
        manager=mgr,
    )
    assert res["mode"] == "execute"
    assert res["backup"]["integrity_check"] == "ok"
    assert Path(res["backup"]["backup_path"]).exists()
    assert res["verification"]["passed"] is True
    assert res["verification"]["discrepancies"] == []

    # 3. Verify token & action policies strictly
    d_bundle = build_dynamo_bundle(mgr)
    assert d_bundle.user_repo.get_refresh_session("rt-active").revoked is False  # type: ignore[union-attr]
    assert d_bundle.user_repo.get_refresh_session("rt-revoked").revoked is True  # type: ignore[union-attr]
    assert d_bundle.user_repo.get_refresh_session("rt-expired") is None
    assert d_bundle.ai_repo.get_pending_action("act-executing").status == PendingActionStatus.EXPIRED  # type: ignore[union-attr]
    assert d_bundle.ai_repo.get_pending_action("act-pending-ok").status == PendingActionStatus.PENDING  # type: ignore[union-attr]

    # Confirmed AI action's IDEMP# lock blocks replay
    claim_status, _ = d_bundle.ai_repo.claim_pending_action_for_execution(
        "act-confirmed", user_id=ids["coach_id"], now_iso=_iso()
    )
    assert claim_status == "already_confirmed"

    # 4. AnalyticsService parity between SQLite and migrated DynamoDB
    s_bundle = build_sqlite_bundle(SqliteDatabase(db_path))
    mgr_user = s_bundle.user_repo.get_by_id(ids["mgr_id"])
    assert mgr_user is not None
    s_stats = AnalyticsService(
        perf_repo=s_bundle.performance_repo,
        match_repo=s_bundle.match_repo,
        player_repo=s_bundle.player_repo,
        team_repo=s_bundle.team_repo,
        training_repo=s_bundle.training_repo,
    ).get_player_analytics(ids["p1_id"], current_user=mgr_user)
    d_stats = AnalyticsService(
        perf_repo=d_bundle.performance_repo,
        match_repo=d_bundle.match_repo,
        player_repo=d_bundle.player_repo,
        team_repo=d_bundle.team_repo,
        training_repo=d_bundle.training_repo,
    ).get_player_analytics(ids["p1_id"], current_user=mgr_user)
    assert s_stats.batting == d_stats.batting
    assert s_stats.attendance == d_stats.attendance

    # 5. Idempotent second run writes 0 new items and skips cleanly
    res2 = run_migration_cli(
        sqlite_path=db_path,
        execute=True,
        resume=False,
        skip_verify_aws=True,
        backup_dir=tmp_path / "backups",
        checkpoint_path=tmp_path / "backups" / "ckpt.json",
        settings=settings,
        manager=mgr,
    )
    assert res2["execution"]["written_new_items"] == 0
    assert res2["execution"]["skipped_existing_idempotent"] == res["execution"]["total_planned_items"]


def test_interrupted_migration_resume_and_selective_rollback(tmp_path: Path) -> None:
    db_path = tmp_path / "resume.db"
    _seed_full_sqlite(db_path)
    snap = SqliteSnapshotReader.read_and_validate(db_path)
    plan = DynamoMigrationTransformer.build_plan(snap)

    store = InMemoryDynamoStore()
    mgr = InMemoryDynamoManager(store)
    loader = DynamoMigrationLoader(mgr)
    ckpt = tmp_path / "ckpt.json"

    # Inject transient network/service fault partway through (`training_plans`)
    store.inject_error_on_table["teampulse_training_plans"] = ClientError(
        {"Error": {"Code": "InternalServerError", "Message": "Simulated outage"}},
        "PutItem",
    )
    with pytest.raises(Exception):
        loader.execute(plan, dry_run=False, checkpoint_path=ckpt, resume=False)

    ckpt_data = json.loads(ckpt.read_text(encoding="utf-8"))
    assert ckpt_data["status"] == "in_progress"
    assert len(ckpt_data["created_entries"]) > 0

    # Place an unrelated record in DynamoDB that MUST NOT be deleted by rollback
    unrelated = {
        "pk": "USER#unrelated",
        "sk": "META",
        "user_id": "unrelated",
        "email": "unrelated@example.com",
        "full_name": "Unrelated",
        "password_hash": "h",
        "role": "player",
    }
    mgr.table("users").put_item(Item=unrelated)

    # Clear fault and resume to completion
    store.inject_error_on_table.clear()
    resumed = loader.execute(plan, dry_run=False, checkpoint_path=ckpt, resume=True)
    assert resumed.written_new_items == 1  # only the remaining training_plan item
    assert MigrationVerifier(mgr).verify(snap, plan).passed is True

    # Selective rollback removes ONLY migrated entries and leaves unrelated record intact
    removed = loader.rollback_from_checkpoint(ckpt)
    assert removed == len(plan.items)
    assert mgr.table("users").get_item(Key={"pk": "USER#unrelated", "sk": "META"}).get("Item") is not None


def test_migration_rejects_corrupt_duplicate_and_nonmatching_target_conflict(tmp_path: Path) -> None:
    db_path = tmp_path / "bad.db"
    ids = _seed_full_sqlite(db_path)

    # Inject case-insensitive duplicate email bypassing SQLite binary UNIQUE
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO users (user_id, email, full_name, password_hash, role, player_id, is_active, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, NULL, 1, ?, ?)
            """,
            ("dup-u", "manager@teampulse.test", "Dup", "h", "player", _iso(), _iso()),
        )
    with pytest.raises(ValidationDomainError, match="Duplicate"):
        SqliteSnapshotReader.read_and_validate(db_path)

    # Clean DB conflicts safely if target DynamoDB already holds non-matching record
    clean_path = tmp_path / "clean.db"
    ids2 = _seed_full_sqlite(clean_path)
    snap2 = SqliteSnapshotReader.read_and_validate(clean_path)
    plan2 = DynamoMigrationTransformer.build_plan(snap2)

    store = InMemoryDynamoStore()
    mgr = InMemoryDynamoManager(store)
    mgr.table("users").put_item(
        Item={
            "pk": f"USER#{ids2['mgr_id']}",
            "sk": "META",
            "user_id": ids2["mgr_id"],
            "email": "someone_else@example.com",
        }
    )
    with pytest.raises(ConflictError, match="non-matching"):
        DynamoMigrationLoader(mgr).execute(plan2, dry_run=False)
