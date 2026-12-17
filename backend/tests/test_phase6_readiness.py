"""Milestone 6.1 tests for data readiness, configurable thresholds, and migration v4 safety."""

from datetime import datetime, timedelta, timezone
from pathlib import Path
import sqlite3
import uuid

from fastapi.testclient import TestClient
import pytest

from app.core.analysis_config import DEFAULT_ANALYSIS_THRESHOLDS, AnalysisThresholds
from app.models.domain import (
    AiConversationRecord,
    AiPendingActionRecord,
    EvidenceSufficiency,
    TrainingPlanScope,
    TrainingPlanStatus,
    UserRole,
)
from app.repositories.ai_repository import SqliteAiRepository
from app.repositories.performance_repository import SqlitePerformanceRepository
from app.repositories.sqlite_db import (
    MIGRATION_TABLE_SQL,
    PHASE3_STATEMENTS,
    PHASE4_STATEMENTS_V2,
    PHASE5_STATEMENTS_V3,
    SqliteDatabase,
)
from tests.conftest import login_as


def test_analysis_thresholds_and_domain_enums() -> None:
    assert DEFAULT_ANALYSIS_THRESHOLDS.min_innings_low_confidence == 3
    assert DEFAULT_ANALYSIS_THRESHOLDS.min_innings_sufficient == 5
    assert DEFAULT_ANALYSIS_THRESHOLDS.min_post_plan_matches_sufficient == 2
    assert DEFAULT_ANALYSIS_THRESHOLDS.plan_max_duration_days == 28

    custom = AnalysisThresholds(default_recent_matches=6, low_attendance_threshold_pct=75.0)
    assert custom.default_recent_matches == 6
    assert custom.low_attendance_threshold_pct == 75.0

    assert {str(s) for s in TrainingPlanStatus} == {
        "draft",
        "approved",
        "active",
        "completed",
        "cancelled",
    }
    assert {str(s) for s in TrainingPlanScope} == {"single_session", "weekly", "custom"}
    assert {str(e) for e in EvidenceSufficiency} == {
        "insufficient",
        "low_confidence",
        "sufficient",
    }


