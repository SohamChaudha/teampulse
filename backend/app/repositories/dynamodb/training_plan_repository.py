"""DynamoDB `teampulse_training_plans` repository with atomic plan-session scheduling."""

from datetime import datetime, timezone
from typing import Any

from boto3.dynamodb.conditions import Key

from app.core.exceptions import ConflictError, NotFoundError
from app.models.domain import (
    AttendanceStatus,
    TrainingAttendanceRecord,
    TrainingPlanRecord,
    TrainingPlanScope,
    TrainingPlanStatus,
    TrainingSessionRecord,
)
from app.repositories.base import TrainingPlanRepository
from app.repositories.dynamodb.training_repository import DynamoTrainingRepository
from app.repositories.dynamodb_client import DynamoDbClientManager, translate_dynamo_error
from app.repositories.dynamodb_schedule_manager import (
    DynamoScheduleManager,
    player_schedule_pk,
    team_schedule_pk,
    venue_schedule_pk,
)
from app.repositories.dynamodb_utils import (
    TransactionCancelledDomainError,
    batch_get_all,
    get_item_strong,
    query_all,
    resolve_single_via_keys_gsi,
    to_dynamo_item,
    to_dynamo_value,
    transact_write,
)

_SINGLE_TXN_PLAYER_LIMIT = 20
_MAX_OPTIMISTIC_RETRIES = 3


