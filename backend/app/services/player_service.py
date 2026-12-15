"""Cricket player management business logic and cross-team isolation."""

from datetime import datetime, timezone
import uuid

from app.core.exceptions import AuthorizationError, NotFoundError
from app.core.logging import audit_log
from app.models.domain import (
    PlayerRecord,
    TeamRecord,
    UserRecord,
    UserRole,
    default_career_summary,
)
from app.repositories.base import PlayerRepository, TeamRepository, UserRepository
from app.schemas.player import PlayerCreate, PlayerListResponse, PlayerResponse, PlayerUpdate
from app.utils.sanitize import clean_optional_text, clean_text


def to_player_response(player: PlayerRecord) -> PlayerResponse:
    """Convert internal PlayerRecord to API response schema."""
    return PlayerResponse(
        player_id=player.player_id,
        team_id=player.team_id,
        linked_user_id=player.linked_user_id,
        sport_type=player.sport_type,
        full_name=player.full_name,
        jersey_number=player.jersey_number,
        date_of_birth=player.date_of_birth,
        playing_role=player.playing_role,
        batting_style=player.batting_style,
        bowling_style=player.bowling_style,
        status=player.status,
        career_summary=player.career_summary,
        created_at=player.created_at,
        updated_at=player.updated_at,
    )


class PlayerService:
    """Enforce team ownership, role scoping, and validation for player CRUD."""

    def __init__(
        self,
        player_repo: PlayerRepository,
        team_repo: TeamRepository,
        user_repo: UserRepository,
    ) -> None:
        self._player_repo = player_repo
        self._team_repo = team_repo
        self._user_repo = user_repo

    def _require_team(self, team_id: str) -> TeamRecord:
        team = self._team_repo.get_by_id(team_id)
        if not team:
            raise NotFoundError("Team not found.")
        return team

    def _require_team_member(self, team_id: str, current_user: UserRecord) -> TeamRecord:
        team = self._require_team(team_id)
        if current_user.role != UserRole.ADMIN and not self._team_repo.is_user_team_member(
            team_id, current_user.user_id
        ):
            raise AuthorizationError("You do not have access to this team's players.")
        return team

    def _require_team_manager(self, team_id: str, current_user: UserRecord) -> TeamRecord:
        team = self._require_team(team_id)
        if current_user.role != UserRole.ADMIN and team.manager_user_id != current_user.user_id:
            raise AuthorizationError("Only an admin or the team manager can modify squad players.")
        return team

    def create_player(
        self, team_id: str, payload: PlayerCreate, *, current_user: UserRecord
    ) -> PlayerResponse:
        """Create a cricket player inside the specified team."""
        self._require_team_manager(team_id, current_user)

        if payload.linked_user_id:
            linked_user = self._user_repo.get_by_id(payload.linked_user_id)
            if not linked_user:
                raise NotFoundError("Linked user account not found.")

        now = datetime.now(timezone.utc).isoformat()
        player = PlayerRecord(
            player_id=str(uuid.uuid4()),
            team_id=team_id,
            linked_user_id=payload.linked_user_id,
            sport_type="cricket",
            full_name=clean_text(payload.full_name),
            jersey_number=payload.jersey_number,
            date_of_birth=payload.date_of_birth.isoformat() if payload.date_of_birth else None,
            playing_role=payload.playing_role,
            batting_style=clean_optional_text(payload.batting_style),
            bowling_style=clean_optional_text(payload.bowling_style),
            status=payload.status,
            career_summary=default_career_summary(),
            is_archived=False,
            archived_at=None,
            created_at=now,
            updated_at=now,
        )
        created = self._player_repo.create_player(player)
        if payload.linked_user_id:
            self._user_repo.link_player_profile(
                payload.linked_user_id, player_id=created.player_id, team_id=team_id
            )
        audit_log(
            "player_created",
            player_id=created.player_id,
            team_id=team_id,
            actor_user_id=current_user.user_id,
        )
        return to_player_response(created)

    def list_players(
        self,
        team_id: str,
        *,
        current_user: UserRecord,
        search: str | None = None,
        playing_role: str | None = None,
        status: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> PlayerListResponse:
        """List active squad players for an authorized team."""
        self._require_team_member(team_id, current_user)
        items, total = self._player_repo.list_by_team(
            team_id,
            search=search,
            playing_role=playing_role,
            status=status,
            limit=limit,
            offset=offset,
        )
        return PlayerListResponse(
            items=[to_player_response(p) for p in items],
            total=total,
            limit=limit,
            offset=offset,
        )

    def get_player(self, player_id: str, *, current_user: UserRecord) -> PlayerResponse:
        """Retrieve a single player after verifying team membership."""
        player = self._player_repo.get_by_id(player_id)
        if not player:
            raise NotFoundError("Player not found.")
        self._require_team_member(player.team_id, current_user)
        return to_player_response(player)

    def update_player(
        self, player_id: str, payload: PlayerUpdate, *, current_user: UserRecord
    ) -> PlayerResponse:
        """Update player profile (Manager/Admin) or availability status only (Coach)."""
        player = self._player_repo.get_by_id(player_id)
        if not player:
            raise NotFoundError("Player not found.")

        updates = payload.model_dump(exclude_unset=True)

        if current_user.role == UserRole.PLAYER:
            raise AuthorizationError("Players cannot modify squad profiles.")

        if current_user.role == UserRole.COACH:
            self._require_team_member(player.team_id, current_user)
            if not set(updates.keys()).issubset({"status"}):
                raise AuthorizationError("Coaches may only update player availability status.")
        else:
            self._require_team_manager(player.team_id, current_user)

        if "full_name" in updates and updates["full_name"] is not None:
            updates["full_name"] = clean_text(updates["full_name"])
        if "date_of_birth" in updates:
            updates["date_of_birth"] = (
                updates["date_of_birth"].isoformat() if updates["date_of_birth"] else None
            )
        for opt_field in ("batting_style", "bowling_style"):
            if opt_field in updates:
                updates[opt_field] = clean_optional_text(updates[opt_field])
        if "linked_user_id" in updates and updates["linked_user_id"]:
            linked_user = self._user_repo.get_by_id(updates["linked_user_id"])
            if not linked_user:
                raise NotFoundError("Linked user account not found.")

        updated = self._player_repo.update_player(player_id, updates)
        if not updated:
            raise NotFoundError("Player not found.")

        if updates.get("linked_user_id"):
            self._user_repo.link_player_profile(
                updates["linked_user_id"], player_id=player_id, team_id=player.team_id
            )

        audit_log(
            "player_updated",
            player_id=player_id,
            team_id=player.team_id,
            actor_user_id=current_user.user_id,
            fields=list(updates.keys()),
        )
        return to_player_response(updated)

    def archive_player(self, player_id: str, *, current_user: UserRecord) -> PlayerResponse:
        """Soft-archive a player via DELETE /api/v1/players/{player_id}."""
        player = self._player_repo.get_by_id(player_id)
        if not player:
            raise NotFoundError("Player not found.")
        self._require_team_manager(player.team_id, current_user)

        archived_at = datetime.now(timezone.utc).isoformat()
        archived = self._player_repo.archive_player(player_id, archived_at=archived_at)
        if not archived:
            raise NotFoundError("Player not found.")
        audit_log(
            "player_archived",
            player_id=player_id,
            team_id=player.team_id,
            actor_user_id=current_user.user_id,
        )
        return to_player_response(archived)
