"""Cricket match scheduling and lifecycle management service."""

from datetime import datetime, timezone
import uuid

from app.core.exceptions import (
    AuthorizationError,
    NotFoundError,
    ValidationDomainError,
)
from app.core.logging import audit_log
from app.models.domain import (
    MatchFormat,
    MatchRecord,
    MatchSquadRecord,
    MatchStatus,
    PlayerStatus,
    ResultType,
    TeamRecord,
    UserRecord,
    UserRole,
)
from app.repositories.base import PlayerRepository, TeamRepository
from app.repositories.match_repository import SqliteMatchRepository
from app.schemas.match import (
    MatchCreate,
    MatchResponse,
    MatchSquadUpdate,
    MatchUpdate,
    SquadMemberResponse,
)
from app.services.scheduling_service import SchedulingService
from app.utils.sanitize import clean_optional_text, clean_text

_ALLOWED_STATUS_TRANSITIONS: dict[MatchStatus, set[MatchStatus]] = {
    MatchStatus.SCHEDULED: {
        MatchStatus.SCHEDULED,
        MatchStatus.IN_PROGRESS,
        MatchStatus.COMPLETED,
        MatchStatus.CANCELLED,
        MatchStatus.POSTPONED,
    },
    MatchStatus.POSTPONED: {
        MatchStatus.POSTPONED,
        MatchStatus.SCHEDULED,
        MatchStatus.CANCELLED,
    },
    MatchStatus.IN_PROGRESS: {
        MatchStatus.IN_PROGRESS,
        MatchStatus.COMPLETED,
        MatchStatus.CANCELLED,
    },
    MatchStatus.COMPLETED: {MatchStatus.COMPLETED},
    MatchStatus.CANCELLED: {MatchStatus.CANCELLED},
}


def to_match_response(match: MatchRecord) -> MatchResponse:
    """Serialize MatchRecord into MatchResponse."""
    return MatchResponse(
        match_id=match.match_id,
        team_id=match.team_id,
        opponent_name=match.opponent_name,
        opponent_team_id=match.opponent_team_id,
        sport_type=match.sport_type,
        format=match.format,
        custom_overs=match.custom_overs,
        venue=match.venue,
        start_time=match.start_time,
        end_time=match.end_time,
        status=match.status,
        result_type=match.result_type,
        team_score=match.team_score,
        team_wickets=match.team_wickets,
        team_balls=match.team_balls,
        opponent_score=match.opponent_score,
        opponent_wickets=match.opponent_wickets,
        opponent_balls=match.opponent_balls,
        winning_margin=match.winning_margin,
        notes=match.notes,
        created_at=match.created_at,
        updated_at=match.updated_at,
    )


