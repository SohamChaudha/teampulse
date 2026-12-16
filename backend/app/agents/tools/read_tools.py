"""Authorized, bounded read-only ADK tools backed by Phase 3-4 TeamPulse services."""

from collections.abc import Callable
from typing import Any

from app.agents.context import get_execution_context
from app.agents.tools.common import safe_tool
from app.core.exceptions import AuthorizationError, NotFoundError
from app.models.domain import UserRole

_MAX_PLAYERS_LIMIT = 25
_MAX_MATCHES_LIMIT = 20
_MAX_SESSIONS_LIMIT = 20
_MAX_LEADERBOARD_ITEMS = 5


@safe_tool("get_team_overview", audit_event="ai_tool_read_executed")
def get_team_overview(
    match_format: str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
) -> dict[str, Any]:
    """Retrieve the active team summary, analytics, win %, upcoming schedule counts, and top performers."""
    ctx = get_execution_context()
    team = ctx.team_service.get_team(ctx.team_id, current_user=ctx.current_user)
    analytics = ctx.analytics_service.get_team_analytics(
        ctx.team_id,
        current_user=ctx.current_user,
        match_format=match_format,
        start_date=start_date,
        end_date=end_date,
    )
    data = analytics.model_dump()
    data["team"] = team.model_dump()
    data["top_run_scorers"] = data["top_run_scorers"][:_MAX_LEADERBOARD_ITEMS]
    data["leading_wicket_takers"] = data["leading_wicket_takers"][:_MAX_LEADERBOARD_ITEMS]
    return {"status": "ok", "data": data}


@safe_tool("list_team_players", audit_event="ai_tool_read_executed")
def list_team_players(
    search: str | None = None,
    playing_role: str | None = None,
    status: str | None = None,
    limit: int = 25,
) -> dict[str, Any]:
    """List authorized active squad players for the active cricket team with optional filters."""
    ctx = get_execution_context()
    bounded_limit = max(1, min(int(limit), _MAX_PLAYERS_LIMIT))
    roster = ctx.player_service.list_players(
        ctx.team_id,
        current_user=ctx.current_user,
        search=search,
        playing_role=playing_role,
        status=status,
        limit=bounded_limit,
        offset=0,
    )
    players = [
        {
            "player_id": p.player_id,
            "full_name": p.full_name,
            "jersey_number": p.jersey_number,
            "playing_role": str(p.playing_role),
            "batting_style": p.batting_style,
            "bowling_style": p.bowling_style,
            "status": str(p.status),
        }
        for p in roster.items
    ]
    return {
        "status": "ok",
        "team_id": ctx.team_id,
        "total": roster.total,
        "returned_count": len(players),
        "players": players,
    }


@safe_tool("get_player_details_and_stats", audit_event="ai_tool_read_executed")
def get_player_details_and_stats(
    player_id: str | None = None,
    player_name: str | None = None,
    match_format: str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
    recent_innings: int = 5,
) -> dict[str, Any]:
    """Retrieve permitted player profile, batting/bowling/fielding stats, recent form, and attendance."""
    ctx = get_execution_context()
    target_player_id = (player_id or "").strip() or None

    if not target_player_id and not (player_name or "").strip():
        if ctx.current_user.role == UserRole.PLAYER and ctx.current_user.player_id:
            target_player_id = ctx.current_user.player_id
        else:
            return {
                "status": "error",
                "error_type": "validation_error",
                "status_code": 422,
                "message": "Provide player_id or player_name to look up player statistics.",
            }

    if not target_player_id and player_name:
        query = player_name.strip()
        matches = ctx.player_service.list_players(
            ctx.team_id,
            current_user=ctx.current_user,
            search=query,
            limit=10,
            offset=0,
        )
        if matches.total == 0:
            return {
                "status": "not_found",
                "message": f"No active player matching '{query}' was found in this team.",
                "candidates": [],
            }
        exact = [p for p in matches.items if p.full_name.strip().lower() == query.lower()]
        resolved = exact if len(exact) == 1 else matches.items
        if len(resolved) > 1:
            return {
                "status": "ambiguous",
                "message": f"Multiple players match '{query}'. Ask the user to specify one.",
                "candidates": [
                    {
                        "player_id": p.player_id,
                        "full_name": p.full_name,
                        "playing_role": str(p.playing_role),
                        "jersey_number": p.jersey_number,
                    }
                    for p in resolved[:10]
                ],
            }
        target_player_id = resolved[0].player_id

    assert target_player_id is not None
    player = ctx.player_service.get_player(target_player_id, current_user=ctx.current_user)
    if player.team_id != ctx.team_id:
        raise AuthorizationError("Requested player does not belong to the active team session.")

    bounded_recent = max(1, min(int(recent_innings), 10))
    stats = ctx.analytics_service.get_player_analytics(
        target_player_id,
        current_user=ctx.current_user,
        match_format=match_format,
        start_date=start_date,
        end_date=end_date,
        recent_innings=bounded_recent,
    )
    attendance = ctx.training_service.get_player_attendance(
        target_player_id,
        current_user=ctx.current_user,
        start_date=start_date,
        end_date=end_date,
    )
    return {
        "status": "ok",
        "player": player.model_dump(),
        "analytics": stats.model_dump(),
        "attendance": attendance.model_dump(),
    }


