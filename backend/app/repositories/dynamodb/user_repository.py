"""DynamoDB `teampulse_users` repository (users, atomic email locks, rotating refresh sessions)."""

from datetime import datetime, timezone
from typing import Any

from boto3.dynamodb.conditions import Attr, Key

from app.core.exceptions import ConflictError
from app.models.domain import RefreshSessionRecord, UserRecord, UserRole
from app.repositories.base import UserRepository
from app.repositories.dynamodb_client import DynamoDbClientManager, translate_dynamo_error
from app.repositories.dynamodb_utils import (
    TransactionCancelledDomainError,
    get_item_strong,
    query_all,
    to_dynamo_item,
    transact_write,
)


class DynamoUserRepository(UserRepository):
    """Persist users, atomic email uniqueness sentinels, and token_version-guarded refresh sessions."""

    def __init__(self, manager: DynamoDbClientManager) -> None:
        self._manager = manager
        self._table_name = manager.table_name("users")
        self._table = manager.table("users")
        self._teams_table_name = manager.table_name("teams")
        self._players_table_name = manager.table_name("players")

    @staticmethod
    def _item_to_user(item: dict[str, Any]) -> UserRecord:
        return UserRecord(
            user_id=item["user_id"],
            email=item["email"],
            full_name=item["full_name"],
            password_hash=item["password_hash"],
            role=UserRole(item["role"]),
            team_ids=list(item.get("team_ids", [])),
            player_id=item.get("player_id"),
            is_active=bool(item.get("is_active", True)),
            token_version=int(item.get("token_version", 1)),
            created_at=item.get("created_at", ""),
            updated_at=item.get("updated_at", ""),
        )

    def create_user(self, user: UserRecord) -> UserRecord:
        norm_email = user.email.strip().lower()
        user_item = to_dynamo_item(
            {
                "pk": f"USER#{user.user_id}",
                "sk": "META",
                "user_id": user.user_id,
                "email": norm_email,
                "full_name": user.full_name,
                "password_hash": user.password_hash,
                "role": str(user.role),
                "team_ids": list(user.team_ids),
                "player_id": user.player_id,
                "is_active": bool(user.is_active),
                "token_version": int(user.token_version),
                "entity_type": "USER",
                "directory_sort_key": f"{user.full_name.strip().lower()}#{user.user_id}",
                "created_at": user.created_at,
                "updated_at": user.updated_at,
            }
        )
        email_item = {
            "pk": f"EMAIL#{norm_email}",
            "sk": "META",
            "user_id": user.user_id,
            "created_at": user.created_at,
        }
        try:
            transact_write(
                self._manager,
                [
                    {
                        "Put": {
                            "TableName": self._table_name,
                            "Item": email_item,
                            "ConditionExpression": "attribute_not_exists(pk)",
                        }
                    },
                    {
                        "Put": {
                            "TableName": self._table_name,
                            "Item": user_item,
                            "ConditionExpression": "attribute_not_exists(pk)",
                        }
                    },
                ],
                operation="create_user",
                conflict_message="An account with this email already exists.",
            )
            return user
        except TransactionCancelledDomainError as exc:
            raise ConflictError("An account with this email already exists.") from exc

    def get_by_id(self, user_id: str) -> UserRecord | None:
        item = get_item_strong(self._table, pk=f"USER#{user_id}", sk="META")
        return self._item_to_user(item) if item else None

    def get_by_email(self, email: str) -> UserRecord | None:
        norm = email.strip().lower()
        sentinel = get_item_strong(self._table, pk=f"EMAIL#{norm}", sk="META")
        if not sentinel:
            return None
        return self.get_by_id(sentinel["user_id"])

    def list_users(
        self, *, role: str | None = None, is_active: bool | None = None
    ) -> list[UserRecord]:
        kwargs: dict[str, Any] = {
            "IndexName": "user-directory-index",
            "KeyConditionExpression": Key("entity_type").eq("USER"),
            "ScanIndexForward": True,
        }
        filter_expr = None
        if role is not None:
            filter_expr = Attr("role").eq(role)
        if is_active is not None:
            act_cond = Attr("is_active").eq(bool(is_active))
            filter_expr = act_cond if filter_expr is None else (filter_expr & act_cond)
        if filter_expr is not None:
            kwargs["FilterExpression"] = filter_expr

        rows = query_all(self._table, **kwargs)
        return [self._item_to_user(r) for r in rows]

    def update_role_and_status(
        self,
        user_id: str,
        *,
        role: str | None = None,
        is_active: bool | None = None,
    ) -> UserRecord | None:
        existing = self.get_by_id(user_id)
        if not existing:
            return None
        now = datetime.now(timezone.utc).isoformat()
        next_role = role if role is not None else str(existing.role)
        next_active = bool(is_active) if is_active is not None else existing.is_active
        try:
            resp = self._table.update_item(
                Key={"pk": f"USER#{user_id}", "sk": "META"},
                UpdateExpression=(
                    "SET #rl = :role, is_active = :active, updated_at = :now "
                    "ADD token_version :inc"
                ),
                ConditionExpression="attribute_exists(pk)",
                ExpressionAttributeNames={"#rl": "role"},
                ExpressionAttributeValues={
                    ":role": next_role,
                    ":active": next_active,
                    ":now": now,
                    ":inc": 1,
                },
                ReturnValues="ALL_NEW",
            )
            return self._item_to_user(resp["Attributes"])
        except Exception as exc:
            raise translate_dynamo_error(exc, operation="update_role_and_status") from exc

    def link_player_profile(self, user_id: str, *, player_id: str, team_id: str) -> None:
        now = datetime.now(timezone.utc).isoformat()
        user = self.get_by_id(user_id)
        if not user:
            return
        team_ids = list(dict.fromkeys(list(user.team_ids) + [team_id]))
        transact_items = [
            {
                "Update": {
                    "TableName": self._table_name,
                    "Key": {"pk": f"USER#{user_id}", "sk": "META"},
                    "UpdateExpression": "SET player_id = :pid, team_ids = :tids, updated_at = :now",
                    "ConditionExpression": "attribute_exists(pk)",
                    "ExpressionAttributeValues": {
                        ":pid": player_id,
                        ":tids": team_ids,
                        ":now": now,
                    },
                }
            },
            {
                "Put": {
                    "TableName": self._players_table_name,
                    "Item": {
                        "pk": f"USERLINK#{user_id}",
                        "sk": "META",
                        "user_id": user_id,
                        "linked_player_id": player_id,
                        "team_id": team_id,
                        "updated_at": now,
                    },
                    "ConditionExpression": "attribute_not_exists(pk) OR linked_player_id = :pid",
                    "ExpressionAttributeValues": {":pid": player_id},
                }
            },
            {
                "Put": {
                    "TableName": self._teams_table_name,
                    "Item": {
                        "pk": f"TEAM#{team_id}",
                        "sk": f"MEMBER#{user_id}",
                        "team_id": team_id,
                        "member_user_id": user_id,
                        "member_role": "player",
                        "created_at": now,
                    },
                }
            },
        ]
        transact_write(
            self._manager,
            transact_items,
            operation="link_player_profile",
            conflict_message="This user account is already linked to another player profile.",
        )

    def unlink_player_profile(self, user_id: str, *, team_id: str | None = None) -> None:
        now = datetime.now(timezone.utc).isoformat()
        user = self.get_by_id(user_id)
        if not user:
            return

        transact_items: list[dict[str, Any]] = [
            {
                "Delete": {
                    "TableName": self._players_table_name,
                    "Key": {"pk": f"USERLINK#{user_id}", "sk": "META"},
                }
            }
        ]
        next_team_ids = list(user.team_ids)
        if team_id:
            mem = get_item_strong(
                self._manager.table("teams"), pk=f"TEAM#{team_id}", sk=f"MEMBER#{user_id}"
            )
            if mem and mem.get("member_role") == "player":
                transact_items.append(
                    {
                        "Delete": {
                            "TableName": self._teams_table_name,
                            "Key": {"pk": f"TEAM#{team_id}", "sk": f"MEMBER#{user_id}"},
                        }
                    }
                )
                next_team_ids = [t for t in next_team_ids if t != team_id]

        transact_items.append(
            {
                "Update": {
                    "TableName": self._table_name,
                    "Key": {"pk": f"USER#{user_id}", "sk": "META"},
                    "UpdateExpression": "REMOVE player_id SET team_ids = :tids, updated_at = :now",
                    "ConditionExpression": "attribute_exists(pk)",
                    "ExpressionAttributeValues": {":tids": next_team_ids, ":now": now},
                }
            }
        )
        transact_write(self._manager, transact_items, operation="unlink_player_profile")

    def save_refresh_session(self, session: RefreshSessionRecord) -> None:
        item = to_dynamo_item(
            {
                "pk": f"REFRESH#{session.jti}",
                "sk": "META",
                "jti": session.jti,
                "refresh_user_id": session.user_id,
                "expires_at": int(session.expires_at),
                "ttl_epoch": int(session.expires_at),
                "revoked": bool(session.revoked),
                "token_version": int(session.token_version),
                "created_at": session.created_at,
            }
        )
        try:
            self._table.put_item(Item=item)
        except Exception as exc:
            raise translate_dynamo_error(exc, operation="save_refresh_session") from exc

    def get_refresh_session(self, jti: str) -> RefreshSessionRecord | None:
        item = get_item_strong(self._table, pk=f"REFRESH#{jti}", sk="META")
        if not item:
            return None
        user = self.get_by_id(item["refresh_user_id"])
        token_ver = int(item.get("token_version", 1))
        # Strong user token_version check prevents GSI-lag stale refresh token reuse
        effectively_revoked = bool(item.get("revoked", False)) or (
            user is not None and token_ver != int(user.token_version)
        )
        return RefreshSessionRecord(
            jti=item["jti"],
            user_id=item["refresh_user_id"],
            expires_at=int(item["expires_at"]),
            revoked=effectively_revoked,
            token_version=token_ver,
            created_at=item.get("created_at", ""),
        )

    def revoke_refresh_session(self, jti: str) -> None:
        try:
            self._table.update_item(
                Key={"pk": f"REFRESH#{jti}", "sk": "META"},
                UpdateExpression="SET revoked = :rev",
                ConditionExpression="attribute_exists(pk)",
                ExpressionAttributeValues={":rev": True},
            )
        except Exception as exc:
            err = getattr(exc, "response", {}).get("Error", {}).get("Code")
            if err == "ConditionalCheckFailedException":
                return
            raise translate_dynamo_error(exc, operation="revoke_refresh_session") from exc

    def revoke_all_user_refresh_sessions(self, user_id: str) -> None:
        # Increment user's token_version immediately (strongly consistent source of truth)
        now = datetime.now(timezone.utc).isoformat()
        try:
            self._table.update_item(
                Key={"pk": f"USER#{user_id}", "sk": "META"},
                UpdateExpression="SET updated_at = :now ADD token_version :inc",
                ConditionExpression="attribute_exists(pk)",
                ExpressionAttributeValues={":now": now, ":inc": 1},
            )
        except Exception as exc:
            err = getattr(exc, "response", {}).get("Error", {}).get("Code")
            if err != "ConditionalCheckFailedException":
                raise translate_dynamo_error(exc, operation="revoke_all_user_refresh_sessions") from exc

        # Best-effort mark indexed REFRESH# items revoked as well
        key_rows = query_all(
            self._table,
            IndexName="user-refresh-index",
            KeyConditionExpression=Key("refresh_user_id").eq(user_id),
        )
        for row in key_rows:
            try:
                self._table.update_item(
                    Key={"pk": row["pk"], "sk": row["sk"]},
                    UpdateExpression="SET revoked = :rev",
                    ExpressionAttributeValues={":rev": True},
                )
            except Exception:
                continue

    def rotate_refresh_session(self, old_jti: str, new_session: RefreshSessionRecord) -> None:
        new_item = to_dynamo_item(
            {
                "pk": f"REFRESH#{new_session.jti}",
                "sk": "META",
                "jti": new_session.jti,
                "refresh_user_id": new_session.user_id,
                "expires_at": int(new_session.expires_at),
                "ttl_epoch": int(new_session.expires_at),
                "revoked": bool(new_session.revoked),
                "token_version": int(new_session.token_version),
                "created_at": new_session.created_at,
            }
        )
        transact_write(
            self._manager,
            [
                {
                    "Update": {
                        "TableName": self._table_name,
                        "Key": {"pk": f"REFRESH#{old_jti}", "sk": "META"},
                        "UpdateExpression": "SET revoked = :true_val",
                        "ConditionExpression": "attribute_exists(pk) AND revoked = :false_val",
                        "ExpressionAttributeValues": {
                            ":true_val": True,
                            ":false_val": False,
                        },
                    }
                },
                {
                    "Put": {
                        "TableName": self._table_name,
                        "Item": new_item,
                        "ConditionExpression": "attribute_not_exists(pk)",
                    }
                },
            ],
            operation="rotate_refresh_session",
            conflict_message="Refresh token was already used or revoked.",
        )
