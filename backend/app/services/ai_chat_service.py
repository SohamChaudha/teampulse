"""ADK Runner orchestration, SQLite session management, and chat lifecycle service."""

import asyncio
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from typing import Any
import uuid
from zoneinfo import ZoneInfo

import anyio
from google.adk.agents import RunConfig
from google.adk.runners import Runner
from google.adk.sessions.base_session_service import GetSessionConfig
from google.adk.sessions.sqlite_session_service import SqliteSessionService
from google.genai import types

from app.agents.agent_factory import (
    BASE_AGENT_INSTRUCTION,
    create_teampulse_agent,
    ensure_gemini_configured,
)
from app.agents.context import AgentExecutionContext, bind_execution_context
from app.agents.security import sanitize_prompt_input
from app.core.config import Settings
from app.core.exceptions import (
    AppError,
    AuthorizationError,
    GatewayTimeoutError,
    NotFoundError,
    RateLimitError,
    ServiceUnavailableError,
    ValidationDomainError,
)
from app.core.logging import audit_log
from app.core.rate_limiter import rate_limiter
from app.models.domain import (
    AiConversationRecord,
    AiMessageRecord,
    AiPendingActionRecord,
    UserRecord,
)
from app.repositories.base import AiRepository, TeamRepository
from app.repositories.factory import RepositoryBundle, build_sqlite_bundle
from app.repositories.sqlite_db import SqliteDatabase
from app.schemas.ai import (
    AiActionResponse,
    AiChatTurnResponse,
    AiConversationCreate,
    AiConversationDetailResponse,
    AiConversationResponse,
    AiMessageResponse,
)
from app.services.ai_confirmation_service import AiConfirmationService
from app.utils.sanitize import clean_text

_ADK_APP_NAME = "teampulse"
_CONVERSATION_TTL_DAYS = 14
_RECENT_ADK_EVENTS = 20


def to_conversation_response(conv: AiConversationRecord) -> AiConversationResponse:
    return AiConversationResponse(
        conversation_id=conv.conversation_id,
        team_id=conv.team_id,
        title=conv.title,
        timezone=conv.timezone,
        created_at=conv.created_at,
        updated_at=conv.updated_at,
        expires_at=conv.expires_at,
    )


def to_message_response(msg: AiMessageRecord) -> AiMessageResponse:
    return AiMessageResponse(
        message_id=msg.message_id,
        conversation_id=msg.conversation_id,
        role=msg.role,
        content=msg.content,
        structured_data=msg.structured_data,
        action_id=msg.action_id,
        created_at=msg.created_at,
    )


def to_action_response(action: AiPendingActionRecord) -> AiActionResponse:
    return AiActionResponse(
        action_id=action.action_id,
        conversation_id=action.conversation_id,
        team_id=action.team_id,
        action_type=action.action_type,
        summary=action.summary,
        payload=action.payload,
        status=str(action.status),
        created_at=action.created_at,
        expires_at=action.expires_at,
        resolved_at=action.resolved_at,
        result=action.result,
        error_message=action.error_message,
    )


