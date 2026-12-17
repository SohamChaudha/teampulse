"""Authorized scheduling availability and confirmation-pending action proposal tools."""

from collections.abc import Callable
from typing import Any, Literal

from app.agents.context import AgentExecutionContext, get_execution_context
from app.agents.tools.common import parse_datetime_with_timezone, safe_tool
from app.core.exceptions import AuthorizationError, ValidationDomainError
from app.models.domain import MatchFormat, TrainingType
from app.schemas.match import MatchCreate
from app.schemas.training import TrainingSessionCreate
from app.schemas.training_plan import TrainingPlanScheduleRequest
from app.utils.sanitize import clean_optional_text, clean_text

_EXTERNAL_AVAILABILITY_CAVEAT = (
    "Conflict checks cover schedules recorded inside TeamPulse only; external venue and "
    "external opponent availability are not verified outside TeamPulse."
)


def _record_proposal(
    ctx: AgentExecutionContext,
    *,
    action_type: Literal["schedule_match", "schedule_training"],
    summary: str,
    payload: dict[str, Any],
    display_details: dict[str, Any],
) -> dict[str, Any]:
    proposal = {
        "action_type": action_type,
        "team_id": ctx.team_id,
        "summary": summary,
        "payload": payload,
        "display_details": display_details,
        "timezone": ctx.timezone,
        "external_caveat": _EXTERNAL_AVAILABILITY_CAVEAT,
    }
    if ctx.proposal_recorder is not None:
        return ctx.proposal_recorder(proposal)

    ctx.proposed_actions.append(proposal)
    return {
        "status": "proposal_prepared",
        "confirmation_required": True,
        "execution_enabled": False,
        "action_type": action_type,
        "team_id": ctx.team_id,
        "summary": summary,
        "proposal": display_details,
        "payload": payload,
        "external_caveat": _EXTERNAL_AVAILABILITY_CAVEAT,
        "message": (
            "Proposal prepared and conflict-checked. No database changes have been made; "
            "execution requires confirmation safeguards."
        ),
    }


@safe_tool("check_scheduling_availability", audit_event="ai_tool_availability_checked")
def check_scheduling_availability(
    event_type: Literal["match", "training"],
    start_time: str,
    end_time: str,
    venue: str,
    opponent_team_id: str | None = None,
    player_ids: list[str] | None = None,
) -> dict[str, Any]:
    """Check TeamPulse schedule availability for a proposed match or training time window."""
    ctx = get_execution_context()
    clean_venue = clean_text(venue)
    if len(clean_venue) < 2 or len(clean_venue) > 150:
        raise ValidationDomainError("venue must be between 2 and 150 characters.")

    if event_type == "match":
        ctx.match_service._require_team_manager(ctx.team_id, ctx.current_user)
        ctx.match_service._validate_internal_opponent(
            primary_team_id=ctx.team_id,
            opponent_team_id=opponent_team_id,
            current_user=ctx.current_user,
        )
    elif event_type == "training":
        if opponent_team_id:
            raise ValidationDomainError("opponent_team_id applies only to match availability checks.")
        ctx.training_service._require_training_writer(ctx.team_id, ctx.current_user)
    else:
        raise ValidationDomainError("event_type must be 'match' or 'training'.")

    if player_ids:
        ctx.training_service._validate_participants(ctx.team_id, player_ids)

    start_dt = parse_datetime_with_timezone(
        start_time, tz_name=ctx.timezone, field_name="start_time"
    )
    end_dt = parse_datetime_with_timezone(
        end_time, tz_name=ctx.timezone, field_name="end_time"
    )
    if start_dt >= end_dt:
        raise ValidationDomainError("start_time must be strictly earlier than end_time.")

    start_iso = start_dt.isoformat()
    end_iso = end_dt.isoformat()
    team_ids = [ctx.team_id] + ([opponent_team_id] if opponent_team_id else [])

    with ctx.match_repo.db.connect() as conn:
        ctx.scheduling_service.assert_no_conflicts(
            conn,
            team_ids=team_ids,
            venue=clean_venue,
            start_time=start_iso,
            end_time=end_iso,
            player_ids=player_ids,
        )

    return {
        "status": "available",
        "event_type": event_type,
        "team_id": ctx.team_id,
        "venue": clean_venue,
        "start_time": start_iso,
        "end_time": end_iso,
        "timezone": ctx.timezone,
        "external_caveat": _EXTERNAL_AVAILABILITY_CAVEAT,
    }


