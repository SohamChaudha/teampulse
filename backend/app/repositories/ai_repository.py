"""SQLite implementation of AiRepository for conversations and atomic action confirmations."""

import json
import sqlite3
from typing import Any

from app.models.domain import (
    AiConversationRecord,
    AiMessageRecord,
    AiPendingActionRecord,
    PendingActionStatus,
)
from app.repositories.base import AiRepository
from app.repositories.sqlite_db import SqliteDatabase


class SqliteAiRepository(AiRepository):
    """Persist AI conversation metadata, message summaries, and atomic pending confirmations."""

    def __init__(self, db: SqliteDatabase) -> None:
        self._db = db

    @property
    def db(self) -> SqliteDatabase:
        return self._db

    @staticmethod
    def _row_to_conversation(row: sqlite3.Row) -> AiConversationRecord:
        return AiConversationRecord(
            conversation_id=row["conversation_id"],
            user_id=row["user_id"],
            team_id=row["team_id"],
            title=row["title"],
            timezone=row["timezone"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            expires_at=row["expires_at"],
            is_deleted=bool(row["is_deleted"]),
        )

    @staticmethod
    def _row_to_message(row: sqlite3.Row) -> AiMessageRecord:
        raw_struct = row["structured_data_json"]
        return AiMessageRecord(
            message_id=row["message_id"],
            conversation_id=row["conversation_id"],
            role=row["role"],
            content=row["content"],
            structured_data=json.loads(raw_struct) if raw_struct else None,
            action_id=row["action_id"],
            created_at=row["created_at"],
        )

    @staticmethod
    def _row_to_action(row: sqlite3.Row) -> AiPendingActionRecord:
        raw_res = row["result_json"]
        return AiPendingActionRecord(
            action_id=row["action_id"],
            conversation_id=row["conversation_id"],
            user_id=row["user_id"],
            team_id=row["team_id"],
            action_type=row["action_type"],
            summary=row["summary"],
            payload=json.loads(row["payload_json"]),
            status=PendingActionStatus(row["status"]),
            idempotency_key=row["idempotency_key"],
            created_at=row["created_at"],
            expires_at=row["expires_at"],
            resolved_at=row["resolved_at"],
            result=json.loads(raw_res) if raw_res else None,
            error_message=row["error_message"],
        )

    def create_conversation(self, conv: AiConversationRecord) -> AiConversationRecord:
        with self._db.connect() as conn:
            conn.execute(
                """
                INSERT INTO ai_conversations (
                    conversation_id, user_id, team_id, title, timezone,
                    created_at, updated_at, expires_at, is_deleted
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    conv.conversation_id,
                    conv.user_id,
                    conv.team_id,
                    conv.title,
                    conv.timezone,
                    conv.created_at,
                    conv.updated_at,
                    conv.expires_at,
                    int(conv.is_deleted),
                ),
            )
        return conv

    def get_conversation(
        self, conversation_id: str, *, include_deleted: bool = False
    ) -> AiConversationRecord | None:
        sql = "SELECT * FROM ai_conversations WHERE conversation_id = ?"
        if not include_deleted:
            sql += " AND is_deleted = 0"
        with self._db.connect() as conn:
            row = conn.execute(sql, (conversation_id,)).fetchone()
            return self._row_to_conversation(row) if row else None

    def list_conversations(
        self, user_id: str, *, team_id: str | None = None
    ) -> list[AiConversationRecord]:
        sql = "SELECT * FROM ai_conversations WHERE user_id = ? AND is_deleted = 0"
        params: list[Any] = [user_id]
        if team_id:
            sql += " AND team_id = ?"
            params.append(team_id)
        sql += " ORDER BY updated_at DESC"
        with self._db.connect() as conn:
            rows = conn.execute(sql, params).fetchall()
            return [self._row_to_conversation(r) for r in rows]

    def touch_conversation(self, conversation_id: str, *, updated_at: str) -> None:
        with self._db.connect() as conn:
            conn.execute(
                "UPDATE ai_conversations SET updated_at = ? WHERE conversation_id = ?",
                (updated_at, conversation_id),
            )

    def soft_delete_conversation(self, conversation_id: str, *, now_iso: str) -> bool:
        with self._db.connect(immediate=True) as conn:
            cur = conn.execute(
                "UPDATE ai_conversations SET is_deleted = 1, updated_at = ? WHERE conversation_id = ? AND is_deleted = 0",
                (now_iso, conversation_id),
            )
            conn.execute(
                """
                UPDATE ai_pending_actions
                SET status = 'expired', resolved_at = ?
                WHERE conversation_id = ? AND status = 'pending'
                """,
                (now_iso, conversation_id),
            )
            return cur.rowcount > 0

    def add_message(self, msg: AiMessageRecord) -> AiMessageRecord:
        with self._db.connect() as conn:
            conn.execute(
                """
                INSERT INTO ai_messages (
                    message_id, conversation_id, role, content,
                    structured_data_json, action_id, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    msg.message_id,
                    msg.conversation_id,
                    msg.role,
                    msg.content,
                    json.dumps(msg.structured_data) if msg.structured_data is not None else None,
                    msg.action_id,
                    msg.created_at,
                ),
            )
            conn.execute(
                "UPDATE ai_conversations SET updated_at = ? WHERE conversation_id = ?",
                (msg.created_at, msg.conversation_id),
            )
        return msg

    def list_messages(self, conversation_id: str, *, limit: int = 50) -> list[AiMessageRecord]:
        with self._db.connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM (
                    SELECT * FROM ai_messages
                    WHERE conversation_id = ?
                    ORDER BY created_at DESC
                    LIMIT ?
                ) ORDER BY created_at ASC
                """,
                (conversation_id, limit),
            ).fetchall()
            return [self._row_to_message(r) for r in rows]

    def create_pending_action(self, action: AiPendingActionRecord) -> AiPendingActionRecord:
        with self._db.connect() as conn:
            conn.execute(
                """
                INSERT INTO ai_pending_actions (
                    action_id, conversation_id, user_id, team_id, action_type, summary,
                    payload_json, status, idempotency_key, created_at, expires_at,
                    resolved_at, result_json, error_message
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    action.action_id,
                    action.conversation_id,
                    action.user_id,
                    action.team_id,
                    action.action_type,
                    action.summary,
                    json.dumps(action.payload),
                    str(action.status),
                    action.idempotency_key,
                    action.created_at,
                    action.expires_at,
                    action.resolved_at,
                    json.dumps(action.result) if action.result is not None else None,
                    action.error_message,
                ),
            )
        return action

    def get_pending_action(self, action_id: str) -> AiPendingActionRecord | None:
        with self._db.connect() as conn:
            row = conn.execute(
                "SELECT * FROM ai_pending_actions WHERE action_id = ?", (action_id,)
            ).fetchone()
            return self._row_to_action(row) if row else None

    def list_pending_actions(self, conversation_id: str) -> list[AiPendingActionRecord]:
        with self._db.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM ai_pending_actions WHERE conversation_id = ? ORDER BY created_at DESC",
                (conversation_id,),
            ).fetchall()
            return [self._row_to_action(r) for r in rows]

    def claim_pending_action_for_execution(
        self, action_id: str, *, user_id: str, now_iso: str
    ) -> tuple[str, AiPendingActionRecord | None]:
        """Atomically claim a pending action so concurrent confirms never execute twice."""
        with self._db.connect(immediate=True) as conn:
            row = conn.execute(
                "SELECT * FROM ai_pending_actions WHERE action_id = ?", (action_id,)
            ).fetchone()
            if not row:
                return ("not_found", None)
            record = self._row_to_action(row)
            if record.user_id != user_id:
                return ("forbidden", record)
            if record.status == PendingActionStatus.PENDING and record.expires_at <= now_iso:
                conn.execute(
                    "UPDATE ai_pending_actions SET status = 'expired', resolved_at = ? WHERE action_id = ? AND status = 'pending'",
                    (now_iso, action_id),
                )
                expired = conn.execute(
                    "SELECT * FROM ai_pending_actions WHERE action_id = ?", (action_id,)
                ).fetchone()
                return ("expired", self._row_to_action(expired) if expired else record)
            if record.status != PendingActionStatus.PENDING:
                return (f"already_{record.status}", record)

            cur = conn.execute(
                """
                UPDATE ai_pending_actions
                SET status = 'executing'
                WHERE action_id = ? AND user_id = ? AND status = 'pending' AND expires_at > ?
                """,
                (action_id, user_id, now_iso),
            )
            if cur.rowcount == 0:
                latest = conn.execute(
                    "SELECT * FROM ai_pending_actions WHERE action_id = ?", (action_id,)
                ).fetchone()
                latest_rec = self._row_to_action(latest) if latest else record
                return (f"already_{latest_rec.status}", latest_rec)

            claimed = conn.execute(
                "SELECT * FROM ai_pending_actions WHERE action_id = ?", (action_id,)
            ).fetchone()
            return ("claimed", self._row_to_action(claimed))

    def complete_pending_action(
        self,
        action_id: str,
        *,
        status: str,
        resolved_at: str,
        result: dict[str, Any] | None = None,
        error_message: str | None = None,
    ) -> AiPendingActionRecord | None:
        with self._db.connect() as conn:
            conn.execute(
                """
                UPDATE ai_pending_actions
                SET status = ?, resolved_at = ?, result_json = ?, error_message = ?
                WHERE action_id = ?
                """,
                (
                    status,
                    resolved_at,
                    json.dumps(result) if result is not None else None,
                    error_message,
                    action_id,
                ),
            )
            row = conn.execute(
                "SELECT * FROM ai_pending_actions WHERE action_id = ?", (action_id,)
            ).fetchone()
            return self._row_to_action(row) if row else None

    def reject_pending_action(
        self, action_id: str, *, user_id: str, now_iso: str
    ) -> tuple[str, AiPendingActionRecord | None]:
        with self._db.connect(immediate=True) as conn:
            row = conn.execute(
                "SELECT * FROM ai_pending_actions WHERE action_id = ?", (action_id,)
            ).fetchone()
            if not row:
                return ("not_found", None)
            record = self._row_to_action(row)
            if record.user_id != user_id:
                return ("forbidden", record)
            if record.status == PendingActionStatus.PENDING and record.expires_at <= now_iso:
                conn.execute(
                    "UPDATE ai_pending_actions SET status = 'expired', resolved_at = ? WHERE action_id = ?",
                    (now_iso, action_id),
                )
                expired = conn.execute(
                    "SELECT * FROM ai_pending_actions WHERE action_id = ?", (action_id,)
                ).fetchone()
                return ("expired", self._row_to_action(expired) if expired else record)
            if record.status != PendingActionStatus.PENDING:
                return (f"already_{record.status}", record)

            conn.execute(
                """
                UPDATE ai_pending_actions
                SET status = 'rejected', resolved_at = ?
                WHERE action_id = ? AND user_id = ? AND status = 'pending'
                """,
                (now_iso, action_id, user_id),
            )
            updated = conn.execute(
                "SELECT * FROM ai_pending_actions WHERE action_id = ?", (action_id,)
            ).fetchone()
            return ("rejected", self._row_to_action(updated))
