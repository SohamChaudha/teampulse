"""Milestone 4.1 tests for atomic/repeatable migrations, constraints, and Phase 4 repositories."""

from datetime import datetime, timezone
from pathlib import Path
import sqlite3
import uuid

import pytest

from app.models.domain import (
    AttendanceStatus,
    BattingStatus,
    BowlingStatus,
    DismissalStatus,
    MatchFormat,
    MatchPerformanceRecord,
    MatchRecord,
    MatchSquadRecord,
    MatchStatus,
    PlayerRecord,
    PlayingRole,
    SessionStatus,
    TeamRecord,
    TrainingAttendanceRecord,
    TrainingSessionRecord,
    TrainingType,
    UserRecord,
    UserRole,
    default_career_summary,
)
from app.repositories.match_repository import SqliteMatchRepository
from app.repositories.performance_repository import SqlitePerformanceRepository
from app.repositories.player_repository import SqlitePlayerRepository
from app.repositories.sqlite_db import PHASE3_STATEMENTS, SqliteDatabase
from app.repositories.team_repository import SqliteTeamRepository
from app.repositories.training_repository import SqliteTrainingRepository
from app.repositories.user_repository import SqliteUserRepository


def _seed_phase3_only_db(db_path: Path) -> tuple[str, str, str]:
    """Create a Phase 3-only SQLite database with user, team, and player rows."""
    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA foreign_keys = ON;")
    for stmt in PHASE3_STATEMENTS:
        conn.execute(stmt)
    conn.commit()
    conn.close()

    db = SqliteDatabase(db_path)
    now = datetime.now(timezone.utc).isoformat()
    user_id = str(uuid.uuid4())
    team_id = str(uuid.uuid4())
    player_id = str(uuid.uuid4())

    SqliteUserRepository(db).create_user(
        UserRecord(
            user_id=user_id,
            email="phase3mgr@example.com",
            full_name="Phase Three Manager",
            password_hash="$argon2id$dummy",
            role=UserRole.MANAGER,
            created_at=now,
            updated_at=now,
        )
    )
    SqliteTeamRepository(db).create_team(
        TeamRecord(
            team_id=team_id,
            name="Legacy XI",
            club_or_academy="Club",
            sport_type="cricket",
            age_group_or_division="Senior",
            manager_user_id=user_id,
            created_at=now,
            updated_at=now,
        )
    )
    SqlitePlayerRepository(db).create_player(
        PlayerRecord(
            player_id=player_id,
            team_id=team_id,
            full_name="Legacy Batter",
            playing_role=PlayingRole.BATSMAN,
            career_summary=default_career_summary(),
            created_at=now,
            updated_at=now,
        )
    )
    return user_id, team_id, player_id


def test_migration_preserves_phase3_data_and_is_repeatable(tmp_path: Path) -> None:
    db_path = tmp_path / "phase3_upgrade.db"
    user_id, team_id, player_id = _seed_phase3_only_db(db_path)

    db = SqliteDatabase(db_path)
    db.initialize()
    # Second run must be an idempotent no-op
    db.initialize()

    assert SqliteUserRepository(db).get_by_id(user_id).email == "phase3mgr@example.com"
    assert SqliteTeamRepository(db).get_by_id(team_id).name == "Legacy XI"
    assert SqlitePlayerRepository(db).get_by_id(player_id).full_name == "Legacy Batter"

    with db.connect() as conn:
        versions = [r["version"] for r in conn.execute("SELECT version FROM schema_migrations ORDER BY version").fetchall()]
        assert versions == [1, 2, 3, 4]