@safe_tool("propose_schedule_match", audit_event="ai_match_proposal_prepared")
def propose_schedule_match(
    opponent_name: str,
    format: str,
    venue: str,
    start_time: str,
    end_time: str,
    opponent_team_id: str | None = None,
    custom_overs: int | None = None,
    notes: str | None = None,
) -> dict[str, Any]:
    """Validate and prepare a match scheduling proposal requiring explicit user confirmation."""
    ctx = get_execution_context()
    team = ctx.match_service._require_team_manager(ctx.team_id, ctx.current_user)
    ctx.match_service._validate_internal_opponent(
        primary_team_id=ctx.team_id,
        opponent_team_id=opponent_team_id,
        current_user=ctx.current_user,
    )

    start_dt = parse_datetime_with_timezone(
        start_time, tz_name=ctx.timezone, field_name="start_time"
    )
    end_dt = parse_datetime_with_timezone(
        end_time, tz_name=ctx.timezone, field_name="end_time"
    )

    schema = MatchCreate(
        opponent_name=clean_text(opponent_name),
        opponent_team_id=clean_optional_text(opponent_team_id),
        format=MatchFormat(format),
        custom_overs=custom_overs,
        venue=clean_text(venue),
        start_time=start_dt,
        end_time=end_dt,
        notes=clean_optional_text(notes),
    )

    start_iso = schema.utc_start_iso()
    end_iso = schema.utc_end_iso()
    team_ids = [ctx.team_id] + ([schema.opponent_team_id] if schema.opponent_team_id else [])

    with ctx.match_repo.db.connect() as conn:
        ctx.scheduling_service.assert_no_conflicts(
            conn,
            team_ids=team_ids,
            venue=schema.venue,
            start_time=start_iso,
            end_time=end_iso,
        )

    serialized_payload = {
        "opponent_name": schema.opponent_name,
        "opponent_team_id": schema.opponent_team_id,
        "format": str(schema.format),
        "custom_overs": schema.custom_overs,
        "venue": schema.venue,
        "start_time": start_iso,
        "end_time": end_iso,
        "notes": schema.notes,
    }
    summary = (
        f"Schedule {schema.format} match for {team.name} vs {schema.opponent_name} "
        f"at {schema.venue} ({start_iso} to {end_iso})"
    )
    return _record_proposal(
        ctx,
        action_type="schedule_match",
        summary=summary,
        payload=serialized_payload,
        display_details={**serialized_payload, "team_name": team.name},
    )


