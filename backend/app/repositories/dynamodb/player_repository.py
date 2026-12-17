"""DynamoDB `teampulse_players` repository (profiles, jersey sentinels, and perf sync)."""

from datetime import datetime, timezone
from typing import Any

from boto3.dynamodb.conditions import Key

from app.core.exceptions import ConflictError
from app.models.domain import PlayerRecord, PlayerStatus, PlayingRole
from app.repositories.base import PlayerRepository
from app.repositories.dynamodb_client import DynamoDbClientManager, translate_dynamo_error
from app.repositories.dynamodb_utils import (
    TransactionCancelledDomainError,
    query_all,
    resolve_many_via_keys_gsi,
    resolve_single_via_keys_gsi,
    to_dynamo_item,
    to_dynamo_value,
    transact_write,
)


class DynamoPlayerRepository(PlayerRepository):
    """Persist cricket player profiles with atomic active jersey uniqueness."""

    def __init__(self, manager: DynamoDbClientManager) -> None:
        self._manager = manager
        self._table_name = manager.table_name("players")
        self._table = manager.table("players")
        self._perf_table = manager.table("performances")

    @staticmethod
    def _item_to_player(item: dict[str, Any]) -> PlayerRecord:
        return PlayerRecord(
            player_id=item["player_id"],
            team_id=item["team_id"],
            linked_user_id=item.get("linked_user_id"),
            sport_type=item.get("sport_type", "cricket"),
            full_name=item["full_name"],
            jersey_number=int(item["jersey_number"]) if item.get("jersey_number") is not None else None,
            date_of_birth=item.get("date_of_birth"),
            playing_role=PlayingRole(item["playing_role"]),
            batting_style=item.get("batting_style"),
            bowling_style=item.get("bowling_style"),
            status=PlayerStatus(item["status"]),
            career_summary=dict(item.get("career_summary", {})),
            is_archived=bool(item.get("is_archived", False)),
            archived_at=item.get("archived_at"),
            created_at=item.get("created_at", ""),
            updated_at=item.get("updated_at", ""),
        )

    def _sync_perf_player_fields(
        self, player_id: str, *, full_name: str, playing_role: str, is_archived: bool
    ) -> None:
        perf_items = resolve_many_via_keys_gsi(
            self._manager,
            "performances",
            index_name="player-perf-index",
            key_condition=Key("player_id").eq(player_id),
        )
        for row in perf_items:
            try:
                self._perf_table.update_item(
                    Key={"pk": row["pk"], "sk": row["sk"]},
                    UpdateExpression="SET player_name = :n, playing_role = :r, is_archived = :a",
                    ExpressionAttributeValues={
                        ":n": full_name,
                        ":r": playing_role,
                        ":a": is_archived,
                    },
                )
            except Exception:
                continue

    def create_player(self, player: PlayerRecord) -> PlayerRecord:
        item = to_dynamo_item(
            {
                "pk": f"TEAM#{player.team_id}",
                "sk": f"PLAYER#{player.player_id}",
                "player_id": player.player_id,
                "team_id": player.team_id,
                "linked_user_id": player.linked_user_id,
                "sport_type": player.sport_type,
                "full_name": player.full_name,
                "jersey_number": player.jersey_number,
                "date_of_birth": player.date_of_birth,
                "playing_role": str(player.playing_role),
                "batting_style": player.batting_style,
                "bowling_style": player.bowling_style,
                "status": str(player.status),
                "career_summary": dict(player.career_summary),
                "is_archived": bool(player.is_archived),
                "archived_at": player.archived_at,
                "created_at": player.created_at,
                "updated_at": player.updated_at,
            }
        )
        tx: list[dict[str, Any]] = [
            {
                "Put": {
                    "TableName": self._table_name,
                    "Item": item,
                    "ConditionExpression": "attribute_not_exists(sk)",
                }
            }
        ]
        if player.jersey_number is not None and not player.is_archived:
            tx.append(
                {
                    "Put": {
                        "TableName": self._table_name,
                        "Item": {
                            "pk": f"TEAM#{player.team_id}",
                            "sk": f"JERSEY#{player.jersey_number}",
                            "owner_player_id": player.player_id,
                            "created_at": player.created_at,
                        },
                        "ConditionExpression": "attribute_not_exists(sk)",
                    }
                }
            )
        try:
            transact_write(
                self._manager,
                tx,
                operation="create_player",
                conflict_message="A player with this jersey number already exists in the team.",
            )
            return player
        except TransactionCancelledDomainError as exc:
            raise ConflictError("A player with this jersey number already exists in the team.") from exc

    def get_by_id(self, player_id: str, *, include_archived: bool = False) -> PlayerRecord | None:
        item = resolve_single_via_keys_gsi(
            self._manager,
            "players",
            index_name="player-id-index",
            key_condition=Key("player_id").eq(player_id),
        )
        if not item:
            return None
        rec = self._item_to_player(item)
        if not include_archived and rec.is_archived:
            return None
        return rec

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
        rows = query_all(
            self._table,
            ConsistentRead=True,
            KeyConditionExpression=Key("pk").eq(f"TEAM#{team_id}")
            & Key("sk").begins_with("PLAYER#"),
        )
        players = [self._item_to_player(r) for r in rows if not r.get("is_archived", False)]
        if search:
            q = search.strip().lower()
            players = [p for p in players if q in p.full_name.lower()]
        if playing_role:
            players = [p for p in players if str(p.playing_role) == playing_role]
        if status:
            players = [p for p in players if str(p.status) == status]

        players.sort(key=lambda p: p.full_name.lower())
        total = len(players)
        return players[offset : offset + limit], total

    def update_player(self, player_id: str, updates: dict[str, Any]) -> PlayerRecord | None:
        existing = self.get_by_id(player_id, include_archived=False)
        if not existing:
            return None

        now = datetime.now(timezone.utc).isoformat()
        next_jersey = updates["jersey_number"] if "jersey_number" in updates else existing.jersey_number
        next_name = updates["full_name"] if "full_name" in updates else existing.full_name
        next_role = updates["playing_role"] if "playing_role" in updates else existing.playing_role
        next_status = updates["status"] if "status" in updates else existing.status
        next_linked = updates["linked_user_id"] if "linked_user_id" in updates else existing.linked_user_id
        next_dob = updates["date_of_birth"] if "date_of_birth" in updates else existing.date_of_birth
        next_bat = updates["batting_style"] if "batting_style" in updates else existing.batting_style
        next_bowl = updates["bowling_style"] if "bowling_style" in updates else existing.bowling_style

        next_item = to_dynamo_item(
            {
                "pk": f"TEAM#{existing.team_id}",
                "sk": f"PLAYER#{player_id}",
                "player_id": player_id,
                "team_id": existing.team_id,
                "linked_user_id": next_linked,
                "sport_type": existing.sport_type,
                "full_name": next_name,
                "jersey_number": next_jersey,
                "date_of_birth": next_dob,
                "playing_role": str(next_role),
                "batting_style": next_bat,
                "bowling_style": next_bowl,
                "status": str(next_status),
                "career_summary": dict(existing.career_summary),
                "is_archived": False,
                "created_at": existing.created_at,
                "updated_at": now,
            }
        )

        tx: list[dict[str, Any]] = [
            {
                "Put": {
                    "TableName": self._table_name,
                    "Item": next_item,
                    "ConditionExpression": "attribute_exists(sk) AND is_archived = :false_val",
                    "ExpressionAttributeValues": {":false_val": False},
                }
            }
        ]
        if next_jersey != existing.jersey_number:
            if existing.jersey_number is not None:
                tx.append(
                    {
                        "Delete": {
                            "TableName": self._table_name,
                            "Key": {
                                "pk": f"TEAM#{existing.team_id}",
                                "sk": f"JERSEY#{existing.jersey_number}",
                            },
                        }
                    }
                )
            if next_jersey is not None:
                tx.append(
                    {
                        "Put": {
                            "TableName": self._table_name,
                            "Item": {
                                "pk": f"TEAM#{existing.team_id}",
                                "sk": f"JERSEY#{next_jersey}",
                                "owner_player_id": player_id,
                                "created_at": now,
                            },
                            "ConditionExpression": "attribute_not_exists(sk)",
                        }
                    }
                )

        try:
            transact_write(
                self._manager,
                tx,
                operation="update_player",
                conflict_message="A player with this jersey number already exists in the team.",
            )
        except TransactionCancelledDomainError as exc:
            raise ConflictError("A player with this jersey number already exists in the team.") from exc

        if next_name != existing.full_name or str(next_role) != str(existing.playing_role):
            self._sync_perf_player_fields(
                player_id,
                full_name=next_name,
                playing_role=str(next_role),
                is_archived=False,
            )
        return self._item_to_player(next_item)

    def archive_player(self, player_id: str, *, archived_at: str) -> PlayerRecord | None:
        existing = self.get_by_id(player_id, include_archived=False)
        if not existing:
            return None

        tx: list[dict[str, Any]] = [
            {
                "Update": {
                    "TableName": self._table_name,
                    "Key": {"pk": f"TEAM#{existing.team_id}", "sk": f"PLAYER#{player_id}"},
                    "UpdateExpression": "SET is_archived = :t, #st = :inact, archived_at = :aa, updated_at = :aa",
                    "ConditionExpression": "attribute_exists(sk) AND is_archived = :f",
                    "ExpressionAttributeNames": {"#st": "status"},
                    "ExpressionAttributeValues": {
                        ":t": True,
                        ":f": False,
                        ":inact": str(PlayerStatus.INACTIVE),
                        ":aa": archived_at,
                    },
                }
            }
        ]
        if existing.jersey_number is not None:
            tx.append(
                {
                    "Delete": {
                        "TableName": self._table_name,
                        "Key": {
                            "pk": f"TEAM#{existing.team_id}",
                            "sk": f"JERSEY#{existing.jersey_number}",
                        },
                    }
                }
            )
        transact_write(self._manager, tx, operation="archive_player")
        self._sync_perf_player_fields(
            player_id,
            full_name=existing.full_name,
            playing_role=str(existing.playing_role),
            is_archived=True,
        )
        return self.get_by_id(player_id, include_archived=True)

    def update_career_summary(self, player_id: str, summary: dict[str, Any]) -> None:
        existing = self.get_by_id(player_id, include_archived=True)
        if not existing:
            return
        now = datetime.now(timezone.utc).isoformat()
        try:
            self._table.update_item(
                Key={"pk": f"TEAM#{existing.team_id}", "sk": f"PLAYER#{player_id}"},
                UpdateExpression="SET career_summary = :cs, updated_at = :now",
                ExpressionAttributeValues={
                    ":cs": to_dynamo_value(summary),
                    ":now": now,
                },
            )
        except Exception as exc:
            raise translate_dynamo_error(exc, operation="update_career_summary") from exc
