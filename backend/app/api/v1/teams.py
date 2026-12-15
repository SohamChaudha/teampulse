"""Team management endpoints."""

from fastapi import APIRouter, Depends, status

from app.dependencies.auth import get_current_user, require_csrf, require_roles
from app.dependencies.repositories import get_team_repository, get_user_repository
from app.models.domain import UserRecord, UserRole
from app.repositories.base import TeamRepository, UserRepository
from app.schemas.team import TeamCreate, TeamResponse, TeamUpdate
from app.services.team_service import TeamService

router = APIRouter(prefix="/teams", tags=["Teams"])


def get_team_service(
    team_repo: TeamRepository = Depends(get_team_repository),
    user_repo: UserRepository = Depends(get_user_repository),
) -> TeamService:
    """Provide TeamService instance."""
    return TeamService(team_repo=team_repo, user_repo=user_repo)


@router.post(
    "",
    response_model=TeamResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_csrf)],
)
def create_team(
    payload: TeamCreate,
    current_user: UserRecord = Depends(require_roles(UserRole.ADMIN, UserRole.MANAGER)),
    service: TeamService = Depends(get_team_service),
) -> TeamResponse:
    """Create a cricket team."""
    return service.create_team(payload, current_user=current_user)


@router.get("", response_model=list[TeamResponse])
def list_teams(
    current_user: UserRecord = Depends(get_current_user),
    service: TeamService = Depends(get_team_service),
) -> list[TeamResponse]:
    """List teams accessible to the authenticated user."""
    return service.list_teams(current_user=current_user)


@router.get("/{team_id}", response_model=TeamResponse)
def get_team(
    team_id: str,
    current_user: UserRecord = Depends(get_current_user),
    service: TeamService = Depends(get_team_service),
) -> TeamResponse:
    """Get metadata for a single team."""
    return service.get_team(team_id, current_user=current_user)


@router.put(
    "/{team_id}",
    response_model=TeamResponse,
    dependencies=[Depends(require_csrf)],
)
def update_team(
    team_id: str,
    payload: TeamUpdate,
    current_user: UserRecord = Depends(require_roles(UserRole.ADMIN, UserRole.MANAGER)),
    service: TeamService = Depends(get_team_service),
) -> TeamResponse:
    """Update team metadata and coach assignments."""
    return service.update_team(team_id, payload, current_user=current_user)
