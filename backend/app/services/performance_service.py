"""Match performance validation, storage, and career summary synchronization."""

from datetime import datetime, timezone
import json
import uuid

from app.core.exceptions import (
    AuthorizationError,
    NotFoundError,
    ValidationDomainError,
)
from app.core.logging import audit_log
from app.models.domain import (
    MatchFormat,
    MatchPerformanceRecord,
    MatchRecord,
    MatchStatus,
    UserRecord,
    UserRole,
)
from app.repositories.base import (
    MatchRepository,
    PerformanceRepository,
    PlayerRepository,
    TeamRepository,
)
from app.schemas.performance import PerformanceResponse, PerformanceUpsertRequest
from app.services.match_service import MatchService
from app.utils.cricket_stats import (
    aggregate_batting,
    aggregate_bowling,
    aggregate_fielding,
    compute_bowling_economy,
    compute_strike_rate,
    deliveries_to_overs,
)


def to_performance_response(
    record: MatchPerformanceRecord, *, player_name: str | None = None
) -> PerformanceResponse:
    """Serialize MatchPerformanceRecord with derived strike rate, overs, and economy."""
    return PerformanceResponse(
        performance_id=record.performance_id,
        match_id=record.match_id,
        player_id=record.player_id,
        player_name=player_name,
        team_id=record.team_id,
        innings_number=record.innings_number,
        batting_status=record.batting_status,
        runs_scored=record.runs_scored,
        balls_faced=record.balls_faced,
        fours=record.fours,
        sixes=record.sixes,
        dismissal_status=record.dismissal_status,
        strike_rate=compute_strike_rate(record.runs_scored, record.balls_faced),
        bowling_status=record.bowling_status,
        legal_deliveries=record.legal_deliveries,
        overs_bowled=deliveries_to_overs(record.legal_deliveries),
        runs_conceded=record.runs_conceded,
        wickets_taken=record.wickets_taken,
        maidens=record.maidens,
        economy_rate=compute_bowling_economy(record.runs_conceded, record.legal_deliveries),
        catches=record.catches,
        run_outs=record.run_outs,
        stumpings=record.stumpings,
        created_at=record.created_at,
        updated_at=record.updated_at,
    )