@safe_tool("list_or_get_matches", audit_event="ai_tool_read_executed")
def list_or_get_matches(
    match_id: str | None = None,
    status: str | None = None,
    match_format: str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
    limit: int = 20,
) -> dict[str, Any]:
    """List upcoming/completed team matches or retrieve full match details, squad, and scorecard."""
    ctx = get_execution_context()
    if match_id and match_id.strip():
        mid = match_id.strip()
        match = ctx.match_service.get_match(mid, current_user=ctx.current_user)
        if ctx.team_id not in {match.team_id, match.opponent_team_id}:
            raise AuthorizationError("Match does not belong to the active team session.")
        squad = ctx.match_service.get_squad(mid, current_user=ctx.current_user)
        scorecard = ctx.performance_service.get_match_scorecard(mid, current_user=ctx.current_user)
        return {
            "status": "ok",
            "match": match.model_dump(),
            "squad": [member.model_dump() for member in squad],
            "scorecard": [entry.model_dump() for entry in scorecard],
        }

    bounded_limit = max(1, min(int(limit), _MAX_MATCHES_LIMIT))
    items = ctx.match_service.list_matches(
        ctx.team_id,
        current_user=ctx.current_user,
        status=status,
        match_format=match_format,
        start_date=start_date,
        end_date=end_date,
    )
    return {
        "status": "ok",
        "team_id": ctx.team_id,
        "total": len(items),
        "returned_count": min(len(items), bounded_limit),
        "matches": [m.model_dump() for m in items[:bounded_limit]],
    }


@safe_tool("list_training_and_attendance", audit_event="ai_tool_read_executed")
def list_training_and_attendance(
    session_id: str | None = None,
    status: str | None = None,
    training_type: str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
    limit: int = 20,
) -> dict[str, Any]:
    """List team training sessions or retrieve permitted attendance records for a specific session."""
    ctx = get_execution_context()
    if session_id and session_id.strip():
        sid = session_id.strip()
        team_sessions = ctx.training_service.list_sessions(
            ctx.team_id, current_user=ctx.current_user
        )
        session = next((s for s in team_sessions if s.session_id == sid), None)
        if not session:
            raise NotFoundError("Training session not found in the active team.")
        attendance_rows = ctx.training_service.get_session_attendance(
            sid, current_user=ctx.current_user
        )
        if ctx.current_user.role == UserRole.PLAYER:
            own_pid = ctx.current_user.player_id
            attendance_rows = [
                row for row in attendance_rows if own_pid is not None and row.player_id == own_pid
            ]
        return {
            "status": "ok",
            "session": session.model_dump(),
            "attendance": [row.model_dump() for row in attendance_rows],
        }

    bounded_limit = max(1, min(int(limit), _MAX_SESSIONS_LIMIT))
    sessions = ctx.training_service.list_sessions(
        ctx.team_id,
        current_user=ctx.current_user,
        status=status,
        training_type=training_type,
        start_date=start_date,
        end_date=end_date,
    )
    return {
        "status": "ok",
        "team_id": ctx.team_id,
        "total": len(sessions),
        "returned_count": min(len(sessions), bounded_limit),
        "sessions": [s.model_dump() for s in sessions[:bounded_limit]],
    }


READ_ONLY_TOOLS: list[Callable[..., Any]] = [
    get_team_overview,
    list_team_players,
    get_player_details_and_stats,
    list_or_get_matches,
    list_training_and_attendance,
]