def test_migration_is_atomic_on_failure(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    db_path = tmp_path / "atomic_fail.db"
    _seed_phase3_only_db(db_path)

    bad_statements = (
        "CREATE TABLE IF NOT EXISTS matches (match_id TEXT PRIMARY KEY)",
        "INVALID SQL STATEMENT THAT FAILS",
    )
    monkeypatch.setattr("app.repositories.sqlite_db.PHASE4_STATEMENTS_V2", bad_statements)

    db = SqliteDatabase(db_path)
    with pytest.raises(sqlite3.OperationalError):
        db.initialize()

    with db.connect() as conn:
        tables = {
            r["name"]
            for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        assert "matches" not in tables
        assert "schema_migrations" not in tables
        assert {"users", "teams", "players"}.issubset(tables)


def test_phase4_constraints_and_repository_roundtrip(tmp_path: Path) -> None:
    db_path = tmp_path / "phase4_repos.db"
    user_id, team_id, player_id = _seed_phase3_only_db(db_path)
    db = SqliteDatabase(db_path)
    db.initialize()

    now = datetime.now(timezone.utc).isoformat()
    match_repo = SqliteMatchRepository(db)
    perf_repo = SqlitePerformanceRepository(db)
    train_repo = SqliteTrainingRepository(db)

    match_id = str(uuid.uuid4())
    match_repo.create_match(
        MatchRecord(
            match_id=match_id,
            team_id=team_id,
            opponent_name="Rivals XI",
            format=MatchFormat.T20,
            venue="Oval",
            start_time="2026-12-20T10:00:00+00:00",
            end_time="2026-12-20T14:00:00+00:00",
            status=MatchStatus.COMPLETED,
            created_at=now,
            updated_at=now,
        )
    )
    match_repo.replace_squad(
        match_id,
        [MatchSquadRecord(match_id=match_id, player_id=player_id, is_playing_xi=True, created_at=now)],
    )
    assert len(match_repo.get_squad(match_id)) == 1

    # Boundary & multi-innings SQL constraints enforced
    with pytest.raises(sqlite3.IntegrityError):
        perf_repo.upsert_performance(
            MatchPerformanceRecord(
                performance_id=str(uuid.uuid4()),
                match_id=match_id,
                player_id=player_id,
                team_id=team_id,
                innings_number=2,  # Unsupported multi-innings restricted in Phase 4
                created_at=now,
                updated_at=now,
            )
        )
    with pytest.raises(sqlite3.IntegrityError):
        perf_repo.upsert_performance(
            MatchPerformanceRecord(
                performance_id=str(uuid.uuid4()),
                match_id=match_id,
                player_id=player_id,
                team_id=team_id,
                batting_status=BattingStatus.BATTED,
                runs_scored=5,
                balls_faced=3,
                fours=2,  # 8 boundary runs > 5 total runs
                dismissal_status=DismissalStatus.NOT_OUT,
                created_at=now,
                updated_at=now,
            )
        )

    perf_repo.upsert_performance(
        MatchPerformanceRecord(
            performance_id=str(uuid.uuid4()),
            match_id=match_id,
            player_id=player_id,
            team_id=team_id,
            batting_status=BattingStatus.BATTED,
            runs_scored=42,
            balls_faced=28,
            fours=4,
            sixes=2,
            dismissal_status=DismissalStatus.CAUGHT,
            bowling_status=BowlingStatus.BOWLED,
            legal_deliveries=22,  # 3.4 overs
            runs_conceded=24,
            wickets_taken=2,
            maidens=0,
            catches=1,
            created_at=now,
            updated_at=now,
        )
    )
    assert len(perf_repo.list_eligible_for_player(player_id)) == 1

    # Training session distinguishes scheduled participation from actual attendance
    session_id = str(uuid.uuid4())
    train_repo.create_session(
        TrainingSessionRecord(
            session_id=session_id,
            team_id=team_id,
            title="Morning Nets",
            training_type=TrainingType.BATTING,
            venue="Academy Nets",
            start_time="2026-12-21T08:00:00+00:00",
            end_time="2026-12-21T10:00:00+00:00",
            coach_user_id=user_id,
            status=SessionStatus.SCHEDULED,
            created_at=now,
            updated_at=now,
        ),
        participant_player_ids=[player_id],
    )
    scheduled_rows = train_repo.get_attendance(session_id)
    assert len(scheduled_rows) == 1
    assert scheduled_rows[0].is_scheduled is True
    assert scheduled_rows[0].status == AttendanceStatus.NOT_RECORDED

    train_repo.upsert_attendance(
        session_id,
        team_id,
        [
            TrainingAttendanceRecord(
                session_id=session_id,
                player_id=player_id,
                team_id=team_id,
                is_scheduled=True,
                status=AttendanceStatus.PRESENT,
                marked_by=user_id,
                updated_at=now,
            )
        ],
    )

    # Re-instantiate SqliteDatabase to verify persistence across restarts
    reopened_db = SqliteDatabase(db_path)
    assert SqliteMatchRepository(reopened_db).get_by_id(match_id) is not None
    assert SqliteTrainingRepository(reopened_db).get_attendance(session_id)[0].status == AttendanceStatus.PRESENT
