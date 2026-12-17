"""Authentication, token rotation, and brute-force protection service."""

from datetime import datetime, timezone
import uuid

from app.core.config import Settings
from app.core.exceptions import AuthenticationError
from app.core.logging import audit_log
from app.core.rate_limiter import rate_limiter
from app.core.security import (
    create_access_token,
    create_refresh_token,
    decode_token,
    generate_csrf_token,
    hash_password,
    verify_password,
)
from app.models.domain import RefreshSessionRecord, UserRecord, UserRole
from app.repositories.base import UserRepository
from app.schemas.auth import LoginRequest, RegisterRequest, UserPublic
from app.utils.sanitize import clean_text, normalize_email

# Precomputed dummy Argon2id hash to equalize timing when user lookup misses.
_DUMMY_HASH = hash_password("TeamPulse-Dummy-Timing-Guard-2026!")


def to_user_public(user: UserRecord) -> UserPublic:
    """Convert internal UserRecord to safe public schema (omitting password_hash)."""
    return UserPublic(
        user_id=user.user_id,
        email=user.email,
        full_name=user.full_name,
        role=user.role,
        team_ids=user.team_ids,
        player_id=user.player_id,
        is_active=user.is_active,
    )


class AuthService:
    """Handle registration, cookie login, rotating refresh sessions, and logout."""

    def __init__(self, user_repo: UserRepository, settings: Settings) -> None:
        self._user_repo = user_repo
        self._settings = settings

    def register(self, payload: RegisterRequest, *, client_ip: str) -> UserPublic:
        """Register a standard Player account (privileged roles are never self-assigned)."""
        rate_limiter.check_and_record(
            f"register:ip:{client_ip}",
            max_attempts=self._settings.rate_limit_register_max_attempts,
            window_seconds=self._settings.rate_limit_register_window_seconds,
        )

        now = datetime.now(timezone.utc).isoformat()
        email = normalize_email(str(payload.email))
        user = UserRecord(
            user_id=str(uuid.uuid4()),
            email=email,
            full_name=clean_text(payload.full_name),
            password_hash=hash_password(payload.password),
            role=UserRole.PLAYER,
            team_ids=[],
            player_id=None,
            is_active=True,
            created_at=now,
            updated_at=now,
        )
        created = self._user_repo.create_user(user)
        audit_log("user_registered", user_id=created.user_id, role=str(created.role))
        return to_user_public(created)

    def login(
        self, payload: LoginRequest, *, client_ip: str
    ) -> tuple[UserPublic, str, str, str]:
        """Authenticate user and issue access, refresh, and CSRF tokens."""
        email = normalize_email(str(payload.email))
        ip_key = f"login:ip:{client_ip}"
        email_key = f"login:email:{email}"

        rate_limiter.check_and_record(
            ip_key,
            max_attempts=self._settings.rate_limit_login_max_attempts,
            window_seconds=self._settings.rate_limit_login_window_seconds,
        )
        rate_limiter.check_and_record(
            email_key,
            max_attempts=self._settings.rate_limit_login_max_attempts,
            window_seconds=self._settings.rate_limit_login_window_seconds,
        )

        user = self._user_repo.get_by_email(email)
        if not user:
            verify_password(payload.password, _DUMMY_HASH)
            audit_log("login_failed", reason="unknown_email", client_ip=client_ip)
            raise AuthenticationError("Invalid email or password.")

        if not user.is_active or not verify_password(payload.password, user.password_hash):
            audit_log("login_failed", user_id=user.user_id, client_ip=client_ip)
            raise AuthenticationError("Invalid email or password.")

        rate_limiter.reset(ip_key)
        rate_limiter.reset(email_key)

        access_token = create_access_token(
            user_id=user.user_id,
            role=str(user.role),
            settings=self._settings,
        )
        refresh_token, jti, expires_at = create_refresh_token(
            user_id=user.user_id,
            settings=self._settings,
        )
        csrf_token = generate_csrf_token()

        self._user_repo.save_refresh_session(
            RefreshSessionRecord(
                jti=jti,
                user_id=user.user_id,
                expires_at=expires_at,
                revoked=False,
                token_version=user.token_version,
                created_at=datetime.now(timezone.utc).isoformat(),
            )
        )
        audit_log("login_success", user_id=user.user_id, role=str(user.role))
        return to_user_public(user), access_token, refresh_token, csrf_token

    def refresh(self, refresh_token: str | None) -> tuple[UserPublic, str, str, str]:
        """Validate and rotate refresh token with reuse detection."""
        if not refresh_token:
            raise AuthenticationError("Refresh token missing.")

        payload = decode_token(refresh_token, expected_type="refresh", settings=self._settings)
        jti = payload["jti"]
        user_id = payload["sub"]

        session = self._user_repo.get_refresh_session(jti)
        if not session:
            raise AuthenticationError("Refresh session not recognized.")

        if session.revoked:
            # Reuse of a rotated/revoked token indicates potential theft; revoke all sessions.
            self._user_repo.revoke_all_user_refresh_sessions(user_id)
            audit_log("refresh_token_reuse_detected", user_id=user_id, jti=jti)
            raise AuthenticationError("Session invalidated due to token reuse.")

        now_epoch = int(datetime.now(timezone.utc).timestamp())
        if session.expires_at <= now_epoch:
            self._user_repo.revoke_refresh_session(jti)
            raise AuthenticationError("Refresh session expired.")

        user = self._user_repo.get_by_id(user_id)
        if not user or not user.is_active:
            raise AuthenticationError("User account is inactive or no longer exists.")

        access_token = create_access_token(
            user_id=user.user_id,
            role=str(user.role),
            settings=self._settings,
        )
        new_refresh_token, new_jti, new_exp = create_refresh_token(
            user_id=user.user_id,
            settings=self._settings,
        )
        csrf_token = generate_csrf_token()

        self._user_repo.rotate_refresh_session(
            jti,
            RefreshSessionRecord(
                jti=new_jti,
                user_id=user.user_id,
                expires_at=new_exp,
                revoked=False,
                token_version=user.token_version,
                created_at=datetime.now(timezone.utc).isoformat(),
            ),
        )
        audit_log("session_refreshed", user_id=user.user_id)
        return to_user_public(user), access_token, new_refresh_token, csrf_token

    def logout(self, refresh_token: str | None, *, current_user_id: str) -> None:
        """Revoke refresh token session on logout."""
        if refresh_token:
            try:
                payload = decode_token(
                    refresh_token, expected_type="refresh", settings=self._settings
                )
                self._user_repo.revoke_refresh_session(payload["jti"])
            except AuthenticationError:
                pass
        audit_log("logout", user_id=current_user_id)