@safe_tool("propose_schedule_training", audit_event="ai_training_proposal_prepared")
def propose_schedule_training(
    title: str,
    training_type: str,
    venue: str,
    start_time: str,
    end_time: str,
    coach_user_id: str | None = None,
    participant_player_ids: list[str] | None = None,
    description: str | None = None,
) -> dict[str, Any]:
    """Validate and prepare a training session proposal requiring explicit user confirmation."""
    ctx = get_execution_context()
    team = ctx.training_service._require_training_writer(ctx.team_id, ctx.current_user)
    clean_coach_id = clean_optional_text(coach_user_id)
    ctx.training_service._validate_coach(ctx.team_id, clean_coach_id)
    participants = ctx.training_service._validate_participants(
        ctx.team_id, participant_player_ids
    )

    start_dt = parse_datetime_with_timezone(
        start_time, tz_name=ctx.timezone, field_name="start_time"
    )
    end_dt = parse_datetime_with_timezone(
        end_time, tz_name=ctx.timezone, field_name="end_time"
    )

    schema = TrainingSessionCreate(
        title=clean_text(title),
        training_type=TrainingType(training_type),
        coach_user_id=clean_coach_id,
        venue=clean_text(venue),
        start_time=start_dt,
        end_time=end_dt,
        description=clean_optional_text(description),
        participant_player_ids=participants,
    )

    start_iso = schema.utc_start_iso()
    end_iso = schema.utc_end_iso()

    with ctx.training_repo.db.connect() as conn:
        ctx.scheduling_service.assert_no_conflicts(
            conn,
            team_ids=[ctx.team_id],
            venue=schema.venue,
            start_time=start_iso,
            end_time=end_iso,
            player_ids=participants,
        )

    serialized_payload = {
        "title": schema.title,
        "training_type": str(schema.training_type),
        "coach_user_id": schema.coach_user_id,
        "venue": schema.venue,
        "start_time": start_iso,
        "end_time": end_iso,
        "description": schema.description,
        "participant_player_ids": schema.participant_player_ids,
    }
    summary = (
        f"Schedule {schema.training_type} training '{schema.title}' for {team.name} "
        f"at {schema.venue} ({start_iso} to {end_iso})"
    )
    return _record_proposal(
        ctx,
        action_type="schedule_training",
        summary=summary,
        payload=serialized_payload,
        display_details={**serialized_payload, "team_name": team.name},
    )


def execute_confirmed_schedule_action(
    ctx: AgentExecutionContext,
    *,
    action_type: str,
    payload: dict[str, Any],
    confirmation_verified: bool = False,
) -> dict[str, Any]:
    """
    Execute a validated scheduling payload ONLY after authenticated confirmation safeguards pass.

    This helper is intentionally excluded from ACTION_TOOLS so Gemini cannot invoke writes directly.
    """
    if not confirmation_verified:
        raise AuthorizationError(
            "Database-changing execution is disabled without authenticated human confirmation."
        )

    if action_type == "schedule_match":
        match_payload = MatchCreate(**payload)
        created = ctx.match_service.create_match(
            ctx.team_id, match_payload, current_user=ctx.current_user
        )
        return created.model_dump()

    if action_type == "schedule_training":
        training_payload = TrainingSessionCreate(**payload)
        created = ctx.training_service.create_session(
            ctx.team_id, training_payload, current_user=ctx.current_user
        )
        return created.model_dump()

    if action_type == "save_training_plan":
        saved = ctx.training_plan_service.save_draft_from_payload(
            ctx.team_id, payload=payload, current_user=ctx.current_user
        )
        return saved.model_dump()

    if action_type == "approve_training_plan":
        plan_id = str(payload.get("plan_id") or "").strip()
        if not plan_id:
            raise ValidationDomainError("Missing plan_id in confirmation payload.")
        approved = ctx.training_plan_service.approve_plan(
            plan_id, current_user=ctx.current_user
        )
        return approved.model_dump()

    if action_type == "schedule_training_plan":
        plan_id = str(payload.get("plan_id") or "").strip()
        schedule_raw = payload.get("schedule")
        if not plan_id or not isinstance(schedule_raw, dict):
            raise ValidationDomainError("Missing plan_id or schedule payload in confirmation.")
        schedule_req = TrainingPlanScheduleRequest(**schedule_raw)
        scheduled = ctx.training_plan_service.schedule_plan_session(
            plan_id, schedule_req, current_user=ctx.current_user
        )
        return scheduled.model_dump()

    raise ValidationDomainError(f"Unsupported pending action type '{action_type}'.")


ACTION_TOOLS: list[Callable[..., Any]] = [
    check_scheduling_availability,
    propose_schedule_match,
    propose_schedule_training,
]
