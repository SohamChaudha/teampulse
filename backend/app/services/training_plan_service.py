"""Persistent training plan lifecycle, revision, approval, and session scheduling service."""

from datetime import datetime, timedelta, timezone
from typing import Any
import uuid

from app.core.exceptions import (
    AuthorizationError,
    NotFoundError,
    ValidationDomainError,
)
from app.core.logging import audit_log
from app.models.domain import (
    PlayerRecord,
    PlayerStatus,
    TeamRecord,
    TrainingPlanRecord,
    TrainingPlanScope,
    TrainingPlanStatus,
    TrainingType,
    UserRecord,
    UserRole,
)
from app.repositories.base import (
    PlayerRepository,
    TeamRepository,
    TrainingPlanRepository,
)
from app.schemas.analysis import TrainingRecommendationDraft
from app.schemas.training import TrainingSessionCreate
from app.schemas.training_plan import (
    TrainingPlanCreate,
    TrainingPlanLinkedSessionInfo,
    TrainingPlanResponse,
    TrainingPlanScheduleRequest,
    TrainingPlanScheduleResponse,
    TrainingPlanUpdate,
)
from app.services.training_service import TrainingService, to_session_response
from app.utils.sanitize import clean_optional_text, clean_text

_ALLOWED_PLAN_TRANSITIONS: dict[TrainingPlanStatus, set[TrainingPlanStatus]] = {
    TrainingPlanStatus.DRAFT: {
        TrainingPlanStatus.APPROVED,
        TrainingPlanStatus.CANCELLED,
    },
    TrainingPlanStatus.APPROVED: {
        TrainingPlanStatus.ACTIVE,
        TrainingPlanStatus.COMPLETED,
        TrainingPlanStatus.CANCELLED,
    },
    TrainingPlanStatus.ACTIVE: {
        TrainingPlanStatus.COMPLETED,
        TrainingPlanStatus.CANCELLED,
    },
    TrainingPlanStatus.COMPLETED: set(),
    TrainingPlanStatus.CANCELLED: set(),
}


