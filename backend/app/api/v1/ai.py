"""Authenticated AI conversation, chat, and human-confirmation endpoints."""

from datetime import datetime, timezone
import uuid

from fastapi import APIRouter, Body, Depends, Query, status

from app.api.v1.training_plans import get_training_plan_service
from app.core.config import Settings, get_settings
from app.core.exceptions import NotFoundError, ValidationDomainError
from app.core.rate_limiter import rate_limiter
from app.dependencies.auth import get_current_user, require_csrf, require_roles
from app.dependencies.repositories import (
    get_ai_repository,
    get_database,
    get_match_repository,
    get_performance_repository,
    get_player_repository,
    get_team_repository,
    get_training_repository,
)
from app.models.domain import AiMessageRecord, UserRecord, UserRole
from app.repositories.base import (
    AiRepository,
    MatchRepository,
    PerformanceRepository,
    PlayerRepository,
    TeamRepository,
    TrainingRepository,
)
from app.repositories.sqlite_db import SqliteDatabase
from app.schemas.ai import (
    AiActionOutcomeResponse,
    AiChatTurnResponse,
    AiConversationCreate,
    AiConversationDetailResponse,
    AiConversationResponse,
    AiMessageCreate,
)
from app.schemas.analysis import (
    PlayerAnalyzeRequest,
    PlayerAnalyzeResponse,
    TeamInsightsRequest,
    TeamInsightsResponse,
)
from app.schemas.auth import StatusMessage
from app.schemas.training_plan import TrainingPlanResponse
from app.services.ai_chat_service import (
    AiChatService,
    to_action_response,
    to_message_response,
)
from app.services.ai_confirmation_service import AiConfirmationService
from app.services.analysis_engine import AnalysisEngineService
from app.services.coaching_service import CoachingService
from app.services.strength_weakness_service import StrengthWeaknessService
from app.services.team_analysis_service import TeamAnalysisService
from app.services.training_plan_service import TrainingPlanService
from app.utils.sanitize import clean_text

router = APIRouter(prefix="/ai", tags=["AI Assistant"])


def get_ai_confirmation_service(
    db: SqliteDatabase = Depends(get_database),
    ai_repo: AiRepository = Depends(get_ai_repository),
    team_repo: TeamRepository = Depends(get_team_repository),
    settings: Settings = Depends(get_settings),
) -> AiConfirmationService:
    """Provide AiConfirmationService instance."""
    return AiConfirmationService(
        db=db, ai_repo=ai_repo, team_repo=team_repo, settings=settings
    )


def get_ai_chat_service(
    db: SqliteDatabase = Depends(get_database),
    ai_repo: AiRepository = Depends(get_ai_repository),
    team_repo: TeamRepository = Depends(get_team_repository),
    settings: Settings = Depends(get_settings),
    confirmation_service: AiConfirmationService = Depends(get_ai_confirmation_service),
) -> AiChatService:
    """Provide AiChatService instance."""
    return AiChatService(
        db=db,
        ai_repo=ai_repo,
        team_repo=team_repo,
        settings=settings,
        confirmation_service=confirmation_service,
    )


def get_team_analysis_service(
    team_repo: TeamRepository = Depends(get_team_repository),
    match_repo: MatchRepository = Depends(get_match_repository),
    perf_repo: PerformanceRepository = Depends(get_performance_repository),
    training_repo: TrainingRepository = Depends(get_training_repository),
    settings: Settings = Depends(get_settings),
) -> TeamAnalysisService:
    """Provide TeamAnalysisService instance."""
    return TeamAnalysisService(
        team_repo=team_repo,
        match_repo=match_repo,
        perf_repo=perf_repo,
        training_repo=training_repo,
        settings=settings,
    )


def get_coaching_services(
    team_repo: TeamRepository = Depends(get_team_repository),
    player_repo: PlayerRepository = Depends(get_player_repository),
    perf_repo: PerformanceRepository = Depends(get_performance_repository),
    training_repo: TrainingRepository = Depends(get_training_repository),
    settings: Settings = Depends(get_settings),
) -> tuple[StrengthWeaknessService, CoachingService]:
    """Provide StrengthWeaknessService and CoachingService pair."""
    engine = AnalysisEngineService(
        perf_repo=perf_repo,
        player_repo=player_repo,
        team_repo=team_repo,
        training_repo=training_repo,
    )
    assessor = StrengthWeaknessService(
        analysis_engine=engine,
        perf_repo=perf_repo,
        settings=settings,
    )
    coach_svc = CoachingService(
        strength_weakness=assessor,
        team_repo=team_repo,
        training_repo=training_repo,
        settings=settings,
    )
    return assessor, coach_svc