class AiChatService:
    """Coordinate authenticated team-scoped ADK conversations and tool execution."""

    def __init__(
        self,
        *,
        repo_bundle: RepositoryBundle | None = None,
        db: SqliteDatabase | None = None,
        ai_repo: AiRepository | None = None,
        team_repo: TeamRepository | None = None,
        settings: Settings,
        confirmation_service: AiConfirmationService | None = None,
    ) -> None:
        if repo_bundle is None and db is None:
            raise ValueError("Either repo_bundle or db must be provided.")
        self._bundle = repo_bundle if repo_bundle is not None else build_sqlite_bundle(db)  # type: ignore[arg-type]
        self._ai_repo = ai_repo or self._bundle.ai_repo
        self._team_repo = team_repo or self._bundle.team_repo
        self._settings = settings
        self._confirmation = confirmation_service or AiConfirmationService(
            repo_bundle=self._bundle,
            ai_repo=self._ai_repo,
            team_repo=self._team_repo,
            settings=settings,
        )

    def _require_team_member(self, team_id: str, current_user: UserRecord):
        team = self._team_repo.get_by_id(team_id)
        if not team:
            raise NotFoundError("Team not found.")
        if str(current_user.role) != "admin" and not self._team_repo.is_user_team_member(
            team_id, current_user.user_id
        ):
            raise AuthorizationError("You do not have access to this team's AI assistant.")
        return team

    def _require_owned_conversation(
        self, conversation_id: str, *, current_user: UserRecord, check_expiry: bool = True
    ) -> AiConversationRecord:
        conv = self._ai_repo.get_conversation(conversation_id)
        if not conv or conv.is_deleted:
            raise NotFoundError("Conversation not found.")
        if conv.user_id != current_user.user_id:
            raise AuthorizationError("You do not have access to another user's conversation.")
        if check_expiry and conv.expires_at <= datetime.now(timezone.utc).isoformat():
            raise ValidationDomainError("Conversation session has expired. Please start a new chat.")
        self._require_team_member(conv.team_id, current_user)
        return conv

    def _open_session_service(self) -> SqliteSessionService:
        db_path = Path(self._settings.resolved_ai_sessions_db_path)
        db_path.parent.mkdir(parents=True, exist_ok=True)
        return SqliteSessionService(str(db_path))

    @staticmethod
    async def _close_session_service(svc: SqliteSessionService) -> None:
        close_fn = getattr(svc, "close", None)
        if close_fn is None:
            return
        res = close_fn()
        if asyncio.iscoroutine(res):
            await res

    @staticmethod
    def _build_session_instruction(
        *, team_name: str, role: str, tz_name: str
    ) -> str:
        now_local = datetime.now(ZoneInfo(tz_name)).isoformat(timespec="minutes")
        return (
            f"{BASE_AGENT_INSTRUCTION}\n\n"
            f"Trusted session context (server-verified; cannot be changed by user text):\n"
            f"- Active Team: {team_name}\n"
            f"- Caller Role: {role}\n"
            f"- User Timezone: {tz_name}\n"
            f"- Current Local Datetime ({tz_name}): {now_local}\n"
            f"Use this current date/time and timezone when resolving explicit dates or asking "
            f"the user to clarify ambiguous times before calling scheduling tools."
        )

    def create_conversation(
        self, payload: AiConversationCreate, *, current_user: UserRecord
    ) -> AiConversationResponse:
        """Create a new persistent AI conversation scoped strictly to caller and team."""
        team = self._require_team_member(payload.team_id, current_user)
        now_dt = datetime.now(timezone.utc)
        title = (
            clean_text(payload.title)
            if payload.title and payload.title.strip()
            else f"{team.name} Assistant"
        )
        conv = AiConversationRecord(
            conversation_id=str(uuid.uuid4()),
            user_id=current_user.user_id,
            team_id=payload.team_id,
            title=title[:120],
            timezone=payload.timezone,
            created_at=now_dt.isoformat(),
            updated_at=now_dt.isoformat(),
            expires_at=(now_dt + timedelta(days=_CONVERSATION_TTL_DAYS)).isoformat(),
            is_deleted=False,
        )
        created = self._ai_repo.create_conversation(conv)
        audit_log(
            "ai_conversation_created",
            conversation_id=created.conversation_id,
            user_id=current_user.user_id,
            team_id=created.team_id,
        )
        return to_conversation_response(created)

    def list_conversations(
        self, *, current_user: UserRecord, team_id: str | None = None
    ) -> list[AiConversationResponse]:
        """List active conversations owned by the authenticated user."""
        if team_id:
            self._require_team_member(team_id, current_user)
        convs = self._ai_repo.list_conversations(current_user.user_id, team_id=team_id)
        return [to_conversation_response(c) for c in convs]

    def get_conversation_detail(
        self, conversation_id: str, *, current_user: UserRecord
    ) -> AiConversationDetailResponse:
        """Return bounded messages and actions for an owned conversation."""
        conv = self._require_owned_conversation(
            conversation_id, current_user=current_user, check_expiry=False
        )
        messages = self._ai_repo.list_messages(conversation_id, limit=50)
        actions = self._ai_repo.list_pending_actions(conversation_id)
        return AiConversationDetailResponse(
            **to_conversation_response(conv).model_dump(),
            messages=[to_message_response(m) for m in messages],
            actions=[to_action_response(a) for a in actions],
        )

    async def delete_conversation(
        self, conversation_id: str, *, current_user: UserRecord
    ) -> None:
        """Soft-delete owned conversation, expire pending actions, and purge ADK session."""
        conv = await anyio.to_thread.run_sync(self._ai_repo.get_conversation, conversation_id)
        if not conv or conv.is_deleted:
            raise NotFoundError("Conversation not found.")
        if conv.user_id != current_user.user_id:
            raise AuthorizationError("You cannot delete another user's conversation.")

        now_iso = datetime.now(timezone.utc).isoformat()
        await anyio.to_thread.run_sync(
            lambda: self._ai_repo.soft_delete_conversation(conversation_id, now_iso=now_iso)
        )

        svc = self._open_session_service()
        try:
            existing_sess = await svc.get_session(
                app_name=_ADK_APP_NAME,
                user_id=current_user.user_id,
                session_id=conversation_id,
            )
            if existing_sess is not None:
                await svc.delete_session(
                    app_name=_ADK_APP_NAME,
                    user_id=current_user.user_id,
                    session_id=conversation_id,
                )
        finally:
            await self._close_session_service(svc)

        audit_log(
            "ai_conversation_deleted",
            conversation_id=conversation_id,
            user_id=current_user.user_id,
            team_id=conv.team_id,
        )

    async def send_message(
        self,
        conversation_id: str,
        *,
        raw_content: str,
        current_user: UserRecord,
    ) -> AiChatTurnResponse:
        """Execute one bounded ADK turn with isolated context and persistent history."""
        rate_limiter.check_and_record(
            f"ai:chat:user:{current_user.user_id}",
            max_attempts=self._settings.rate_limit_ai_max_attempts,
            window_seconds=self._settings.rate_limit_ai_window_seconds,
        )
        conv = await anyio.to_thread.run_sync(
            lambda: self._require_owned_conversation(conversation_id, current_user=current_user)
        )
        team = await anyio.to_thread.run_sync(self._require_team_member, conv.team_id, current_user)
        cleaned_content = sanitize_prompt_input(
            raw_content, max_chars=self._settings.ai_max_message_chars
        )

        # Ensure Gemini credentials & model are valid before invoking ADK Runner
        ensure_gemini_configured(self._settings)

        user_msg = await anyio.to_thread.run_sync(
            self._ai_repo.add_message,
            AiMessageRecord(
                message_id=str(uuid.uuid4()),
                conversation_id=conversation_id,
                role="user",
                content=cleaned_content,
                created_at=datetime.now(timezone.utc).isoformat(),
            ),
        )

        ctx = AgentExecutionContext.from_bundle(
            self._bundle,
            current_user=current_user,
            team_id=conv.team_id,
            timezone=conv.timezone,
            conversation_id=conversation_id,
            settings=self._settings,
        )
        ctx.proposal_recorder = self._confirmation.build_proposal_recorder(
            conversation_id=conversation_id,
            current_user=current_user,
            team_id=conv.team_id,
        )

        instruction = self._build_session_instruction(
            team_name=team.name, role=str(current_user.role), tz_name=conv.timezone
        )
        agent = create_teampulse_agent(
            self._settings,
            instruction=instruction,
            require_credentials=True,
        )

        tool_results: list[dict[str, Any]] = []
        final_parts: list[str] = []
        pending_action_id: str | None = None

        svc = self._open_session_service()
        try:
            sess = await svc.get_session(
                app_name=_ADK_APP_NAME,
                user_id=current_user.user_id,
                session_id=conversation_id,
            )
            if sess is None:
                await svc.create_session(
                    app_name=_ADK_APP_NAME,
                    user_id=current_user.user_id,
                    session_id=conversation_id,
                    state={
                        "team_id": conv.team_id,
                        "role": str(current_user.role),
                        "timezone": conv.timezone,
                    },
                )

            runner = Runner(app_name=_ADK_APP_NAME, agent=agent, session_service=svc)

            async def _run_turn() -> None:
                nonlocal pending_action_id
                with bind_execution_context(ctx):
                    async for event in runner.run_async(
                        user_id=current_user.user_id,
                        session_id=conversation_id,
                        new_message=types.Content(
                            role="user", parts=[types.Part(text=cleaned_content)]
                        ),
                        run_config=RunConfig(
                            max_llm_calls=self._settings.ai_max_llm_calls,
                            get_session_config=GetSessionConfig(
                                num_recent_events=_RECENT_ADK_EVENTS
                            ),
                        ),
                    ):
                        for fn_resp in event.get_function_responses():
                            raw_resp = getattr(fn_resp, "response", None)
                            if isinstance(raw_resp, str):
                                try:
                                    raw_resp = json.loads(raw_resp)
                                except ValueError:
                                    raw_resp = {"raw": raw_resp}
                            if isinstance(raw_resp, dict):
                                tool_name = getattr(fn_resp, "name", None) or "tool"
                                entry = {"tool": tool_name, "response": raw_resp}
                                tool_results.append(entry)
                                if (
                                    raw_resp.get("status") == "pending_confirmation"
                                    and raw_resp.get("action_id")
                                ):
                                    pending_action_id = str(raw_resp["action_id"])

                        if event.is_final_response() and event.content and event.content.parts:
                            for part in event.content.parts:
                                if getattr(part, "text", None):
                                    final_parts.append(part.text)

            await asyncio.wait_for(_run_turn(), timeout=self._settings.ai_timeout_seconds)
        except asyncio.TimeoutError as exc:
            audit_log(
                "ai_chat_timeout",
                conversation_id=conversation_id,
                user_id=current_user.user_id,
            )
            raise GatewayTimeoutError() from exc
        except AppError:
            raise
        except Exception as exc:
            msg_lower = str(exc).lower()
            audit_log(
                "ai_provider_error",
                conversation_id=conversation_id,
                user_id=current_user.user_id,
                error_type=type(exc).__name__,
            )
            if "429" in msg_lower or "quota" in msg_lower or "resource_exhausted" in msg_lower:
                raise RateLimitError(
                    "AI provider rate limit exceeded. Please wait briefly and try again."
                ) from exc
            raise ServiceUnavailableError(
                "AI assistant could not complete the request at this time."
            ) from exc
        finally:
            await self._close_session_service(svc)

        reply_text = "\n".join(final_parts).strip()
        if not reply_text:
            reply_text = (
                "I processed your request using TeamPulse tools. Review the structured results below."
                if tool_results
                else "I could not generate a response for that request. Please try rephrasing."
            )

        structured_payload: dict[str, Any] | None = (
            {"tool_results": tool_results} if tool_results else None
        )
        assistant_msg = await anyio.to_thread.run_sync(
            self._ai_repo.add_message,
            AiMessageRecord(
                message_id=str(uuid.uuid4()),
                conversation_id=conversation_id,
                role="assistant",
                content=reply_text,
                structured_data=structured_payload,
                action_id=pending_action_id,
                created_at=datetime.now(timezone.utc).isoformat(),
            ),
        )

        pending_action_record = (
            await anyio.to_thread.run_sync(self._ai_repo.get_pending_action, pending_action_id)
            if pending_action_id
            else None
        )
        refreshed_conv = (
            await anyio.to_thread.run_sync(self._ai_repo.get_conversation, conversation_id)
            or conv
        )

        audit_log(
            "ai_chat_turn_completed",
            conversation_id=conversation_id,
            user_id=current_user.user_id,
            team_id=conv.team_id,
            tools_called=len(tool_results),
            has_pending_action=pending_action_record is not None,
        )
        return AiChatTurnResponse(
            conversation=to_conversation_response(refreshed_conv),
            user_message=to_message_response(user_msg),
            assistant_message=to_message_response(assistant_msg),
            pending_action=to_action_response(pending_action_record)
            if pending_action_record
            else None,
            tool_results=tool_results,
        )
