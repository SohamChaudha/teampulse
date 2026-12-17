"""DynamoDB `teampulse_performances` repository (scorecards and analytics queries)."""

from typing import Any

from boto3.dynamodb.conditions import Attr, Key

from app.models.domain import (
    BattingStatus,
    BowlingStatus,
    DismissalStatus,
    MatchPerformanceRecord,
)
from app.repositories.base import (
    MatchRepository,
    PerformanceRepository,
    PlayerRepository,
)
from app.repositories.dynamodb_client import DynamoDbClientManager, translate_dynamo_error
from app.repositories.dynamodb_utils import query_all, to_dynamo_item


def performance_sk(innings_number: int, player_id: str) -> str:
    return f"PERF#{innings_number:03d}#{player_id}"


class DynamoPerformanceRepository(PerformanceRepository):
    """Persist and query match performances with denormalized match & player metadata."""

    def __init__(
        self,
        manager: DynamoDbClientManager,
        *,
        match_repo: MatchRepository,
        player_repo: PlayerRepository,
    ) -> None:
        self._manager = manager
        self._table = manager.table("performances")
        self._match_repo = match_repo
        self._player_repo = player_repo

    @staticmethod
    def _item_to_performance(item: dict[str, Any]) -> MatchPerformanceRecord:
        return MatchPerformanceRecord(
            performance_id=item["performance_id"],
            match_id=item["match_id"],
            player_id=item["player_id"],
            team_id=item["team_id"],
            innings_number=int(item["innings_number"]),
            batting_status=BattingStatus(item["batting_status"]),
            runs_scored=int(item["runs_scored"]),
            balls_faced=int(item["balls_faced"]),
            fours=int(item["fours"]),
            sixes=int(item["sixes"]),
            dismissal_status=(
                DismissalStatus(item["dismissal_status"]) if item.get("dismissal_status") else None
            ),
            bowling_status=BowlingStatus(item["bowling_status"]),
            legal_deliveries=int(item["legal_deliveries"]),
            runs_conceded=int(item["runs_conceded"]),
            wickets_taken=int(item["wickets_taken"]),
            maidens=int(item["maidens"]),
            catches=int(item["catches"]),
            run_outs=int(item["run_outs"]),
            stumpings=int(item["stumpings"]),
            created_at=item.get("created_at", ""),
            updated_at=item.get("updated_at", ""),
        )

    def upsert_performance(self, record: MatchPerformanceRecord) -> MatchPerformanceRecord:
        match = self._match_repo.get_by_id(record.match_id)
        player = self._player_repo.get_by_id(record.player_id, include_archived=True)

        match_start = match.start_time if match else record.created_at
        match_fmt = str(match.format) if match else "T20"
        match_st = str(match.status) if match else "completed"
        opp_name = match.opponent_name if match else ""
        res_type = str(match.result_type) if (match and match.result_type) else None
        venue = match.venue if match else ""

        p_name = player.full_name if player else ""
        p_role = str(player.playing_role) if player else "batsman"
        p_archived = bool(player.is_archived) if player else False

        sk = performance_sk(record.innings_number, record.player_id)
        item = to_dynamo_item(
            {
                "pk": f"MATCH#{record.match_id}",
                "sk": sk,
                "performance_id": record.performance_id,
                "match_id": record.match_id,
                "player_id": record.player_id,
                "team_id": record.team_id,
                "innings_number": int(record.innings_number),
                "batting_status": str(record.batting_status),
                "runs_scored": int(record.runs_scored),
                "balls_faced": int(record.balls_faced),
                "fours": int(record.fours),
                "sixes": int(record.sixes),
                "dismissal_status": str(record.dismissal_status) if record.dismissal_status else None,
                "bowling_status": str(record.bowling_status),
                "legal_deliveries": int(record.legal_deliveries),
                "runs_conceded": int(record.runs_conceded),
                "wickets_taken": int(record.wickets_taken),
                "maidens": int(record.maidens),
                "catches": int(record.catches),
                "run_outs": int(record.run_outs),
                "stumpings": int(record.stumpings),
                "created_at": record.created_at,
                "updated_at": record.updated_at,
                # Denormalized match & player fields synced cleanly on match/player mutation
                "match_format": match_fmt,
                "match_start_time": match_start,
                "match_status": match_st,
                "opponent_name": opp_name,
                "result_type": res_type,
                "venue": venue,
                "player_name": p_name,
                "playing_role": p_role,
                "is_archived": p_archived,
                "perf_sort_key": f"{match_start}#{record.match_id}#{record.innings_number:03d}",
                "team_perf_sort_key": f"{match_start}#{record.match_id}#{record.player_id}#{record.innings_number:03d}",
            }
        )
        try:
            self._table.put_item(Item=item)
            return record
        except Exception as exc:
            raise translate_dynamo_error(exc, operation="upsert_performance") from exc

    def list_by_match(self, match_id: str) -> list[MatchPerformanceRecord]:
        rows = query_all(
            self._table,
            ConsistentRead=True,
            KeyConditionExpression=Key("pk").eq(f"MATCH#{match_id}")
            & Key("sk").begins_with("PERF#"),
        )
        recs = [self._item_to_performance(r) for r in rows]
        recs.sort(key=lambda r: (r.innings_number, r.created_at))
        return recs

    def _query_eligible(
        self,
        *,
        index_name: str,
        pk_attr: str,
        pk_val: str,
        sk_attr: str,
        match_format: str | None = None,
        start_date: str | None = None,
        end_date: str | None = None,
    ) -> list[dict[str, Any]]:
        if start_date and end_date:
            key_cond = Key(pk_attr).eq(pk_val) & Key(sk_attr).between(
                start_date, f"{end_date}\xff"
            )
        elif start_date:
            key_cond = Key(pk_attr).eq(pk_val) & Key(sk_attr).gte(start_date)
        elif end_date:
            key_cond = Key(pk_attr).eq(pk_val) & Key(sk_attr).lte(f"{end_date}\xff")
        else:
            key_cond = Key(pk_attr).eq(pk_val)

        filt = Attr("match_status").eq("completed")
        if match_format:
            filt = filt & Attr("match_format").eq(match_format)

        rows = query_all(
            self._table,
            IndexName=index_name,
            KeyConditionExpression=key_cond,
            FilterExpression=filt,
            ScanIndexForward=True,
        )
        results: list[dict[str, Any]] = []
        for r in rows:
            results.append(
                {
                    **r,
                    "format": r.get("match_format"),
                    "start_time": r.get("match_start_time"),
                    "is_archived": int(bool(r.get("is_archived", False))),
                }
            )
        return results

    def list_eligible_for_player(
        self,
        player_id: str,
        *,
        match_format: str | None = None,
        start_date: str | None = None,
        end_date: str | None = None,
    ) -> list[dict[str, Any]]:
        return self._query_eligible(
            index_name="player-perf-index",
            pk_attr="player_id",
            pk_val=player_id,
            sk_attr="perf_sort_key",
            match_format=match_format,
            start_date=start_date,
            end_date=end_date,
        )

    def list_eligible_for_team(
        self,
        team_id: str,
        *,
        match_format: str | None = None,
        start_date: str | None = None,
        end_date: str | None = None,
    ) -> list[dict[str, Any]]:
        return self._query_eligible(
            index_name="team-perf-index",
            pk_attr="team_id",
            pk_val=team_id,
            sk_attr="team_perf_sort_key",
            match_format=match_format,
            start_date=start_date,
            end_date=end_date,
        )
