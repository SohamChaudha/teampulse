"""ADK tool-layer authorization guardrails, session binding checks, and safe error handling."""

from typing import Any

from app.agents.context import get_execution_context
from app.agents.tools import ALL_AGENT_TOOLS
from app.core.exceptions import AuthorizationError, ValidationDomainError
from app.core.logging import audit_log
from app.models.domain import UserRole

ALLOWED_TOOL_NAMES: frozenset[str] = frozenset(fn.__name__ for fn in ALL_AGENT_TOOLS)
_FORBIDDEN_OVERRIDE_KEYS: frozenset[str] = frozenset(
    {"user_id", "role", "team_id", "actor_user_id", "is_admin", "confirmation_verified"}
)


def sanitize_prompt_input(raw_text: str, *, max_chars: int = 1500) -> str:
    """Validate incoming chat message length and strip control characters."""
    text = (raw_text or "").strip()
    if not text:
        raise ValidationDomainError("Message cannot be empty.")
    if len(text) > max_chars:
        raise ValidationDomainError(f"Message exceeds maximum allowed length of {max_chars} characters.")
    return text


def before_tool_security_guard(
    tool: Any, args: dict[str, Any], tool_context: Any
) -> dict[str, Any] | None:
    """
    Validate trusted execution context, session ownership, and RBAC before every ADK tool call.

    Returns a structured error dict to block tool execution when checks fail, or None to allow.
    """
    tool_name = getattr(tool, "name", "") or ""
    try:
        ctx = get_execution_context()
    except AuthorizationError as exc:
        return {
            "status": "error",
            "error_type": "forbidden",
            "status_code": 403,
            "message": exc.message,
        }

    # Verify ADK session matches bound FastAPI identity and active team
    session = getattr(tool_context, "session", None)
    session_user_id = getattr(session, "user_id", None) if session is not None else None
    if session_user_id is not None and session_user_id != ctx.current_user.user_id:
        audit_log(
            "ai_tool_guard_blocked",
            reason="session_user_mismatch",
            tool=tool_name,
            user_id=ctx.current_user.user_id,
        )
        return {
            "status": "error",
            "error_type": "forbidden",
            "status_code": 403,
            "message": "Session identity mismatch.",
        }

    state = getattr(tool_context, "state", None)
    if state is not None and state.get("team_id") not in (None, ctx.team_id):
        audit_log(
            "ai_tool_guard_blocked",
            reason="session_team_mismatch",
            tool=tool_name,
            user_id=ctx.current_user.user_id,
            team_id=ctx.team_id,
        )
        return {
            "status": "error",
            "error_type": "forbidden",
            "status_code": 403,
            "message": "Session team scope mismatch.",
        }

    if tool_name not in ALLOWED_TOOL_NAMES:
        audit_log(
            "ai_tool_guard_blocked",
            reason="unlisted_tool",
            tool=tool_name,
            user_id=ctx.current_user.user_id,
        )
        return {
            "status": "error",
            "error_type": "forbidden",
            "status_code": 403,
            "message": f"Tool '{tool_name}' is not authorized.",
        }

    if isinstance(args, dict) and any(k in _FORBIDDEN_OVERRIDE_KEYS for k in args):
        audit_log(
            "ai_tool_guard_blocked",
            reason="identity_override_attempt",
            tool=tool_name,
            user_id=ctx.current_user.user_id,
            team_id=ctx.team_id,
        )
        return {
            "status": "error",
            "error_type": "forbidden",
            "status_code": 403,
            "message": "Identity, role, and team authorization cannot be supplied or overridden by tool arguments.",
        }

    # Early RBAC gate on scheduling and coaching-plan proposal tools
    if ctx.current_user.role == UserRole.PLAYER and tool_name in {
        "check_scheduling_availability",
        "propose_schedule_match",
        "propose_schedule_training",
        "propose_training_plan",
        "propose_approve_training_plan",
        "propose_schedule_training_plan",
        "compare_team_players",
    }:
        audit_log(
            "ai_tool_guard_blocked",
            reason="player_scheduling_denied",
            tool=tool_name,
            user_id=ctx.current_user.user_id,
            team_id=ctx.team_id,
        )
        return {
            "status": "error",
            "error_type": "forbidden",
            "status_code": 403,
            "message": "Players are not authorized to check scheduling availability or propose schedules.",
        }

    if ctx.current_user.role == UserRole.COACH and (
        tool_name == "propose_schedule_match"
        or (
            tool_name == "check_scheduling_availability"
            and isinstance(args, dict)
            and args.get("event_type") == "match"
        )
    ):
        audit_log(
            "ai_tool_guard_blocked",
            reason="coach_match_scheduling_denied",
            tool=tool_name,
            user_id=ctx.current_user.user_id,
            team_id=ctx.team_id,
        )
        return {
            "status": "error",
            "error_type": "forbidden",
            "status_code": 403,
            "message": "Coaches are not authorized to schedule matches.",
        }

    return None


def safe_tool_error_handler(
    tool: Any, _args: dict[str, Any], _tool_context: Any, error: Exception
) -> dict[str, Any]:
    """Ensure unhandled tool errors never expose tracebacks, SQL, or secrets to the model."""
    tool_name = getattr(tool, "name", "") or "unknown"
    audit_log("ai_tool_unexpected_error", tool=tool_name, error_type=type(error).__name__)
    return {
        "status": "error",
        "error_type": "error",
        "status_code": 500,
        "message": "Tool execution failed due to an internal validation or service error.",
    }
