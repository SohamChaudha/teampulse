"""SQLite implementation of TeamRepository."""

from datetime import datetime, timezone
import sqlite3
from typing import Any

from app.models.domain import TeamRecord
from app.repositories.base import TeamRepository
from app.repositories.sqlite_db import SqliteDatabase

_ALLOWED_TEAM_FIELDS = {
    "name",
    "club_or_academy",
    "age_group_or_division",
    "manager_user_id",
    "season",
}


class SqliteTeamRepository(TeamRepository):
    """Persist cricket teams and team memberships in SQLite."""

    def __init__(self, db: SqliteDatabase) -> None:
        self._db = db

    def _row_to_team(self, conn: sqlite3.Connection, row: sqlite3.Row) -> TeamRecord:
        coach_rows = conn.execute(
            """
            SELECT user_id FROM team_memberships
            WHERE team_id = ? AND member_role = 'coach'
            ORDER BY created_at ASC
            """,
            (row["team_id"],),
        ).fetchall()
        return TeamRecord(
            team_id=row["team_id"],
            name=row["name"],
            club_or_academy=row["club_or_academy"],
            sport_type=row["sport_type"],
            age_group_or_division=row["age_group_or_division"],
            manager_user_id=row["manager_user_id"],
            coach_user_ids=[r["user_id"] for r in coach_rows],
            season=row["season"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def create_team(self, team: TeamRecord) -> TeamRecord:
        with self._db.connect() as conn:
            conn.execute(
                """
                INSERT INTO teams (
                    team_id, name, club_or_academy, sport_type, age_group_or_division,
                    manager_user_id, season, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    team.team_id,
                    team.name,
                    team.club_or_academy,
                    team.sport_type,
                    team.age_group_or_division,
                    team.manager_user_id,
                    team.season,
                    team.created_at,
                    team.updated_at,
                ),
            )
            conn.execute(
                """
                INSERT OR REPLACE INTO team_memberships (team_id, user_id, member_role, created_at)
                VALUES (?, ?, 'manager', ?)
                """,
                (team.team_id, team.manager_user_id, team.created_at),
            )
            for coach_id in team.coach_user_ids:
                conn.execute(
                    """
                    INSERT INTO team_memberships (team_id, user_id, member_role, created_at)
                    VALUES (?, ?, 'coach', ?)
                    ON CONFLICT (team_id, user_id) DO UPDATE SET member_role = 'coach'
                    """,
                    (team.team_id, coach_id, team.created_at),
                )
        return team

    def get_by_id(self, team_id: str) -> TeamRecord | None:
        with self._db.connect() as conn:
            row = conn.execute("SELECT * FROM teams WHERE team_id = ?", (team_id,)).fetchone()
            if not row:
                return None
            return self._row_to_team(conn, row)

    def list_all(self) -> list[TeamRecord]:
        with self._db.connect() as conn:
            rows = conn.execute("SELECT * FROM teams ORDER BY created_at DESC").fetchall()
            return [self._row_to_team(conn, row) for row in rows]

    def list_for_user(self, user_id: str) -> list[TeamRecord]:
        with self._db.connect() as conn:
            rows = conn.execute(
                """
                SELECT DISTINCT t.*
                FROM teams t
                LEFT JOIN team_memberships tm ON t.team_id = tm.team_id
                WHERE t.manager_user_id = ? OR tm.user_id = ?
                ORDER BY t.created_at DESC
                """,
                (user_id, user_id),
            ).fetchall()
            return [self._row_to_team(conn, row) for row in rows]

    def update_team(self, team_id: str, updates: dict[str, Any]) -> TeamRecord | None:
        now = datetime.now(timezone.utc).isoformat()
        with self._db.connect() as conn:
            existing = conn.execute("SELECT * FROM teams WHERE team_id = ?", (team_id,)).fetchone()
            if not existing:
                return None

            filtered = {k: v for k, v in updates.items() if k in _ALLOWED_TEAM_FIELDS}
            if filtered:
                assignments = ", ".join(f"{col} = ?" for col in filtered)
                params = list(filtered.values()) + [now, team_id]
                conn.execute(
                    f"UPDATE teams SET {assignments}, updated_at = ? WHERE team_id = ?",
                    params,
                )

            if "manager_user_id" in filtered:
                conn.execute(
                    "DELETE FROM team_memberships WHERE team_id = ? AND member_role = 'manager'",
                    (team_id,),
                )
                conn.execute(
                    """
                    INSERT OR REPLACE INTO team_memberships (team_id, user_id, member_role, created_at)
                    VALUES (?, ?, 'manager', ?)
                    """,
                    (team_id, filtered["manager_user_id"], now),
                )

            if "coach_user_ids" in updates and updates["coach_user_ids"] is not None:
                conn.execute(
                    "DELETE FROM team_memberships WHERE team_id = ? AND member_role = 'coach'",
                    (team_id,),
                )
                for coach_id in updates["coach_user_ids"]:
                    conn.execute(
                        """
                        INSERT INTO team_memberships (team_id, user_id, member_role, created_at)
                        VALUES (?, ?, 'coach', ?)
                        ON CONFLICT (team_id, user_id) DO UPDATE SET member_role = 'coach'
                        """,
                        (team_id, coach_id, now),
                    )

            updated = conn.execute("SELECT * FROM teams WHERE team_id = ?", (team_id,)).fetchone()
            return self._row_to_team(conn, updated)

    def is_user_team_member(self, team_id: str, user_id: str) -> bool:
        with self._db.connect() as conn:
            row = conn.execute(
                """
                SELECT 1 FROM teams t
                LEFT JOIN team_memberships tm ON t.team_id = tm.team_id AND tm.user_id = ?
                WHERE t.team_id = ? AND (t.manager_user_id = ? OR tm.user_id IS NOT NULL)
                LIMIT 1
                """,
                (user_id, team_id, user_id),
            ).fetchone()
            return row is not None
