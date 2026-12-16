"""Shared validation, timezone parsing, error mapping, and audit wrapper for ADK tools."""

from collections.abc import Callable
from datetime import datetime, timezone
from functools import wraps
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import ValidationError

from app.agents.context import get_execution_context
from app.core.exceptions import (
    AppError,
    AuthorizationError,
    ConflictError,
    NotFoundError,
    ValidationDomainError,
)
from app.core.logging import audit_log


def error_payload(exc: AppError) -> dict[str, Any]:
    """Map domain exceptions to structured, privacy-safe tool responses."""
    if isinstance(exc, AuthorizationError):
        code = "forbidden"
    elif isinstance(exc, NotFoundError):
        code = "not_found"
    elif isinstance(exc, ConflictError):
        code = "conflict"
    elif isinstance(exc, ValidationDomainError):
        code = "validation_error"
    else:
        code = "error"
    return {
        "status": "error",
        "error_type": code,
        "status_code": exc.status_code,
        "message": exc.message,
    }


def parse_datetime_with_timezone(
    raw_value: str, *, tz_name: str, field_name: str
) -> datetime:
    """
    Parse an ISO datetime string using an explicit timezone context.

    Relative or non-ISO phrases are rejected so the assistant asks for clarification.
    """
    text = (raw_value or "").strip()
    if not text:
        raise ValidationDomainError(f"{field_name} is required in ISO-8601 format (YYYY-MM-DDTHH:MM).")

    try:
        tz = ZoneInfo((tz_name or "UTC").strip())
    except ZoneInfoNotFoundError as exc:
        raise ValidationDomainError(f"Unsupported timezone '{tz_name}'.") from exc

    normalized = f"{text[:-1]}+00:00" if text.endswith(("Z", "z")) else text
    try:
        parsed = datetime.fromisoformat(normalized)
    except ValueError as exc:
        raise ValidationDomainError(
            f"Could not parse {field_name} ('{text}'). Ask the user to clarify an exact date and time (e.g., 2026-12-20T14:00)."
        ) from exc

    if parsed.tzinfo is None or parsed.utcoffset() is None:
        parsed = parsed.replace(tzinfo=tz)
    return parsed.astimezone(timezone.utc)


def pydantic_error_to_domain(exc: ValidationError) -> ValidationDomainError:
    """Convert Pydantic validation errors into a concise domain validation message."""
    messages = []
    for err in exc.errors():
        loc = ".".join(str(p) for p in err.get("loc", []) if p != "__root__")
        msg = err.get("msg", "Invalid value")
        messages.append(f"{loc}: {msg}" if loc else msg)
    return ValidationDomainError("; ".join(messages) or "Invalid tool input.")


def safe_tool(
    tool_name: str, *, audit_event: str = "ai_tool_executed"
) -> Callable[[Callable[..., dict[str, Any]]], Callable[..., dict[str, Any]]]:
    """Wrap ADK tools with trusted context verification, error mapping, and audit logging."""

    def _decorator(fn: Callable[..., dict[str, Any]]) -> Callable[..., dict[str, Any]]:
        @wraps(fn)
        def _wrapper(*args: Any, **kwargs: Any) -> dict[str, Any]:
            try:
                ctx = get_execution_context()
                result = fn(*args, **kwargs)
                audit_log(
                    audit_event,
                    tool=tool_name,
                    user_id=ctx.current_user.user_id,
                    role=str(ctx.current_user.role),
                    team_id=ctx.team_id,
                    status=result.get("status", "ok"),
                )
                return result
            except ValidationError as exc:
                return error_payload(pydantic_error_to_domain(exc))
            except AppError as exc:
                return error_payload(exc)

        return _wrapper

    return _decorator
