"""FastAPI authentication, CSRF, and RBAC dependencies."""

from typing import Callable
from fastapi import Cookie, Depends, Header

from app.core.config import Settings, get_settings
from app.core.exceptions import AuthenticationError, AuthorizationError
from app.core.security import decode_token, verify_csrf_tokens
from app.dependencies.repositories import get_user_repository
from app.models.domain import UserRecord, UserRole
from app.repositories.base import UserRepository


def require_csrf(
    csrf_cookie: str | None = Cookie(default=None, alias="csrf_token"),
    csrf_header: str | None = Header(default=None, alias="X-CSRF-Token"),
) -> None:
    """Verify Double-Submit CSRF token on state-changing requests."""
    if not verify_csrf_tokens(csrf_cookie, csrf_header):
        raise AuthorizationError("Invalid or missing CSRF token.")


def get_current_user(
    access_token: str | None = Cookie(default=None, alias="access_token"),
    settings: Settings = Depends(get_settings),
    user_repo: UserRepository = Depends(get_user_repository),
) -> UserRecord:
    """Authenticate caller from HttpOnly access_token cookie and load active user."""
    if not access_token:
        raise AuthenticationError("Authentication required.")

    payload = decode_token(access_token, expected_type="access", settings=settings)
    user_id = payload.get("sub")
    if not user_id:
        raise AuthenticationError("Invalid authentication token.")

    user = user_repo.get_by_id(user_id)
    if not user or not user.is_active:
        raise AuthenticationError("User account is inactive or no longer exists.")

    return user


def require_roles(*allowed_roles: UserRole) -> Callable[[UserRecord], UserRecord]:
    """Build a FastAPI dependency enforcing allowed RBAC roles."""
    allowed_set = set(allowed_roles)

    def _check_role(current_user: UserRecord = Depends(get_current_user)) -> UserRecord:
        if current_user.role not in allowed_set:
            raise AuthorizationError("Insufficient permissions for this operation.")
        return current_user

    return _check_role
