"""Cricket match scheduling, status, and cancellation endpoints."""

from fastapi import APIRouter, Depends, Query, status

from app.dependencies.auth import get_current_user, require_csrf, require_roles
from app.dependencies.repositories import (
    get_match_repository,
    get_player_repository,
    get_team_repository,
)
from app.models.domain import MatchFormat, MatchStatus, UserRecord, UserRole
from app.repositories.base import MatchRepository, PlayerRepository, TeamRepository
from app.schemas.match import (
    MatchCreate,
    MatchResponse,
    MatchSquadUpdate,
    MatchUpdate,
    SquadMemberResponse,
)
from app.services.match_service import MatchService

router = APIRouter(tags=["Matches"])


def get_match_service(
    match_repo: MatchRepository = Depends(get_match_repository),
    team_repo: TeamRepository = Depends(get_team_repository),
    player_repo: PlayerRepository = Depends(get_player_repository),
) -> MatchService:
    """Provide MatchService instance."""
    return MatchService(match_repo=match_repo, team_repo=team_repo, player_repo=player_repo)


@router.post(
    "/teams/{team_id}/matches",
    response_model=MatchResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_csrf)],
)
def create_match(
    team_id: str,
    payload: MatchCreate,
    current_user: UserRecord = Depends(require_roles(UserRole.ADMIN, UserRole.MANAGER)),
    service: MatchService = Depends(get_match_service),
) -> MatchResponse:
    """Schedule a new cricket match after conflict checks."""
    return service.create_match(team_id, payload, current_user=current_user)


@router.get("/teams/{team_id}/matches", response_model=list[MatchResponse])
def list_team_matches(
    team_id: str,
    match_status: MatchStatus | None = Query(default=None, alias="status"),
    match_format: MatchFormat | None = Query(default=None, alias="format"),
    start_date: str | None = Query(default=None, max_length=64),
    end_date: str | None = Query(default=None, max_length=64),
    current_user: UserRecord = Depends(get_current_user),
    service: MatchService = Depends(get_match_service),
) -> list[MatchResponse]:
    """List scheduled and completed matches for an authorized team."""
    return service.list_matches(
        team_id,
        current_user=current_user,
        status=str(match_status) if match_status else None,
        match_format=str(match_format) if match_format else None,
        start_date=start_date,
        end_date=end_date,
    )


@router.get("/matches/{match_id}", response_model=MatchResponse)
def get_match(
    match_id: str,
    current_user: UserRecord = Depends(get_current_user),
    service: MatchService = Depends(get_match_service),
) -> MatchResponse:
    """Get match details."""
    return service.get_match(match_id, current_user=current_user)


@router.put(
    "/matches/{match_id}",
    response_model=MatchResponse,
    dependencies=[Depends(require_csrf)],
)
def update_match(
    match_id: str,
    payload: MatchUpdate,
    current_user: UserRecord = Depends(require_roles(UserRole.ADMIN, UserRole.MANAGER)),
    service: MatchService = Depends(get_match_service),
) -> MatchResponse:
    """Update match schedule details or lifecycle status."""
    return service.update_match(match_id, payload, current_user=current_user)


@router.delete(
    "/matches/{match_id}",
    response_model=MatchResponse,
    dependencies=[Depends(require_csrf)],
)
def cancel_match(
    match_id: str,
    current_user: UserRecord = Depends(require_roles(UserRole.ADMIN, UserRole.MANAGER)),
    service: MatchService = Depends(get_match_service),
) -> MatchResponse:
    """Cancel a scheduled, postponed, or in-progress match."""
    return service.cancel_match(match_id, current_user=current_user)


@router.get("/matches/{match_id}/squad", response_model=list[SquadMemberResponse])
def get_match_squad(
    match_id: str,
    current_user: UserRecord = Depends(get_current_user),
    service: MatchService = Depends(get_match_service),
) -> list[SquadMemberResponse]:
    """Get selected squad members for a match."""
    return service.get_squad(match_id, current_user=current_user)


@router.put(
    "/matches/{match_id}/squad",
    response_model=list[SquadMemberResponse],
    dependencies=[Depends(require_csrf)],
)
def set_match_squad(
    match_id: str,
    payload: MatchSquadUpdate,
    current_user: UserRecord = Depends(require_roles(UserRole.ADMIN, UserRole.MANAGER)),
    service: MatchService = Depends(get_match_service),
) -> list[SquadMemberResponse]:
    """Set or replace the match squad selection."""
    return service.set_squad(match_id, payload, current_user=current_user)
