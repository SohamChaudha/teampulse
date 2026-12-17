"""Strongly consistent scheduling conflict checks and optimistic HEADER locks (`teampulse_schedules`)."""

from typing import Any

from boto3.dynamodb.conditions import Key

from app.core.exceptions import ConflictError
from app.repositories.dynamodb_client import DynamoDbClientManager
from app.repositories.dynamodb_utils import get_item_strong, query_all


def normalize_venue(venue: str) -> str:
    return " ".join(venue.strip().lower().split())


def team_schedule_pk(team_id: str) -> str:
    return f"TEAM#{team_id}"


def venue_schedule_pk(venue: str) -> str:
    return f"VENUE#{normalize_venue(venue)}"


def player_schedule_pk(player_id: str) -> str:
    return f"PLAYER#{player_id}"


def event_sk(start_time: str, event_type: str, event_id: str) -> str:
    return f"EVT#{start_time}#{event_type}#{event_id}"


class DynamoScheduleManager:
    """
    Maintain strongly consistent scheduling conflict detection & versioned locks in `teampulse_schedules`.

    Partition keys:
      - `TEAM#<team_id>`
      - `VENUE#<normalized_venue>`
      - `PLAYER#<player_id>`
    Sort keys:
      - `HEADER` (`schedule_version: int`)
      - `EVT#<start_time>#<match|training>#<event_id>`
    """

    def __init__(self, manager: DynamoDbClientManager) -> None:
        self._manager = manager
        self._table_name = manager.table_name("schedules")
        self._table = manager.table("schedules")

    def inspect_and_assert_no_conflicts(
        self,
        *,
        team_ids: list[str],
        venue: str | None,
        start_time: str,
        end_time: str,
        player_ids: list[str] | None = None,
        exclude_match_id: str | None = None,
        exclude_session_id: str | None = None,
    ) -> dict[str, int]:
        """
        Query active schedule events with `ConsistentRead=True`, raise ConflictError on overlap,
        and return `{pk: current_schedule_version}` for optimistic HEADER locking.
        """
        header_versions: dict[str, int] = {}

        def _check_partition(pk: str, *, team_msg_mode: str | None = None, venue_mode: bool = False) -> None:
            hdr = get_item_strong(self._table, pk=pk, sk="HEADER")
            header_versions[pk] = int(hdr.get("schedule_version", 0)) if hdr else 0

            events = query_all(
                self._table,
                ConsistentRead=True,
                KeyConditionExpression=Key("pk").eq(pk)
                & Key("sk").between("EVT#", f"EVT#{end_time}\xff"),
            )
            for evt in events:
                if evt.get("status") == "cancelled":
                    continue
                if evt.get("end_time", "") <= start_time:
                    continue
                if evt.get("start_time", "") >= end_time:
                    continue
                etype = evt.get("event_type")
                eid = evt.get("event_id")
                if etype == "match" and exclude_match_id and eid == exclude_match_id:
                    continue
                if etype == "training" and exclude_session_id and eid == exclude_session_id:
                    continue

                if venue_mode:
                    if etype == "match":
                        raise ConflictError(
                            "Scheduling conflict: this venue is already booked in TeamPulse during this time window."
                        )
                    raise ConflictError(
                        "Scheduling conflict: this venue is already booked for training in TeamPulse during this time window."
                    )
                if team_msg_mode == "team":
                    if etype == "match":
                        raise ConflictError(
                            "Scheduling conflict: a team already has an active match during this time window."
                        )
                    raise ConflictError(
                        "Scheduling conflict: a team already has an active training session during this time window."
                    )
                if etype == "match":
                    raise ConflictError(
                        "Scheduling conflict: one or more selected players are already scheduled for another match."
                    )
                raise ConflictError(
                    "Scheduling conflict: one or more selected players have an overlapping training session."
                )

        for tid in dict.fromkeys(t for t in team_ids if t):
            _check_partition(team_schedule_pk(tid), team_msg_mode="team")

        if venue is not None and venue.strip():
            _check_partition(venue_schedule_pk(venue), venue_mode=True)

        if player_ids:
            for pid in dict.fromkeys(p for p in player_ids if p):
                _check_partition(player_schedule_pk(pid))

        return header_versions

    def build_header_lock_items(self, header_versions: dict[str, int]) -> list[dict[str, Any]]:
        """Build TransactWriteItems `Update` clauses verifying and bumping each HEADER version."""
        items: list[dict[str, Any]] = []
        for pk, expected_ver in header_versions.items():
            if expected_ver == 0:
                items.append(
                    {
                        "Update": {
                            "TableName": self._table_name,
                            "Key": {"pk": pk, "sk": "HEADER"},
                            "UpdateExpression": "SET schedule_version = :next_v",
                            "ConditionExpression": "attribute_not_exists(pk)",
                            "ExpressionAttributeValues": {":next_v": 1},
                        }
                    }
                )
            else:
                items.append(
                    {
                        "Update": {
                            "TableName": self._table_name,
                            "Key": {"pk": pk, "sk": "HEADER"},
                            "UpdateExpression": "SET schedule_version = :next_v",
                            "ConditionExpression": "schedule_version = :exp_v",
                            "ExpressionAttributeValues": {
                                ":next_v": expected_ver + 1,
                                ":exp_v": expected_ver,
                            },
                        }
                    }
                )
        return items

    def build_event_put(
        self,
        *,
        pk: str,
        start_time: str,
        end_time: str,
        event_type: str,
        event_id: str,
        team_id: str,
        status: str,
    ) -> dict[str, Any]:
        return {
            "Put": {
                "TableName": self._table_name,
                "Item": {
                    "pk": pk,
                    "sk": event_sk(start_time, event_type, event_id),
                    "event_id": event_id,
                    "event_type": event_type,
                    "team_id": team_id,
                    "start_time": start_time,
                    "end_time": end_time,
                    "status": status,
                },
            }
        }

    def build_event_delete(
        self, *, pk: str, start_time: str, event_type: str, event_id: str
    ) -> dict[str, Any]:
        return {
            "Delete": {
                "TableName": self._table_name,
                "Key": {"pk": pk, "sk": event_sk(start_time, event_type, event_id)},
            }
        }
