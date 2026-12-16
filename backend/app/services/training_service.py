"""Training session scheduling, conflict checks, and attendance service."""

from datetime import datetime, timezone
import uuid

from app.core.exceptions import (
    AuthorizationError,
    NotFoundError,
    ValidationDomainError,
)
from app.core.logging import audit_log
from app.models.domain import (
    PlayerStatus,
    SessionStatus,
    TeamRecord,
    TrainingAttendanceRecord,
    TrainingSessionRecord,
    UserRecord,
    UserRole,
)
from app.repositories.base import PlayerRepository, TeamRepository, UserRepository
from app.repositories.training_repository import SqliteTrainingRepository
from app.schemas.training import (
    AttendanceBulkUpdate,
    AttendanceRecordResponse,
    PlayerAttendanceHistoryItem,
    PlayerAttendanceSummaryResponse,
    TrainingSessionCreate,
    TrainingSessionResponse,
    TrainingSessionUpdate,
)
from app.services.scheduling_service import SchedulingService
from app.utils.cricket_stats import compute_attendance_summary
from app.utils.sanitize import clean_optional_text, clean_text

_ALLOWED_SESSION_TRANSITIONS: dict[SessionStatus, set[SessionStatus]] = {
    SessionStatus.SCHEDULED: {
        SessionStatus.SCHEDULED,
        SessionStatus.COMPLETED,
        SessionStatus.CANCELLED,
    },
    SessionStatus.COMPLETED: {SessionStatus.COMPLETED},
    SessionStatus.CANCELLED: {SessionStatus.CANCELLED},
}


def to_session_response(
    session: TrainingSessionRecord, *, scheduled_player_ids: list[str] | None = None
) -> TrainingSessionResponse:
    """Serialize TrainingSessionRecord into TrainingSessionResponse."""
    return TrainingSessionResponse(
        session_id=session.session_id,
        team_id=session.team_id,
        title=session.title,
        training_type=session.training_type,
        coach_user_id=session.coach_user_id,
        venue=session.venue,
        start_time=session.start_time,
        end_time=session.end_time,
        status=session.status,
        description=session.description,
        scheduled_player_ids=scheduled_player_ids or [],
        created_at=session.created_at,
        updated_at=session.updated_at,
    )


