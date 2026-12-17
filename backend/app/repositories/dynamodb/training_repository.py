"""DynamoDB `teampulse_training_sessions` repository with <=25 txn / >25 saga scheduling."""

from datetime import datetime, timezone
from typing import Any

from boto3.dynamodb.conditions import Key

from app.core.exceptions import ConflictError, NotFoundError
from app.models.domain import (
    AttendanceStatus,
    SessionStatus,
    TrainingAttendanceRecord,
    TrainingSessionRecord,
    TrainingType,
)
from app.repositories.base import TrainingRepository
from app.repositories.dynamodb_client import DynamoDbClientManager, translate_dynamo_error
from app.repositories.dynamodb_schedule_manager import (
    DynamoScheduleManager,
    event_sk,
    player_schedule_pk,
    team_schedule_pk,
    venue_schedule_pk,
)
from app.repositories.dynamodb_utils import (
    TransactionCancelledDomainError,
    get_item_strong,
    query_all,
    to_dynamo_item,
    to_dynamo_value,
    transact_write,
)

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

_SINGLE_TXN_PLAYER_LIMIT = 20
_SAGA_BATCH_SIZE = 25
_MAX_OPTIMISTIC_RETRIES = 3


class DynamoTrainingRepository(TrainingRepository):
    """Persist training sessions, scheduled participation, attendance, and schedule locks."""

    def __init__(self, manager: DynamoDbClientManager) -> None:
        self._manager = manager
        self._table_name = manager.table_name("training_sessions")
        self._table = manager.table("training_sessions")
        self._schedule_mgr = DynamoScheduleManager(manager)

    @staticmethod
    def _item_to_session(item: dict[str, Any]) -> TrainingSessionRecord:
        return TrainingSessionRecord(
            session_id=item["session_id"],
            team_id=item["team_id"],
            title=item["title"],
            training_type=TrainingType(item["training_type"]),
            coach_user_id=item.get("coach_user_id"),
            venue=item["venue"],
            start_time=item["start_time"],
            end_time=item["end_time"],
            status=SessionStatus(item["status"]),
            description=item.get("description"),
            created_at=item.get("created_at", ""),
            updated_at=item.get("updated_at", ""),
        )

    @staticmethod
    def _session_to_item(
        session: TrainingSessionRecord, *, scheduling_state: str = "ACTIVE"
    ) -> dict[str, Any]:
        return to_dynamo_item(
            {
                "pk": f"SESSION#{session.session_id}",
                "sk": "META",
                "session_id": session.session_id,
                "team_id": session.team_id,
                "title": session.title,
                "training_type": str(session.training_type),
                "coach_user_id": session.coach_user_id,
                "venue": session.venue,
                "start_time": session.start_time,
                "end_time": session.end_time,
                "status": str(session.status),
                "description": session.description,
                "scheduling_state": scheduling_state,
                "created_at": session.created_at,
                "updated_at": session.updated_at,
            }
        )

    @staticmethod
    def _item_to_attendance(item: dict[str, Any]) -> TrainingAttendanceRecord:
        return TrainingAttendanceRecord(
            session_id=item["session_id"],
            player_id=item["player_id"],
            team_id=item["team_id"],
            is_scheduled=bool(item.get("is_scheduled", True)),
            status=AttendanceStatus(item.get("status", AttendanceStatus.NOT_RECORDED)),
            remarks=item.get("remarks"),
            marked_by=item.get("marked_by"),
            updated_at=item.get("updated_at", ""),
        )

    @staticmethod
    def _attendance_to_item(
        rec: TrainingAttendanceRecord, session: TrainingSessionRecord
    ) -> dict[str, Any]:
        return to_dynamo_item(
            {
                "pk": f"SESSION#{rec.session_id}",
                "sk": f"ATT#{rec.player_id}",
                "session_id": rec.session_id,
                "player_id": rec.player_id,
                "team_id": rec.team_id,
                "is_scheduled": bool(rec.is_scheduled),
                "status": str(rec.status),
                "remarks": rec.remarks,
                "marked_by": rec.marked_by,
                "updated_at": rec.updated_at,
                "session_title": session.title,
                "training_type": str(session.training_type),
                "venue": session.venue,
                "session_start_time": session.start_time,
                "session_end_time": session.end_time,
                "session_status": str(session.status),
                "att_sort_key": f"{session.start_time}#{session.session_id}",
            }
        )

    @staticmethod
    def _only_header_lock_failed(exc: TransactionCancelledDomainError) -> bool:
        if not exc.reasons:
            return False
        codes = [r.get("Code") for r in exc.reasons if r.get("Code") not in (None, "None")]
        return bool(codes) and all(c == "ConditionalCheckFailed" for c in codes)

    def _get_attendance_items(self, session_id: str) -> list[dict[str, Any]]:
        return query_all(
            self._table,
            ConsistentRead=True,
            KeyConditionExpression=Key("pk").eq(f"SESSION#{session_id}")
            & Key("sk").begins_with("ATT#"),
        )

    def create_session(
        self, session: TrainingSessionRecord, *, participant_player_ids: list[str] | None = None
    ) -> TrainingSessionRecord:
        p_ids = list(dict.fromkeys(participant_player_ids or []))
        items_to_write: list[dict[str, Any]] = [self._session_to_item(session)]
        for pid in p_ids:
            items_to_write.append(
                self._attendance_to_item(
                    TrainingAttendanceRecord(
                        session_id=session.session_id,
                        player_id=pid,
                        team_id=session.team_id,
                        is_scheduled=True,
                        status=AttendanceStatus.NOT_RECORDED,
                        updated_at=session.created_at,
                    ),
                    session,
                )
            )
        try:
            for chunk_start in range(0, len(items_to_write), 100):
                tx = [
                    {"Put": {"TableName": self._table_name, "Item": item}}
                    for item in items_to_write[chunk_start : chunk_start + 100]
                ]
                transact_write(self._manager, tx, operation="create_session")
            return session
        except Exception as exc:
            raise translate_dynamo_error(exc, operation="create_session") from exc

    def get_by_id(self, session_id: str) -> TrainingSessionRecord | None:
        item = get_item_strong(self._table, pk=f"SESSION#{session_id}", sk="META")
        return self._item_to_session(item) if item else None

    def list_by_team(
        self,
        team_id: str,
        *,
        status: str | None = None,
        training_type: str | None = None,
        start_date: str | None = None,
        end_date: str | None = None,
    ) -> list[TrainingSessionRecord]:
        rows = query_all(
            self._table,
            IndexName="team-session-time-index",
            KeyConditionExpression=Key("team_id").eq(team_id),
            ScanIndexForward=True,
        )
        sessions: list[TrainingSessionRecord] = []
        for row in rows:
            rec = self._item_to_session(row)
            if status and str(rec.status) != status:
                continue
            if training_type and str(rec.training_type) != training_type:
                continue
            if start_date and rec.end_time < start_date:
                continue
            if end_date and rec.start_time > end_date:
                continue
            sessions.append(rec)
        sessions.sort(key=lambda s: s.start_time)
        return sessions

    @staticmethod
    def _apply_updates(
        existing: TrainingSessionRecord, updates: dict[str, Any], now_iso: str
    ) -> TrainingSessionRecord:
        merged = {
            "session_id": existing.session_id,
            "team_id": existing.team_id,
            "title": existing.title,
            "training_type": existing.training_type,
            "coach_user_id": existing.coach_user_id,
            "venue": existing.venue,
            "start_time": existing.start_time,
            "end_time": existing.end_time,
            "status": existing.status,
            "description": existing.description,
            "created_at": existing.created_at,
            "updated_at": now_iso,
        }
        for key, value in updates.items():
            if key in _ALLOWED_SESSION_FIELDS:
                merged[key] = value
        merged["training_type"] = TrainingType(merged["training_type"])
        merged["status"] = SessionStatus(merged["status"])
        return TrainingSessionRecord(**merged)

    def _build_updated_attendance_items(
        self,
        existing_att_items: list[dict[str, Any]],
        updated_session: TrainingSessionRecord,
        *,
        participant_player_ids: list[str] | None,
        now_iso: str,
    ) -> list[dict[str, Any]]:
        by_pid = {it["player_id"]: self._item_to_attendance(it) for it in existing_att_items}
        desired = set(participant_player_ids) if participant_player_ids is not None else None
        out_items: list[dict[str, Any]] = []

        if desired is not None:
            for pid, rec in by_pid.items():
                if pid in desired:
                    rec.is_scheduled = True
                else:
                    rec.is_scheduled = False
                rec.updated_at = now_iso
                out_items.append(self._attendance_to_item(rec, updated_session))
            for pid in desired:
                if pid not in by_pid:
                    new_rec = TrainingAttendanceRecord(
                        session_id=updated_session.session_id,
                        player_id=pid,
                        team_id=updated_session.team_id,
                        is_scheduled=True,
                        status=AttendanceStatus.NOT_RECORDED,
                        updated_at=now_iso,
                    )
                    out_items.append(self._attendance_to_item(new_rec, updated_session))
        else:
            for rec in by_pid.values():
                out_items.append(self._attendance_to_item(rec, updated_session))

        return out_items

    def update_session(
        self,
        session_id: str,
        updates: dict[str, Any],
        *,
        participant_player_ids: list[str] | None = None,
    ) -> TrainingSessionRecord | None:
        item = get_item_strong(self._table, pk=f"SESSION#{session_id}", sk="META")
        if not item:
            return None
        existing = self._item_to_session(item)
        now_iso = datetime.now(timezone.utc).isoformat()
        updated = self._apply_updates(existing, updates, now_iso)
        att_items = self._build_updated_attendance_items(
            self._get_attendance_items(session_id),
            updated,
            participant_player_ids=participant_player_ids,
            now_iso=now_iso,
        )
        all_puts = [self._session_to_item(updated)] + att_items
        for idx in range(0, len(all_puts), 100):
            tx = [{"Put": {"TableName": self._table_name, "Item": x}} for x in all_puts[idx : idx + 100]]
            transact_write(self._manager, tx, operation="update_session")
        return updated

    def get_attendance(self, session_id: str) -> list[TrainingAttendanceRecord]:
        items = self._get_attendance_items(session_id)
        recs = [self._item_to_attendance(it) for it in items]
        recs.sort(key=lambda r: r.player_id)
        return recs

    def upsert_attendance(
        self, session_id: str, team_id: str, records: list[TrainingAttendanceRecord]
    ) -> list[TrainingAttendanceRecord]:
        meta_item = get_item_strong(self._table, pk=f"SESSION#{session_id}", sk="META")
        if not meta_item:
            raise NotFoundError("Training session not found.")
        session = self._item_to_session(meta_item)
        existing_map = {
            it["player_id"]: self._item_to_attendance(it)
            for it in self._get_attendance_items(session_id)
        }

        items_to_put: list[dict[str, Any]] = []
        for rec in records:
            prev = existing_map.get(rec.player_id)
            merged = TrainingAttendanceRecord(
                session_id=session_id,
                player_id=rec.player_id,
                team_id=team_id,
                is_scheduled=prev.is_scheduled if prev is not None else rec.is_scheduled,
                status=rec.status,
                remarks=rec.remarks,
                marked_by=rec.marked_by,
                updated_at=rec.updated_at,
            )
            items_to_put.append(self._attendance_to_item(merged, session))

        for idx in range(0, len(items_to_put), 100):
            tx = [
                {"Put": {"TableName": self._table_name, "Item": x}}
                for x in items_to_put[idx : idx + 100]
            ]
            transact_write(self._manager, tx, operation="upsert_attendance")

        return self.get_attendance(session_id)

    def list_player_attendance(
        self,
        player_id: str,
        *,
        start_date: str | None = None,
        end_date: str | None = None,
    ) -> list[dict[str, Any]]:
        rows = query_all(
            self._table,
            IndexName="player-attendance-index",
            KeyConditionExpression=Key("player_id").eq(player_id),
            ScanIndexForward=True,
        )
        results: list[dict[str, Any]] = []
        for r in rows:
            if r.get("session_status") == "cancelled":
                continue
            s_start = r.get("session_start_time", "")
            if start_date and s_start < start_date:
                continue
            if end_date and s_start > end_date:
                continue
            results.append(
                {
                    "session_id": r["session_id"],
                    "player_id": r["player_id"],
                    "team_id": r["team_id"],
                    "is_scheduled": int(bool(r.get("is_scheduled", True))),
                    "status": r.get("status", "not_recorded"),
                    "remarks": r.get("remarks"),
                    "marked_by": r.get("marked_by"),
                    "updated_at": r.get("updated_at", ""),
                    "title": r.get("session_title", ""),
                    "training_type": r.get("training_type", "fitness"),
                    "venue": r.get("venue", ""),
                    "start_time": s_start,
                    "end_time": r.get("session_end_time", ""),
                    "session_status": r.get("session_status", "scheduled"),
                }
            )
        results.sort(key=lambda x: x["start_time"])
        return results

    def get_scheduled_player_ids(self, session_id: str) -> list[str]:
        items = self._get_attendance_items(session_id)
        return sorted(it["player_id"] for it in items if bool(it.get("is_scheduled", False)))

    def create_session_checked(
        self,
        session: TrainingSessionRecord,
        *,
        participant_player_ids: list[str] | None = None,
    ) -> TrainingSessionRecord:
        p_ids = list(dict.fromkeys(participant_player_ids or []))
        is_active = str(session.status) != str(SessionStatus.CANCELLED)

        if not is_active or len(p_ids) <= _SINGLE_TXN_PLAYER_LIMIT:
            for attempt in range(_MAX_OPTIMISTIC_RETRIES):
                header_versions = (
                    self._schedule_mgr.inspect_and_assert_no_conflicts(
                        team_ids=[session.team_id],
                        venue=session.venue,
                        start_time=session.start_time,
                        end_time=session.end_time,
                        player_ids=p_ids or None,
                    )
                    if is_active
                    else {}
                )
                tx_items: list[dict[str, Any]] = [
                    {
                        "Put": {
                            "TableName": self._table_name,
                            "Item": self._session_to_item(session),
                            "ConditionExpression": "attribute_not_exists(pk)",
                        }
                    }
                ]
                for pid in p_ids:
                    att_rec = TrainingAttendanceRecord(
                        session_id=session.session_id,
                        player_id=pid,
                        team_id=session.team_id,
                        is_scheduled=True,
                        status=AttendanceStatus.NOT_RECORDED,
                        updated_at=session.created_at,
                    )
                    tx_items.append(
                        {"Put": {"TableName": self._table_name, "Item": self._attendance_to_item(att_rec, session)}}
                    )
                if is_active:
                    tx_items.append(
                        self._schedule_mgr.build_event_put(
                            pk=team_schedule_pk(session.team_id),
                            start_time=session.start_time,
                            end_time=session.end_time,
                            event_type="training",
                            event_id=session.session_id,
                            team_id=session.team_id,
                            status=str(session.status),
                        )
                    )
                    if session.venue and session.venue.strip():
                        tx_items.append(
                            self._schedule_mgr.build_event_put(
                                pk=venue_schedule_pk(session.venue),
                                start_time=session.start_time,
                                end_time=session.end_time,
                                event_type="training",
                                event_id=session.session_id,
                                team_id=session.team_id,
                                status=str(session.status),
                            )
                        )
                    for pid in p_ids:
                        tx_items.append(
                            self._schedule_mgr.build_event_put(
                                pk=player_schedule_pk(pid),
                                start_time=session.start_time,
                                end_time=session.end_time,
                                event_type="training",
                                event_id=session.session_id,
                                team_id=session.team_id,
                                status=str(session.status),
                            )
                        )
                    tx_items.extend(self._schedule_mgr.build_header_lock_items(header_versions))

                try:
                    transact_write(
                        self._manager,
                        tx_items,
                        operation="create_session_checked",
                        conflict_message="Training session conflict detected.",
                    )
                    return session
                except TransactionCancelledDomainError as exc:
                    if self._only_header_lock_failed(exc) and attempt + 1 < _MAX_OPTIMISTIC_RETRIES:
                        continue
                    raise ConflictError(
                        "Scheduling conflict detected while confirming training session."
                    ) from exc

            raise ConflictError("Scheduling conflict detected while confirming training session.")

        # >20 participants: Two-Phase Reservation Saga (stays strictly <= 100 tx items/call)
        committed_player_ids: list[str] = []
        phase1_committed = False
        try:
            for attempt in range(_MAX_OPTIMISTIC_RETRIES):
                hdrs = self._schedule_mgr.inspect_and_assert_no_conflicts(
                    team_ids=[session.team_id],
                    venue=session.venue,
                    start_time=session.start_time,
                    end_time=session.end_time,
                    player_ids=p_ids,
                )
                team_venue_hdrs = {
                    k: v
                    for k, v in hdrs.items()
                    if k.startswith("TEAM#") or k.startswith("VENUE#")
                }
                p1_tx: list[dict[str, Any]] = [
                    {
                        "Put": {
                            "TableName": self._table_name,
                            "Item": self._session_to_item(session, scheduling_state="COMMITTING"),
                            "ConditionExpression": "attribute_not_exists(pk)",
                        }
                    },
                    self._schedule_mgr.build_event_put(
                        pk=team_schedule_pk(session.team_id),
                        start_time=session.start_time,
                        end_time=session.end_time,
                        event_type="training",
                        event_id=session.session_id,
                        team_id=session.team_id,
                        status=str(session.status),
                    ),
                ]
                if session.venue and session.venue.strip():
                    p1_tx.append(
                        self._schedule_mgr.build_event_put(
                            pk=venue_schedule_pk(session.venue),
                            start_time=session.start_time,
                            end_time=session.end_time,
                            event_type="training",
                            event_id=session.session_id,
                            team_id=session.team_id,
                            status=str(session.status),
                        )
                    )
                p1_tx.extend(self._schedule_mgr.build_header_lock_items(team_venue_hdrs))
                try:
                    transact_write(self._manager, p1_tx, operation="create_session_saga_p1")
                    phase1_committed = True
                    break
                except TransactionCancelledDomainError as exc:
                    if self._only_header_lock_failed(exc) and attempt + 1 < _MAX_OPTIMISTIC_RETRIES:
                        continue
                    raise ConflictError(
                        "Scheduling conflict detected while reserving team/venue slot."
                    ) from exc

            if not phase1_committed:
                raise ConflictError("Scheduling conflict detected while reserving team/venue slot.")

            for start_idx in range(0, len(p_ids), _SAGA_BATCH_SIZE):
                batch = p_ids[start_idx : start_idx + _SAGA_BATCH_SIZE]
                batch_ok = False
                for attempt in range(_MAX_OPTIMISTIC_RETRIES):
                    p_hdrs = self._schedule_mgr.inspect_and_assert_no_conflicts(
                        team_ids=[],
                        venue=None,
                        start_time=session.start_time,
                        end_time=session.end_time,
                        player_ids=batch,
                        exclude_session_id=session.session_id,
                    )
                    batch_tx: list[dict[str, Any]] = []
                    for pid in batch:
                        att_rec = TrainingAttendanceRecord(
                            session_id=session.session_id,
                            player_id=pid,
                            team_id=session.team_id,
                            is_scheduled=True,
                            status=AttendanceStatus.NOT_RECORDED,
                            updated_at=session.created_at,
                        )
                        batch_tx.append(
                            {
                                "Put": {
                                    "TableName": self._table_name,
                                    "Item": self._attendance_to_item(att_rec, session),
                                }
                            }
                        )
                        batch_tx.append(
                            self._schedule_mgr.build_event_put(
                                pk=player_schedule_pk(pid),
                                start_time=session.start_time,
                                end_time=session.end_time,
                                event_type="training",
                                event_id=session.session_id,
                                team_id=session.team_id,
                                status=str(session.status),
                            )
                        )
                    batch_tx.extend(self._schedule_mgr.build_header_lock_items(p_hdrs))
                    try:
                        transact_write(self._manager, batch_tx, operation="create_session_saga_p2")
                        committed_player_ids.extend(batch)
                        batch_ok = True
                        break
                    except TransactionCancelledDomainError as exc:
                        if self._only_header_lock_failed(exc) and attempt + 1 < _MAX_OPTIMISTIC_RETRIES:
                            continue
                        raise ConflictError(
                            "Player scheduling conflict detected while confirming participants."
                        ) from exc
                if not batch_ok:
                    raise ConflictError(
                        "Player scheduling conflict detected while confirming participants."
                    )

            self._table.update_item(
                Key={"pk": f"SESSION#{session.session_id}", "sk": "META"},
                UpdateExpression="SET scheduling_state = :act",
                ConditionExpression="scheduling_state = :comm",
                ExpressionAttributeValues={":act": "ACTIVE", ":comm": "COMMITTING"},
            )
            return session
        except Exception:
            if phase1_committed:
                self._rollback_session_saga(session, committed_player_ids)
            raise

    def _rollback_session_saga(
        self, session: TrainingSessionRecord, committed_player_ids: list[str]
    ) -> None:
        """Compensating rollback for partial Phase-2 training session reservation failures."""
        sched_table = self._manager.table("schedules")
        try:
            sched_table.delete_item(
                Key={
                    "pk": team_schedule_pk(session.team_id),
                    "sk": event_sk(session.start_time, "training", session.session_id),
                }
            )
            if session.venue and session.venue.strip():
                sched_table.delete_item(
                    Key={
                        "pk": venue_schedule_pk(session.venue),
                        "sk": event_sk(session.start_time, "training", session.session_id),
                    }
                )
            for pid in committed_player_ids:
                sched_table.delete_item(
                    Key={
                        "pk": player_schedule_pk(pid),
                        "sk": event_sk(session.start_time, "training", session.session_id),
                    }
                )
                self._table.delete_item(
                    Key={"pk": f"SESSION#{session.session_id}", "sk": f"ATT#{pid}"}
                )
            self._table.delete_item(
                Key={"pk": f"SESSION#{session.session_id}", "sk": "META"}
            )
        except Exception:
            # Best-effort rollback; re-raise original error cleanly
            pass

    def update_session_checked(
        self,
        session_id: str,
        updates: dict[str, Any],
        *,
        participant_player_ids: list[str] | None = None,
        team_id: str,
        venue_to_check: str | None,
        start_time: str,
        end_time: str,
        check_conflicts: bool = True,
    ) -> TrainingSessionRecord | None:
        for attempt in range(_MAX_OPTIMISTIC_RETRIES):
            meta_item = get_item_strong(self._table, pk=f"SESSION#{session_id}", sk="META")
            if not meta_item:
                return None
            existing = self._item_to_session(meta_item)
            existing_att = self._get_attendance_items(session_id)
            old_scheduled_ids = [
                it["player_id"] for it in existing_att if bool(it.get("is_scheduled", False))
            ]

            now_iso = datetime.now(timezone.utc).isoformat()
            updated = self._apply_updates(existing, updates, now_iso)
            target_player_ids = (
                list(dict.fromkeys(participant_player_ids))
                if participant_player_ids is not None
                else old_scheduled_ids
            )
            new_is_active = str(updated.status) != str(SessionStatus.CANCELLED)

            header_versions: dict[str, int] = {}
            if check_conflicts and new_is_active:
                header_versions = self._schedule_mgr.inspect_and_assert_no_conflicts(
                    team_ids=[team_id],
                    venue=venue_to_check,
                    start_time=start_time,
                    end_time=end_time,
                    player_ids=target_player_ids or None,
                    exclude_session_id=session_id,
                )

            att_items = self._build_updated_attendance_items(
                existing_att,
                updated,
                participant_player_ids=participant_player_ids,
                now_iso=now_iso,
            )

            ops_by_key: dict[tuple[str, str], dict[str, Any]] = {}
            if str(existing.status) != str(SessionStatus.CANCELLED):
                old_pks = [team_schedule_pk(existing.team_id)]
                if existing.venue and existing.venue.strip():
                    old_pks.append(venue_schedule_pk(existing.venue))
                old_pks.extend(player_schedule_pk(pid) for pid in old_scheduled_ids)
                for pk in dict.fromkeys(old_pks):
                    sk = event_sk(existing.start_time, "training", session_id)
                    ops_by_key[(pk, sk)] = self._schedule_mgr.build_event_delete(
                        pk=pk, start_time=existing.start_time, event_type="training", event_id=session_id
                    )

            if new_is_active:
                new_pks = [team_schedule_pk(updated.team_id)]
                if updated.venue and updated.venue.strip():
                    new_pks.append(venue_schedule_pk(updated.venue))
                new_pks.extend(player_schedule_pk(pid) for pid in target_player_ids)
                for pk in dict.fromkeys(new_pks):
                    sk = event_sk(updated.start_time, "training", session_id)
                    ops_by_key[(pk, sk)] = self._schedule_mgr.build_event_put(
                        pk=pk,
                        start_time=updated.start_time,
                        end_time=updated.end_time,
                        event_type="training",
                        event_id=session_id,
                        team_id=updated.team_id,
                        status=str(updated.status),
                    )

            meta_put = {
                "Put": {
                    "TableName": self._table_name,
                    "Item": self._session_to_item(updated),
                    "ConditionExpression": "attribute_exists(pk) AND updated_at = :prev_ua",
                    "ExpressionAttributeValues": to_dynamo_value(
                        {":prev_ua": existing.updated_at}
                    ),
                }
            }
            all_tx: list[dict[str, Any]] = [meta_put]
            all_tx.extend({"Put": {"TableName": self._table_name, "Item": x}} for x in att_items)
            all_tx.extend(ops_by_key.values())
            all_tx.extend(self._schedule_mgr.build_header_lock_items(header_versions))

            if len(all_tx) <= 100:
                try:
                    transact_write(
                        self._manager,
                        all_tx,
                        operation="update_session_checked",
                        conflict_message="Training session update conflict detected.",
                    )
                    return updated
                except TransactionCancelledDomainError as exc:
                    if self._only_header_lock_failed(exc) and attempt + 1 < _MAX_OPTIMISTIC_RETRIES:
                        continue
                    raise ConflictError(
                        "Concurrent session update or scheduling conflict detected."
                    ) from exc
            else:
                # Apply in bounded chunks preserving conflict check header locks first
                sched_plus_hdr = list(ops_by_key.values()) + self._schedule_mgr.build_header_lock_items(
                    header_versions
                )
                first_tx: list[dict[str, Any]] = [meta_put]
                remaining_cap = 100 - len(first_tx)
                if len(sched_plus_hdr) <= remaining_cap:
                    first_tx.extend(sched_plus_hdr)
                    try:
                        transact_write(self._manager, first_tx, operation="update_session_checked_hdr")
                    except TransactionCancelledDomainError as exc:
                        if self._only_header_lock_failed(exc) and attempt + 1 < _MAX_OPTIMISTIC_RETRIES:
                            continue
                        raise ConflictError(
                            "Concurrent session update or scheduling conflict detected."
                        ) from exc
                    for idx in range(0, len(att_items), 100):
                        tx = [
                            {"Put": {"TableName": self._table_name, "Item": x}}
                            for x in att_items[idx : idx + 100]
                        ]
                        transact_write(self._manager, tx, operation="update_session_checked_att")
                    return updated
                else:
                    transact_write(self._manager, [meta_put], operation="update_session_checked_meta")
                    for idx in range(0, len(sched_plus_hdr), 100):
                        transact_write(
                            self._manager,
                            sched_plus_hdr[idx : idx + 100],
                            operation="update_session_checked_sched",
                        )
                    for idx in range(0, len(att_items), 100):
                        tx = [
                            {"Put": {"TableName": self._table_name, "Item": x}}
                            for x in att_items[idx : idx + 100]
                        ]
                        transact_write(self._manager, tx, operation="update_session_checked_att")
                    return updated

        raise ConflictError("Concurrent session update or scheduling conflict detected.")
