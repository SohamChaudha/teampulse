"""Password hashing, JWT lifecycle, HttpOnly cookie helpers, and CSRF protection."""

from datetime import datetime, timedelta, timezone
import hmac
import secrets
from typing import Any
import uuid

from fastapi import Response
import jwt
from pwdlib import PasswordHash
from pwdlib.hashers.argon2 import Argon2Hasher

from app.core.config import Settings, validate_jwt_secret
from app.core.exceptions import AuthenticationError

_password_hasher = PasswordHash((Argon2Hasher(),))


def hash_password(plain_password: str) -> str:
    """Hash a plaintext password using Argon2id."""
    return _password_hasher.hash(plain_password)


def verify_password(plain_password: str, password_hash: str) -> bool:
    """Verify a plaintext password against a stored Argon2id hash."""
    try:
        return _password_hasher.verify(plain_password, password_hash)
    except Exception:
        return False


def generate_csrf_token() -> str:
    """Generate a cryptographically secure random CSRF token."""
    return secrets.token_urlsafe(32)


def verify_csrf_tokens(cookie_token: str | None, header_token: str | None) -> bool:
    """Constant-time validation of Double-Submit CSRF tokens."""
    if not cookie_token or not header_token:
        return False
    return hmac.compare_digest(cookie_token, header_token)


def create_access_token(
    *,
    user_id: str,
    role: str,
    settings: Settings,
    expires_delta: timedelta | None = None,
) -> str:
    """Create a short-lived signed JWT access token."""
    secret = validate_jwt_secret(settings.jwt_secret_key)
    now = datetime.now(timezone.utc)
    expire = now + (expires_delta or timedelta(minutes=settings.access_token_expire_minutes))
    payload: dict[str, Any] = {
        "sub": user_id,
        "role": role,
        "type": "access",
        "jti": str(uuid.uuid4()),
        "iat": int(now.timestamp()),
        "exp": int(expire.timestamp()),
    }
    return jwt.encode(payload, secret, algorithm=settings.jwt_algorithm)


def create_refresh_token(
    *,
    user_id: str,
    settings: Settings,
    expires_delta: timedelta | None = None,
) -> tuple[str, str, int]:
    """Create a rotating JWT refresh token and return (token, jti, expires_at_epoch)."""
    secret = validate_jwt_secret(settings.jwt_secret_key)
    now = datetime.now(timezone.utc)
    expire = now + (expires_delta or timedelta(days=settings.refresh_token_expire_days))
    jti = str(uuid.uuid4())
    exp_ts = int(expire.timestamp())
    payload: dict[str, Any] = {
        "sub": user_id,
        "type": "refresh",
        "jti": jti,
        "iat": int(now.timestamp()),
        "exp": exp_ts,
    }
    token = jwt.encode(payload, secret, algorithm=settings.jwt_algorithm)
    return token, jti, exp_ts


def decode_token(token: str, *, expected_type: str, settings: Settings) -> dict[str, Any]:
    """Decode and validate a JWT access or refresh token."""
    secret = validate_jwt_secret(settings.jwt_secret_key)
    try:
        payload = jwt.decode(
            token,
            secret,
            algorithms=[settings.jwt_algorithm],
            options={"require": ["sub", "type", "jti", "exp", "iat"]},
        )
    except jwt.ExpiredSignatureError as exc:
        raise AuthenticationError("Session token has expired.") from exc
    except jwt.PyJWTError as exc:
        raise AuthenticationError("Invalid authentication token.") from exc

    if payload.get("type") != expected_type:
        raise AuthenticationError("Invalid token type.")
    return payload


def set_auth_cookies(
    response: Response,
    *,
    access_token: str,
    refresh_token: str,
    csrf_token: str,
    settings: Settings,
) -> None:
    """Attach HttpOnly auth cookies and readable CSRF double-submit cookie."""
    response.set_cookie(
        key="access_token",
        value=access_token,
        httponly=True,
        secure=settings.cookie_secure,
        samesite=settings.cookie_samesite,
        path="/api",
        max_age=settings.access_token_expire_minutes * 60,
    )
    response.set_cookie(
        key="refresh_token",
        value=refresh_token,
        httponly=True,
        secure=settings.cookie_secure,
        samesite=settings.cookie_samesite,
        path="/api/v1/auth",
        max_age=settings.refresh_token_expire_days * 86400,
    )
    response.set_cookie(
        key="csrf_token",
        value=csrf_token,
        httponly=False,
        secure=settings.cookie_secure,
        samesite=settings.cookie_samesite,
        path="/",
        max_age=settings.refresh_token_expire_days * 86400,
    )


def clear_auth_cookies(response: Response, *, settings: Settings) -> None:
    """Clear auth and CSRF cookies from the client."""
    response.delete_cookie(key="access_token", path="/api", samesite=settings.cookie_samesite)
    response.delete_cookie(key="refresh_token", path="/api/v1/auth", samesite=settings.cookie_samesite)
    response.delete_cookie(key="csrf_token", path="/", samesite=settings.cookie_samesite)
