"""Authentication endpoints for cookie JWT login, rotation, logout, and registration."""

from fastapi import APIRouter, Cookie, Depends, Request, Response, status

from app.core.config import Settings, get_settings
from app.core.security import clear_auth_cookies, set_auth_cookies
from app.dependencies.auth import get_current_user, require_csrf
from app.dependencies.repositories import get_user_repository
from app.models.domain import UserRecord
from app.repositories.base import UserRepository
from app.schemas.auth import AuthResponse, LoginRequest, RegisterRequest, StatusMessage, UserPublic
from app.services.auth_service import AuthService, to_user_public

router = APIRouter(prefix="/auth", tags=["Authentication"])


def get_auth_service(
    user_repo: UserRepository = Depends(get_user_repository),
    settings: Settings = Depends(get_settings),
) -> AuthService:
    """Provide AuthService instance."""
    return AuthService(user_repo=user_repo, settings=settings)


@router.post("/register", response_model=UserPublic, status_code=status.HTTP_201_CREATED)
def register(
    payload: RegisterRequest,
    request: Request,
    service: AuthService = Depends(get_auth_service),
) -> UserPublic:
    """Register a standard Player account (elevated roles cannot be self-assigned)."""
    client_ip = request.client.host if request.client else "unknown"
    return service.register(payload, client_ip=client_ip)


@router.post("/login", response_model=AuthResponse)
def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    settings: Settings = Depends(get_settings),
    service: AuthService = Depends(get_auth_service),
) -> AuthResponse:
    """Authenticate user and issue HttpOnly access/refresh cookies plus CSRF cookie."""
    client_ip = request.client.host if request.client else "unknown"
    user_public, access_token, refresh_token, csrf_token = service.login(
        payload, client_ip=client_ip
    )
    set_auth_cookies(
        response,
        access_token=access_token,
        refresh_token=refresh_token,
        csrf_token=csrf_token,
        settings=settings,
    )
    return AuthResponse(user=user_public)


@router.post("/refresh", response_model=AuthResponse, dependencies=[Depends(require_csrf)])
def refresh(
    response: Response,
    refresh_token: str | None = Cookie(default=None, alias="refresh_token"),
    settings: Settings = Depends(get_settings),
    service: AuthService = Depends(get_auth_service),
) -> AuthResponse:
    """Validate and rotate refresh token, reissuing cookies."""
    user_public, new_access, new_refresh, new_csrf = service.refresh(refresh_token)
    set_auth_cookies(
        response,
        access_token=new_access,
        refresh_token=new_refresh,
        csrf_token=new_csrf,
        settings=settings,
    )
    return AuthResponse(user=user_public)


@router.post("/logout", response_model=StatusMessage, dependencies=[Depends(require_csrf)])
def logout(
    response: Response,
    refresh_token: str | None = Cookie(default=None, alias="refresh_token"),
    current_user: UserRecord = Depends(get_current_user),
    settings: Settings = Depends(get_settings),
    service: AuthService = Depends(get_auth_service),
) -> StatusMessage:
    """Revoke refresh session and clear authentication cookies."""
    service.logout(refresh_token, current_user_id=current_user.user_id)
    clear_auth_cookies(response, settings=settings)
    return StatusMessage(status="ok", detail="Logged out successfully.")


@router.get("/me", response_model=UserPublic)
def get_me(current_user: UserRecord = Depends(get_current_user)) -> UserPublic:
    """Return currently authenticated user's profile and roles."""
    return to_user_public(current_user)