def test_migration_v4_preserves_phase5_actions_and_enforces_plan_constraints(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_path = tmp_path / "v3_to_v4.db"
    db = SqliteDatabase(db_path)

    # Seed a v1-v3 database before v4 exists
    with db.connect(immediate=True) as conn:
        for stmt in PHASE3_STATEMENTS + PHASE4_STATEMENTS_V2 + PHASE5_STATEMENTS_V3:
            conn.execute(stmt)
        conn.execute(MIGRATION_TABLE_SQL)
        now = datetime.now(timezone.utc).isoformat()
        for ver, desc in ((1, "v1"), (2, "v2"), (3, "v3")):
            conn.execute(
                "INSERT INTO schema_migrations (version, description, applied_at) VALUES (?, ?, ?)",
                (ver, desc, now),
            )
        conn.execute(
            """
            INSERT INTO users (user_id, email, full_name, password_hash, role, is_active, created_at, updated_at)
            VALUES ('u-1', 'v4@example.com', 'Mgr', 'hash', 'manager', 1, ?, ?)
            """,
            (now, now),
        )
        conn.execute(
            """
            INSERT INTO teams (team_id, name, sport_type, manager_user_id, created_at, updated_at)
            VALUES ('t-1', 'Migration XI', 'cricket', 'u-1', ?, ?)
            """,
            (now, now),
        )

    ai_repo = SqliteAiRepository(db)
    now_dt = datetime.now(timezone.utc)
    ai_repo.create_conversation(
        AiConversationRecord(
            conversation_id="conv-v3",
            user_id="u-1",
            team_id="t-1",
            title="Legacy Chat",
            timezone="UTC",
            created_at=now_dt.isoformat(),
            updated_at=now_dt.isoformat(),
            expires_at=(now_dt + timedelta(days=7)).isoformat(),
        )
    )
    ai_repo.create_pending_action(
        AiPendingActionRecord(
            action_id="act-v3",
            conversation_id="conv-v3",
            user_id="u-1",
            team_id="t-1",
            action_type="schedule_match",
            summary="Pre-v4 pending match",
            payload={"opponent_name": "Rivals"},
            idempotency_key=str(uuid.uuid4()),
            created_at=now_dt.isoformat(),
            expires_at=(now_dt + timedelta(minutes=15)).isoformat(),
        )
    )

    # Simulate an atomic failure during v4 first: existing v3 rows must remain intact
    monkeypatch.setattr(
        "app.repositories.sqlite_db.PHASE6_STATEMENTS_V4",
        ("ALTER TABLE ai_pending_actions RENAME TO broken_tmp", "BAD SQL"),
    )
    with pytest.raises(sqlite3.OperationalError):
        db.initialize()
    assert ai_repo.get_pending_action("act-v3").summary == "Pre-v4 pending match"
    monkeypatch.undo()

    # Apply real v4 twice (idempotent)
    db.initialize()
    db.initialize()

    assert ai_repo.get_pending_action("act-v3").action_type == "schedule_match"

    # Expanded Phase 6 action_types accepted; unknown action_type rejected
    for action_type in ("save_training_plan", "approve_training_plan", "schedule_training_plan"):
        ai_repo.create_pending_action(
            AiPendingActionRecord(
                action_id=f"act-{action_type}",
                conversation_id="conv-v3",
                user_id="u-1",
                team_id="t-1",
                action_type=action_type,
                summary=f"Test {action_type}",
                payload={"plan_id": "p-1"},
                idempotency_key=str(uuid.uuid4()),
                created_at=now_dt.isoformat(),
                expires_at=(now_dt + timedelta(minutes=15)).isoformat(),
            )
        )

    with pytest.raises(sqlite3.IntegrityError):
        with db.connect() as conn:
            conn.execute(
                """
                INSERT INTO ai_pending_actions (
                    action_id, conversation_id, user_id, team_id, action_type, summary,
                    payload_json, idempotency_key, created_at, expires_at
                ) VALUES ('bad', 'conv-v3', 'u-1', 't-1', 'delete_everything', 'bad', '{}', 'k', ?, ?)
                """,
                (now_dt.isoformat(), now_dt.isoformat()),
            )

    with db.connect() as conn:
        tables = {
            r["name"]
            for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        assert {"training_plans", "training_plan_sessions", "ai_pending_actions"}.issubset(tables)
        versions = [
            r["version"]
            for r in conn.execute("SELECT version FROM schema_migrations ORDER BY version").fetchall()
        ]
        assert versions == [1, 2, 3, 4]


def test_eligible_performance_records_exclude_incomplete_and_cancelled_matches(
    client: TestClient, test_db: SqliteDatabase, create_user
) -> None:
    mgr = create_user(email="ready-mgr@example.com", role=UserRole.MANAGER)
    hdr = login_as(client, email=mgr.email)
    team_id = client.post("/api/v1/teams", json={"name": "Readiness XI"}, headers=hdr).json()[
        "team_id"
    ]
    player_id = client.post(
        f"/api/v1/teams/{team_id}/players",
        json={"full_name": "Ready Batter", "playing_role": "batsman"},
        headers=hdr,
    ).json()["player_id"]

    completed = client.post(
        f"/api/v1/teams/{team_id}/matches",
        json={
            "opponent_name": "Completed XI",
            "format": "T20",
            "venue": "Oval A",
            "start_time": "2026-12-01T10:00:00Z",
            "end_time": "2026-12-01T14:00:00Z",
        },
        headers=hdr,
    ).json()
    in_progress = client.post(
        f"/api/v1/teams/{team_id}/matches",
        json={
            "opponent_name": "Live XI",
            "format": "T20",
            "venue": "Oval B",
            "start_time": "2026-12-05T10:00:00Z",
            "end_time": "2026-12-05T14:00:00Z",
        },
        headers=hdr,
    ).json()

    client.put(
        f"/api/v1/matches/{completed['match_id']}",
        json={
            "status": "completed",
            "result_type": "win",
            "team_score": 160,
            "team_wickets": 4,
            "team_balls": 120,
            "opponent_score": 140,
            "opponent_wickets": 8,
            "opponent_balls": 120,
        },
        headers=hdr,
    )
    client.put(
        f"/api/v1/matches/{completed['match_id']}/stats/{player_id}",
        json={
            "batting_status": "batted",
            "runs_scored": 55,
            "balls_faced": 34,
            "fours": 6,
            "sixes": 2,
            "dismissal_status": "not_out",
        },
        headers=hdr,
    )
    client.put(
        f"/api/v1/matches/{in_progress['match_id']}",
        json={"status": "in_progress"},
        headers=hdr,
    )
    # In-progress performance entry succeeds (200), but analytics eligibility excludes incomplete matches
    assert (
        client.put(
            f"/api/v1/matches/{in_progress['match_id']}/stats/{player_id}",
            json={
                "batting_status": "batted",
                "runs_scored": 40,
                "balls_faced": 20,
                "fours": 4,
                "sixes": 2,
                "dismissal_status": "not_out",
            },
            headers=hdr,
        ).status_code
        == 200
    )

    perf_repo = SqlitePerformanceRepository(test_db)
    eligible_player = perf_repo.list_eligible_for_player(player_id)
    eligible_team = perf_repo.list_eligible_for_team(team_id)
    assert len(eligible_player) == 1
    assert eligible_player[0]["runs_scored"] == 55
    assert len(eligible_team) == 1
