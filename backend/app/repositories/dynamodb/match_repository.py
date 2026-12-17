"""DynamoDB `teampulse_matches` repository with strongly consistent scheduling and squad locks."""

from datetime import datetime, timezone
from typing import Any

from boto3.dynamodb.conditions import Key

from app.core.exceptions import ConflictError, NotFoundError
from app.models.domain import (
    MatchFormat,
    MatchRecord,
    MatchSquadRecord,
    MatchStatus,
    ResultType,
)
from app.repositories.base import MatchRepository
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

_ALLOWED_MATCH_FIELDS = {
    "opponent_name",
    "opponent_team_id",
    "format",
    "custom_overs",
    "venue",
    "start_time",
    "end_time",
    "status",
    "result_type",
    "team_score",
    "team_wickets",
    "team_balls",
    "opponent_score",
    "opponent_wickets",
    "opponent_balls",
    "winning_margin",
    "notes",
}

_PERF_DENORM_FIELDS = {
    "format",
    "start_time",
    "status",
    "opponent_name",
    "result_type",
    "venue",
}

_MAX_OPTIMISTIC_RETRIES = 3


class DynamoMatchRepository(MatchRepository):
    """Persist cricket matches, embedded squads, and atomic schedule entries."""

    def __init__(self, manager: DynamoDbClientManager) -> None:
        self._manager = manager
        self._table_name = manager.table_name("matches")
        self._table = manager.table("matches")
        self._perf_table = manager.table("performances")
        self._schedule_mgr = DynamoScheduleManager(manager)

    @staticmethod
    def _item_to_match(item: dict[str, Any]) -> MatchRecord:
        return MatchRecord(
            match_id=item["match_id"],
            team_id=item["team_id"],
            opponent_name=item["opponent_name"],
            opponent_team_id=item.get("opponent_team_id"),
            sport_type=item.get("sport_type", "cricket"),
            format=MatchFormat(item["format"]),
            custom_overs=int(item["custom_overs"]) if item.get("custom_overs") is not None else None,
            venue=item["venue"],
            start_time=item["start_time"],
            end_time=item["end_time"],
            status=MatchStatus(item["status"]),
            result_type=ResultType(item["result_type"]) if item.get("result_type") else None,
            team_score=int(item["team_score"]) if item.get("team_score") is not None else None,
            team_wickets=int(item["team_wickets"]) if item.get("team_wickets") is not None else None,
            team_balls=int(item["team_balls"]) if item.get("team_balls") is not None else None,
            opponent_score=(
                int(item["opponent_score"]) if item.get("opponent_score") is not None else None
            ),
            opponent_wickets=(
                int(item["opponent_wickets"]) if item.get("opponent_wickets") is not None else None
            ),
            opponent_balls=(
                int(item["opponent_balls"]) if item.get("opponent_balls") is not None else None
            ),
            winning_margin=item.get("winning_margin"),
            notes=item.get("notes"),
            created_at=item.get("created_at", ""),
            updated_at=item.get("updated_at", ""),
        )

    @staticmethod
    def _match_to_item(match: MatchRecord, squad: list[dict[str, Any]] | None = None) -> dict[str, Any]:
        data: dict[str, Any] = {
            "pk": f"MATCH#{match.match_id}",
            "sk": "META",
            "match_id": match.match_id,
            "team_id": match.team_id,
            "opponent_name": match.opponent_name,
            "opponent_team_id": match.opponent_team_id,
            "sport_type": match.sport_type,
            "format": str(match.format),
            "custom_overs": match.custom_overs,
            "venue": match.venue,
            "start_time": match.start_time,
            "end_time": match.end_time,
            "status": str(match.status),
            "result_type": str(match.result_type) if match.result_type else None,
            "team_score": match.team_score,
            "team_wickets": match.team_wickets,
            "team_balls": match.team_balls,
            "opponent_score": match.opponent_score,
            "opponent_wickets": match.opponent_wickets,
            "opponent_balls": match.opponent_balls,
            "winning_margin": match.winning_margin,
            "notes": match.notes,
            "squad": squad if squad is not None else [],
            "created_at": match.created_at,
            "updated_at": match.updated_at,
        }
        return to_dynamo_item(data)

    @staticmethod
    def _item_to_squad_list(item: dict[str, Any]) -> list[MatchSquadRecord]:
        match_id = item["match_id"]
        records = [
            MatchSquadRecord(
                match_id=match_id,
                player_id=entry["player_id"],
                is_playing_xi=bool(entry.get("is_playing_xi", True)),
                selection_role=entry.get("selection_role"),
                created_at=entry.get("created_at", ""),
            )
            for entry in item.get("squad", [])
        ]
        records.sort(key=lambda m: m.created_at)
        return records

    @staticmethod
    def _squad_to_list_payload(members: list[MatchSquadRecord]) -> list[dict[str, Any]]:
        return [
            to_dynamo_item(
                {
                    "player_id": m.player_id,
                    "is_playing_xi": bool(m.is_playing_xi),
                    "selection_role": m.selection_role,
                    "created_at": m.created_at,
                }
            )
            for m in members
        ]

    @staticmethod
    def _only_header_lock_failed(exc: TransactionCancelledDomainError) -> bool:
        if not exc.reasons:
            return False
        codes = [r.get("Code") for r in exc.reasons if r.get("Code") not in (None, "None")]
        return bool(codes) and all(c == "ConditionalCheckFailed" for c in codes)

    def _sync_performances_metadata(self, updated: MatchRecord) -> None:
        """Keep denormalized match fields on `teampulse_performances` synchronized."""
        rows = query_all(
            self._perf_table,
            ConsistentRead=True,
            KeyConditionExpression=Key("pk").eq(f"MATCH#{updated.match_id}")
            & Key("sk").begins_with("PERF#"),
        )
        for row in rows:
            innings_num = int(row["innings_number"])
            player_id = row["player_id"]
            sets = [
                "match_format = :mf",
                "match_start_time = :ms",
                "match_status = :mst",
                "opponent_name = :opp",
                "venue = :ven",
                "perf_sort_key = :psk",
                "team_perf_sort_key = :tpsk",
            ]
            vals: dict[str, Any] = {
                ":mf": str(updated.format),
                ":ms": updated.start_time,
                ":mst": str(updated.status),
                ":opp": updated.opponent_name,
                ":ven": updated.venue,
                ":psk": f"{updated.start_time}#{updated.match_id}#{innings_num:03d}",
                ":tpsk": f"{updated.start_time}#{updated.match_id}#{player_id}#{innings_num:03d}",
            }
            expr = f"SET {', '.join(sets)}"
            if updated.result_type is not None:
                expr += ", result_type = :rt"
                vals[":rt"] = str(updated.result_type)
            else:
                expr += " REMOVE result_type"
            try:
                self._perf_table.update_item(
                    Key={"pk": row["pk"], "sk": row["sk"]},
                    UpdateExpression=expr,
                    ExpressionAttributeValues=vals,
                )
            except Exception as exc:
                raise translate_dynamo_error(exc, operation="sync_performance_match_meta") from exc

    def create_match(self, match: MatchRecord) -> MatchRecord:
        item = self._match_to_item(match, squad=[])
        try:
            self._table.put_item(
                Item=item,
                ConditionExpression="attribute_not_exists(pk)",
            )
            return match
        except Exception as exc:
            raise translate_dynamo_error(exc, operation="create_match") from exc

    def get_by_id(self, match_id: str) -> MatchRecord | None:
        item = get_item_strong(self._table, pk=f"MATCH#{match_id}", sk="META")
        return self._item_to_match(item) if item else None

    def list_by_team(
        self,
        team_id: str,
        *,
        status: str | None = None,
        match_format: str | None = None,
        start_date: str | None = None,
        end_date: str | None = None,
    ) -> list[MatchRecord]:
        home_rows = query_all(
            self._table,
            IndexName="team-match-time-index",
            KeyConditionExpression=Key("team_id").eq(team_id),
            ScanIndexForward=True,
        )
        opp_rows = query_all(
            self._table,
            IndexName="opp-match-time-index",
            KeyConditionExpression=Key("opponent_team_id").eq(team_id),
            ScanIndexForward=True,
        )

        by_id: dict[str, dict[str, Any]] = {}
        for row in home_rows + opp_rows:
            mid = row.get("match_id")
            if mid and mid not in by_id:
                by_id[mid] = row

        matches: list[MatchRecord] = []
        for row in by_id.values():
            rec = self._item_to_match(row)
            if status and str(rec.status) != status:
                continue
            if match_format and str(rec.format) != match_format:
                continue
            if start_date and rec.end_time < start_date:
                continue
            if end_date and rec.start_time > end_date:
                continue
            matches.append(rec)

        matches.sort(key=lambda m: m.start_time)
        return matches

    @staticmethod
    def _apply_updates_to_record(existing: MatchRecord, updates: dict[str, Any], now_iso: str) -> MatchRecord:
        merged = {
            "match_id": existing.match_id,
            "team_id": existing.team_id,
            "opponent_name": existing.opponent_name,
            "opponent_team_id": existing.opponent_team_id,
            "sport_type": existing.sport_type,
            "format": existing.format,
            "custom_overs": existing.custom_overs,
            "venue": existing.venue,
            "start_time": existing.start_time,
            "end_time": existing.end_time,
            "status": existing.status,
            "result_type": existing.result_type,
            "team_score": existing.team_score,
            "team_wickets": existing.team_wickets,
            "team_balls": existing.team_balls,
            "opponent_score": existing.opponent_score,
            "opponent_wickets": existing.opponent_wickets,
            "opponent_balls": existing.opponent_balls,
            "winning_margin": existing.winning_margin,
            "notes": existing.notes,
            "created_at": existing.created_at,
            "updated_at": now_iso,
        }
        for key, value in updates.items():
            if key in _ALLOWED_MATCH_FIELDS:
                merged[key] = value
        merged["format"] = MatchFormat(merged["format"])
        merged["status"] = MatchStatus(merged["status"])
        if merged["result_type"] is not None:
            merged["result_type"] = ResultType(merged["result_type"])
        return MatchRecord(**merged)

    def update_match(self, match_id: str, updates: dict[str, Any]) -> MatchRecord | None:
        item = get_item_strong(self._table, pk=f"MATCH#{match_id}", sk="META")
        if not item:
            return None
        existing = self._item_to_match(item)
        now_iso = datetime.now(timezone.utc).isoformat()
        updated = self._apply_updates_to_record(existing, updates, now_iso)
        new_item = self._match_to_item(updated, squad=item.get("squad", []))
        try:
            self._table.put_item(Item=new_item)
        except Exception as exc:
            raise translate_dynamo_error(exc, operation="update_match") from exc

        if any(k in _PERF_DENORM_FIELDS for k in updates):
            self._sync_performances_metadata(updated)
        return updated

    def get_squad(self, match_id: str) -> list[MatchSquadRecord]:
        item = get_item_strong(self._table, pk=f"MATCH#{match_id}", sk="META")
        if not item:
            return []
        return self._item_to_squad_list(item)

    def replace_squad(
        self, match_id: str, members: list[MatchSquadRecord]
    ) -> list[MatchSquadRecord]:
        item = get_item_strong(self._table, pk=f"MATCH#{match_id}", sk="META")
        if not item:
            raise NotFoundError("Match not found.")
        payload = self._squad_to_list_payload(members)
        now_iso = datetime.now(timezone.utc).isoformat()
        try:
            self._table.update_item(
                Key={"pk": f"MATCH#{match_id}", "sk": "META"},
                UpdateExpression="SET squad = :sq, updated_at = :ua",
                ExpressionAttributeValues={":sq": payload, ":ua": now_iso},
            )
            return members
        except Exception as exc:
            raise translate_dynamo_error(exc, operation="replace_squad") from exc

    def check_schedule_conflicts(
        self,
        *,
        team_ids: list[str],
        venue: str | None,
        start_time: str,
        end_time: str,
        player_ids: list[str] | None = None,
        exclude_match_id: str | None = None,
        exclude_session_id: str | None = None,
    ) -> None:
        self._schedule_mgr.inspect_and_assert_no_conflicts(
            team_ids=team_ids,
            venue=venue,
            start_time=start_time,
            end_time=end_time,
            player_ids=player_ids,
            exclude_match_id=exclude_match_id,
            exclude_session_id=exclude_session_id,
        )

    def create_match_checked(self, match: MatchRecord) -> MatchRecord:
        teams = list(
            dict.fromkeys(
                t for t in ([match.team_id] + ([match.opponent_team_id] if match.opponent_team_id else [])) if t
            )
        )
        for attempt in range(_MAX_OPTIMISTIC_RETRIES):
            header_versions = self._schedule_mgr.inspect_and_assert_no_conflicts(
                team_ids=teams,
                venue=match.venue,
                start_time=match.start_time,
                end_time=match.end_time,
            )
            transact_items: list[dict[str, Any]] = [
                {
                    "Put": {
                        "TableName": self._table_name,
                        "Item": self._match_to_item(match, squad=[]),
                        "ConditionExpression": "attribute_not_exists(pk)",
                    }
                }
            ]
            if str(match.status) != str(MatchStatus.CANCELLED):
                for tid in teams:
                    transact_items.append(
                        self._schedule_mgr.build_event_put(
                            pk=team_schedule_pk(tid),
                            start_time=match.start_time,
                            end_time=match.end_time,
                            event_type="match",
                            event_id=match.match_id,
                            team_id=match.team_id,
                            status=str(match.status),
                        )
                    )
                if match.venue and match.venue.strip():
                    transact_items.append(
                        self._schedule_mgr.build_event_put(
                            pk=venue_schedule_pk(match.venue),
                            start_time=match.start_time,
                            end_time=match.end_time,
                            event_type="match",
                            event_id=match.match_id,
                            team_id=match.team_id,
                            status=str(match.status),
                        )
                    )
                transact_items.extend(self._schedule_mgr.build_header_lock_items(header_versions))
            try:
                transact_write(
                    self._manager,
                    transact_items,
                    operation="create_match_checked",
                    conflict_message="Match already exists or scheduling lock changed concurrently.",
                )
                return match
            except TransactionCancelledDomainError as exc:
                if self._only_header_lock_failed(exc) and attempt + 1 < _MAX_OPTIMISTIC_RETRIES:
                    continue
                raise ConflictError(
                    "Scheduling conflict detected while confirming match slot."
                ) from exc
        raise ConflictError("Scheduling conflict detected while confirming match slot.")

    def update_match_checked(
        self,
        match_id: str,
        updates: dict[str, Any],
        *,
        teams_to_check: list[str],
        venue_to_check: str | None,
        start_time: str,
        end_time: str,
        check_conflicts: bool = True,
    ) -> MatchRecord | None:
        for attempt in range(_MAX_OPTIMISTIC_RETRIES):
            item = get_item_strong(self._table, pk=f"MATCH#{match_id}", sk="META")
            if not item:
                return None
            existing = self._item_to_match(item)
            raw_squad = item.get("squad", [])
            squad_ids = [s["player_id"] for s in raw_squad]

            now_iso = datetime.now(timezone.utc).isoformat()
            updated = self._apply_updates_to_record(existing, updates, now_iso)

            header_versions: dict[str, int] = {}
            if check_conflicts and str(updated.status) != str(MatchStatus.CANCELLED):
                header_versions = self._schedule_mgr.inspect_and_assert_no_conflicts(
                    team_ids=teams_to_check,
                    venue=venue_to_check,
                    start_time=start_time,
                    end_time=end_time,
                    player_ids=squad_ids or None,
                    exclude_match_id=match_id,
                )

            ops_by_key: dict[tuple[str, str], dict[str, Any]] = {}
            if str(existing.status) != str(MatchStatus.CANCELLED):
                old_teams = list(
                    dict.fromkeys(
                        t
                        for t in (
                            [existing.team_id]
                            + ([existing.opponent_team_id] if existing.opponent_team_id else [])
                        )
                        if t
                    )
                )
                old_pks = [team_schedule_pk(t) for t in old_teams]
                if existing.venue and existing.venue.strip():
                    old_pks.append(venue_schedule_pk(existing.venue))
                old_pks.extend(player_schedule_pk(pid) for pid in squad_ids)
                for pk in dict.fromkeys(old_pks):
                    sk = event_sk(existing.start_time, "match", match_id)
                    ops_by_key[(pk, sk)] = self._schedule_mgr.build_event_delete(
                        pk=pk, start_time=existing.start_time, event_type="match", event_id=match_id
                    )

            if str(updated.status) != str(MatchStatus.CANCELLED):
                new_teams = list(
                    dict.fromkeys(
                        t
                        for t in (
                            [updated.team_id]
                            + ([updated.opponent_team_id] if updated.opponent_team_id else [])
                        )
                        if t
                    )
                )
                new_pks = [team_schedule_pk(t) for t in new_teams]
                if updated.venue and updated.venue.strip():
                    new_pks.append(venue_schedule_pk(updated.venue))
                new_pks.extend(player_schedule_pk(pid) for pid in squad_ids)
                for pk in dict.fromkeys(new_pks):
                    sk = event_sk(updated.start_time, "match", match_id)
                    ops_by_key[(pk, sk)] = self._schedule_mgr.build_event_put(
                        pk=pk,
                        start_time=updated.start_time,
                        end_time=updated.end_time,
                        event_type="match",
                        event_id=match_id,
                        team_id=updated.team_id,
                        status=str(updated.status),
                    )

            transact_items: list[dict[str, Any]] = [
                {
                    "Put": {
                        "TableName": self._table_name,
                        "Item": self._match_to_item(updated, squad=raw_squad),
                        "ConditionExpression": "attribute_exists(pk) AND updated_at = :prev_ua",
                        "ExpressionAttributeValues": to_dynamo_value(
                            {":prev_ua": existing.updated_at}
                        ),
                    }
                }
            ]
            transact_items.extend(ops_by_key.values())
            transact_items.extend(self._schedule_mgr.build_header_lock_items(header_versions))

            try:
                transact_write(
                    self._manager,
                    transact_items,
                    operation="update_match_checked",
                    conflict_message="Concurrent match update or schedule conflict detected.",
                )
                if any(k in _PERF_DENORM_FIELDS for k in updates):
                    self._sync_performances_metadata(updated)
                return updated
            except TransactionCancelledDomainError as exc:
                if self._only_header_lock_failed(exc) and attempt + 1 < _MAX_OPTIMISTIC_RETRIES:
                    continue
                raise ConflictError("Concurrent match update or scheduling conflict detected.") from exc

        raise ConflictError("Concurrent match update or scheduling conflict detected.")

    def replace_squad_checked(
        self,
        match_id: str,
        members: list[MatchSquadRecord],
        *,
        start_time: str,
        end_time: str,
    ) -> list[MatchSquadRecord]:
        new_player_ids = [m.player_id for m in members]
        for attempt in range(_MAX_OPTIMISTIC_RETRIES):
            item = get_item_strong(self._table, pk=f"MATCH#{match_id}", sk="META")
            if not item:
                raise NotFoundError("Match not found.")
            existing = self._item_to_match(item)
            old_ids = {s["player_id"] for s in item.get("squad", [])}

            header_versions: dict[str, int] = {}
            is_active = str(existing.status) != str(MatchStatus.CANCELLED)
            if is_active and new_player_ids:
                header_versions = self._schedule_mgr.inspect_and_assert_no_conflicts(
                    team_ids=[],
                    venue=None,
                    start_time=start_time,
                    end_time=end_time,
                    player_ids=new_player_ids,
                    exclude_match_id=match_id,
                )

            ops_by_key: dict[tuple[str, str], dict[str, Any]] = {}
            for removed_pid in old_ids - set(new_player_ids):
                pk = player_schedule_pk(removed_pid)
                sk = event_sk(existing.start_time, "match", match_id)
                ops_by_key[(pk, sk)] = self._schedule_mgr.build_event_delete(
                    pk=pk, start_time=existing.start_time, event_type="match", event_id=match_id
                )

            if is_active:
                for added_pid in new_player_ids:
                    pk = player_schedule_pk(added_pid)
                    sk = event_sk(existing.start_time, "match", match_id)
                    ops_by_key[(pk, sk)] = self._schedule_mgr.build_event_put(
                        pk=pk,
                        start_time=existing.start_time,
                        end_time=existing.end_time,
                        event_type="match",
                        event_id=match_id,
                        team_id=existing.team_id,
                        status=str(existing.status),
                    )

            now_iso = datetime.now(timezone.utc).isoformat()
            payload = self._squad_to_list_payload(members)
            transact_items: list[dict[str, Any]] = [
                {
                    "Update": {
                        "TableName": self._table_name,
                        "Key": {"pk": f"MATCH#{match_id}", "sk": "META"},
                        "UpdateExpression": "SET squad = :sq, updated_at = :ua",
                        "ConditionExpression": "attribute_exists(pk) AND updated_at = :prev_ua",
                        "ExpressionAttributeValues": {
                            ":sq": payload,
                            ":ua": now_iso,
                            ":prev_ua": existing.updated_at,
                        },
                    }
                }
            ]
            transact_items.extend(ops_by_key.values())
            transact_items.extend(self._schedule_mgr.build_header_lock_items(header_versions))

            try:
                transact_write(
                    self._manager,
                    transact_items,
                    operation="replace_squad_checked",
                    conflict_message="Concurrent squad change or player schedule conflict detected.",
                )
                return members
            except TransactionCancelledDomainError as exc:
                if self._only_header_lock_failed(exc) and attempt + 1 < _MAX_OPTIMISTIC_RETRIES:
                    continue
                raise ConflictError(
                    "Player scheduling conflict or concurrent squad modification detected."
                ) from exc

        raise ConflictError("Player scheduling conflict or concurrent squad modification detected.")