class PerformanceService:
    """Validate and persist cricket match performances."""

    def __init__(
        self,
        perf_repo: PerformanceRepository,
        match_repo: MatchRepository,
        player_repo: PlayerRepository,
        team_repo: TeamRepository,
    ) -> None:
        self._perf_repo = perf_repo
        self._match_repo = match_repo
        self._player_repo = player_repo
        self._team_repo = team_repo

    def _require_match(self, match_id: str) -> MatchRecord:
        match = self._match_repo.get_by_id(match_id)
        if not match:
            raise NotFoundError("Match not found.")
        return match

    def _require_match_read_access(self, match: MatchRecord, current_user: UserRecord) -> None:
        if current_user.role == UserRole.ADMIN:
            return
        in_primary = self._team_repo.is_user_team_member(match.team_id, current_user.user_id)
        in_opp = bool(
            match.opponent_team_id
            and self._team_repo.is_user_team_member(match.opponent_team_id, current_user.user_id)
        )
        if not (in_primary or in_opp):
            raise AuthorizationError("You do not have access to this match scorecard.")

    def _require_match_stats_writer(self, match: MatchRecord, current_user: UserRecord) -> None:
        if current_user.role == UserRole.ADMIN:
            return
        if current_user.role == UserRole.MANAGER:
            team = self._team_repo.get_by_id(match.team_id)
            if team and team.manager_user_id == current_user.user_id:
                return
        if current_user.role == UserRole.COACH:
            if self._team_repo.is_user_team_member(match.team_id, current_user.user_id):
                return
        raise AuthorizationError("Insufficient permissions to record stats for this match.")

    def _sync_player_career_summary(self, player_id: str) -> None:
        eligible = self._perf_repo.list_eligible_for_player(player_id)
        bat = aggregate_batting(eligible)
        bowl = aggregate_bowling(eligible)
        fld = aggregate_fielding(eligible)
        summary = {
            "matches": bat["matches_played"],
            "runs": bat["total_runs"],
            "balls_faced": bat["balls_faced"],
            "fours": bat["total_fours"],
            "sixes": bat["total_sixes"],
            "not_outs": bat["not_outs"],
            "overs_bowled": bowl["overs_bowled"],
            "wickets": bowl["total_wickets"],
            "runs_conceded": bowl["runs_conceded"],
            "catches": fld["catches"],
        }
        # Persist synced career_summary directly even if player was archived later
        with self._player_repo._db.connect() as conn:  # type: ignore[attr-defined]
            conn.execute(
                "UPDATE players SET career_summary = ? WHERE player_id = ?",
                (json.dumps(summary), player_id),
            )

    def upsert_match_performance(
        self,
        match_id: str,
        player_id: str,
        payload: PerformanceUpsertRequest,
        *,
        current_user: UserRecord,
    ) -> PerformanceResponse:
        """Record or update a player's single-innings match statistics."""
        match = self._require_match(match_id)
        self._require_match_stats_writer(match, current_user)

        if match.format == MatchFormat.TEST:
            raise ValidationDomainError(
                "Multi-innings Test match performance scoring is not supported in Phase 4."
            )
        if match.status not in {MatchStatus.IN_PROGRESS, MatchStatus.COMPLETED}:
            raise ValidationDomainError(
                f"Performances can only be recorded for 'in_progress' or 'completed' matches (current: '{match.status}')."
            )

        player = self._player_repo.get_by_id(player_id, include_archived=True)
        if not player:
            raise NotFoundError("Player not found.")
        if player.team_id != match.team_id:
            raise AuthorizationError("Cannot record match stats for a player from another team.")

        squad = self._match_repo.get_squad(match_id)
        if squad and all(member.player_id != player_id for member in squad):
            raise ValidationDomainError("Player is not part of the selected squad for this match.")
        if not squad and player.is_archived:
            raise ValidationDomainError("Cannot record new stats for an archived player.")

        max_balls = MatchService._max_balls_for_format(match.format, match.custom_overs)
        if max_balls is not None and payload.legal_deliveries > max_balls:
            raise ValidationDomainError(
                f"legal_deliveries ({payload.legal_deliveries}) exceeds maximum ({max_balls}) for {match.format}."
            )

        now = datetime.now(timezone.utc).isoformat()
        record = MatchPerformanceRecord(
            performance_id=str(uuid.uuid4()),
            match_id=match_id,
            player_id=player_id,
            team_id=match.team_id,
            innings_number=payload.innings_number,
            batting_status=payload.batting_status,
            runs_scored=payload.runs_scored,
            balls_faced=payload.balls_faced,
            fours=payload.fours,
            sixes=payload.sixes,
            dismissal_status=payload.dismissal_status,
            bowling_status=payload.bowling_status,
            legal_deliveries=payload.legal_deliveries,
            runs_conceded=payload.runs_conceded,
            wickets_taken=payload.wickets_taken,
            maidens=payload.maidens,
            catches=payload.catches,
            run_outs=payload.run_outs,
            stumpings=payload.stumpings,
            created_at=now,
            updated_at=now,
        )
        saved = self._perf_repo.upsert_performance(record)
        self._sync_player_career_summary(player_id)

        audit_log(
            "match_performance_recorded",
            match_id=match_id,
            player_id=player_id,
            team_id=match.team_id,
            actor_user_id=current_user.user_id,
        )
        return to_performance_response(saved, player_name=player.full_name)

    def get_match_scorecard(
        self, match_id: str, *, current_user: UserRecord
    ) -> list[PerformanceResponse]:
        """Return all player performances for a match, including archived players' historical rows."""
        match = self._require_match(match_id)
        self._require_match_read_access(match, current_user)

        rows = self._perf_repo.list_by_match(match_id)
        responses: list[PerformanceResponse] = []
        for row in rows:
            player = self._player_repo.get_by_id(row.player_id, include_archived=True)
            responses.append(
                to_performance_response(row, player_name=player.full_name if player else None)
            )
        return responses
