"""Atomic human-confirmation and idempotency service for AI-proposed mutations."""

from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from typing import Any
import uuid

from app.agents.context import AgentExecutionContext
from app.agents.tools.action_tools import execute_confirmed_schedule_action
from app.core.config import Settings, get_settings
from app.core.exceptions import (
    AppError,
    AuthorizationError,
    ConflictError,
    NotFoundError,
    ValidationDomainError,
)
from app.core.logging import audit_log
from app.models.domain import (
    AiMessageRecord,
    AiPendingActionRecord,
    PendingActionStatus,
    UserRecord,
    UserRole,
)
from app.repositories.base import AiRepository, TeamRepository
from app.repositories.factory import RepositoryBundle, build_sqlite_bundle
from app.repositories.sqlite_db import SqliteDatabase


class AiConfirmationService:
    """Manage creation, revalidation, atomic confirmation, and rejection of pending AI actions."""

    def __init__(
        self,
        *,
        repo_bundle: RepositoryBundle | None = None,
        db: SqliteDatabase | None = None,
        ai_repo: AiRepository | None = None,
        team_repo: TeamRepository | None = None,
        settings: Settings | None = None,
    ) -> None:
        if repo_bundle is None and db is None:
            raise ValueError("Either repo_bundle or db must be provided.")
        self._bundle = repo_bundle if repo_bundle is not None else build_sqlite_bundle(db)  # type: ignore[arg-type]
        self._ai_repo = ai_repo or self._bundle.ai_repo
        self._team_repo = team_repo or self._bundle.team_repo
        self._settings = settings or get_settings()

    def build_proposal_recorder(
        self,
        *,
        conversation_id: str,
        current_user: UserRecord,
        team_id: str,
    ) -> Callable[[dict[str, Any]], dict[str, Any]]:
        """Return a proposal_recorder callback bound to an authenticated conversation."""

        def _record(proposal: dict[str, Any]) -> dict[str, Any]:
            conv = self._ai_repo.get_conversation(conversation_id)
            if not conv or conv.is_deleted:
                raise NotFoundError("Conversation not found.")
            if conv.user_id != current_user.user_id or conv.team_id != team_id:
                raise AuthorizationError("Conversation does not match authenticated user/team scope.")

            now_dt = datetime.now(timezone.utc)
            expires_dt = now_dt + timedelta(minutes=self._settings.ai_action_ttl_minutes)
            action = AiPendingActionRecord(
                action_id=str(uuid.uuid4()),
                conversation_id=conversation_id,
                user_id=current_user.user_id,
                team_id=team_id,
                action_type=str(proposal["action_type"]),
                summary=str(proposal["summary"]),
                payload=dict(proposal["payload"]),
                status=PendingActionStatus.PENDING,
                idempotency_key=str(uuid.uuid4()),
                created_at=now_dt.isoformat(),
                expires_at=expires_dt.isoformat(),
            )
            saved = self._ai_repo.create_pending_action(action)
            audit_log(
                "ai_pending_action_created",
                action_id=saved.action_id,
                action_type=saved.action_type,
                user_id=current_user.user_id,
                team_id=team_id,
            )
            return {
                "status": "pending_confirmation",
                "confirmation_required": True,
                "execution_enabled": True,
                "action_id": saved.action_id,
                "action_type": saved.action_type,
                "team_id": saved.team_id,
                "summary": saved.summary,
                "proposal": proposal.get("display_details", saved.payload),
                "expires_at": saved.expires_at,
                "external_caveat": proposal.get("external_caveat"),
                "message": (
                    "Proposal saved and awaiting explicit user confirmation in TeamPulse. "
                    "No database changes have been made yet."
                ),
            }

        return _record

    def _verify_live_action_authorization(
        self, action: AiPendingActionRecord, *, current_user: UserRecord
    ) -> None:
        if not current_user.is_active:
            raise AuthorizationError("Inactive user accounts cannot confirm actions.")
        if action.user_id != current_user.user_id:
            raise AuthorizationError("You may only confirm actions created in your own session.")

        conv = self._ai_repo.get_conversation(action.conversation_id)
        if not conv or conv.is_deleted:
            raise ConflictError("Conversation is no longer active.")
        if conv.team_id != action.team_id:
            raise AuthorizationError("Conversation team scope mismatch.")

        team = self._team_repo.get_by_id(action.team_id)
        if not team:
            raise NotFoundError("Target team not found.")

        if action.action_type == "schedule_match":
            allowed = current_user.role == UserRole.ADMIN or team.manager_user_id == current_user.user_id
            if not allowed:
                raise AuthorizationError("Only an admin or the team manager can confirm match scheduling.")
            opp_id = action.payload.get("opponent_team_id")
            if opp_id:
                opp_team = self._team_repo.get_by_id(opp_id)
                if not opp_team:
                    raise NotFoundError("Internal opponent team not found.")
                if current_user.role != UserRole.ADMIN and opp_team.manager_user_id != current_user.user_id:
                    raise AuthorizationError("Authorization for internal opponent team has changed.")
        elif action.action_type in {
            "schedule_training",
            "save_training_plan",
            "approve_training_plan",
            "schedule_training_plan",
        }:
            allowed = (
                current_user.role == UserRole.ADMIN
                or team.manager_user_id == current_user.user_id
                or (
                    current_user.role == UserRole.COACH
                    and self._team_repo.is_user_team_member(action.team_id, current_user.user_id)
                )
            )
            if not allowed:
                raise AuthorizationError(
                    "Insufficient permissions to confirm training actions for this team."
                )
        else:
            raise ValidationDomainError(f"Unsupported action type '{action.action_type}'.")

    def confirm_action(
        self, action_id: str, *, current_user: UserRecord
    ) -> AiPendingActionRecord:
        """Revalidate permissions/conflicts and atomically execute a pending action at most once."""
        existing = self._ai_repo.get_pending_action(action_id)
        if not existing:
            raise NotFoundError("Pending action not found.")
        if existing.user_id != current_user.user_id:
            raise AuthorizationError("You do not have permission to confirm this action.")

        try:
            self._verify_live_action_authorization(existing, current_user=current_user)
        except AuthorizationError as exc:
            if existing.status == PendingActionStatus.PENDING:
                self._ai_repo.complete_pending_action(
                    action_id,
                    status=PendingActionStatus.FAILED,
                    resolved_at=datetime.now(timezone.utc).isoformat(),
                    error_message=exc.message,
                )
            audit_log(
                "ai_action_confirm_denied",
                action_id=action_id,
                user_id=current_user.user_id,
                reason=exc.message,
            )
            raise

        now_iso = datetime.now(timezone.utc).isoformat()
        claim_status, claimed = self._ai_repo.claim_pending_action_for_execution(
            action_id, user_id=current_user.user_id, now_iso=now_iso
        )
        if claim_status == "not_found":
            raise NotFoundError("Pending action not found.")
        if claim_status == "forbidden":
            raise AuthorizationError("You do not have permission to confirm this action.")
        if claim_status == "expired":
            audit_log("ai_action_expired", action_id=action_id, user_id=current_user.user_id)
            raise ValidationDomainError("This proposed action has expired. Please create a new proposal.")
        if claim_status != "claimed" or claimed is None:
            raise ConflictError(
                f"Action cannot be confirmed because its status is already '{claimed.status if claimed else 'resolved'}'."
            )

        ctx = AgentExecutionContext.from_bundle(
            self._bundle,
            current_user=current_user,
            team_id=claimed.team_id,
            conversation_id=claimed.conversation_id,
        )

        try:
            result = execute_confirmed_schedule_action(
                ctx,
                action_type=claimed.action_type,
                payload=claimed.payload,
                confirmation_verified=True,
            )
        except AppError as exc:
            done_iso = datetime.now(timezone.utc).isoformat()
            self._ai_repo.complete_pending_action(
                action_id,
                status=PendingActionStatus.FAILED,
                resolved_at=done_iso,
                error_message=exc.message,
            )
            self._ai_repo.add_message(
                AiMessageRecord(
                    message_id=str(uuid.uuid4()),
                    conversation_id=claimed.conversation_id,
                    role="system",
                    content=f"Action failed during confirmation: {exc.message}",
                    action_id=action_id,
                    created_at=done_iso,
                )
            )
            audit_log(
                "ai_action_failed",
                action_id=action_id,
                action_type=claimed.action_type,
                user_id=current_user.user_id,
                reason=exc.message,
            )
            raise

        done_iso = datetime.now(timezone.utc).isoformat()
        completed = self._ai_repo.complete_pending_action(
            action_id,
            status=PendingActionStatus.CONFIRMED,
            resolved_at=done_iso,
            result=result,
        )
        self._ai_repo.add_message(
            AiMessageRecord(
                message_id=str(uuid.uuid4()),
                conversation_id=claimed.conversation_id,
                role="system",
                content=f"Confirmed and executed: {claimed.summary}",
                structured_data={"action_result": result},
                action_id=action_id,
                created_at=done_iso,
            )
        )
        audit_log(
            "ai_action_confirmed",
            action_id=action_id,
            action_type=claimed.action_type,
            user_id=current_user.user_id,
            team_id=claimed.team_id,
        )
        assert completed is not None
        return completed

    def reject_action(
        self, action_id: str, *, current_user: UserRecord
    ) -> AiPendingActionRecord:
        """Cancel a pending action without modifying domain records."""
        now_iso = datetime.now(timezone.utc).isoformat()
        outcome, record = self._ai_repo.reject_pending_action(
            action_id, user_id=current_user.user_id, now_iso=now_iso
        )
        if outcome == "not_found":
            raise NotFoundError("Pending action not found.")
        if outcome == "forbidden":
            raise AuthorizationError("You do not have permission to reject this action.")
        if outcome == "expired":
            raise ValidationDomainError("This proposed action has already expired.")
        if outcome != "rejected" or record is None:
            raise ConflictError(
                f"Action cannot be rejected because its status is already '{record.status if record else 'resolved'}'."
            )

        self._ai_repo.add_message(
            AiMessageRecord(
                message_id=str(uuid.uuid4()),
                conversation_id=record.conversation_id,
                role="system",
                content=f"Action rejected by user: {record.summary}",
                action_id=action_id,
                created_at=now_iso,
            )
        )
        audit_log(
            "ai_action_rejected",
            action_id=action_id,
            action_type=record.action_type,
            user_id=current_user.user_id,
            team_id=record.team_id,
        )
        return record
