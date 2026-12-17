"""DynamoDB `teampulse_ai_conversations` repository (conversations, messages, atomic actions, IDEMP# locks)."""

from typing import Any

from boto3.dynamodb.conditions import Key

from app.core.exceptions import ConflictError
from app.models.domain import (
    AiConversationRecord,
    AiMessageRecord,
    AiPendingActionRecord,
    PendingActionStatus,
)
from app.repositories.base import AiRepository
from app.repositories.dynamodb_client import DynamoDbClientManager, translate_dynamo_error
from app.repositories.dynamodb_utils import (
    TransactionCancelledDomainError,
    get_item_strong,
    iso_to_epoch,
    query_all,
    resolve_single_via_keys_gsi,
    to_dynamo_item,
    to_dynamo_value,
    transact_write,
)

_ACTION_IDEMP_RETENTION_SECONDS = 86400


class DynamoAiRepository(AiRepository):
    """Persist AI conversations, ordered messages, TTL attributes, and atomic pending actions."""

    def __init__(self, manager: DynamoDbClientManager) -> None:
        self._manager = manager
        self._table_name = manager.table_name("ai_conversations")
        self._table = manager.table("ai_conversations")

    @staticmethod
    def _item_to_conversation(item: dict[str, Any]) -> AiConversationRecord:
        return AiConversationRecord(
            conversation_id=item["conversation_id"],
            user_id=item["user_id"],
            team_id=item["team_id"],
            title=item["title"],
            timezone=item.get("timezone", "UTC"),
            created_at=item.get("created_at", ""),
            updated_at=item.get("updated_at", ""),
            expires_at=item.get("expires_at", ""),
            is_deleted=bool(item.get("is_deleted", False)),
        )

    @staticmethod
    def _item_to_message(item: dict[str, Any]) -> AiMessageRecord:
        return AiMessageRecord(
            message_id=item["message_id"],
            conversation_id=item["conversation_id"],
            role=item["role"],
            content=item["content"],
            structured_data=item.get("structured_data"),
            action_id=item.get("linked_action_id"),
            created_at=item.get("created_at", ""),
        )

    @staticmethod
    def _item_to_action(item: dict[str, Any]) -> AiPendingActionRecord:
        return AiPendingActionRecord(
            action_id=item["action_id"],
            conversation_id=item["conversation_id"],
            user_id=item["user_id"],
            team_id=item["team_id"],
            action_type=item["action_type"],
            summary=item["summary"],
            payload=dict(item.get("payload") or {}),
            status=PendingActionStatus(item["status"]),
            idempotency_key=item["idempotency_key"],
            created_at=item.get("created_at", ""),
            expires_at=item.get("expires_at", ""),
            resolved_at=item.get("resolved_at"),
            result=item.get("result"),
            error_message=item.get("error_message"),
        )

    def create_conversation(self, conv: AiConversationRecord) -> AiConversationRecord:
        ttl = iso_to_epoch(conv.expires_at) if conv.expires_at else None
        item = to_dynamo_item(
            {
                "pk": f"CONV#{conv.conversation_id}",
                "sk": "META",
                "conversation_id": conv.conversation_id,
                "user_id": conv.user_id,
                "team_id": conv.team_id,
                "title": conv.title,
                "timezone": conv.timezone,
                "created_at": conv.created_at,
                "updated_at": conv.updated_at,
                # conv_updated_at exists ONLY on META so user-conv-index cleanly projects conversations
                "conv_updated_at": conv.updated_at,
                "expires_at": conv.expires_at,
                "is_deleted": bool(conv.is_deleted),
                "ttl_epoch": ttl,
            }
        )
        try:
            self._table.put_item(Item=item, ConditionExpression="attribute_not_exists(pk)")
            return conv
        except Exception as exc:
            raise translate_dynamo_error(exc, operation="create_conversation") from exc

    def get_conversation(
        self, conversation_id: str, *, include_deleted: bool = False
    ) -> AiConversationRecord | None:
        item = get_item_strong(self._table, pk=f"CONV#{conversation_id}", sk="META")
        if not item:
            return None
        conv = self._item_to_conversation(item)
        if not include_deleted and conv.is_deleted:
            return None
        return conv

    def list_conversations(
        self, user_id: str, *, team_id: str | None = None
    ) -> list[AiConversationRecord]:
        rows = query_all(
            self._table,
            IndexName="user-conv-index",
            KeyConditionExpression=Key("user_id").eq(user_id),
            ScanIndexForward=False,
        )
        convs: list[AiConversationRecord] = []
        for row in rows:
            conv = self._item_to_conversation(row)
            if conv.is_deleted:
                continue
            if team_id is not None and conv.team_id != team_id:
                continue
            convs.append(conv)
        convs.sort(key=lambda c: c.updated_at, reverse=True)
        return convs

    def touch_conversation(self, conversation_id: str, *, updated_at: str) -> None:
        try:
            self._table.update_item(
                Key={"pk": f"CONV#{conversation_id}", "sk": "META"},
                UpdateExpression="SET updated_at = :u, conv_updated_at = :u",
                ExpressionAttributeValues={":u": updated_at},
            )
        except Exception as exc:
            raise translate_dynamo_error(exc, operation="touch_conversation") from exc

    def soft_delete_conversation(self, conversation_id: str, *, now_iso: str) -> bool:
        item = get_item_strong(self._table, pk=f"CONV#{conversation_id}", sk="META")
        if not item or bool(item.get("is_deleted", False)):
            return False

        actions = query_all(
            self._table,
            ConsistentRead=True,
            KeyConditionExpression=Key("pk").eq(f"CONV#{conversation_id}")
            & Key("sk").begins_with("ACTION#"),
        )
        pending_actions = [
            a for a in actions if a.get("status") == str(PendingActionStatus.PENDING)
        ]

        tx_items: list[dict[str, Any]] = [
            {
                "Update": {
                    "TableName": self._table_name,
                    "Key": {"pk": f"CONV#{conversation_id}", "sk": "META"},
                    "UpdateExpression": "SET is_deleted = :del, updated_at = :now, conv_updated_at = :now",
                    "ConditionExpression": "attribute_exists(pk) AND is_deleted = :not_del",
                    "ExpressionAttributeValues": {
                        ":del": True,
                        ":now": now_iso,
                        ":not_del": False,
                    },
                }
            }
        ]
        for pa in pending_actions[:99]:
            tx_items.append(
                {
                    "Update": {
                        "TableName": self._table_name,
                        "Key": {"pk": pa["pk"], "sk": pa["sk"]},
                        "UpdateExpression": "SET #st = :exp, resolved_at = :now",
                        "ExpressionAttributeNames": {"#st": "status"},
                        "ExpressionAttributeValues": {
                            ":exp": str(PendingActionStatus.EXPIRED),
                            ":now": now_iso,
                        },
                    }
                }
            )
        try:
            transact_write(self._manager, tx_items, operation="soft_delete_conversation")
            return True
        except TransactionCancelledDomainError:
            return False

    def add_message(self, msg: AiMessageRecord) -> AiMessageRecord:
        # Store action reference as `linked_action_id` so ONLY ACTION# items populate action-id-index
        msg_item = to_dynamo_item(
            {
                "pk": f"CONV#{msg.conversation_id}",
                "sk": f"MSG#{msg.created_at}#{msg.message_id}",
                "message_id": msg.message_id,
                "conversation_id": msg.conversation_id,
                "role": msg.role,
                "content": msg.content,
                "structured_data": msg.structured_data,
                "linked_action_id": msg.action_id,
                "created_at": msg.created_at,
            }
        )
        tx_items = [
            {"Put": {"TableName": self._table_name, "Item": msg_item}},
            {
                "Update": {
                    "TableName": self._table_name,
                    "Key": {"pk": f"CONV#{msg.conversation_id}", "sk": "META"},
                    "UpdateExpression": "SET updated_at = :u, conv_updated_at = :u",
                    "ExpressionAttributeValues": {":u": msg.created_at},
                }
            },
        ]
        try:
            transact_write(self._manager, tx_items, operation="add_message")
            return msg
        except Exception as exc:
            raise translate_dynamo_error(exc, operation="add_message") from exc

    def list_messages(self, conversation_id: str, *, limit: int = 50) -> list[AiMessageRecord]:
        try:
            resp = self._table.query(
                ConsistentRead=True,
                KeyConditionExpression=Key("pk").eq(f"CONV#{conversation_id}")
                & Key("sk").begins_with("MSG#"),
                ScanIndexForward=False,
                Limit=limit,
            )
            items = resp.get("Items", [])
            from app.repositories.dynamodb_utils import from_dynamo_value

            msgs = [self._item_to_message(from_dynamo_value(r)) for r in items]
            msgs.sort(key=lambda m: (m.created_at, m.message_id))
            return msgs
        except Exception as exc:
            raise translate_dynamo_error(exc, operation="list_messages") from exc

    def create_pending_action(self, action: AiPendingActionRecord) -> AiPendingActionRecord:
        ttl = (
            iso_to_epoch(action.expires_at) + _ACTION_IDEMP_RETENTION_SECONDS
            if action.expires_at
            else None
        )
        item = to_dynamo_item(
            {
                "pk": f"CONV#{action.conversation_id}",
                "sk": f"ACTION#{action.action_id}",
                "action_id": action.action_id,
                "conversation_id": action.conversation_id,
                "user_id": action.user_id,
                "team_id": action.team_id,
                "action_type": action.action_type,
                "summary": action.summary,
                "payload": action.payload,
                "status": str(action.status),
                "idempotency_key": action.idempotency_key,
                "created_at": action.created_at,
                "expires_at": action.expires_at,
                "resolved_at": action.resolved_at,
                "result": action.result,
                "error_message": action.error_message,
                "ttl_epoch": ttl,
            }
        )
        try:
            self._table.put_item(
                Item=item,
                ConditionExpression="attribute_not_exists(sk)",
            )
            return action
        except Exception as exc:
            raise translate_dynamo_error(exc, operation="create_pending_action") from exc

    def _resolve_action_item(self, action_id: str) -> dict[str, Any] | None:
        return resolve_single_via_keys_gsi(
            self._manager,
            "ai_conversations",
            index_name="action-id-index",
            key_condition=Key("action_id").eq(action_id),
        )

    def get_pending_action(self, action_id: str) -> AiPendingActionRecord | None:
        item = self._resolve_action_item(action_id)
        return self._item_to_action(item) if item else None

    def list_pending_actions(self, conversation_id: str) -> list[AiPendingActionRecord]:
        rows = query_all(
            self._table,
            ConsistentRead=True,
            KeyConditionExpression=Key("pk").eq(f"CONV#{conversation_id}")
            & Key("sk").begins_with("ACTION#"),
        )
        actions = [self._item_to_action(r) for r in rows]
        actions.sort(key=lambda a: a.created_at, reverse=True)
        return actions

    def _expire_if_pending(
        self, pk: str, sk: str, *, now_iso: str, current: AiPendingActionRecord
    ) -> AiPendingActionRecord:
        try:
            self._table.update_item(
                Key={"pk": pk, "sk": sk},
                UpdateExpression="SET #st = :exp, resolved_at = :now",
                ConditionExpression="#st = :pend",
                ExpressionAttributeNames={"#st": "status"},
                ExpressionAttributeValues={
                    ":exp": str(PendingActionStatus.EXPIRED),
                    ":now": now_iso,
                    ":pend": str(PendingActionStatus.PENDING),
                },
            )
        except Exception:
            pass
        refreshed = get_item_strong(self._table, pk=pk, sk=sk)
        return self._item_to_action(refreshed) if refreshed else current

    def claim_pending_action_for_execution(
        self, action_id: str, *, user_id: str, now_iso: str
    ) -> tuple[str, AiPendingActionRecord | None]:
        """Atomically transition PENDING->EXECUTING paired with an IDEMP# lock item."""
        item = self._resolve_action_item(action_id)
        if not item:
            return ("not_found", None)
        pk, sk = item["pk"], item["sk"]
        record = self._item_to_action(item)
        if record.user_id != user_id:
            return ("forbidden", record)

        if record.status == PendingActionStatus.PENDING and record.expires_at <= now_iso:
            expired = self._expire_if_pending(pk, sk, now_iso=now_iso, current=record)
            return ("expired", expired)

        if record.status != PendingActionStatus.PENDING:
            return (f"already_{record.status}", record)

        idemp_ttl = (
            iso_to_epoch(record.expires_at) + _ACTION_IDEMP_RETENTION_SECONDS
            if record.expires_at
            else None
        )
        tx_items: list[dict[str, Any]] = [
            {
                "Update": {
                    "TableName": self._table_name,
                    "Key": {"pk": pk, "sk": sk},
                    "UpdateExpression": "SET #st = :exec",
                    "ConditionExpression": "user_id = :uid AND #st = :pend AND expires_at > :now",
                    "ExpressionAttributeNames": {"#st": "status"},
                    "ExpressionAttributeValues": {
                        ":exec": str(PendingActionStatus.EXECUTING),
                        ":uid": user_id,
                        ":pend": str(PendingActionStatus.PENDING),
                        ":now": now_iso,
                    },
                }
            },
            {
                "Put": {
                    "TableName": self._table_name,
                    # Note: omit `action_id` here so action-id-index never collides with IDEMP#
                    "Item": to_dynamo_item(
                        {
                            "pk": f"IDEMP#{record.idempotency_key}",
                            "sk": "META",
                            "target_action_id": record.action_id,
                            "user_id": record.user_id,
                            "created_at": now_iso,
                            "ttl_epoch": idemp_ttl,
                        }
                    ),
                    "ConditionExpression": "attribute_not_exists(pk)",
                }
            },
        ]
        try:
            transact_write(
                self._manager,
                tx_items,
                operation="claim_pending_action",
                conflict_message="Action already claimed or expired.",
            )
        except TransactionCancelledDomainError:
            latest_item = get_item_strong(self._table, pk=pk, sk=sk)
            if not latest_item:
                return ("not_found", None)
            latest = self._item_to_action(latest_item)
            if latest.status == PendingActionStatus.PENDING and latest.expires_at <= now_iso:
                latest = self._expire_if_pending(pk, sk, now_iso=now_iso, current=latest)
                return ("expired", latest)
            return (f"already_{latest.status}", latest)

        claimed_item = get_item_strong(self._table, pk=pk, sk=sk)
        return ("claimed", self._item_to_action(claimed_item) if claimed_item else record)

    def complete_pending_action(
        self,
        action_id: str,
        *,
        status: str,
        resolved_at: str,
        result: dict[str, Any] | None = None,
        error_message: str | None = None,
    ) -> AiPendingActionRecord | None:
        item = self._resolve_action_item(action_id)
        if not item:
            return None
        pk, sk = item["pk"], item["sk"]
        sets = ["#st = :st", "resolved_at = :ra"]
        removes: list[str] = []
        vals: dict[str, Any] = {":st": status, ":ra": resolved_at}
        if result is not None:
            sets.append("#res = :res")
            vals[":res"] = to_dynamo_value(result)
        else:
            removes.append("#res")
        if error_message is not None:
            sets.append("error_message = :em")
            vals[":em"] = error_message
        else:
            removes.append("error_message")

        names: dict[str, str] = {"#st": "status"}
        if result is not None or "#res" in removes:
            names["#res"] = "result"

        expr = f"SET {', '.join(sets)}"
        if removes:
            expr += f" REMOVE {', '.join(removes)}"
        try:
            self._table.update_item(
                Key={"pk": pk, "sk": sk},
                UpdateExpression=expr,
                ExpressionAttributeNames=names,
                ExpressionAttributeValues=vals,
            )
            latest = get_item_strong(self._table, pk=pk, sk=sk)
            return self._item_to_action(latest) if latest else None
        except Exception as exc:
            raise translate_dynamo_error(exc, operation="complete_pending_action") from exc

    def reject_pending_action(
        self, action_id: str, *, user_id: str, now_iso: str
    ) -> tuple[str, AiPendingActionRecord | None]:
        item = self._resolve_action_item(action_id)
        if not item:
            return ("not_found", None)
        pk, sk = item["pk"], item["sk"]
        record = self._item_to_action(item)
        if record.user_id != user_id:
            return ("forbidden", record)

        if record.status == PendingActionStatus.PENDING and record.expires_at <= now_iso:
            expired = self._expire_if_pending(pk, sk, now_iso=now_iso, current=record)
            return ("expired", expired)

        if record.status != PendingActionStatus.PENDING:
            return (f"already_{record.status}", record)

        tx_items = [
            {
                "Update": {
                    "TableName": self._table_name,
                    "Key": {"pk": pk, "sk": sk},
                    "UpdateExpression": "SET #st = :rej, resolved_at = :now",
                    "ConditionExpression": "user_id = :uid AND #st = :pend AND expires_at > :now",
                    "ExpressionAttributeNames": {"#st": "status"},
                    "ExpressionAttributeValues": {
                        ":rej": str(PendingActionStatus.REJECTED),
                        ":uid": user_id,
                        ":pend": str(PendingActionStatus.PENDING),
                        ":now": now_iso,
                    },
                }
            }
        ]
        try:
            transact_write(
                self._manager,
                tx_items,
                operation="reject_pending_action",
                conflict_message="Action already resolved or expired.",
            )
        except TransactionCancelledDomainError:
            latest_item = get_item_strong(self._table, pk=pk, sk=sk)
            if not latest_item:
                return ("not_found", None)
            latest = self._item_to_action(latest_item)
            if latest.status == PendingActionStatus.PENDING and latest.expires_at <= now_iso:
                latest = self._expire_if_pending(pk, sk, now_iso=now_iso, current=latest)
                return ("expired", latest)
            return (f"already_{latest.status}", latest)

        updated = get_item_strong(self._table, pk=pk, sk=sk)
        return ("rejected", self._item_to_action(updated) if updated else record)
