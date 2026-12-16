"""SQLite implementation of PerformanceRepository."""

import sqlite3
from typing import Any

from app.models.domain import (
    BattingStatus,
    BowlingStatus,
    DismissalStatus,
    MatchPerformanceRecord,
)
from app.repositories.base import PerformanceRepository
from app.repositories.sqlite_db import SqliteDatabase


class SqlitePerformanceRepository(PerformanceRepository):
    """Persist and query match batting, bowling, and fielding performances."""

    def __init__(self, db: SqliteDatabase) -> None:
        self._db = db

    @property
    def db(self) -> SqliteDatabase:
        return self._db

    @staticmethod
    def _row_to_performance(row: sqlite3.Row) -> MatchPerformanceRecord:
        return MatchPerformanceRecord(
            performance_id=row["performance_id"],
            match_id=row["match_id"],
            player_id=row["player_id"],
            team_id=row["team_id"],
            innings_number=row["innings_number"],
            batting_status=BattingStatus(row["batting_status"]),
            runs_scored=row["runs_scored"],
            balls_faced=row["balls_faced"],
            fours=row["fours"],
            sixes=row["sixes"],
            dismissal_status=(
                DismissalStatus(row["dismissal_status"]) if row["dismissal_status"] else None
            ),
            bowling_status=BowlingStatus(row["bowling_status"]),
            legal_deliveries=row["legal_deliveries"],
            runs_conceded=row["runs_conceded"],
            wickets_taken=row["wickets_taken"],
            maidens=row["maidens"],
            catches=row["catches"],
            run_outs=row["run_outs"],
            stumpings=row["stumpings"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def upsert_performance(self, record: MatchPerformanceRecord) -> MatchPerformanceRecord:
        with self._db.connect(immediate=True) as conn:
            conn.execute(
                """
                INSERT INTO match_performances (
                    performance_id, match_id, player_id, team_id, innings_number,
                    batting_status, runs_scored, balls_faced, fours, sixes, dismissal_status,
                    bowling_status, legal_deliveries, runs_conceded, wickets_taken, maidens,
                    catches, run_outs, stumpings, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (match_id, player_id, innings_number) DO UPDATE SET
                    batting_status = excluded.batting_status,
                    runs_scored = excluded.runs_scored,
                    balls_faced = excluded.balls_faced,
                    fours = excluded.fours,
                    sixes = excluded.sixes,
                    dismissal_status = excluded.dismissal_status,
                    bowling_status = excluded.bowling_status,
                    legal_deliveries = excluded.legal_deliveries,
                    runs_conceded = excluded.runs_conceded,
                    wickets_taken = excluded.wickets_taken,
                    maidens = excluded.maidens,
                    catches = excluded.catches,
                    run_outs = excluded.run_outs,
                    stumpings = excluded.stumpings,
                    updated_at = excluded.updated_at
                """,
                (
                    record.performance_id,
                    record.match_id,
                    record.player_id,
                    record.team_id,
                    record.innings_number,
                    str(record.batting_status),
                    record.runs_scored,
                    record.balls_faced,
                    record.fours,
                    record.sixes,
                    str(record.dismissal_status) if record.dismissal_status else None,
                    str(record.bowling_status),
                    record.legal_deliveries,
                    record.runs_conceded,
                    record.wickets_taken,
                    record.maidens,
                    record.catches,
                    record.run_outs,
                    record.stumpings,
                    record.created_at,
                    record.updated_at,
                ),
            )
            row = conn.execute(
                """
                SELECT * FROM match_performances
                WHERE match_id = ? AND player_id = ? AND innings_number = ?
                """,
                (record.match_id, record.player_id, record.innings_number),
            ).fetchone()
            assert row is not None
            return self._row_to_performance(row)

    def list_by_match(self, match_id: str) -> list[MatchPerformanceRecord]:
        with self._db.connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM match_performances
                WHERE match_id = ?
                ORDER BY innings_number ASC, created_at ASC
                """,
                (match_id,),
            ).fetchall()
            return [self._row_to_performance(r) for r in rows]

    def list_eligible_for_player(
        self,
        player_id: str,
        *,
        match_format: str | None = None,
        start_date: str | None = None,
        end_date: str | None = None,
    ) -> list[dict[str, Any]]:
        clauses = ["mp.player_id = ?", "m.status = 'completed'"]
        params: list[Any] = [player_id]

        if match_format:
            clauses.append("m.format = ?")
            params.append(match_format)
        if start_date:
            clauses.append("m.start_time >= ?")
            params.append(start_date)
        if end_date:
            clauses.append("m.start_time <= ?")
            params.append(end_date)

        where_sql = " AND ".join(clauses)
        with self._db.connect() as conn:
            rows = conn.execute(
                f"""
                SELECT mp.*, m.format, m.start_time, m.opponent_name, m.result_type, m.venue
                FROM match_performances mp
                INNER JOIN matches m ON mp.match_id = m.match_id
                WHERE {where_sql}
                ORDER BY m.start_time ASC, mp.innings_number ASC
                """,
                params,
            ).fetchall()
            return [dict(r) for r in rows]

    def list_eligible_for_team(
        self,
        team_id: str,
        *,
        match_format: str | None = None,
        start_date: str | None = None,
        end_date: str | None = None,
    ) -> list[dict[str, Any]]:
        clauses = ["mp.team_id = ?", "m.status = 'completed'"]
        params: list[Any] = [team_id]

        if match_format:
            clauses.append("m.format = ?")
            params.append(match_format)
        if start_date:
            clauses.append("m.start_time >= ?")
            params.append(start_date)
        if end_date:
            clauses.append("m.start_time <= ?")
            params.append(end_date)

        where_sql = " AND ".join(clauses)
        with self._db.connect() as conn:
            rows = conn.execute(
                f"""
                SELECT mp.*, m.format, m.start_time, m.result_type,
                       p.full_name AS player_name, p.playing_role, p.is_archived
                FROM match_performances mp
                INNER JOIN matches m ON mp.match_id = m.match_id
                INNER JOIN players p ON mp.player_id = p.player_id
                WHERE {where_sql}
                ORDER BY m.start_time ASC
                """,
                params,
            ).fetchall()
            return [dict(r) for r in rows]
