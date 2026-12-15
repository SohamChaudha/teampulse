"""Cricket player management endpoints."""

from fastapi import APIRouter, Depends, Query, status

from app.dependencies.auth import get_current_user, require_csrf, require_roles
from app.dependencies.repositories import (
    get_player_repository,
    get_team_repository,
    get_user_repository,
)
from app.models.domain import PlayerStatus, PlayingRole, UserRecord, UserRole
from app.repositories.base import PlayerRepository, TeamRepository, UserRepository
from app.schemas.player import PlayerCreate, PlayerListResponse, PlayerResponse, PlayerUpdate
from app.services.player_service import PlayerService

router = APIRouter(tags=["Players"])


def get_player_service(
    player_repo: PlayerRepository = Depends(get_player_repository),
    team_repo: TeamRepository = Depends(get_team_repository),
    user_repo: UserRepository = Depends(get_user_repository),
) -> PlayerService:
    """Provide PlayerService instance."""
    return PlayerService(player_repo=player_repo, team_repo=team_repo, user_repo=user_repo)


@router.post(
    "/teams/{team_id}/players",
    response_model=PlayerResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_csrf)],
)
def create_player(
    team_id: str,
    payload: PlayerCreate,
    current_user: UserRecord = Depends(require_roles(UserRole.ADMIN, UserRole.MANAGER)),
    service: PlayerService = Depends(get_player_service),
) -> PlayerResponse:
    """Add a cricket player to a team's roster."""
    return service.create_player(team_id, payload, current_user=current_user)


@router.get("/teams/{team_id}/players", response_model=PlayerListResponse)
def list_team_players(
    team_id: str,
    search: str | None = Query(default=None, max_length=100),
    playing_role: PlayingRole | None = Query(default=None),
    player_status: PlayerStatus | None = Query(default=None, alias="status"),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    current_user: UserRecord = Depends(get_current_user),
    service: PlayerService = Depends(get_player_service),
) -> PlayerListResponse:
    """List, search, filter, and paginate active players in a team."""
    return service.list_players(
        team_id,
        current_user=current_user,
        search=search,
        playing_role=str(playing_role) if playing_role else None,
        status=str(player_status) if player_status else None,
        limit=limit,
        offset=offset,
    )


@router.get("/players/{player_id}", response_model=PlayerResponse)
def get_player(
    player_id: str,
    current_user: UserRecord = Depends(get_current_user),
    service: PlayerService = Depends(get_player_service),
) -> PlayerResponse:
    """Get a single cricket player profile."""
    return service.get_player(player_id, current_user=current_user)


@router.put(
    "/players/{player_id}",
    response_model=PlayerResponse,
    dependencies=[Depends(require_csrf)],
)
def update_player(
    player_id: str,
    payload: PlayerUpdate,
    current_user: UserRecord = Depends(
        require_roles(UserRole.ADMIN, UserRole.MANAGER, UserRole.COACH)
    ),
    service: PlayerService = Depends(get_player_service),
) -> PlayerResponse:
    """Update player profile (Manager/Admin) or status only (Coach)."""
    return service.update_player(player_id, payload, current_user=current_user)


@router.delete(
    "/players/{player_id}",
    response_model=PlayerResponse,
    dependencies=[Depends(require_csrf)],
)
def archive_player(
    player_id: str,
    current_user: UserRecord = Depends(require_roles(UserRole.ADMIN, UserRole.MANAGER)),
    service: PlayerService = Depends(get_player_service),
) -> PlayerResponse:
    """Soft-archive a cricket player from the active squad."""
    return service.archive_player(player_id, current_user=current_user)
