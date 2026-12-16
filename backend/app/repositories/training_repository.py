"""SQLite implementation of TrainingRepository."""

from datetime import datetime, timezone
import sqlite3
from typing import Any

from app.models.domain import (
    AttendanceStatus,
    SessionStatus,
    TrainingAttendanceRecord,
    TrainingSessionRecord,
    TrainingType,
)
from app.repositories.base import TrainingRepository
from app.repositories.sqlite_db import SqliteDatabase

_ALLOWED_SESSION_FIELDS = {
    "title",
    "training_type",
    "coach_user_id",
    "venue",
    "start_time",
    "end_time",
    "status",
    "description",
}


class SqliteTrainingRepository(TrainingRepository):
    """Persist training sessions, scheduled participation, and actual attendance."""

    def __init__(self, db: SqliteDatabase) -> None:
        self._db = db

    @property
    def db(self) -> SqliteDatabase:
        return self._db

    @staticmethod
    def _row_to_session(row: sqlite3.Row) -> TrainingSessionRecord:
        return TrainingSessionRecord(
            session_id=row["session_id"],
            team_id=row["team_id"],
            title=row["title"],
            training_type=TrainingType(row["training_type"]),
            coach_user_id=row["coach_user_id"],
            venue=row["venue"],
            start_time=row["start_time"],
            end_time=row["end_time"],
            status=SessionStatus(row["status"]),
            description=row["description"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    @staticmethod
    def _row_to_attendance(row: sqlite3.Row) -> TrainingAttendanceRecord:
        return TrainingAttendanceRecord(
            session_id=row["session_id"],
            player_id=row["player_id"],
            team_id=row["team_id"],
            is_scheduled=bool(row["is_scheduled"]),
            status=AttendanceStatus(row["status"]),
            remarks=row["remarks"],
            marked_by=row["marked_by"],
            updated_at=row["updated_at"],
        )

    def insert_session_conn(
        self,
        conn: sqlite3.Connection,
        session: TrainingSessionRecord,
        *,
        participant_player_ids: list[str] | None = None,
    ) -> TrainingSessionRecord:
        conn.execute(
            """
            INSERT INTO training_sessions (
                session_id, team_id, title, training_type, coach_user_id,
                venue, start_time, end_time, status, description, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                session.session_id,
                session.team_id,
                session.title,
                str(session.training_type),
                session.coach_user_id,
                session.venue,
                session.start_time,
                session.end_time,
                str(session.status),
                session.description,
                session.created_at,
                session.updated_at,
            ),
        )
        if participant_player_ids:
            for player_id in dict.fromkeys(participant_player_ids):
                conn.execute(
                    """
                    INSERT INTO training_attendance (
                        session_id, player_id, team_id, is_scheduled, status, remarks, marked_by, updated_at
                    ) VALUES (?, ?, ?, 1, 'not_recorded', NULL, NULL, ?)
                    """,
                    (session.session_id, player_id, session.team_id, session.created_at),
                )
        return session

    def create_session(
        self,
        session: TrainingSessionRecord,
        *,
        participant_player_ids: list[str] | None = None,
    ) -> TrainingSessionRecord:
        with self._db.connect(immediate=True) as conn:
            return self.insert_session_conn(
                conn, session, participant_player_ids=participant_player_ids
            )

    def get_by_id(self, session_id: str) -> TrainingSessionRecord | None:
        with self._db.connect() as conn:
            row = conn.execute(
                "SELECT * FROM training_sessions WHERE session_id = ?", (session_id,)
            ).fetchone()
            return self._row_to_session(row) if row else None

    def list_by_team(
        self,
        team_id: str,
        *,
        status: str | None = None,
        training_type: str | None = None,
        start_date: str | None = None,
        end_date: str | None = None,
    ) -> list[TrainingSessionRecord]:
        clauses = ["team_id = ?"]
        params: list[Any] = [team_id]

        if status:
            clauses.append("status = ?")
            params.append(status)
        if training_type:
            clauses.append("training_type = ?")
            params.append(training_type)
        if start_date:
            clauses.append("end_time >= ?")
            params.append(start_date)
        if end_date:
            clauses.append("start_time <= ?")
            params.append(end_date)

        where_sql = " AND ".join(clauses)
        with self._db.connect() as conn:
            rows = conn.execute(
                f"SELECT * FROM training_sessions WHERE {where_sql} ORDER BY start_time ASC",
                params,
            ).fetchall()
            return [self._row_to_session(r) for r in rows]

    def update_session_conn(
        self,
        conn: sqlite3.Connection,
        session_id: str,
        updates: dict[str, Any],
        *,
        participant_player_ids: list[str] | None = None,
    ) -> TrainingSessionRecord | None:
        now = datetime.now(timezone.utc).isoformat()
        existing = conn.execute(
            "SELECT * FROM training_sessions WHERE session_id = ?", (session_id,)
        ).fetchone()
        if not existing:
            return None

        filtered = {
            k: (str(v) if isinstance(v, (TrainingType, SessionStatus)) else v)
            for k, v in updates.items()
            if k in _ALLOWED_SESSION_FIELDS
        }
        if filtered:
            assignments = ", ".join(f"{col} = ?" for col in filtered)
            params = list(filtered.values()) + [now, session_id]
            conn.execute(
                f"UPDATE training_sessions SET {assignments}, updated_at = ? WHERE session_id = ?",
                params,
            )

        if participant_player_ids is not None:
            team_id = existing["team_id"]
            desired = set(participant_player_ids)
            conn.execute(
                """
                UPDATE training_attendance SET is_scheduled = 0, updated_at = ?
                WHERE session_id = ?
                """,
                (now, session_id),
            )
            for pid in desired:
                conn.execute(
                    """
                    INSERT INTO training_attendance (
                        session_id, player_id, team_id, is_scheduled, status, remarks, marked_by, updated_at
                    ) VALUES (?, ?, ?, 1, 'not_recorded', NULL, NULL, ?)
                    ON CONFLICT (session_id, player_id) DO UPDATE SET
                        is_scheduled = 1,
                        updated_at = excluded.updated_at
                    """,
                    (session_id, pid, team_id, now),
                )

        row = conn.execute(
            "SELECT * FROM training_sessions WHERE session_id = ?", (session_id,)
        ).fetchone()
        return self._row_to_session(row) if row else None

    def update_session(
        self,
        session_id: str,
        updates: dict[str, Any],
        *,
        participant_player_ids: list[str] | None = None,
    ) -> TrainingSessionRecord | None:
        with self._db.connect(immediate=True) as conn:
            return self.update_session_conn(
                conn, session_id, updates, participant_player_ids=participant_player_ids
            )

    def get_attendance(self, session_id: str) -> list[TrainingAttendanceRecord]:
        with self._db.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM training_attendance WHERE session_id = ? ORDER BY player_id ASC",
                (session_id,),
            ).fetchall()
            return [self._row_to_attendance(r) for r in rows]

    def upsert_attendance(
        self, session_id: str, team_id: str, records: list[TrainingAttendanceRecord]
    ) -> list[TrainingAttendanceRecord]:
        with self._db.connect(immediate=True) as conn:
            for rec in records:
                conn.execute(
                    """
                    INSERT INTO training_attendance (
                        session_id, player_id, team_id, is_scheduled, status, remarks, marked_by, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT (session_id, player_id) DO UPDATE SET
                        status = excluded.status,
                        remarks = excluded.remarks,
                        marked_by = excluded.marked_by,
                        updated_at = excluded.updated_at
                    """,
                    (
                        session_id,
                        rec.player_id,
                        team_id,
                        int(rec.is_scheduled),
                        str(rec.status),
                        rec.remarks,
                        rec.marked_by,
                        rec.updated_at,
                    ),
                )
            rows = conn.execute(
                "SELECT * FROM training_attendance WHERE session_id = ? ORDER BY player_id ASC",
                (session_id,),
            ).fetchall()
            return [self._row_to_attendance(r) for r in rows]

    def list_player_attendance(
        self,
        player_id: str,
        *,
        start_date: str | None = None,
        end_date: str | None = None,
    ) -> list[dict[str, Any]]:
        clauses = ["ta.player_id = ?", "ts.status != 'cancelled'"]
        params: list[Any] = [player_id]

        if start_date:
            clauses.append("ts.start_time >= ?")
            params.append(start_date)
        if end_date:
            clauses.append("ts.start_time <= ?")
            params.append(end_date)

        where_sql = " AND ".join(clauses)
        with self._db.connect() as conn:
            rows = conn.execute(
                f"""
                SELECT ta.*, ts.title, ts.training_type, ts.venue,
                       ts.start_time, ts.end_time, ts.status AS session_status
                FROM training_attendance ta
                INNER JOIN training_sessions ts ON ta.session_id = ts.session_id
                WHERE {where_sql}
                ORDER BY ts.start_time ASC
                """,
                params,
            ).fetchall()
            return [dict(r) for r in rows]
