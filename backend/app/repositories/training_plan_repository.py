"""SQLite implementation of TrainingPlanRepository."""

from datetime import datetime, timezone
import json
import sqlite3
from typing import Any

from app.core.exceptions import NotFoundError
from app.models.domain import (
    TrainingPlanRecord,
    TrainingPlanScope,
    TrainingPlanStatus,
    TrainingSessionRecord,
)
from app.repositories.base import TrainingPlanRepository
from app.repositories.sqlite_db import SqliteDatabase
from app.repositories.training_repository import SqliteTrainingRepository
from app.services.scheduling_service import SchedulingService


class SqliteTrainingPlanRepository(TrainingPlanRepository):
    """Persist training plans, revisions, approvals, and linked training sessions."""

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
    def _row_to_plan(
        row: sqlite3.Row, *, linked_session_ids: list[str] | None = None
    ) -> TrainingPlanRecord:
        return TrainingPlanRecord(
            plan_id=row["plan_id"],
            team_id=row["team_id"],
            target_type=row["target_type"],
            player_id=row["player_id"],
            target_player_ids=json.loads(row["target_player_ids_json"] or "[]"),
            title=row["title"],
            plan_scope=TrainingPlanScope(row["plan_scope"]),
            duration_days=int(row["duration_days"]),
            match_format=row["match_format"],
            analysis_period_start=row["analysis_period_start"],
            analysis_period_end=row["analysis_period_end"],
            objectives=row["objectives"],
            evidence_snapshot=json.loads(row["evidence_snapshot_json"] or "{}"),
            activities=json.loads(row["activities_json"] or "[]"),
            baseline_metrics=json.loads(row["baseline_metrics_json"] or "{}"),
            status=TrainingPlanStatus(row["status"]),
            source=row["source"],
            version=int(row["version"]),
            created_by=row["created_by"],
            approved_by=row["approved_by"],
            approved_at=row["approved_at"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            linked_session_ids=linked_session_ids if linked_session_ids is not None else [],
        )

    def _fetch_linked_ids(self, conn: sqlite3.Connection, plan_id: str) -> list[str]:
        rows = conn.execute(
            """
            SELECT session_id FROM training_plan_sessions
            WHERE plan_id = ?
            ORDER BY activity_index ASC, created_at ASC
            """,
            (plan_id,),
        ).fetchall()
        return [r["session_id"] for r in rows]

    def create(self, plan: TrainingPlanRecord) -> TrainingPlanRecord:
        with self._db.connect(immediate=True) as conn:
            conn.execute(
                """
                INSERT INTO training_plans (
                    plan_id, team_id, target_type, player_id, target_player_ids_json,
                    title, plan_scope, duration_days, match_format,
                    analysis_period_start, analysis_period_end, objectives,
                    evidence_snapshot_json, activities_json, baseline_metrics_json,
                    status, source, version, created_by, approved_by, approved_at,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    plan.plan_id,
                    plan.team_id,
                    plan.target_type,
                    plan.player_id,
                    json.dumps(plan.target_player_ids),
                    plan.title,
                    str(plan.plan_scope),
                    plan.duration_days,
                    plan.match_format,
                    plan.analysis_period_start,
                    plan.analysis_period_end,
                    plan.objectives,
                    json.dumps(plan.evidence_snapshot),
                    json.dumps(plan.activities),
                    json.dumps(plan.baseline_metrics),
                    str(plan.status),
                    plan.source,
                    plan.version,
                    plan.created_by,
                    plan.approved_by,
                    plan.approved_at,
                    plan.created_at,
                    plan.updated_at,
                ),
            )
        return plan

    def get_by_id(self, plan_id: str) -> TrainingPlanRecord | None:
        with self._db.connect() as conn:
            row = conn.execute(
                "SELECT * FROM training_plans WHERE plan_id = ?", (plan_id,)
            ).fetchone()
            if not row:
                return None
            linked = self._fetch_linked_ids(conn, plan_id)
            return self._row_to_plan(row, linked_session_ids=linked)

    def list_by_team(
        self, team_id: str, *, player_id: str | None = None, status: str | None = None
    ) -> list[TrainingPlanRecord]:
        sql = "SELECT * FROM training_plans WHERE team_id = ?"
        params: list[Any] = [team_id]
        if status:
            sql += " AND status = ?"
            params.append(status)
        sql += " ORDER BY updated_at DESC, created_at DESC"

        with self._db.connect() as conn:
            rows = conn.execute(sql, tuple(params)).fetchall()
            results: list[TrainingPlanRecord] = []
            for row in rows:
                linked = self._fetch_linked_ids(conn, row["plan_id"])
                plan = self._row_to_plan(row, linked_session_ids=linked)
                if player_id is not None:
                    if plan.player_id != player_id and player_id not in plan.target_player_ids:
                        continue
                results.append(plan)
            return results

    def update(self, plan: TrainingPlanRecord) -> TrainingPlanRecord:
        with self._db.connect(immediate=True) as conn:
            conn.execute(
                """
                UPDATE training_plans SET
                    target_type = ?,
                    player_id = ?,
                    target_player_ids_json = ?,
                    title = ?,
                    plan_scope = ?,
                    duration_days = ?,
                    match_format = ?,
                    analysis_period_start = ?,
                    analysis_period_end = ?,
                    objectives = ?,
                    evidence_snapshot_json = ?,
                    activities_json = ?,
                    baseline_metrics_json = ?,
                    status = ?,
                    source = ?,
                    version = ?,
                    approved_by = ?,
                    approved_at = ?,
                    updated_at = ?
                WHERE plan_id = ?
                """,
                (
                    plan.target_type,
                    plan.player_id,
                    json.dumps(plan.target_player_ids),
                    plan.title,
                    str(plan.plan_scope),
                    plan.duration_days,
                    plan.match_format,
                    plan.analysis_period_start,
                    plan.analysis_period_end,
                    plan.objectives,
                    json.dumps(plan.evidence_snapshot),
                    json.dumps(plan.activities),
                    json.dumps(plan.baseline_metrics),
                    str(plan.status),
                    plan.source,
                    plan.version,
                    plan.approved_by,
                    plan.approved_at,
                    plan.updated_at,
                    plan.plan_id,
                ),
            )
            linked = self._fetch_linked_ids(conn, plan.plan_id)
            plan.linked_session_ids = linked
        return plan

    def link_session(
        self, plan_id: str, session_id: str, *, activity_index: int = 0, created_at: str
    ) -> None:
        with self._db.connect(immediate=True) as conn:
            conn.execute(
                """
                INSERT OR IGNORE INTO training_plan_sessions (
                    plan_id, session_id, activity_index, created_at
                ) VALUES (?, ?, ?, ?)
                """,
                (plan_id, session_id, activity_index, created_at),
            )

    def list_linked_session_links(self, plan_id: str) -> list[dict[str, Any]]:
        with self._db.connect() as conn:
            rows = conn.execute(
                """
                SELECT
                    l.plan_id,
                    l.session_id,
                    l.activity_index,
                    l.created_at,
                    s.title AS session_title,
                    s.training_type,
                    s.venue,
                    s.start_time,
                    s.end_time,
                    s.status AS session_status
                FROM training_plan_sessions l
                JOIN training_sessions s ON s.session_id = l.session_id
                WHERE l.plan_id = ?
                ORDER BY l.activity_index ASC, s.start_time ASC
                """,
                (plan_id,),
            ).fetchall()
            return [dict(r) for r in rows]

    def schedule_session_checked(
        self,
        plan_id: str,
        session: TrainingSessionRecord,
        *,
        activity_index: int = 0,
        participant_player_ids: list[str] | None = None,
    ) -> tuple[TrainingPlanRecord, TrainingSessionRecord]:
        now_iso = datetime.now(timezone.utc).isoformat()
        training_helper = SqliteTrainingRepository(self._db, self._scheduling)
        with self._db.connect(immediate=True) as conn:
            self._scheduling.assert_no_conflicts(
                conn,
                team_ids=[session.team_id],
                venue=session.venue,
                start_time=session.start_time,
                end_time=session.end_time,
                player_ids=participant_player_ids,
            )
            created_session = training_helper.insert_session_conn(
                conn, session, participant_player_ids=participant_player_ids
            )
            conn.execute(
                """
                INSERT OR IGNORE INTO training_plan_sessions (
                    plan_id, session_id, activity_index, created_at
                ) VALUES (?, ?, ?, ?)
                """,
                (plan_id, created_session.session_id, activity_index, now_iso),
            )
            row = conn.execute(
                "SELECT * FROM training_plans WHERE plan_id = ?", (plan_id,)
            ).fetchone()
            if not row:
                raise NotFoundError("Training plan not found.")
            if row["status"] == str(TrainingPlanStatus.APPROVED):
                conn.execute(
                    "UPDATE training_plans SET status = ?, updated_at = ? WHERE plan_id = ?",
                    (str(TrainingPlanStatus.ACTIVE), now_iso, plan_id),
                )
                row = conn.execute(
                    "SELECT * FROM training_plans WHERE plan_id = ?", (plan_id,)
                ).fetchone()
                assert row is not None
            linked = self._fetch_linked_ids(conn, plan_id)
            return self._row_to_plan(row, linked_session_ids=linked), created_session