class DynamoTrainingPlanRepository(TrainingPlanRepository):
    """Persist training plans, embedded session links, and atomic plan-session scheduling."""

    def __init__(self, manager: DynamoDbClientManager) -> None:
        self._manager = manager
        self._table_name = manager.table_name("training_plans")
        self._table = manager.table("training_plans")
        self._session_table_name = manager.table_name("training_sessions")
        self._schedule_mgr = DynamoScheduleManager(manager)

    @staticmethod
    def _item_to_plan(item: dict[str, Any]) -> TrainingPlanRecord:
        links = sorted(
            item.get("linked_sessions", []),
            key=lambda x: (int(x.get("activity_index", 0)), x.get("created_at", "")),
        )
        return TrainingPlanRecord(
            plan_id=item["plan_id"],
            team_id=item["team_id"],
            target_type=item["target_type"],
            player_id=item.get("player_id"),
            target_player_ids=list(item.get("target_player_ids") or []),
            title=item["title"],
            plan_scope=TrainingPlanScope(item["plan_scope"]),
            duration_days=int(item["duration_days"]),
            match_format=item.get("match_format"),
            analysis_period_start=item.get("analysis_period_start"),
            analysis_period_end=item.get("analysis_period_end"),
            objectives=item["objectives"],
            evidence_snapshot=dict(item.get("evidence_snapshot") or {}),
            activities=list(item.get("activities") or []),
            baseline_metrics=dict(item.get("baseline_metrics") or {}),
            status=TrainingPlanStatus(item["status"]),
            source=item.get("source", "ai_generated"),
            version=int(item.get("version", 1)),
            created_by=item["created_by"],
            approved_by=item.get("approved_by"),
            approved_at=item.get("approved_at"),
            created_at=item.get("created_at", ""),
            updated_at=item.get("updated_at", ""),
            linked_session_ids=[link["session_id"] for link in links],
        )

    @staticmethod
    def _plan_to_item(
        plan: TrainingPlanRecord, *, linked_sessions: list[dict[str, Any]] | None = None
    ) -> dict[str, Any]:
        return to_dynamo_item(
            {
                "pk": f"TEAM#{plan.team_id}",
                "sk": f"PLAN#{plan.plan_id}",
                "plan_id": plan.plan_id,
                "team_id": plan.team_id,
                "target_type": plan.target_type,
                "player_id": plan.player_id,
                "target_player_ids": list(plan.target_player_ids),
                "title": plan.title,
                "plan_scope": str(plan.plan_scope),
                "duration_days": int(plan.duration_days),
                "match_format": plan.match_format,
                "analysis_period_start": plan.analysis_period_start,
                "analysis_period_end": plan.analysis_period_end,
                "objectives": plan.objectives,
                "evidence_snapshot": plan.evidence_snapshot,
                "activities": plan.activities,
                "baseline_metrics": plan.baseline_metrics,
                "status": str(plan.status),
                "source": plan.source,
                "version": int(plan.version),
                "created_by": plan.created_by,
                "approved_by": plan.approved_by,
                "approved_at": plan.approved_at,
                "created_at": plan.created_at,
                "updated_at": plan.updated_at,
                "linked_sessions": linked_sessions if linked_sessions is not None else [],
            }
        )

    @staticmethod
    def _only_header_lock_failed(exc: TransactionCancelledDomainError) -> bool:
        if not exc.reasons:
            return False
        codes = [r.get("Code") for r in exc.reasons if r.get("Code") not in (None, "None")]
        return bool(codes) and all(c == "ConditionalCheckFailed" for c in codes)

    def _resolve_plan_item(self, plan_id: str) -> dict[str, Any] | None:
        return resolve_single_via_keys_gsi(
            self._manager,
            "training_plans",
            index_name="plan-id-index",
            key_condition=Key("plan_id").eq(plan_id),
        )

    def create(self, plan: TrainingPlanRecord) -> TrainingPlanRecord:
        item = self._plan_to_item(plan, linked_sessions=[])
        try:
            self._table.put_item(
                Item=item,
                ConditionExpression="attribute_not_exists(sk)",
            )
            return plan
        except Exception as exc:
            raise translate_dynamo_error(exc, operation="create_training_plan") from exc

    def get_by_id(self, plan_id: str) -> TrainingPlanRecord | None:
        item = self._resolve_plan_item(plan_id)
        return self._item_to_plan(item) if item else None

    def list_by_team(
        self, team_id: str, *, player_id: str | None = None, status: str | None = None
    ) -> list[TrainingPlanRecord]:
        rows = query_all(
            self._table,
            ConsistentRead=True,
            KeyConditionExpression=Key("pk").eq(f"TEAM#{team_id}")
            & Key("sk").begins_with("PLAN#"),
        )
        results: list[TrainingPlanRecord] = []
        for row in rows:
            plan = self._item_to_plan(row)
            if status and str(plan.status) != status:
                continue
            if player_id is not None:
                if plan.player_id != player_id and player_id not in plan.target_player_ids:
                    continue
            results.append(plan)
        results.sort(key=lambda p: (p.updated_at, p.created_at), reverse=True)
        return results

    def update(self, plan: TrainingPlanRecord) -> TrainingPlanRecord:
        existing = self._resolve_plan_item(plan.plan_id)
        if not existing:
            raise NotFoundError("Training plan not found.")
        linked_sessions = list(existing.get("linked_sessions") or [])
        item = self._plan_to_item(plan, linked_sessions=linked_sessions)
        try:
            self._table.put_item(Item=item)
        except Exception as exc:
            raise translate_dynamo_error(exc, operation="update_training_plan") from exc
        updated = self._item_to_plan(item)
        plan.linked_session_ids = updated.linked_session_ids
        return plan

    def link_session(
        self, plan_id: str, session_id: str, *, activity_index: int = 0, created_at: str
    ) -> None:
        item = self._resolve_plan_item(plan_id)
        if not item:
            raise NotFoundError("Training plan not found.")
        links = list(item.get("linked_sessions") or [])
        if any(lnk.get("session_id") == session_id for lnk in links):
            return
        links.append(
            {
                "session_id": session_id,
                "activity_index": int(activity_index),
                "created_at": created_at,
            }
        )
        try:
            self._table.update_item(
                Key={"pk": item["pk"], "sk": item["sk"]},
                UpdateExpression="SET linked_sessions = :ls",
                ExpressionAttributeValues={":ls": to_dynamo_value(links)},
            )
        except Exception as exc:
            raise translate_dynamo_error(exc, operation="link_session") from exc

    def list_linked_session_links(self, plan_id: str) -> list[dict[str, Any]]:
        item = self._resolve_plan_item(plan_id)
        if not item:
            return []
        links = list(item.get("linked_sessions") or [])
        if not links:
            return []

        keys = [{"pk": f"SESSION#{lnk['session_id']}", "sk": "META"} for lnk in links]
        sessions = batch_get_all(
            self._manager, "training_sessions", keys, consistent_read=True
        )
        sess_map = {s["session_id"]: s for s in sessions}

        joined: list[dict[str, Any]] = []
        for lnk in links:
            sid = lnk["session_id"]
            sess = sess_map.get(sid)
            if not sess:
                continue
            joined.append(
                {
                    "plan_id": plan_id,
                    "session_id": sid,
                    "activity_index": int(lnk.get("activity_index", 0)),
                    "created_at": lnk.get("created_at", ""),
                    "session_title": sess["title"],
                    "training_type": sess["training_type"],
                    "venue": sess["venue"],
                    "start_time": sess["start_time"],
                    "end_time": sess["end_time"],
                    "session_status": sess["status"],
                }
            )
        joined.sort(key=lambda r: (r["activity_index"], r["start_time"]))
        return joined

    def schedule_session_checked(
        self,
        plan_id: str,
        session: TrainingSessionRecord,
        *,
        activity_index: int = 0,
        participant_player_ids: list[str] | None = None,
    ) -> tuple[TrainingPlanRecord, TrainingSessionRecord]:
        p_ids = list(dict.fromkeys(participant_player_ids or []))
        now_iso = datetime.now(timezone.utc).isoformat()

        if len(p_ids) <= _SINGLE_TXN_PLAYER_LIMIT:
            for attempt in range(_MAX_OPTIMISTIC_RETRIES):
                plan_item = self._resolve_plan_item(plan_id)
                if not plan_item:
                    raise NotFoundError("Training plan not found.")
                existing_links = list(plan_item.get("linked_sessions") or [])
                if not any(lnk.get("session_id") == session.session_id for lnk in existing_links):
                    existing_links.append(
                        {
                            "session_id": session.session_id,
                            "activity_index": int(activity_index),
                            "created_at": now_iso,
                        }
                    )

                header_versions = self._schedule_mgr.inspect_and_assert_no_conflicts(
                    team_ids=[session.team_id],
                    venue=session.venue,
                    start_time=session.start_time,
                    end_time=session.end_time,
                    player_ids=p_ids or None,
                )

                tx_items: list[dict[str, Any]] = [
                    {
                        "Put": {
                            "TableName": self._session_table_name,
                            "Item": DynamoTrainingRepository._session_to_item(session),
                            "ConditionExpression": "attribute_not_exists(pk)",
                        }
                    }
                ]
                for pid in p_ids:
                    att = TrainingAttendanceRecord(
                        session_id=session.session_id,
                        player_id=pid,
                        team_id=session.team_id,
                        is_scheduled=True,
                        status=AttendanceStatus.NOT_RECORDED,
                        updated_at=session.created_at,
                    )
                    tx_items.append(
                        {
                            "Put": {
                                "TableName": self._session_table_name,
                                "Item": DynamoTrainingRepository._attendance_to_item(att, session),
                            }
                        }
                    )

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

                next_status = (
                    str(TrainingPlanStatus.ACTIVE)
                    if plan_item.get("status") == str(TrainingPlanStatus.APPROVED)
                    else plan_item.get("status")
                )
                next_updated_at = (
                    now_iso
                    if plan_item.get("status") == str(TrainingPlanStatus.APPROVED)
                    else plan_item.get("updated_at")
                )
                tx_items.append(
                    {
                        "Update": {
                            "TableName": self._table_name,
                            "Key": {"pk": plan_item["pk"], "sk": plan_item["sk"]},
                            "UpdateExpression": "SET linked_sessions = :ls, #st = :nst, updated_at = :nua",
                            "ConditionExpression": "attribute_exists(pk) AND updated_at = :prev_ua",
                            "ExpressionAttributeNames": {"#st": "status"},
                            "ExpressionAttributeValues": {
                                ":ls": to_dynamo_value(existing_links),
                                ":nst": next_status,
                                ":nua": next_updated_at,
                                ":prev_ua": plan_item.get("updated_at"),
                            },
                        }
                    }
                )

                try:
                    transact_write(
                        self._manager,
                        tx_items,
                        operation="plan_schedule_session_checked",
                        conflict_message="Training plan or schedule conflict detected.",
                    )
                    updated_plan = get_item_strong(
                        self._table, pk=plan_item["pk"], sk=plan_item["sk"]
                    )
                    assert updated_plan is not None
                    return self._item_to_plan(updated_plan), session
                except TransactionCancelledDomainError as exc:
                    if self._only_header_lock_failed(exc) and attempt + 1 < _MAX_OPTIMISTIC_RETRIES:
                        continue
                    raise ConflictError(
                        "Concurrent plan update or scheduling conflict detected."
                    ) from exc

            raise ConflictError("Concurrent plan update or scheduling conflict detected.")

        # >20 participants fallback: reserve session via saga then link plan
        plan_item = self._resolve_plan_item(plan_id)
        if not plan_item:
            raise NotFoundError("Training plan not found.")
        training_repo = DynamoTrainingRepository(self._manager)
        created_session = training_repo.create_session_checked(
            session, participant_player_ids=p_ids
        )
        try:
            self.link_session(
                plan_id, created_session.session_id, activity_index=activity_index, created_at=now_iso
            )
            if plan_item.get("status") == str(TrainingPlanStatus.APPROVED):
                self._table.update_item(
                    Key={"pk": plan_item["pk"], "sk": plan_item["sk"]},
                    UpdateExpression="SET #st = :act, updated_at = :u",
                    ExpressionAttributeNames={"#st": "status"},
                    ExpressionAttributeValues={
                        ":act": str(TrainingPlanStatus.ACTIVE),
                        ":u": now_iso,
                    },
                )
            refreshed = self._resolve_plan_item(plan_id)
            assert refreshed is not None
            return self._item_to_plan(refreshed), created_session
        except Exception:
            training_repo._rollback_session_saga(created_session, p_ids)
            raise