class TrainingPlanService:
    """Manage draft/approved/active training plans and link scheduled training sessions."""

    def __init__(
        self,
        *,
        plan_repo: TrainingPlanRepository,
        team_repo: TeamRepository,
        player_repo: PlayerRepository,
        training_service: TrainingService,
    ) -> None:
        self._plan_repo = plan_repo
        self._team_repo = team_repo
        self._player_repo = player_repo
        self._training_service = training_service

    def _require_team(self, team_id: str) -> TeamRecord:
        team = self._team_repo.get_by_id(team_id)
        if not team:
            raise NotFoundError("Team not found.")
        return team

    def _require_team_member(self, team_id: str, current_user: UserRecord) -> TeamRecord:
        team = self._require_team(team_id)
        if current_user.role != UserRole.ADMIN and not self._team_repo.is_user_team_member(
            team_id, current_user.user_id
        ):
            raise AuthorizationError("You do not have access to this team's training plans.")
        return team

    def _require_plan_writer(self, team_id: str, current_user: UserRecord) -> TeamRecord:
        team = self._require_team(team_id)
        if current_user.role == UserRole.ADMIN:
            return team
        if current_user.role == UserRole.MANAGER and team.manager_user_id == current_user.user_id:
            return team
        if current_user.role == UserRole.COACH and self._team_repo.is_user_team_member(
            team_id, current_user.user_id
        ):
            return team
        raise AuthorizationError("Insufficient permissions to manage training plans for this team.")

    def _resolve_self_player_id(self, team_id: str, current_user: UserRecord) -> str | None:
        players, _ = self._player_repo.list_by_team(team_id, limit=250)
        for p in players:
            if p.linked_user_id == current_user.user_id:
                return p.player_id
        return None

    def _validate_targets_and_injury_safety(
        self,
        team_id: str,
        *,
        target_type: str,
        player_id: str | None,
        target_player_ids: list[str],
        activities: list[dict[str, Any]],
    ) -> tuple[str | None, list[str]]:
        if target_type == "player":
            if not player_id:
                raise ValidationDomainError("player_id is required when target_type is 'player'.")
            p = self._player_repo.get_by_id(player_id, include_archived=True)
            if not p or p.is_archived:
                raise NotFoundError("Target player does not exist or is archived.")
            if p.team_id != team_id:
                raise AuthorizationError("Target player does not belong to this team.")
            resolved_players = [p]
            clean_ids = [p.player_id]
            clean_primary: str | None = p.player_id
        else:
            deduped = list(dict.fromkeys(pid.strip() for pid in target_player_ids if pid.strip()))
            if not deduped:
                raise ValidationDomainError("Group training plans require at least one target player.")
            resolved_players = []
            for pid in deduped:
                p = self._player_repo.get_by_id(pid, include_archived=True)
                if not p or p.is_archived:
                    raise NotFoundError(f"Target player '{pid}' does not exist or is archived.")
                if p.team_id != team_id:
                    raise AuthorizationError("Cannot assign players from another team to a training plan.")
                resolved_players.append(p)
            clean_ids = [p.player_id for p in resolved_players]
            clean_primary = None

        has_injured = any(p.status == PlayerStatus.INJURED for p in resolved_players)
        if has_injured:
            for act in activities:
                if act.get("intensity") != "low" or act.get("training_type") == str(
                    TrainingType.FITNESS
                ):
                    raise ValidationDomainError(
                        "Injured players may only be assigned low-intensity non-fitness recovery activities until cleared."
                    )

        return clean_primary, clean_ids

    def _to_response(self, plan: TrainingPlanRecord) -> TrainingPlanResponse:
        raw_links = self._plan_repo.list_linked_session_links(plan.plan_id)
        linked_sessions = [
            TrainingPlanLinkedSessionInfo(
                session_id=row["session_id"],
                activity_index=int(row["activity_index"]),
                session_title=row["session_title"],
                training_type=row["training_type"],
                venue=row["venue"],
                start_time=row["start_time"],
                end_time=row["end_time"],
                session_status=row["session_status"],
                created_at=row["created_at"],
            )
            for row in raw_links
        ]
        return TrainingPlanResponse(
            plan_id=plan.plan_id,
            team_id=plan.team_id,
            target_type=plan.target_type,
            player_id=plan.player_id,
            target_player_ids=list(plan.target_player_ids),
            title=plan.title,
            plan_scope=plan.plan_scope,
            duration_days=plan.duration_days,
            match_format=plan.match_format,
            analysis_period_start=plan.analysis_period_start,
            analysis_period_end=plan.analysis_period_end,
            objectives=plan.objectives,
            evidence_snapshot=dict(plan.evidence_snapshot),
            activities=list(plan.activities),
            baseline_metrics=dict(plan.baseline_metrics),
            status=plan.status,
            source=plan.source,
            version=plan.version,
            created_by=plan.created_by,
            approved_by=plan.approved_by,
            approved_at=plan.approved_at,
            created_at=plan.created_at,
            updated_at=plan.updated_at,
            linked_session_ids=[s.session_id for s in linked_sessions],
            linked_sessions=linked_sessions,
        )

    def save_draft_from_payload(
        self,
        team_id: str,
        *,
        payload: dict[str, Any],
        current_user: UserRecord,
    ) -> TrainingPlanResponse:
        """Persist a confirmed AI TrainingRecommendationDraft payload as a saved draft plan."""
        draft = TrainingRecommendationDraft.model_validate(payload)
        if draft.team_id != team_id:
            raise AuthorizationError("Draft training plan team does not match confirmation scope.")
        create_req = TrainingPlanCreate(
            target_type="player",
            player_id=draft.player_id,
            target_player_ids=[draft.player_id],
            title=draft.title[:140],
            plan_scope=TrainingPlanScope(draft.plan_scope),
            duration_days=draft.duration_days,
            match_format=draft.match_format,
            analysis_period_start=draft.analysis_period_start,
            analysis_period_end=draft.analysis_period_end,
            objectives=draft.objectives[:600],
            evidence_snapshot=draft.evidence_snapshot,
            activities=draft.activities,
            baseline_metrics=draft.baseline_metrics,
            source="ai_generated",
        )
        return self.create_plan(team_id, create_req, current_user=current_user)

    def create_plan(
        self,
        team_id: str,
        payload: TrainingPlanCreate,
        *,
        current_user: UserRecord,
    ) -> TrainingPlanResponse:
        """Create and persist a draft training plan after validating permissions and targets."""
        self._require_plan_writer(team_id, current_user)
        activities_dicts = [act.model_dump() for act in payload.activities]
        clean_player_id, clean_target_ids = self._validate_targets_and_injury_safety(
            team_id,
            target_type=payload.target_type,
            player_id=payload.player_id,
            target_player_ids=payload.target_player_ids,
            activities=activities_dicts,
        )

        now_iso = datetime.now(timezone.utc).isoformat()
        record = TrainingPlanRecord(
            plan_id=str(uuid.uuid4()),
            team_id=team_id,
            target_type=payload.target_type,
            player_id=clean_player_id,
            target_player_ids=clean_target_ids,
            title=clean_text(payload.title),
            plan_scope=payload.plan_scope,
            duration_days=payload.duration_days,
            match_format=clean_optional_text(payload.match_format),
            analysis_period_start=payload.analysis_period_start,
            analysis_period_end=payload.analysis_period_end,
            objectives=clean_text(payload.objectives),
            evidence_snapshot=dict(payload.evidence_snapshot),
            activities=activities_dicts,
            baseline_metrics=dict(payload.baseline_metrics),
            status=TrainingPlanStatus.DRAFT,
            source=payload.source,
            version=1,
            created_by=current_user.user_id,
            approved_by=None,
            approved_at=None,
            created_at=now_iso,
            updated_at=now_iso,
        )
        created = self._plan_repo.create(record)
        audit_log(
            "training_plan_saved",
            plan_id=created.plan_id,
            team_id=team_id,
            source=created.source,
            actor_user_id=current_user.user_id,
        )
        return self._to_response(created)

    def list_plans(
        self,
        team_id: str,
        *,
        current_user: UserRecord,
        player_id: str | None = None,
        status: str | None = None,
    ) -> list[TrainingPlanResponse]:
        """List saved training plans, restricting Players strictly to plans targeting themselves."""
        self._require_team_member(team_id, current_user)
        effective_player_id = player_id
        if current_user.role == UserRole.PLAYER:
            own_id = self._resolve_self_player_id(team_id, current_user)
            if not own_id:
                return []
            if player_id and player_id != own_id:
                raise AuthorizationError("Players may only view their own training plans.")
            effective_player_id = own_id

        plans = self._plan_repo.list_by_team(
            team_id, player_id=effective_player_id, status=status
        )
        return [self._to_response(p) for p in plans]

    def get_plan(self, plan_id: str, *, current_user: UserRecord) -> TrainingPlanResponse:
        """Fetch an individual training plan enforcing team and player privacy boundaries."""
        plan = self._plan_repo.get_by_id(plan_id)
        if not plan:
            raise NotFoundError("Training plan not found.")
        self._require_team_member(plan.team_id, current_user)

        if current_user.role == UserRole.PLAYER:
            own_id = self._resolve_self_player_id(plan.team_id, current_user)
            if not own_id or (plan.player_id != own_id and own_id not in plan.target_player_ids):
                raise AuthorizationError("Players may only view their own training plans.")

        return self._to_response(plan)

    def update_plan(
        self, plan_id: str, payload: TrainingPlanUpdate, *, current_user: UserRecord
    ) -> TrainingPlanResponse:
        """Revise a draft or approved training plan; editing an approved plan returns it to draft."""
        plan = self._plan_repo.get_by_id(plan_id)
        if not plan:
            raise NotFoundError("Training plan not found.")
        self._require_plan_writer(plan.team_id, current_user)

        if plan.status not in {TrainingPlanStatus.DRAFT, TrainingPlanStatus.APPROVED}:
            raise ValidationDomainError(
                f"Training plan cannot be edited while in '{plan.status}' status."
            )

        updates = payload.model_dump(exclude_unset=True)
        if not updates:
            return self._to_response(plan)

        new_title = clean_text(payload.title) if payload.title is not None else plan.title
        new_objectives = (
            clean_text(payload.objectives) if payload.objectives is not None else plan.objectives
        )
        new_duration = payload.duration_days if payload.duration_days is not None else plan.duration_days
        if plan.plan_scope == TrainingPlanScope.SINGLE_SESSION and new_duration != 1:
            raise ValidationDomainError("single_session plans must keep duration_days=1.")
        if plan.plan_scope == TrainingPlanScope.WEEKLY and new_duration != 7:
            raise ValidationDomainError("weekly plans must keep duration_days=7.")

        new_activities = (
            [act.model_dump() for act in payload.activities]
            if payload.activities is not None
            else plan.activities
        )
        new_targets = (
            payload.target_player_ids if payload.target_player_ids is not None else plan.target_player_ids
        )
        clean_player_id, clean_target_ids = self._validate_targets_and_injury_safety(
            plan.team_id,
            target_type=plan.target_type,
            player_id=plan.player_id,
            target_player_ids=new_targets,
            activities=new_activities,
        )

        # Revisions to an approved plan require re-approval before scheduling
        plan.title = new_title
        plan.objectives = new_objectives
        plan.duration_days = new_duration
        plan.activities = new_activities
        plan.player_id = clean_player_id
        plan.target_player_ids = clean_target_ids
        plan.version += 1
        if plan.status == TrainingPlanStatus.APPROVED:
            plan.status = TrainingPlanStatus.DRAFT
            plan.approved_by = None
            plan.approved_at = None
        plan.updated_at = datetime.now(timezone.utc).isoformat()

        updated = self._plan_repo.update(plan)
        audit_log(
            "training_plan_revised",
            plan_id=updated.plan_id,
            team_id=updated.team_id,
            version=updated.version,
            actor_user_id=current_user.user_id,
        )
        return self._to_response(updated)

    def approve_plan(self, plan_id: str, *, current_user: UserRecord) -> TrainingPlanResponse:
        """Transition a draft training plan to approved after revalidating targets and safety."""
        plan = self._plan_repo.get_by_id(plan_id)
        if not plan:
            raise NotFoundError("Training plan not found.")
        self._require_plan_writer(plan.team_id, current_user)

        if TrainingPlanStatus.APPROVED not in _ALLOWED_PLAN_TRANSITIONS[plan.status]:
            raise ValidationDomainError(
                f"Cannot approve training plan from '{plan.status}' status."
            )

        self._validate_targets_and_injury_safety(
            plan.team_id,
            target_type=plan.target_type,
            player_id=plan.player_id,
            target_player_ids=plan.target_player_ids,
            activities=plan.activities,
        )

        now_iso = datetime.now(timezone.utc).isoformat()
        plan.status = TrainingPlanStatus.APPROVED
        plan.approved_by = current_user.user_id
        plan.approved_at = now_iso
        plan.updated_at = now_iso
        updated = self._plan_repo.update(plan)

        audit_log(
            "training_plan_approved",
            plan_id=updated.plan_id,
            team_id=updated.team_id,
            version=updated.version,
            actor_user_id=current_user.user_id,
        )
        return self._to_response(updated)

    def complete_plan(self, plan_id: str, *, current_user: UserRecord) -> TrainingPlanResponse:
        """Mark an approved or active training plan as completed."""
        plan = self._plan_repo.get_by_id(plan_id)
        if not plan:
            raise NotFoundError("Training plan not found.")
        self._require_plan_writer(plan.team_id, current_user)

        if TrainingPlanStatus.COMPLETED not in _ALLOWED_PLAN_TRANSITIONS[plan.status]:
            raise ValidationDomainError(
                f"Cannot complete training plan from '{plan.status}' status."
            )

        plan.status = TrainingPlanStatus.COMPLETED
        plan.updated_at = datetime.now(timezone.utc).isoformat()
        updated = self._plan_repo.update(plan)
        audit_log(
            "training_plan_completed",
            plan_id=updated.plan_id,
            team_id=updated.team_id,
            actor_user_id=current_user.user_id,
        )
        return self._to_response(updated)

    def cancel_plan(self, plan_id: str, *, current_user: UserRecord) -> TrainingPlanResponse:
        """Cancel a draft, approved, or active training plan."""
        plan = self._plan_repo.get_by_id(plan_id)
        if not plan:
            raise NotFoundError("Training plan not found.")
        self._require_plan_writer(plan.team_id, current_user)

        if TrainingPlanStatus.CANCELLED not in _ALLOWED_PLAN_TRANSITIONS[plan.status]:
            raise ValidationDomainError(
                f"Cannot cancel training plan from '{plan.status}' status."
            )

        plan.status = TrainingPlanStatus.CANCELLED
        plan.updated_at = datetime.now(timezone.utc).isoformat()
        updated = self._plan_repo.update(plan)
        audit_log(
            "training_plan_cancelled",
            plan_id=updated.plan_id,
            team_id=updated.team_id,
            actor_user_id=current_user.user_id,
        )
        return self._to_response(updated)

    def schedule_plan_session(
        self,
        plan_id: str,
        payload: TrainingPlanScheduleRequest,
        *,
        current_user: UserRecord,
    ) -> TrainingPlanScheduleResponse:
        """Schedule an approved/active plan activity into training_sessions with full conflict checks."""
        plan = self._plan_repo.get_by_id(plan_id)
        if not plan:
            raise NotFoundError("Training plan not found.")
        self._require_plan_writer(plan.team_id, current_user)

        if plan.status not in {TrainingPlanStatus.APPROVED, TrainingPlanStatus.ACTIVE}:
            raise ValidationDomainError(
                f"Training plan must be 'approved' or 'active' before scheduling sessions (current: '{plan.status}')."
            )
        if payload.activity_index >= len(plan.activities):
            raise ValidationDomainError(
                f"activity_index {payload.activity_index} out of bounds for plan with {len(plan.activities)} activities."
            )

        activity = plan.activities[payload.activity_index]
        raw_title = payload.title or f"{activity['drill_name']} ({plan.title})"
        session_title = clean_text(raw_title)[:120]
        session_type = payload.training_type or TrainingType(activity["training_type"])
        duration_mins = int(activity.get("duration_minutes") or 60)
        end_dt = payload.end_time or (payload.start_time + timedelta(minutes=duration_mins))

        if payload.participant_player_ids is not None:
            participants = payload.participant_player_ids
        elif plan.target_type == "player" and plan.player_id:
            participants = [plan.player_id]
        else:
            participants = list(plan.target_player_ids)

        description_parts = [activity.get("drill_description") or plan.objectives]
        if payload.description:
            description_parts.append(payload.description)
        session_desc = clean_optional_text(" — ".join(p for p in description_parts if p))

        session_req = TrainingSessionCreate(
            title=session_title,
            training_type=session_type,
            coach_user_id=payload.coach_user_id,
            venue=clean_text(payload.venue),
            start_time=payload.start_time,
            end_time=end_dt,
            description=session_desc,
            participant_player_ids=participants,
        )
        # Atomically validate coach/participants, check conflicts, create session, link plan, and activate
        session_record, validated_participants = self._training_service.prepare_session_record(
            plan.team_id, session_req, current_user=current_user
        )
        updated_plan, created_session_rec = self._plan_repo.schedule_session_checked(
            plan.plan_id,
            session_record,
            activity_index=payload.activity_index,
            participant_player_ids=validated_participants,
        )
        created_session = to_session_response(
            created_session_rec, scheduled_player_ids=validated_participants or []
        )

        audit_log(
            "training_session_created",
            session_id=created_session.session_id,
            team_id=plan.team_id,
            actor_user_id=current_user.user_id,
        )

        audit_log(
            "training_plan_session_scheduled",
            plan_id=plan.plan_id,
            session_id=created_session.session_id,
            team_id=plan.team_id,
            activity_index=payload.activity_index,
            actor_user_id=current_user.user_id,
        )
        return TrainingPlanScheduleResponse(
            plan=self._to_response(updated_plan),
            session=created_session,
        )
