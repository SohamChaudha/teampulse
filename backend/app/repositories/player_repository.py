"""SQLite implementation of PlayerRepository."""

from datetime import datetime, timezone
import json
import sqlite3
from typing import Any

from app.core.exceptions import ConflictError
from app.models.domain import PlayerRecord, PlayerStatus, PlayingRole
from app.repositories.base import PlayerRepository
from app.repositories.sqlite_db import SqliteDatabase

_ALLOWED_PLAYER_FIELDS = {
    "full_name",
    "jersey_number",
    "date_of_birth",
    "playing_role",
    "batting_style",
    "bowling_style",
    "status",
    "linked_user_id",
}


class SqlitePlayerRepository(PlayerRepository):
    """Persist cricket player profiles with soft-archive and search/filter support."""

    def __init__(self, db: SqliteDatabase) -> None:
        self._db = db

    @staticmethod
    def _row_to_player(row: sqlite3.Row) -> PlayerRecord:
        return PlayerRecord(
            player_id=row["player_id"],
            team_id=row["team_id"],
            linked_user_id=row["linked_user_id"],
            sport_type=row["sport_type"],
            full_name=row["full_name"],
            jersey_number=row["jersey_number"],
            date_of_birth=row["date_of_birth"],
            playing_role=PlayingRole(row["playing_role"]),
            batting_style=row["batting_style"],
            bowling_style=row["bowling_style"],
            status=PlayerStatus(row["status"]),
            career_summary=json.loads(row["career_summary"]),
            is_archived=bool(row["is_archived"]),
            archived_at=row["archived_at"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def create_player(self, player: PlayerRecord) -> PlayerRecord:
        with self._db.connect() as conn:
            try:
                conn.execute(
                    """
                    INSERT INTO players (
                        player_id, team_id, linked_user_id, sport_type, full_name,
                        jersey_number, date_of_birth, playing_role, batting_style, bowling_style,
                        status, career_summary, is_archived, archived_at, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        player.player_id,
                        player.team_id,
                        player.linked_user_id,
                        player.sport_type,
                        player.full_name,
                        player.jersey_number,
                        player.date_of_birth,
                        str(player.playing_role),
                        player.batting_style,
                        player.bowling_style,
                        str(player.status),
                        json.dumps(player.career_summary),
                        int(player.is_archived),
                        player.archived_at,
                        player.created_at,
                        player.updated_at,
                    ),
                )
            except sqlite3.IntegrityError as exc:
                raise ConflictError("A player with this jersey number already exists in the team.") from exc
        return player

    def get_by_id(self, player_id: str, *, include_archived: bool = False) -> PlayerRecord | None:
        sql = "SELECT * FROM players WHERE player_id = ?"
        if not include_archived:
            sql += " AND is_archived = 0"
        with self._db.connect() as conn:
            row = conn.execute(sql, (player_id,)).fetchone()
            return self._row_to_player(row) if row else None

    def list_by_team(
        self,
        team_id: str,
        *,
        search: str | None = None,
        playing_role: str | None = None,
        status: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[PlayerRecord], int]:
        where_clauses = ["team_id = ?", "is_archived = 0"]
        params: list[Any] = [team_id]

        if search:
            where_clauses.append("LOWER(full_name) LIKE ?")
            params.append(f"%{search.strip().lower()}%")
        if playing_role:
            where_clauses.append("playing_role = ?")
            params.append(playing_role)
        if status:
            where_clauses.append("status = ?")
            params.append(status)

        where_sql = " AND ".join(where_clauses)
        with self._db.connect() as conn:
            total_row = conn.execute(
                f"SELECT COUNT(*) AS cnt FROM players WHERE {where_sql}",
                params,
            ).fetchone()
            total = int(total_row["cnt"]) if total_row else 0

            rows = conn.execute(
                f"""
                SELECT * FROM players
                WHERE {where_sql}
                ORDER BY full_name COLLATE NOCASE ASC
                LIMIT ? OFFSET ?
                """,
                params + [limit, offset],
            ).fetchall()
            return [self._row_to_player(r) for r in rows], total

    def update_player(self, player_id: str, updates: dict[str, Any]) -> PlayerRecord | None:
        now = datetime.now(timezone.utc).isoformat()
        filtered = {
            k: (str(v) if isinstance(v, (PlayingRole, PlayerStatus)) else v)
            for k, v in updates.items()
            if k in _ALLOWED_PLAYER_FIELDS
        }
        if not filtered:
            return self.get_by_id(player_id)

        assignments = ", ".join(f"{col} = ?" for col in filtered)
        params = list(filtered.values()) + [now, player_id]
        with self._db.connect() as conn:
            try:
                cur = conn.execute(
                    f"UPDATE players SET {assignments}, updated_at = ? WHERE player_id = ? AND is_archived = 0",
                    params,
                )
            except sqlite3.IntegrityError as exc:
                raise ConflictError("A player with this jersey number already exists in the team.") from exc
            if cur.rowcount == 0:
                return None
            row = conn.execute("SELECT * FROM players WHERE player_id = ?", (player_id,)).fetchone()
            return self._row_to_player(row) if row else None

    def archive_player(self, player_id: str, *, archived_at: str) -> PlayerRecord | None:
        with self._db.connect() as conn:
            cur = conn.execute(
                """
                UPDATE players
                SET is_archived = 1, status = 'inactive', archived_at = ?, updated_at = ?
                WHERE player_id = ? AND is_archived = 0
                """,
                (archived_at, archived_at, player_id),
            )
            if cur.rowcount == 0:
                return None
            row = conn.execute("SELECT * FROM players WHERE player_id = ?", (player_id,)).fetchone()
            return self._row_to_player(row) if row else None

    def update_career_summary(self, player_id: str, summary: dict[str, Any]) -> None:
        now = datetime.now(timezone.utc).isoformat()
        with self._db.connect() as conn:
            conn.execute(
                "UPDATE players SET career_summary = ?, updated_at = ? WHERE player_id = ?",
                (json.dumps(summary), now, player_id),
            )
