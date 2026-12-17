"""SQLite implementation of MatchRepository with transactional conflict support."""

import sqlite3
from datetime import datetime, timezone
from typing import Any

from app.core.exceptions import ConflictError
from app.models.domain import (
    MatchFormat,
    MatchRecord,
    MatchSquadRecord,
    MatchStatus,
    ResultType,
)
from app.repositories.base import MatchRepository
from app.repositories.sqlite_db import SqliteDatabase
from app.services.scheduling_service import SchedulingService

_ALLOWED_MATCH_FIELDS = {
    "opponent_name",
    "opponent_team_id",
    "format",
    "custom_overs",
    "venue",
    "start_time",
    "end_time",
    "status",
    "result_type",
    "team_score",
    "team_wickets",
    "team_balls",
    "opponent_score",
    "opponent_wickets",
    "opponent_balls",
    "winning_margin",
    "notes",
}


class SqliteMatchRepository(MatchRepository):
    """Persist cricket matches, match squads, and atomic conflict-checked updates."""

    def __init__(
        self,
        db: SqliteDatabase,
        scheduling_service: SchedulingService | None = None,
    ) -> None:
        self._db = db
        self._scheduling = scheduling_service or SchedulingService()

    @property
    def db(self) -> SqliteDatabase:
        return self._db

    @staticmethod
    def _row_to_match(row: sqlite3.Row) -> MatchRecord:
        return MatchRecord(
            match_id=row["match_id"],
            team_id=row["team_id"],
            opponent_name=row["opponent_name"],
            opponent_team_id=row["opponent_team_id"],
            sport_type=row["sport_type"],
            format=MatchFormat(row["format"]),
            custom_overs=row["custom_overs"],
            venue=row["venue"],
            start_time=row["start_time"],
            end_time=row["end_time"],
            status=MatchStatus(row["status"]),
            result_type=ResultType(row["result_type"]) if row["result_type"] else None,
            team_score=row["team_score"],
            team_wickets=row["team_wickets"],
            team_balls=row["team_balls"],
            opponent_score=row["opponent_score"],
            opponent_wickets=row["opponent_wickets"],
            opponent_balls=row["opponent_balls"],
            winning_margin=row["winning_margin"],
            notes=row["notes"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    @staticmethod
    def _row_to_squad(row: sqlite3.Row) -> MatchSquadRecord:
        return MatchSquadRecord(
            match_id=row["match_id"],
            player_id=row["player_id"],
            is_playing_xi=bool(row["is_playing_xi"]),
            selection_role=row["selection_role"],
            created_at=row["created_at"],
        )

    def insert_match_conn(self, conn: sqlite3.Connection, match: MatchRecord) -> MatchRecord:
        conn.execute(
            """
            INSERT INTO matches (
                match_id, team_id, opponent_name, opponent_team_id, sport_type, format,
                custom_overs, venue, start_time, end_time, status, result_type,
                team_score, team_wickets, team_balls, opponent_score, opponent_wickets,
                opponent_balls, winning_margin, notes, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                match.match_id,
                match.team_id,
                match.opponent_name,
                match.opponent_team_id,
                match.sport_type,
                str(match.format),
                match.custom_overs,
                match.venue,
                match.start_time,
                match.end_time,
                str(match.status),
                str(match.result_type) if match.result_type else None,
                match.team_score,
                match.team_wickets,
                match.team_balls,
                match.opponent_score,
                match.opponent_wickets,
                match.opponent_balls,
                match.winning_margin,
                match.notes,
                match.created_at,
                match.updated_at,
            ),
        )
        return match

    def create_match(self, match: MatchRecord) -> MatchRecord:
        with self._db.connect(immediate=True) as conn:
            return self.insert_match_conn(conn, match)

    def get_by_id(self, match_id: str) -> MatchRecord | None:
        with self._db.connect() as conn:
            row = conn.execute("SELECT * FROM matches WHERE match_id = ?", (match_id,)).fetchone()
            return self._row_to_match(row) if row else None

    def list_by_team(
        self,
        team_id: str,
        *,
        status: str | None = None,
        match_format: str | None = None,
        start_date: str | None = None,
        end_date: str | None = None,
    ) -> list[MatchRecord]:
        clauses = ["(team_id = ? OR opponent_team_id = ?)"]
        params: list[Any] = [team_id, team_id]

        if status:
            clauses.append("status = ?")
            params.append(status)
        if match_format:
            clauses.append("format = ?")
            params.append(match_format)
        if start_date:
            clauses.append("end_time >= ?")
            params.append(start_date)
        if end_date:
            clauses.append("start_time <= ?")
            params.append(end_date)

        where_sql = " AND ".join(clauses)
        with self._db.connect() as conn:
            rows = conn.execute(
                f"SELECT * FROM matches WHERE {where_sql} ORDER BY start_time ASC",
                params,
            ).fetchall()
            return [self._row_to_match(r) for r in rows]

    def update_match_conn(
        self, conn: sqlite3.Connection, match_id: str, updates: dict[str, Any]
    ) -> MatchRecord | None:
        now = datetime.now(timezone.utc).isoformat()
        filtered = {
            k: (str(v) if isinstance(v, (MatchFormat, MatchStatus, ResultType)) else v)
            for k, v in updates.items()
            if k in _ALLOWED_MATCH_FIELDS
        }
        if not filtered:
            row = conn.execute("SELECT * FROM matches WHERE match_id = ?", (match_id,)).fetchone()
            return self._row_to_match(row) if row else None

        assignments = ", ".join(f"{col} = ?" for col in filtered)
        params = list(filtered.values()) + [now, match_id]
        cur = conn.execute(
            f"UPDATE matches SET {assignments}, updated_at = ? WHERE match_id = ?",
            params,
        )
        if cur.rowcount == 0:
            return None
        row = conn.execute("SELECT * FROM matches WHERE match_id = ?", (match_id,)).fetchone()
        return self._row_to_match(row) if row else None

    def update_match(self, match_id: str, updates: dict[str, Any]) -> MatchRecord | None:
        with self._db.connect(immediate=True) as conn:
            return self.update_match_conn(conn, match_id, updates)

    def get_squad_conn(self, conn: sqlite3.Connection, match_id: str) -> list[MatchSquadRecord]:
        rows = conn.execute(
            "SELECT * FROM match_squads WHERE match_id = ? ORDER BY created_at ASC",
            (match_id,),
        ).fetchall()
        return [self._row_to_squad(r) for r in rows]

    def get_squad(self, match_id: str) -> list[MatchSquadRecord]:
        with self._db.connect() as conn:
            return self.get_squad_conn(conn, match_id)

    def replace_squad_conn(
        self, conn: sqlite3.Connection, match_id: str, members: list[MatchSquadRecord]
    ) -> list[MatchSquadRecord]:
        conn.execute("DELETE FROM match_squads WHERE match_id = ?", (match_id,))
        for member in members:
            try:
                conn.execute(
                    """
                    INSERT INTO match_squads (match_id, player_id, is_playing_xi, selection_role, created_at)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (
                        match_id,
                        member.player_id,
                        int(member.is_playing_xi),
                        member.selection_role,
                        member.created_at,
                    ),
                )
            except sqlite3.IntegrityError as exc:
                raise ConflictError("Duplicate or invalid player in match squad.") from exc
        return members

    def replace_squad(
        self, match_id: str, members: list[MatchSquadRecord]
    ) -> list[MatchSquadRecord]:
        with self._db.connect(immediate=True) as conn:
            return self.replace_squad_conn(conn, match_id, members)

    def check_schedule_conflicts(
        self,
        *,
        team_ids: list[str],
        venue: str | None,
        start_time: str,
        end_time: str,
        player_ids: list[str] | None = None,
        exclude_match_id: str | None = None,
        exclude_session_id: str | None = None,
    ) -> None:
        with self._db.connect() as conn:
            self._scheduling.assert_no_conflicts(
                conn,
                team_ids=team_ids,
                venue=venue,
                start_time=start_time,
                end_time=end_time,
                player_ids=player_ids,
                exclude_match_id=exclude_match_id,
                exclude_session_id=exclude_session_id,
            )

    def create_match_checked(self, match: MatchRecord) -> MatchRecord:
        teams_to_check = [match.team_id] + ([match.opponent_team_id] if match.opponent_team_id else [])
        with self._db.connect(immediate=True) as conn:
            self._scheduling.assert_no_conflicts(
                conn,
                team_ids=teams_to_check,
                venue=match.venue,
                start_time=match.start_time,
                end_time=match.end_time,
            )
            return self.insert_match_conn(conn, match)

    def update_match_checked(
        self,
        match_id: str,
        updates: dict[str, Any],
        *,
        teams_to_check: list[str],
        venue_to_check: str | None,
        start_time: str,
        end_time: str,
        check_conflicts: bool = True,
    ) -> MatchRecord | None:
        with self._db.connect(immediate=True) as conn:
            if check_conflicts:
                squad_ids = [s.player_id for s in self.get_squad_conn(conn, match_id)]
                self._scheduling.assert_no_conflicts(
                    conn,
                    team_ids=teams_to_check,
                    venue=venue_to_check,
                    start_time=start_time,
                    end_time=end_time,
                    player_ids=squad_ids or None,
                    exclude_match_id=match_id,
                )
            return self.update_match_conn(conn, match_id, updates)

    def replace_squad_checked(
        self,
        match_id: str,
        members: list[MatchSquadRecord],
        *,
        start_time: str,
        end_time: str,
    ) -> list[MatchSquadRecord]:
        player_ids = [m.player_id for m in members]
        with self._db.connect(immediate=True) as conn:
            self._scheduling.assert_no_conflicts(
                conn,
                team_ids=[],
                venue=None,
                start_time=start_time,
                end_time=end_time,
                player_ids=player_ids,
                exclude_match_id=match_id,
            )
            return self.replace_squad_conn(conn, match_id, members)
