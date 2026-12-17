"""Authorized Phase 6 ADK coaching and analysis tools (draft-only; never auto-writes plans)."""

from collections.abc import Callable
from datetime import timedelta
from typing import Any

from app.agents.context import AgentExecutionContext, get_execution_context
from app.agents.tools.common import parse_datetime_with_timezone, safe_tool
from app.core.exceptions import AuthorizationError, ValidationDomainError
from app.models.domain import TrainingPlanStatus, UserRole
from app.utils.sanitize import clean_text


def _resolve_team_player(
    ctx: AgentExecutionContext, *, player_id: str | None, player_name: str | None
) -> tuple[str | None, dict[str, Any] | None]:
    target_id = (player_id or "").strip() or None
    if not target_id and not (player_name or "").strip():
        if ctx.current_user.role == UserRole.PLAYER and ctx.current_user.player_id:
            return ctx.current_user.player_id, None
        return None, {
            "status": "error",
            "error_type": "validation_error",
            "status_code": 422,
            "message": "Provide player_id or player_name to run coaching analysis.",
        }

    if not target_id and player_name:
        query = player_name.strip()
        matches = ctx.player_service.list_players(
            ctx.team_id,
            current_user=ctx.current_user,
            search=query,
            limit=10,
            offset=0,
        )
        if matches.total == 0:
            return None, {
                "status": "not_found",
                "message": f"No active player matching '{query}' was found in this team.",
                "candidates": [],
            }
        exact = [p for p in matches.items if p.full_name.strip().lower() == query.lower()]
        resolved = exact if len(exact) == 1 else matches.items
        if len(resolved) > 1:
            return None, {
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
        target_id = resolved[0].player_id

    assert target_id is not None
    player = ctx.player_service.get_player(target_id, current_user=ctx.current_user)
    if player.team_id != ctx.team_id:
        raise AuthorizationError("Requested player does not belong to the active team session.")
    return target_id, None


@safe_tool("analyze_player_performance", audit_event="ai_tool_player_analyzed")
def analyze_player_performance(
    player_id: str | None = None,
    player_name: str | None = None,
    match_format: str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
    recent_matches: int = 5,
) -> dict[str, Any]:
    """Run deterministic cricket analysis and evidence-based strength/weakness assessment for a player."""
    ctx = get_execution_context()
    target_id, early_resp = _resolve_team_player(
        ctx, player_id=player_id, player_name=player_name
    )
    if early_resp is not None:
        return early_resp

    assert target_id is not None
    bounded_recent = max(1, min(int(recent_matches), 20))
    report = ctx.strength_weakness.assess_player(
        target_id,
        current_user=ctx.current_user,
        match_format=match_format,
        start_date=start_date,
        end_date=end_date,
        recent_matches=bounded_recent,
        use_llm_explanation=False,
    )
    return {"status": "ok", "report": report.model_dump()}


@safe_tool("propose_training_plan", audit_event="ai_training_plan_proposed")
def propose_training_plan(
    player_id: str | None = None,
    player_name: str | None = None,
    plan_scope: str = "weekly",
    duration_days: int | None = None,
    match_format: str | None = None,
    coach_objectives: str | None = None,
) -> dict[str, Any]:
    """Generate a draft personalized training plan grounded in player evidence and await confirmation."""
    ctx = get_execution_context()
    target_id, early_resp = _resolve_team_player(
        ctx, player_id=player_id, player_name=player_name
    )
    if early_resp is not None:
        return early_resp

    assert target_id is not None
    draft = ctx.coaching_service.generate_player_recommendation(
        target_id,
        current_user=ctx.current_user,
        plan_scope=plan_scope,
        duration_days=duration_days,
        match_format=match_format,
        coach_objectives=coach_objectives,
        use_llm=False,
    )
    draft_payload = draft.model_dump()
    if ctx.proposal_recorder is not None:
        return ctx.proposal_recorder(
            {
                "action_type": "save_training_plan",
                "team_id": ctx.team_id,
                "summary": f"Save draft training plan '{draft.title}' ({draft.duration_days}d)",
                "payload": draft_payload,
                "display_details": {
                    "title": draft.title,
                    "player_name": draft.full_name,
                    "plan_scope": draft.plan_scope,
                    "duration_days": draft.duration_days,
                    "injury_caution": draft.injury_caution,
                    "activities_count": len(draft.activities),
                },
            }
        )

    return {
        "status": "draft_prepared",
        "confirmation_required": True,
        "execution_enabled": False,
        "action_type": "save_training_plan",
        "draft": draft_payload,
        "message": (
            "Draft training plan generated from verified evidence. It has NOT been saved yet; "
            "explicit user confirmation is required to persist."
        ),
    }


@safe_tool("analyze_team_performance", audit_event="ai_tool_team_analyzed")
def analyze_team_performance(
    match_format: str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
    recent_matches: int = 5,
) -> dict[str, Any]:
    """Analyze completed team match outcomes, batting/bowling/fielding totals, player contributions, and attendance trends."""
    ctx = get_execution_context()
    bounded_recent = max(2, min(int(recent_matches), 20))
    report = ctx.team_analysis.analyze_team(
        ctx.team_id,
        current_user=ctx.current_user,
        match_format=match_format,
        start_date=start_date,
        end_date=end_date,
        recent_matches=bounded_recent,
    )
    return {"status": "ok", "report": report.model_dump()}


@safe_tool("compare_team_players", audit_event="ai_tool_players_compared")
def compare_team_players(
    player_ids: list[str] | None = None,
    player_names: list[str] | None = None,
    match_format: str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
    recent_matches: int = 5,
) -> dict[str, Any]:
    """Compare 2 to 5 players within the active team using consistent format and period rules."""
    ctx = get_execution_context()
    if ctx.current_user.role == UserRole.PLAYER:
        raise AuthorizationError("Players are not authorized to run squad comparisons.")

    resolved_ids: list[str] = [pid.strip() for pid in (player_ids or []) if pid and pid.strip()]
    for name in player_names or []:
        if not name or not name.strip():
            continue
        pid, early_resp = _resolve_team_player(ctx, player_id=None, player_name=name)
        if early_resp is not None:
            return early_resp
        if pid:
            resolved_ids.append(pid)

    unique_ids = list(dict.fromkeys(resolved_ids))
    bounded_recent = max(2, min(int(recent_matches), 20))
    report = ctx.player_comparison.compare_players(
        ctx.team_id,
        player_ids=unique_ids,
        current_user=ctx.current_user,
        match_format=match_format,
        start_date=start_date,
        end_date=end_date,
        recent_matches=bounded_recent,
    )
    return {"status": "ok", "report": report.model_dump()}


@safe_tool("propose_approve_training_plan", audit_event="ai_training_plan_approve_proposed")
def propose_approve_training_plan(plan_id: str) -> dict[str, Any]:
    """Prepare a confirmation-gated request to approve an existing draft training plan."""
    ctx = get_execution_context()
    if ctx.current_user.role == UserRole.PLAYER:
        raise AuthorizationError("Players cannot approve team training plans.")

    plan = ctx.training_plan_service.get_plan(plan_id.strip(), current_user=ctx.current_user)
    if plan.team_id != ctx.team_id:
        raise AuthorizationError("Training plan does not belong to the active team session.")
    if plan.status != TrainingPlanStatus.DRAFT:
        raise ValidationDomainError(
            f"Only draft training plans can be proposed for approval (current status: '{plan.status}')."
        )

    proposal_payload = {"plan_id": plan.plan_id, "version": plan.version}
    if ctx.proposal_recorder is not None:
        return ctx.proposal_recorder(
            {
                "action_type": "approve_training_plan",
                "team_id": ctx.team_id,
                "summary": f"Approve training plan '{plan.title}' (v{plan.version})",
                "payload": proposal_payload,
                "display_details": {
                    "plan_id": plan.plan_id,
                    "title": plan.title,
                    "version": plan.version,
                    "activities_count": len(plan.activities),
                },
            }
        )
    return {
        "status": "draft_prepared",
        "confirmation_required": True,
        "execution_enabled": False,
        "action_type": "approve_training_plan",
        "proposal": proposal_payload,
        "message": "Approval proposal prepared. Explicit confirmation is required to approve.",
    }


@safe_tool("propose_schedule_training_plan", audit_event="ai_training_plan_schedule_proposed")
def propose_schedule_training_plan(
    plan_id: str,
    venue: str,
    start_time: str,
    activity_index: int = 0,
    end_time: str | None = None,
    coach_user_id: str | None = None,
) -> dict[str, Any]:
    """Check conflicts and prepare confirmation-gated scheduling of an approved training plan activity."""
    ctx = get_execution_context()
    if ctx.current_user.role == UserRole.PLAYER:
        raise AuthorizationError("Players cannot schedule training plan sessions.")

    plan = ctx.training_plan_service.get_plan(plan_id.strip(), current_user=ctx.current_user)
    if plan.team_id != ctx.team_id:
        raise AuthorizationError("Training plan does not belong to the active team session.")
    if plan.status not in {TrainingPlanStatus.APPROVED, TrainingPlanStatus.ACTIVE}:
        raise ValidationDomainError(
            f"Training plan must be approved before scheduling (current status: '{plan.status}')."
        )
    if activity_index < 0 or activity_index >= len(plan.activities):
        raise ValidationDomainError(
            f"activity_index {activity_index} out of bounds for plan with {len(plan.activities)} activities."
        )

    activity = plan.activities[activity_index]
    start_dt = parse_datetime_with_timezone(
        start_time, tz_name=ctx.timezone, field_name="start_time"
    )
    end_dt = (
        parse_datetime_with_timezone(end_time, tz_name=ctx.timezone, field_name="end_time")
        if end_time
        else start_dt + timedelta(minutes=int(activity.duration_minutes))
    )
    if start_dt >= end_dt:
        raise ValidationDomainError("start_time must be strictly earlier than end_time.")

    clean_venue = clean_text(venue)
    participants = (
        [plan.player_id] if plan.target_type == "player" and plan.player_id else list(plan.target_player_ids)
    )
    with ctx.training_repo.db.connect() as conn:
        ctx.scheduling_service.assert_no_conflicts(
            conn,
            team_ids=[ctx.team_id],
            venue=clean_venue,
            start_time=start_dt.isoformat(),
            end_time=end_dt.isoformat(),
            player_ids=participants,
        )

    schedule_dict = {
        "activity_index": activity_index,
        "venue": clean_venue,
        "coach_user_id": coach_user_id,
        "start_time": start_dt.isoformat(),
        "end_time": end_dt.isoformat(),
        "participant_player_ids": participants,
    }
    proposal_payload = {"plan_id": plan.plan_id, "schedule": schedule_dict}
    if ctx.proposal_recorder is not None:
        return ctx.proposal_recorder(
            {
                "action_type": "schedule_training_plan",
                "team_id": ctx.team_id,
                "summary": (
                    f"Schedule activity '{activity.drill_name}' from plan '{plan.title}' "
                    f"at {clean_venue} ({start_dt.isoformat()})"
                ),
                "payload": proposal_payload,
                "display_details": {
                    "plan_id": plan.plan_id,
                    "plan_title": plan.title,
                    "drill_name": activity.drill_name,
                    **schedule_dict,
                },
            }
        )
    return {
        "status": "draft_prepared",
        "confirmation_required": True,
        "execution_enabled": False,
        "action_type": "schedule_training_plan",
        "proposal": proposal_payload,
        "message": "Schedule proposal prepared. Explicit confirmation is required to create the session.",
    }


@safe_tool("track_training_progress", audit_event="ai_tool_progress_tracked")
def track_training_progress(
    plan_id: str | None = None,
    player_id: str | None = None,
    player_name: str | None = None,
    match_format: str | None = None,
) -> dict[str, Any]:
    """Compare baseline vs post-plan metrics and linked training attendance without claiming causation."""
    ctx = get_execution_context()
    if plan_id and plan_id.strip():
        report = ctx.improvement_tracking.evaluate_plan_progress(
            plan_id.strip(),
            current_user=ctx.current_user,
            match_format=match_format,
        )
        if report.team_id != ctx.team_id:
            raise AuthorizationError("Training plan does not belong to the active team session.")
        return {"status": "ok", "scope": "plan", "report": report.model_dump()}

    target_id, early_resp = _resolve_team_player(
        ctx, player_id=player_id, player_name=player_name
    )
    if early_resp is not None:
        return early_resp

    assert target_id is not None
    summary = ctx.improvement_tracking.track_player_progress(
        target_id,
        current_user=ctx.current_user,
        match_format=match_format,
    )
    return {"status": "ok", "scope": "player", "report": summary.model_dump()}


COACHING_TOOLS: list[Callable[..., Any]] = [
    analyze_player_performance,
    propose_training_plan,
    propose_approve_training_plan,
    propose_schedule_training_plan,
    analyze_team_performance,
    compare_team_players,
    track_training_progress,
]