@router.post(
    "/conversations",
    response_model=AiConversationResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_csrf)],
)
def create_conversation(
    payload: AiConversationCreate,
    current_user: UserRecord = Depends(get_current_user),
    service: AiChatService = Depends(get_ai_chat_service),
) -> AiConversationResponse:
    """Create a team-scoped AI assistant conversation owned by the caller."""
    return service.create_conversation(payload, current_user=current_user)


@router.get("/conversations", response_model=list[AiConversationResponse])
def list_conversations(
    team_id: str | None = Query(default=None, max_length=64),
    current_user: UserRecord = Depends(get_current_user),
    service: AiChatService = Depends(get_ai_chat_service),
) -> list[AiConversationResponse]:
    """List the caller's own active AI conversations."""
    return service.list_conversations(current_user=current_user, team_id=team_id)


@router.get("/conversations/{conversation_id}", response_model=AiConversationDetailResponse)
def get_conversation(
    conversation_id: str,
    current_user: UserRecord = Depends(get_current_user),
    service: AiChatService = Depends(get_ai_chat_service),
) -> AiConversationDetailResponse:
    """Retrieve messages and pending/resolved actions for an owned conversation."""
    return service.get_conversation_detail(conversation_id, current_user=current_user)


@router.post(
    "/conversations/{conversation_id}/messages",
    response_model=AiChatTurnResponse,
    dependencies=[Depends(require_csrf)],
)
async def send_message(
    conversation_id: str,
    payload: AiMessageCreate,
    current_user: UserRecord = Depends(get_current_user),
    service: AiChatService = Depends(get_ai_chat_service),
) -> AiChatTurnResponse:
    """Send a prompt to the TeamPulse ADK assistant and return structured tool responses."""
    return await service.send_message(
        conversation_id, raw_content=payload.content, current_user=current_user
    )


@router.delete(
    "/conversations/{conversation_id}",
    response_model=StatusMessage,
    dependencies=[Depends(require_csrf)],
)
async def delete_conversation(
    conversation_id: str,
    current_user: UserRecord = Depends(get_current_user),
    service: AiChatService = Depends(get_ai_chat_service),
) -> StatusMessage:
    """Delete an owned AI conversation and expire its pending proposals."""
    await service.delete_conversation(conversation_id, current_user=current_user)
    return StatusMessage(status="ok", detail="Conversation deleted.")


@router.post(
    "/actions/{action_id}/confirm",
    response_model=AiActionOutcomeResponse,
    dependencies=[Depends(require_csrf)],
)
def confirm_action(
    action_id: str,
    current_user: UserRecord = Depends(get_current_user),
    service: AiConfirmationService = Depends(get_ai_confirmation_service),
    ai_repo: AiRepository = Depends(get_ai_repository),
) -> AiActionOutcomeResponse:
    """Confirm and atomically execute an AI-proposed match or training schedule."""
    action = service.confirm_action(action_id, current_user=current_user)
    recent = ai_repo.list_messages(action.conversation_id, limit=5)
    sys_msg = next((m for m in reversed(recent) if m.action_id == action.action_id and m.role == "system"), None)
    return AiActionOutcomeResponse(
        action=to_action_response(action),
        system_message=to_message_response(sys_msg) if sys_msg else None,
    )


