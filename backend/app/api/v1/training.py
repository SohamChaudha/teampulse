"""Training session scheduling and attendance endpoints."""

from fastapi import APIRouter, Depends, Query, status

from app.dependencies.auth import get_current_user, require_csrf, require_roles
from app.dependencies.repositories import (
    get_player_repository,
    get_team_repository,
    get_training_repository,
    get_user_repository,
)
from app.models.domain import SessionStatus, TrainingType, UserRecord, UserRole
from app.repositories.base import (
    PlayerRepository,
    TeamRepository,
    TrainingRepository,
    UserRepository,
)
from app.schemas.training import (
    AttendanceBulkUpdate,
    AttendanceRecordResponse,
    PlayerAttendanceSummaryResponse,
    TrainingSessionCreate,
    TrainingSessionResponse,
    TrainingSessionUpdate,
)
from app.services.training_service import TrainingService

router = APIRouter(tags=["Training"])


def get_training_service(
    training_repo: TrainingRepository = Depends(get_training_repository),
    team_repo: TeamRepository = Depends(get_team_repository),
    player_repo: PlayerRepository = Depends(get_player_repository),
    user_repo: UserRepository = Depends(get_user_repository),
) -> TrainingService:
    """Provide TrainingService instance."""
    return TrainingService(
        training_repo=training_repo,
        team_repo=team_repo,
        player_repo=player_repo,
        user_repo=user_repo,
    )


@router.post(
    "/teams/{team_id}/training/sessions",
    response_model=TrainingSessionResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_csrf)],
)
def create_training_session(
    team_id: str,
    payload: TrainingSessionCreate,
    current_user: UserRecord = Depends(
        require_roles(UserRole.ADMIN, UserRole.MANAGER, UserRole.COACH)
    ),
    service: TrainingService = Depends(get_training_service),
) -> TrainingSessionResponse:
    """Schedule a cricket training session."""
    return service.create_session(team_id, payload, current_user=current_user)


@router.get("/teams/{team_id}/training/sessions", response_model=list[TrainingSessionResponse])
def list_training_sessions(
    team_id: str,
    session_status: SessionStatus | None = Query(default=None, alias="status"),
    training_type: TrainingType | None = Query(default=None),
    start_date: str | None = Query(default=None, max_length=64),
    end_date: str | None = Query(default=None, max_length=64),
    current_user: UserRecord = Depends(get_current_user),
    service: TrainingService = Depends(get_training_service),
) -> list[TrainingSessionResponse]:
    """List training sessions for an authorized team."""
    return service.list_sessions(
        team_id,
        current_user=current_user,
        status=str(session_status) if session_status else None,
        training_type=str(training_type) if training_type else None,
        start_date=start_date,
        end_date=end_date,
    )


@router.put(
    "/training/sessions/{session_id}",
    response_model=TrainingSessionResponse,
    dependencies=[Depends(require_csrf)],
)
def update_training_session(
    session_id: str,
    payload: TrainingSessionUpdate,
    current_user: UserRecord = Depends(
        require_roles(UserRole.ADMIN, UserRole.MANAGER, UserRole.COACH)
    ),
    service: TrainingService = Depends(get_training_service),
) -> TrainingSessionResponse:
    """Update, complete, or cancel a training session."""
    return service.update_session(session_id, payload, current_user=current_user)


@router.get(
    "/training/sessions/{session_id}/attendance",
    response_model=list[AttendanceRecordResponse],
)
def get_session_attendance(
    session_id: str,
    current_user: UserRecord = Depends(get_current_user),
    service: TrainingService = Depends(get_training_service),
) -> list[AttendanceRecordResponse]:
    """Retrieve attendance roster for a training session."""
    return service.get_session_attendance(session_id, current_user=current_user)


@router.put(
    "/training/sessions/{session_id}/attendance",
    response_model=list[AttendanceRecordResponse],
    dependencies=[Depends(require_csrf)],
)
def mark_session_attendance(
    session_id: str,
    payload: AttendanceBulkUpdate,
    current_user: UserRecord = Depends(
        require_roles(UserRole.ADMIN, UserRole.MANAGER, UserRole.COACH)
    ),
    service: TrainingService = Depends(get_training_service),
) -> list[AttendanceRecordResponse]:
    """Mark or update attendance records for a training session."""
    return service.mark_session_attendance(session_id, payload, current_user=current_user)


@router.get(
    "/players/{player_id}/attendance",
    response_model=PlayerAttendanceSummaryResponse,
)
def get_player_attendance(
    player_id: str,
    start_date: str | None = Query(default=None, max_length=64),
    end_date: str | None = Query(default=None, max_length=64),
    current_user: UserRecord = Depends(get_current_user),
    service: TrainingService = Depends(get_training_service),
) -> PlayerAttendanceSummaryResponse:
    """Retrieve a player's training attendance summary and history."""
    return service.get_player_attendance(
        player_id, current_user=current_user, start_date=start_date, end_date=end_date
    )
