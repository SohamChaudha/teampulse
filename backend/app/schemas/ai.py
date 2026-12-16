"""AI conversation, message, and human-confirmation request/response schemas."""

from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from pydantic import BaseModel, ConfigDict, Field, field_validator


class AiConversationCreate(BaseModel):
    """Create a user- and team-scoped AI assistant conversation."""

    model_config = ConfigDict(extra="forbid")

    team_id: str = Field(min_length=1, max_length=64)
    title: str | None = Field(default=None, max_length=120)
    timezone: str = Field(default="UTC", min_length=1, max_length=64)

    @field_validator("timezone")
    @classmethod
    def validate_timezone(cls, value: str) -> str:
        tz_name = value.strip()
        try:
            ZoneInfo(tz_name)
        except ZoneInfoNotFoundError as exc:
            raise ValueError(f"Unsupported IANA timezone '{tz_name}'.") from exc
        return tz_name


class AiMessageCreate(BaseModel):
    """Send a chat message to an AI conversation."""

    model_config = ConfigDict(extra="forbid")

    content: str = Field(min_length=1, max_length=4000)


class AiActionResponse(BaseModel):
    """Serialized confirmation-gated AI pending/resolved action."""

    action_id: str
    conversation_id: str
    team_id: str
    action_type: str
    summary: str
    payload: dict[str, Any]
    status: str
    created_at: str
    expires_at: str
    resolved_at: str | None = None
    result: dict[str, Any] | None = None
    error_message: str | None = None


class AiMessageResponse(BaseModel):
    """Serialized conversation turn message with optional structured tool payloads."""

    message_id: str
    conversation_id: str
    role: str
    content: str
    structured_data: dict[str, Any] | None = None
    action_id: str | None = None
    created_at: str


class AiConversationResponse(BaseModel):
    """Serialized AI conversation summary."""

    conversation_id: str
    team_id: str
    title: str
    timezone: str
    created_at: str
    updated_at: str
    expires_at: str


class AiConversationDetailResponse(AiConversationResponse):
    """Full conversation details with persisted messages and actions."""

    messages: list[AiMessageResponse] = Field(default_factory=list)
    actions: list[AiActionResponse] = Field(default_factory=list)


class AiChatTurnResponse(BaseModel):
    """Result returned by sending a chat message to the ADK assistant."""

    conversation: AiConversationResponse
    user_message: AiMessageResponse
    assistant_message: AiMessageResponse
    pending_action: AiActionResponse | None = None
    tool_results: list[dict[str, Any]] = Field(default_factory=list)


class AiActionOutcomeResponse(BaseModel):
    """Response returned when confirming or rejecting a pending AI action."""

    action: AiActionResponse
    system_message: AiMessageResponse | None = None
