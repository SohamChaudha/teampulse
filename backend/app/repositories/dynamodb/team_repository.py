"""DynamoDB `teampulse_teams` repository (teams and atomic memberships)."""

from datetime import datetime, timezone
from typing import Any

from boto3.dynamodb.conditions import Key

from app.models.domain import TeamRecord
from app.repositories.base import TeamRepository
from app.repositories.dynamodb_client import DynamoDbClientManager
from app.repositories.dynamodb_utils import (
    get_item_strong,
    query_all,
    resolve_many_via_keys_gsi,
    to_dynamo_item,
    transact_write,
)

_ALLOWED_TEAM_FIELDS = {
    "name",
    "club_or_academy",
    "age_group_or_division",
    "manager_user_id",
    "coach_user_ids",
    "season",
}


class DynamoTeamRepository(TeamRepository):
    """Persist cricket teams and `MEMBER#` memberships transactionally."""

    def __init__(self, manager: DynamoDbClientManager) -> None:
        self._manager = manager
        self._table_name = manager.table_name("teams")
        self._table = manager.table("teams")
        self._users_table_name = manager.table_name("users")
        self._users_table = manager.table("users")

    @staticmethod
    def _item_to_team(item: dict[str, Any]) -> TeamRecord:
        return TeamRecord(
            team_id=item["team_id"],
            name=item["name"],
            club_or_academy=item.get("club_or_academy"),
            sport_type=item.get("sport_type", "cricket"),
            age_group_or_division=item.get("age_group_or_division"),
            manager_user_id=item["manager_user_id"],
            coach_user_ids=list(item.get("coach_user_ids", [])),
            season=item.get("season"),
            created_at=item.get("created_at", ""),
            updated_at=item.get("updated_at", ""),
        )

    def _sync_user_team_ids(self, user_id: str, *, add_team: str | None = None, remove_team: str | None = None) -> None:
        user_item = get_item_strong(self._users_table, pk=f"USER#{user_id}", sk="META")
        if not user_item:
            return
        cur = list(user_item.get("team_ids", []))
        if add_team and add_team not in cur:
            cur.append(add_team)
        if remove_team:
            cur = [t for t in cur if t != remove_team]
        self._users_table.update_item(
            Key={"pk": f"USER#{user_id}", "sk": "META"},
            UpdateExpression="SET team_ids = :tids, updated_at = :now",
            ExpressionAttributeValues={
                ":tids": cur,
                ":now": datetime.now(timezone.utc).isoformat(),
            },
        )

    def create_team(self, team: TeamRecord) -> TeamRecord:
        meta_item = to_dynamo_item(
            {
                "pk": f"TEAM#{team.team_id}",
                "sk": "META",
                "team_id": team.team_id,
                "name": team.name,
                "club_or_academy": team.club_or_academy,
                "sport_type": team.sport_type,
                "age_group_or_division": team.age_group_or_division,
                "manager_user_id": team.manager_user_id,
                "coach_user_ids": list(team.coach_user_ids),
                "season": team.season,
                "created_at": team.created_at,
                "updated_at": team.updated_at,
            }
        )
        tx: list[dict[str, Any]] = [
            {
                "Put": {
                    "TableName": self._table_name,
                    "Item": meta_item,
                    "ConditionExpression": "attribute_not_exists(pk)",
                }
            },
            {
                "Put": {
                    "TableName": self._table_name,
                    "Item": {
                        "pk": f"TEAM#{team.team_id}",
                        "sk": f"MEMBER#{team.manager_user_id}",
                        "team_id": team.team_id,
                        "member_user_id": team.manager_user_id,
                        "member_role": "manager",
                        "created_at": team.created_at,
                    },
                }
            },
        ]
        for coach_id in team.coach_user_ids:
            tx.append(
                {
                    "Put": {
                        "TableName": self._table_name,
                        "Item": {
                            "pk": f"TEAM#{team.team_id}",
                            "sk": f"MEMBER#{coach_id}",
                            "team_id": team.team_id,
                            "member_user_id": coach_id,
                            "member_role": "coach",
                            "created_at": team.created_at,
                        },
                    }
                }
            )
        transact_write(self._manager, tx, operation="create_team")

        self._sync_user_team_ids(team.manager_user_id, add_team=team.team_id)
        for coach_id in team.coach_user_ids:
            self._sync_user_team_ids(coach_id, add_team=team.team_id)
        return team

    def get_by_id(self, team_id: str) -> TeamRecord | None:
        item = get_item_strong(self._table, pk=f"TEAM#{team_id}", sk="META")
        return self._item_to_team(item) if item else None

    def list_all(self) -> list[TeamRecord]:
        rows = query_all(
            self._table,
            IndexName="sport-index",
            KeyConditionExpression=Key("sport_type").eq("cricket"),
            ScanIndexForward=False,
        )
        return [self._item_to_team(r) for r in rows]

    def list_for_user(self, user_id: str) -> list[TeamRecord]:
        member_items = resolve_many_via_keys_gsi(
            self._manager,
            "teams",
            index_name="user-teams-index",
            key_condition=Key("member_user_id").eq(user_id),
        )
        team_ids = list(dict.fromkeys(m["team_id"] for m in member_items if m.get("team_id")))
        teams: list[TeamRecord] = []
        for tid in team_ids:
            t = self.get_by_id(tid)
            if t:
                teams.append(t)
        teams.sort(key=lambda t: t.created_at, reverse=True)
        return teams

    def update_team(self, team_id: str, updates: dict[str, Any]) -> TeamRecord | None:
        existing = self.get_by_id(team_id)
        if not existing:
            return None

        now = datetime.now(timezone.utc).isoformat()
        next_mgr = updates.get("manager_user_id", existing.manager_user_id)
        next_coaches = (
            list(updates["coach_user_ids"])
            if "coach_user_ids" in updates and updates["coach_user_ids"] is not None
            else list(existing.coach_user_ids)
        )

        updated_meta = to_dynamo_item(
            {
                "pk": f"TEAM#{team_id}",
                "sk": "META",
                "team_id": team_id,
                "name": updates.get("name", existing.name),
                "club_or_academy": updates.get("club_or_academy", existing.club_or_academy),
                "sport_type": existing.sport_type,
                "age_group_or_division": updates.get(
                    "age_group_or_division", existing.age_group_or_division
                ),
                "manager_user_id": next_mgr,
                "coach_user_ids": next_coaches,
                "season": updates.get("season", existing.season),
                "created_at": existing.created_at,
                "updated_at": now,
            }
        )

        tx: list[dict[str, Any]] = [
            {
                "Put": {
                    "TableName": self._table_name,
                    "Item": updated_meta,
                    "ConditionExpression": "attribute_exists(pk)",
                }
            }
        ]

        old_members = query_all(
            self._table,
            ConsistentRead=True,
            KeyConditionExpression=Key("pk").eq(f"TEAM#{team_id}")
            & Key("sk").begins_with("MEMBER#"),
        )
        old_mgr_coaches = {
            m["member_user_id"]
            for m in old_members
            if m.get("member_role") in {"manager", "coach"}
        }
        desired_staff: dict[str, str] = {cid: "coach" for cid in next_coaches}
        desired_staff[next_mgr] = "manager"

        for uid in old_mgr_coaches:
            if uid not in desired_staff:
                tx.append(
                    {
                        "Delete": {
                            "TableName": self._table_name,
                            "Key": {"pk": f"TEAM#{team_id}", "sk": f"MEMBER#{uid}"},
                        }
                    }
                )
        for uid, role in desired_staff.items():
            tx.append(
                {
                    "Put": {
                        "TableName": self._table_name,
                        "Item": {
                            "pk": f"TEAM#{team_id}",
                            "sk": f"MEMBER#{uid}",
                            "team_id": team_id,
                            "member_user_id": uid,
                            "member_role": role,
                            "created_at": now,
                        },
                    }
                }
            )

        transact_write(self._manager, tx, operation="update_team")

        for uid in old_mgr_coaches - set(desired_staff.keys()):
            self._sync_user_team_ids(uid, remove_team=team_id)
        for uid in desired_staff:
            self._sync_user_team_ids(uid, add_team=team_id)

        return self._item_to_team(updated_meta)

    def is_user_team_member(self, team_id: str, user_id: str) -> bool:
        meta = get_item_strong(self._table, pk=f"TEAM#{team_id}", sk="META")
        if meta and meta.get("manager_user_id") == user_id:
            return True
        mem = get_item_strong(self._table, pk=f"TEAM#{team_id}", sk=f"MEMBER#{user_id}")
        return mem is not None