class MatchService:
    """Handle match scheduling, conflict checks, status transitions, and cancellation."""

    def __init__(
        self,
        match_repo: SqliteMatchRepository,
        team_repo: TeamRepository,
        player_repo: PlayerRepository | None = None,
        scheduling_service: SchedulingService | None = None,
    ) -> None:
        self._match_repo = match_repo
        self._team_repo = team_repo
        self._player_repo = player_repo
        self._scheduling = scheduling_service or SchedulingService()

    def _require_team(self, team_id: str) -> TeamRecord:
        team = self._team_repo.get_by_id(team_id)
        if not team:
            raise NotFoundError("Team not found.")
        return team

    def _require_team_manager(self, team_id: str, current_user: UserRecord) -> TeamRecord:
        team = self._require_team(team_id)
        if current_user.role != UserRole.ADMIN and team.manager_user_id != current_user.user_id:
            raise AuthorizationError("Only an admin or the team manager can manage matches.")
        return team

    def _validate_internal_opponent(
        self,
        *,
        primary_team_id: str,
        opponent_team_id: str | None,
        current_user: UserRecord,
    ) -> None:
        if not opponent_team_id:
            return
        if opponent_team_id == primary_team_id:
            raise ValidationDomainError("A team cannot schedule a match against itself.")
        opp_team = self._team_repo.get_by_id(opponent_team_id)
        if not opp_team:
            raise NotFoundError("Internal opponent team not found.")
        if current_user.role != UserRole.ADMIN and opp_team.manager_user_id != current_user.user_id:
            raise AuthorizationError(
                "You are not authorized to book a match involving another registered team."
            )

    def create_match(
        self, team_id: str, payload: MatchCreate, *, current_user: UserRecord
    ) -> MatchResponse:
        """Schedule a match inside an atomic transaction after checking conflicts."""
        self._require_team_manager(team_id, current_user)
        self._validate_internal_opponent(
            primary_team_id=team_id,
            opponent_team_id=payload.opponent_team_id,
            current_user=current_user,
        )

        now = datetime.now(timezone.utc).isoformat()
        start_iso = payload.utc_start_iso()
        end_iso = payload.utc_end_iso()
        clean_venue = clean_text(payload.venue)
        teams_to_check = [team_id] + ([payload.opponent_team_id] if payload.opponent_team_id else [])

        record = MatchRecord(
            match_id=str(uuid.uuid4()),
            team_id=team_id,
            opponent_name=clean_text(payload.opponent_name),
            opponent_team_id=payload.opponent_team_id,
            sport_type="cricket",
            format=payload.format,
            custom_overs=payload.custom_overs,
            venue=clean_venue,
            start_time=start_iso,
            end_time=end_iso,
            status=MatchStatus.SCHEDULED,
            notes=clean_optional_text(payload.notes),
            created_at=now,
            updated_at=now,
        )

        with self._match_repo.db.connect(immediate=True) as conn:
            self._scheduling.assert_no_conflicts(
                conn,
                team_ids=teams_to_check,
                venue=clean_venue,
                start_time=start_iso,
                end_time=end_iso,
            )
            created = self._match_repo.insert_match_conn(conn, record)

        audit_log(
            "match_scheduled",
            match_id=created.match_id,
            team_id=team_id,
            actor_user_id=current_user.user_id,
        )
        return to_match_response(created)

    def list_matches(
        self,
        team_id: str,
        *,
        current_user: UserRecord,
        status: str | None = None,
        match_format: str | None = None,
        start_date: str | None = None,
        end_date: str | None = None,
    ) -> list[MatchResponse]:
        """List matches visible to an authorized team member or admin."""
        self._require_team(team_id)
        if current_user.role != UserRole.ADMIN and not self._team_repo.is_user_team_member(
            team_id, current_user.user_id
        ):
            raise AuthorizationError("You do not have access to this team's matches.")

        matches = self._match_repo.list_by_team(
            team_id,
            status=status,
            match_format=match_format,
            start_date=start_date,
            end_date=end_date,
        )
        return [to_match_response(m) for m in matches]

    def get_match(self, match_id: str, *, current_user: UserRecord) -> MatchResponse:
        """Retrieve a match after verifying team membership (primary or internal opponent)."""
        match = self._match_repo.get_by_id(match_id)
        if not match:
            raise NotFoundError("Match not found.")

        if current_user.role != UserRole.ADMIN:
            in_primary = self._team_repo.is_user_team_member(match.team_id, current_user.user_id)
            in_opp = bool(
                match.opponent_team_id
                and self._team_repo.is_user_team_member(match.opponent_team_id, current_user.user_id)
            )
            if not (in_primary or in_opp):
                raise AuthorizationError("You do not have access to this match.")

        return to_match_response(match)

    def update_match(
        self, match_id: str, payload: MatchUpdate, *, current_user: UserRecord
    ) -> MatchResponse:
        """Update match schedule or status with transition and conflict validation."""
        existing = self._match_repo.get_by_id(match_id)
        if not existing:
            raise NotFoundError("Match not found.")
        self._require_team_manager(existing.team_id, current_user)

        updates = payload.model_dump(exclude_unset=True)
        next_status = updates.get("status", existing.status)
        if next_status not in _ALLOWED_STATUS_TRANSITIONS[existing.status]:
            raise ValidationDomainError(
                f"Invalid match status transition from '{existing.status}' to '{next_status}'."
            )

        if "opponent_team_id" in updates:
            self._validate_internal_opponent(
                primary_team_id=existing.team_id,
                opponent_team_id=updates["opponent_team_id"],
                current_user=current_user,
            )

        next_format = updates.get("format", existing.format)
        next_custom_overs = (
            updates["custom_overs"] if "custom_overs" in updates else existing.custom_overs
        )
        if next_format == MatchFormat.CUSTOM and next_custom_overs is None:
            raise ValidationDomainError("custom_overs is required when format is Custom.")
        if next_format != MatchFormat.CUSTOM and next_custom_overs is not None:
            if "custom_overs" in updates:
                raise ValidationDomainError("custom_overs is only allowed when format is Custom.")
            updates["custom_overs"] = None

        next_start = (
            updates["start_time"].astimezone(timezone.utc).isoformat()
            if updates.get("start_time") is not None
            else existing.start_time
        )
        next_end = (
            updates["end_time"].astimezone(timezone.utc).isoformat()
            if updates.get("end_time") is not None
            else existing.end_time
        )
        if updates.get("start_time") is not None:
            if updates["start_time"].tzinfo is None:
                raise ValidationDomainError("start_time must include timezone information.")
            updates["start_time"] = next_start
        if updates.get("end_time") is not None:
            if updates["end_time"].tzinfo is None:
                raise ValidationDomainError("end_time must include timezone information.")
            updates["end_time"] = next_end
        if next_start >= next_end:
            raise ValidationDomainError("start_time must be strictly earlier than end_time.")

        if "opponent_name" in updates and updates["opponent_name"] is not None:
            updates["opponent_name"] = clean_text(updates["opponent_name"])
        if "venue" in updates and updates["venue"] is not None:
            updates["venue"] = clean_text(updates["venue"])
        if "notes" in updates:
            updates["notes"] = clean_optional_text(updates["notes"])
        if "winning_margin" in updates:
            updates["winning_margin"] = clean_optional_text(updates["winning_margin"])

        self._validate_result_fields(existing=existing, updates=updates, next_status=next_status, next_format=next_format, next_custom_overs=next_custom_overs)

        next_venue = updates.get("venue", existing.venue)
        next_opp_team = (
            updates["opponent_team_id"]
            if "opponent_team_id" in updates
            else existing.opponent_team_id
        )
        teams_to_check = [existing.team_id] + ([next_opp_team] if next_opp_team else [])

        with self._match_repo.db.connect(immediate=True) as conn:
            if next_status != MatchStatus.CANCELLED:
                squad_ids = [s.player_id for s in self._match_repo.get_squad_conn(conn, match_id)]
                self._scheduling.assert_no_conflicts(
                    conn,
                    team_ids=teams_to_check,
                    venue=next_venue,
                    start_time=next_start,
                    end_time=next_end,
                    player_ids=squad_ids or None,
                    exclude_match_id=match_id,
                )
            updated = self._match_repo.update_match_conn(conn, match_id, updates)

        if not updated:
            raise NotFoundError("Match not found.")
        audit_log("match_updated", match_id=match_id, actor_user_id=current_user.user_id)
        return to_match_response(updated)

    def cancel_match(self, match_id: str, *, current_user: UserRecord) -> MatchResponse:
        """Cancel a scheduled, postponed, or in-progress match."""
        existing = self._match_repo.get_by_id(match_id)
        if not existing:
            raise NotFoundError("Match not found.")
        self._require_team_manager(existing.team_id, current_user)

        if existing.status == MatchStatus.COMPLETED:
            raise ValidationDomainError("Completed matches cannot be cancelled.")
        if existing.status == MatchStatus.CANCELLED:
            return to_match_response(existing)

        updated = self._match_repo.update_match(match_id, {"status": MatchStatus.CANCELLED})
        if not updated:
            raise NotFoundError("Match not found.")
        audit_log("match_cancelled", match_id=match_id, actor_user_id=current_user.user_id)
        return to_match_response(updated)

    @staticmethod
    def _max_balls_for_format(match_format: MatchFormat, custom_overs: int | None) -> int | None:
        if match_format == MatchFormat.T10:
            return 60
        if match_format == MatchFormat.T20:
            return 120
        if match_format == MatchFormat.ODI:
            return 300
        if match_format == MatchFormat.CUSTOM and custom_overs is not None:
            return custom_overs * 6
        return None

    def _validate_result_fields(
        self,
        *,
        existing: MatchRecord,
        updates: dict,
        next_status: MatchStatus,
        next_format: MatchFormat,
        next_custom_overs: int | None,
    ) -> None:
        result_keys = {
            "result_type",
            "team_score",
            "team_wickets",
            "team_balls",
            "opponent_score",
            "opponent_wickets",
            "opponent_balls",
            "winning_margin",
        }
        score_keys = {
            "team_score",
            "team_wickets",
            "team_balls",
            "opponent_score",
            "opponent_wickets",
            "opponent_balls",
        }
        touched_result = any(k in updates and updates[k] is not None for k in result_keys)
        touched_scores = any(k in updates and updates[k] is not None for k in score_keys)

        if next_status != MatchStatus.COMPLETED and touched_result:
            raise ValidationDomainError(
                "Match result and scores can only be recorded when match status is 'completed'."
            )

        if next_format == MatchFormat.TEST and touched_scores:
            raise ValidationDomainError(
                "Multi-innings Test match scoring is not supported in Phase 4; Test matches support scheduling and status/result_type updates only."
            )

        next_result = updates.get("result_type", existing.result_type)
        if next_status == MatchStatus.COMPLETED and next_result is None:
            raise ValidationDomainError(
                "result_type is required when completing a match."
            )

        max_balls = self._max_balls_for_format(next_format, next_custom_overs)
        for balls_field in ("team_balls", "opponent_balls"):
            val = updates.get(balls_field, getattr(existing, balls_field))
            if val is not None and max_balls is not None and val > max_balls:
                raise ValidationDomainError(
                    f"{balls_field} ({val}) exceeds maximum legal balls ({max_balls}) for {next_format}."
                )

        t_score = updates.get("team_score", existing.team_score)
        o_score = updates.get("opponent_score", existing.opponent_score)
        if next_status == MatchStatus.COMPLETED and t_score is not None and o_score is not None:
            if next_result == ResultType.WIN and t_score <= o_score:
                raise ValidationDomainError("Win result requires team_score > opponent_score.")
            if next_result == ResultType.LOSS and t_score >= o_score:
                raise ValidationDomainError("Loss result requires team_score < opponent_score.")
            if next_result == ResultType.TIE and t_score != o_score:
                raise ValidationDomainError("Tie result requires team_score == opponent_score.")

    def get_squad(self, match_id: str, *, current_user: UserRecord) -> list[SquadMemberResponse]:
        """Return match squad after verifying team read access."""
        match = self._match_repo.get_by_id(match_id)
        if not match:
            raise NotFoundError("Match not found.")
        if current_user.role != UserRole.ADMIN:
            in_primary = self._team_repo.is_user_team_member(match.team_id, current_user.user_id)
            in_opp = bool(
                match.opponent_team_id
                and self._team_repo.is_user_team_member(match.opponent_team_id, current_user.user_id)
            )
            if not (in_primary or in_opp):
                raise AuthorizationError("You do not have access to this match squad.")

        members = self._match_repo.get_squad(match_id)
        responses: list[SquadMemberResponse] = []
        for m in members:
            player = self._player_repo.get_by_id(m.player_id, include_archived=True) if self._player_repo else None
            responses.append(
                SquadMemberResponse(
                    match_id=m.match_id,
                    player_id=m.player_id,
                    full_name=player.full_name if player else None,
                    playing_role=str(player.playing_role) if player else None,
                    is_playing_xi=m.is_playing_xi,
                    selection_role=m.selection_role,
                    created_at=m.created_at,
                )
            )
        return responses

    def set_squad(
        self, match_id: str, payload: MatchSquadUpdate, *, current_user: UserRecord
    ) -> list[SquadMemberResponse]:
        """Validate and atomically replace a match's selected playing squad."""
        if not self._player_repo:
            raise RuntimeError("PlayerRepository is required for squad selection.")

        match = self._match_repo.get_by_id(match_id)
        if not match:
            raise NotFoundError("Match not found.")
        self._require_team_manager(match.team_id, current_user)

        if match.status in {MatchStatus.CANCELLED, MatchStatus.COMPLETED}:
            raise ValidationDomainError(
                f"Cannot modify squad for a '{match.status}' match."
            )

        player_ids = [m.player_id for m in payload.members]
        if len(set(player_ids)) != len(player_ids):
            raise ValidationDomainError("Duplicate players are not allowed in match squad.")

        xi_count = sum(1 for m in payload.members if m.is_playing_xi)
        if xi_count > 11:
            raise ValidationDomainError("Playing XI cannot exceed 11 players.")

        players_by_id = {}
        for pid in player_ids:
            player = self._player_repo.get_by_id(pid, include_archived=True)
            if not player or player.is_archived:
                raise ValidationDomainError(f"Player '{pid}' does not exist or is archived.")
            if player.team_id != match.team_id:
                raise AuthorizationError("Cannot select players belonging to another team.")
            if player.status != PlayerStatus.ACTIVE:
                raise ValidationDomainError(
                    f"Player '{player.full_name}' is not available (status: {player.status})."
                )
            players_by_id[pid] = player

        now = datetime.now(timezone.utc).isoformat()
        squad_records = [
            MatchSquadRecord(
                match_id=match_id,
                player_id=m.player_id,
                is_playing_xi=m.is_playing_xi,
                selection_role=clean_optional_text(m.selection_role),
                created_at=now,
            )
            for m in payload.members
        ]

        with self._match_repo.db.connect(immediate=True) as conn:
            self._scheduling.assert_no_conflicts(
                conn,
                team_ids=[],
                venue=None,
                start_time=match.start_time,
                end_time=match.end_time,
                player_ids=player_ids,
                exclude_match_id=match_id,
            )
            saved = self._match_repo.replace_squad_conn(conn, match_id, squad_records)

        audit_log(
            "match_squad_updated",
            match_id=match_id,
            team_id=match.team_id,
            player_count=len(saved),
            actor_user_id=current_user.user_id,
        )
        return [
            SquadMemberResponse(
                match_id=s.match_id,
                player_id=s.player_id,
                full_name=players_by_id[s.player_id].full_name,
                playing_role=str(players_by_id[s.player_id].playing_role),
                is_playing_xi=s.is_playing_xi,
                selection_role=s.selection_role,
                created_at=s.created_at,
            )
            for s in saved
        ]