@router.post(
    "/actions/{action_id}/reject",
    response_model=AiActionOutcomeResponse,
    dependencies=[Depends(require_csrf)],
)
def reject_action(
    action_id: str,
    current_user: UserRecord = Depends(get_current_user),
    service: AiConfirmationService = Depends(get_ai_confirmation_service),
    ai_repo: AiRepository = Depends(get_ai_repository),
) -> AiActionOutcomeResponse:
    """Reject a pending AI scheduling proposal without mutating team records."""
    action = service.reject_action(action_id, current_user=current_user)
    recent = ai_repo.list_messages(action.conversation_id, limit=5)
    sys_msg = next(
        (m for m in reversed(recent) if m.action_id == action.action_id and m.role == "system"),
        None,
    ) or AiMessageRecord(
        message_id=str(uuid.uuid4()),
        conversation_id=action.conversation_id,
        role="system",
        content="Action rejected.",
        action_id=action.action_id,
        created_at=datetime.now(timezone.utc).isoformat(),
    )
    return AiActionOutcomeResponse(
        action=to_action_response(action),
        system_message=to_message_response(sys_msg),
    )


@router.post(
    "/teams/{team_id}/insights",
    response_model=TeamInsightsResponse,
    dependencies=[
        Depends(require_roles(UserRole.ADMIN, UserRole.MANAGER, UserRole.COACH)),
        Depends(require_csrf),
    ],
)
def get_team_coaching_insights(
    team_id: str,
    payload: TeamInsightsRequest,
    current_user: UserRecord = Depends(get_current_user),
    service: TeamAnalysisService = Depends(get_team_analysis_service),
    settings: Settings = Depends(get_settings),
) -> TeamInsightsResponse:
    """Generate deterministic team performance analysis plus guarded AI coaching summary."""
    rate_limiter.check_and_record(
        f"ai:insights:user:{current_user.user_id}",
        max_attempts=settings.rate_limit_ai_max_attempts,
        window_seconds=settings.rate_limit_ai_window_seconds,
    )
    cleaned_question = clean_text(payload.question)
    if len(cleaned_question) < 3:
        raise ValidationDomainError("Question must be at least 3 characters long.")
    return service.answer_team_insight_question(
        team_id,
        question=cleaned_question,
        current_user=current_user,
        match_format=payload.match_format,
        start_date=payload.start_date,
        end_date=payload.end_date,
        recent_matches=payload.recent_matches,
    )


@router.post(
    "/players/{player_id}/analyze",
    response_model=PlayerAnalyzeResponse,
    dependencies=[
        Depends(require_roles(UserRole.ADMIN, UserRole.MANAGER, UserRole.COACH)),
        Depends(require_csrf),
    ],
)
def analyze_player_coaching(
    player_id: str,
    payload: PlayerAnalyzeRequest = Body(default_factory=PlayerAnalyzeRequest),
    current_user: UserRecord = Depends(get_current_user),
    services: tuple[StrengthWeaknessService, CoachingService] = Depends(get_coaching_services),
    settings: Settings = Depends(get_settings),
) -> PlayerAnalyzeResponse:
    """Run evidence-based player assessment and draft recommendation preview (draft not saved yet)."""
    rate_limiter.check_and_record(
        f"ai:player-analyze:user:{current_user.user_id}",
        max_attempts=settings.rate_limit_ai_max_attempts,
        window_seconds=settings.rate_limit_ai_window_seconds,
    )
    assessor, coaching = services
    assessment = assessor.assess_player(
        player_id,
        current_user=current_user,
        match_format=payload.match_format,
        recent_matches=payload.recent_matches,
        use_llm_explanation=True,
    )
    draft = coaching.generate_player_recommendation(
        player_id,
        current_user=current_user,
        plan_scope=payload.plan_scope,
        duration_days=payload.duration_days,
        match_format=payload.match_format,
        coach_objectives=payload.coach_objectives,
        use_llm=True,
    )
    return PlayerAnalyzeResponse(assessment=assessment, draft_recommendation=draft)


@router.get("/players/{player_id}/recommendations", response_model=list[TrainingPlanResponse])
def list_player_recommendations(
    player_id: str,
    current_user: UserRecord = Depends(get_current_user),
    player_repo: PlayerRepository = Depends(get_player_repository),
    plan_service: TrainingPlanService = Depends(get_training_plan_service),
) -> list[TrainingPlanResponse]:
    """List saved training plans / coaching recommendations targeting an authorized player."""
    player = player_repo.get_by_id(player_id, include_archived=True)
    if not player:
        raise NotFoundError("Player not found.")
    return plan_service.list_plans(
        player.team_id,
        current_user=current_user,
        player_id=player_id,
    )