class TrainingService:
    """Manage training sessions, scheduled participants, and attendance."""

    def __init__(
        self,
        training_repo: SqliteTrainingRepository,
        team_repo: TeamRepository,
        player_repo: PlayerRepository,
        user_repo: UserRepository,
        scheduling_service: SchedulingService | None = None,
    ) -> None:
        self._training_repo = training_repo
        self._team_repo = team_repo
        self._player_repo = player_repo
        self._user_repo = user_repo
        self._scheduling = scheduling_service or SchedulingService()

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
            raise AuthorizationError("You do not have access to this team's training data.")
        return team

    def _require_training_writer(self, team_id: str, current_user: UserRecord) -> TeamRecord:
        team = self._require_team(team_id)
        if current_user.role == UserRole.ADMIN:
            return team
        if current_user.role == UserRole.MANAGER and team.manager_user_id == current_user.user_id:
            return team
        if current_user.role == UserRole.COACH and self._team_repo.is_user_team_member(
            team_id, current_user.user_id
        ):
            return team
        raise AuthorizationError("Insufficient permissions to manage training for this team.")

    def _validate_coach(self, team_id: str, coach_user_id: str | None) -> None:
        if not coach_user_id:
            return
        coach = self._user_repo.get_by_id(coach_user_id)
        if not coach:
            raise NotFoundError("Assigned coach user not found.")
        if coach.role not in {UserRole.COACH, UserRole.MANAGER, UserRole.ADMIN}:
            raise ValidationDomainError("Assigned coach must hold coach, manager, or admin role.")
        if coach.role != UserRole.ADMIN and not self._team_repo.is_user_team_member(
            team_id, coach_user_id
        ):
            raise AuthorizationError("Assigned coach is not a member of this team.")

    def _validate_participants(
        self, team_id: str, player_ids: list[str] | None, *, require_active: bool = True
    ) -> list[str] | None:
        if player_ids is None:
            return None
        if len(set(player_ids)) != len(player_ids):
            raise ValidationDomainError("Duplicate players are not allowed in training participants.")
        for pid in player_ids:
            player = self._player_repo.get_by_id(pid, include_archived=True)
            if not player or player.is_archived:
                raise ValidationDomainError(f"Player '{pid}' does not exist or is archived.")
            if player.team_id != team_id:
                raise AuthorizationError("Cannot assign players from another team.")
            if require_active and player.status != PlayerStatus.ACTIVE:
                raise ValidationDomainError(
                    f"Player '{player.full_name}' is not available (status: {player.status})."
                )
        return player_ids

    def create_session(
        self, team_id: str, payload: TrainingSessionCreate, *, current_user: UserRecord
    ) -> TrainingSessionResponse:
        """Schedule a training session after transactional conflict checks."""
        self._require_training_writer(team_id, current_user)
        self._validate_coach(team_id, payload.coach_user_id)
        participants = self._validate_participants(team_id, payload.participant_player_ids)

        now = datetime.now(timezone.utc).isoformat()
        start_iso = payload.utc_start_iso()
        end_iso = payload.utc_end_iso()
        clean_venue = clean_text(payload.venue)

        record = TrainingSessionRecord(
            session_id=str(uuid.uuid4()),
            team_id=team_id,
            title=clean_text(payload.title),
            training_type=payload.training_type,
            coach_user_id=payload.coach_user_id,
            venue=clean_venue,
            start_time=start_iso,
            end_time=end_iso,
            status=SessionStatus.SCHEDULED,
            description=clean_optional_text(payload.description),
            created_at=now,
            updated_at=now,
        )

        with self._training_repo.db.connect(immediate=True) as conn:
            self._scheduling.assert_no_conflicts(
                conn,
                team_ids=[team_id],
                venue=clean_venue,
                start_time=start_iso,
                end_time=end_iso,
                player_ids=participants,
            )
            created = self._training_repo.insert_session_conn(
                conn, record, participant_player_ids=participants
            )

        audit_log(
            "training_session_created",
            session_id=created.session_id,
            team_id=team_id,
            actor_user_id=current_user.user_id,
        )
        return to_session_response(created, scheduled_player_ids=participants or [])

    def list_sessions(
        self,
        team_id: str,
        *,
        current_user: UserRecord,
        status: str | None = None,
        training_type: str | None = None,
        start_date: str | None = None,
        end_date: str | None = None,
    ) -> list[TrainingSessionResponse]:
        """List training sessions for an authorized team."""
        self._require_team_member(team_id, current_user)
        sessions = self._training_repo.list_by_team(
            team_id,
            status=status,
            training_type=training_type,
            start_date=start_date,
            end_date=end_date,
        )
        results: list[TrainingSessionResponse] = []
        for s in sessions:
            att = self._training_repo.get_attendance(s.session_id)
            scheduled = [a.player_id for a in att if a.is_scheduled]
            results.append(to_session_response(s, scheduled_player_ids=scheduled))
        return results

    def update_session(
        self, session_id: str, payload: TrainingSessionUpdate, *, current_user: UserRecord
    ) -> TrainingSessionResponse:
        """Update, complete, or cancel a training session with conflict checks."""
        existing = self._training_repo.get_by_id(session_id)
        if not existing:
            raise NotFoundError("Training session not found.")
        self._require_training_writer(existing.team_id, current_user)

        updates = payload.model_dump(exclude_unset=True)
        next_status = updates.get("status", existing.status)
        if next_status not in _ALLOWED_SESSION_TRANSITIONS[existing.status]:
            raise ValidationDomainError(
                f"Invalid session status transition from '{existing.status}' to '{next_status}'."
            )

        if "coach_user_id" in updates:
            self._validate_coach(existing.team_id, updates["coach_user_id"])

        participant_ids = updates.pop("participant_player_ids", None)
        validated_participants = self._validate_participants(
            existing.team_id, participant_ids, require_active=next_status != SessionStatus.CANCELLED
        )

        next_start = (
            updates["start_time"].astimezone(timezone.utc).isoformat()
            if updates.get("start_time") is not None
            else existing.start_time
        )
        next_end = (
            updates["end_time"].astimezone(timezone.utc).isoformat()
            if updates.get("end_time") is not None
            else existing.end_time
        )
        if updates.get("start_time") is not None:
            if updates["start_time"].tzinfo is None:
                raise ValidationDomainError("start_time must include timezone information.")
            updates["start_time"] = next_start
        if updates.get("end_time") is not None:
            if updates["end_time"].tzinfo is None:
                raise ValidationDomainError("end_time must include timezone information.")
            updates["end_time"] = next_end
        if next_start >= next_end:
            raise ValidationDomainError("start_time must be strictly earlier than end_time.")

        if "title" in updates and updates["title"] is not None:
            updates["title"] = clean_text(updates["title"])
        if "venue" in updates and updates["venue"] is not None:
            updates["venue"] = clean_text(updates["venue"])
        if "description" in updates:
            updates["description"] = clean_optional_text(updates["description"])

        next_venue = updates.get("venue", existing.venue)
        with self._training_repo.db.connect(immediate=True) as conn:
            if next_status != SessionStatus.CANCELLED:
                check_players = validated_participants
                if check_players is None:
                    rows = conn.execute(
                        "SELECT player_id FROM training_attendance WHERE session_id = ? AND is_scheduled = 1",
                        (session_id,),
                    ).fetchall()
                    check_players = [r["player_id"] for r in rows]
                self._scheduling.assert_no_conflicts(
                    conn,
                    team_ids=[existing.team_id],
                    venue=next_venue,
                    start_time=next_start,
                    end_time=next_end,
                    player_ids=check_players or None,
                    exclude_session_id=session_id,
                )
            updated = self._training_repo.update_session_conn(
                conn, session_id, updates, participant_player_ids=validated_participants
            )

        if not updated:
            raise NotFoundError("Training session not found.")
        att = self._training_repo.get_attendance(session_id)
        scheduled = [a.player_id for a in att if a.is_scheduled]
        audit_log("training_session_updated", session_id=session_id, actor_user_id=current_user.user_id)
        return to_session_response(updated, scheduled_player_ids=scheduled)

    def get_session_attendance(
        self, session_id: str, *, current_user: UserRecord
    ) -> list[AttendanceRecordResponse]:
        """Return session attendance roster."""
        session = self._training_repo.get_by_id(session_id)
        if not session:
            raise NotFoundError("Training session not found.")
        self._require_team_member(session.team_id, current_user)

        rows = self._training_repo.get_attendance(session_id)
        responses: list[AttendanceRecordResponse] = []
        for row in rows:
            player = self._player_repo.get_by_id(row.player_id, include_archived=True)
            responses.append(
                AttendanceRecordResponse(
                    session_id=row.session_id,
                    player_id=row.player_id,
                    player_name=player.full_name if player else None,
                    team_id=row.team_id,
                    is_scheduled=row.is_scheduled,
                    status=row.status,
                    remarks=row.remarks,
                    marked_by=row.marked_by,
                    updated_at=row.updated_at,
                )
            )
        return responses

    def mark_session_attendance(
        self, session_id: str, payload: AttendanceBulkUpdate, *, current_user: UserRecord
    ) -> list[AttendanceRecordResponse]:
        """Mark or update training attendance for one or more squad players."""
        session = self._training_repo.get_by_id(session_id)
        if not session:
            raise NotFoundError("Training session not found.")
        self._require_training_writer(session.team_id, current_user)

        if session.status == SessionStatus.CANCELLED:
            raise ValidationDomainError("Cannot record attendance for a cancelled training session.")

        player_ids = [r.player_id for r in payload.records]
        if len(set(player_ids)) != len(player_ids):
            raise ValidationDomainError("Duplicate player entries are not allowed in attendance payload.")

        existing_rows = {
            r.player_id: r for r in self._training_repo.get_attendance(session_id)
        }
        players_map = {}
        for pid in player_ids:
            player = self._player_repo.get_by_id(pid, include_archived=True)
            if not player or player.is_archived:
                raise ValidationDomainError(f"Player '{pid}' does not exist or is archived.")
            if player.team_id != session.team_id:
                raise AuthorizationError("Cannot mark attendance for players from another team.")
            players_map[pid] = player

        now = datetime.now(timezone.utc).isoformat()
        to_save = [
            TrainingAttendanceRecord(
                session_id=session_id,
                player_id=item.player_id,
                team_id=session.team_id,
                is_scheduled=existing_rows[item.player_id].is_scheduled
                if item.player_id in existing_rows
                else False,
                status=item.status,
                remarks=clean_optional_text(item.remarks),
                marked_by=current_user.user_id,
                updated_at=now,
            )
            for item in payload.records
        ]

        saved = self._training_repo.upsert_attendance(session_id, session.team_id, to_save)
        audit_log(
            "training_attendance_marked",
            session_id=session_id,
            team_id=session.team_id,
            count=len(payload.records),
            actor_user_id=current_user.user_id,
        )
        return [
            AttendanceRecordResponse(
                session_id=row.session_id,
                player_id=row.player_id,
                player_name=players_map[row.player_id].full_name
                if row.player_id in players_map
                else (
                    self._player_repo.get_by_id(row.player_id, include_archived=True).full_name
                    if self._player_repo.get_by_id(row.player_id, include_archived=True)
                    else None
                ),
                team_id=row.team_id,
                is_scheduled=row.is_scheduled,
                status=row.status,
                remarks=row.remarks,
                marked_by=row.marked_by,
                updated_at=row.updated_at,
            )
            for row in saved
        ]

    def get_player_attendance(
        self,
        player_id: str,
        *,
        current_user: UserRecord,
        start_date: str | None = None,
        end_date: str | None = None,
    ) -> PlayerAttendanceSummaryResponse:
        """Return player attendance history and percentage with strict player privacy enforcement."""
        player = self._player_repo.get_by_id(player_id, include_archived=True)
        if not player:
            raise NotFoundError("Player not found.")

        self._require_team_member(player.team_id, current_user)

        # Enforce self-only privacy for Player role using trusted DB link (never user_id == player_id).
        if current_user.role == UserRole.PLAYER:
            is_self = (
                player.linked_user_id is not None
                and player.linked_user_id == current_user.user_id
                and current_user.player_id == player.player_id
            )
            if not is_self:
                raise AuthorizationError("Players may only view their own training attendance.")

        rows = self._training_repo.list_player_attendance(
            player_id, start_date=start_date, end_date=end_date
        )
        summary = compute_attendance_summary(rows)
        history = [
            PlayerAttendanceHistoryItem(
                session_id=r["session_id"],
                title=r["title"],
                training_type=r["training_type"],
                venue=r["venue"],
                start_time=r["start_time"],
                end_time=r["end_time"],
                session_status=r["session_status"],
                is_scheduled=bool(r["is_scheduled"]),
                status=r["status"],
                remarks=r["remarks"],
            )
            for r in rows
        ]
        return PlayerAttendanceSummaryResponse(
            player_id=player.player_id,
            player_name=player.full_name,
            summary=summary,
            records=history,
        )
