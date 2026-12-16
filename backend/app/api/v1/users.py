"""Admin and Manager user lookup endpoints for team and player assignments."""

from fastapi import APIRouter, Depends, Query

from app.core.exceptions import AuthorizationError
from app.dependencies.auth import require_roles
from app.dependencies.repositories import get_user_repository
from app.models.domain import UserRecord, UserRole
from app.repositories.base import UserRepository
from app.schemas.auth import UserPublic
from app.services.auth_service import to_user_public

router = APIRouter(prefix="/users", tags=["Users"])


@router.get("", response_model=list[UserPublic])
def list_assignable_users(
    role: UserRole | None = Query(default=None),
    active_only: bool = Query(default=True),
    current_user: UserRecord = Depends(require_roles(UserRole.ADMIN, UserRole.MANAGER)),
    user_repo: UserRepository = Depends(get_user_repository),
) -> list[UserPublic]:
    """List user accounts for assignment; Managers are scoped to coaches and players."""
    if current_user.role == UserRole.MANAGER and role not in {UserRole.COACH, UserRole.PLAYER}:
        raise AuthorizationError("Managers may only query coach or player user accounts.")

    users = user_repo.list_users(
        role=str(role) if role is not None else None,
        is_active=True if active_only else None,
    )
    return [to_user_public(u) for u in users]
