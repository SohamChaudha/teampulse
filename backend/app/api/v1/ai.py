"""Authenticated AI conversation, chat, and human-confirmation endpoints."""

from datetime import datetime, timezone
import uuid

from fastapi import APIRouter, Depends, Query, status

from app.core.config import Settings, get_settings
from app.dependencies.auth import get_current_user, require_csrf
from app.dependencies.repositories import (
    get_ai_repository,
    get_database,
    get_team_repository,
)
from app.models.domain import AiMessageRecord, UserRecord
from app.repositories.base import AiRepository, TeamRepository
from app.repositories.sqlite_db import SqliteDatabase
from app.schemas.ai import (
    AiActionOutcomeResponse,
    AiChatTurnResponse,
    AiConversationCreate,
    AiConversationDetailResponse,
    AiConversationResponse,
    AiMessageCreate,
)
from app.schemas.auth import StatusMessage
from app.services.ai_chat_service import (
    AiChatService,
    to_action_response,
    to_message_response,
)
from app.services.ai_confirmation_service import AiConfirmationService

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
