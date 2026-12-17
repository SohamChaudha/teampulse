"""Training plan persistence, revision, approval, and session scheduling endpoints."""

from fastapi import APIRouter, Depends, Query, status

from app.api.v1.training import get_training_service
from app.dependencies.auth import get_current_user, require_csrf, require_roles
from app.dependencies.repositories import (
    get_performance_repository,
    get_player_repository,
    get_team_repository,
    get_training_plan_repository,
    get_training_repository,
)
from app.models.domain import MatchFormat, TrainingPlanStatus, UserRecord, UserRole
from app.repositories.base import (
    PerformanceRepository,
    PlayerRepository,
    TeamRepository,
    TrainingPlanRepository,
    TrainingRepository,
)
from app.schemas.training_plan import (
    PlayerImprovementSummary,
    TrainingPlanCreate,
    TrainingPlanProgressReport,
    TrainingPlanResponse,
    TrainingPlanScheduleRequest,
    TrainingPlanScheduleResponse,
    TrainingPlanUpdate,
)
from app.services.analysis_engine import AnalysisEngineService
from app.services.improvement_tracking_service import ImprovementTrackingService
from app.services.training_plan_service import TrainingPlanService
from app.services.training_service import TrainingService

router = APIRouter(tags=["Training Plans"])


def get_training_plan_service(
    plan_repo: TrainingPlanRepository = Depends(get_training_plan_repository),
    team_repo: TeamRepository = Depends(get_team_repository),
    player_repo: PlayerRepository = Depends(get_player_repository),
    training_service: TrainingService = Depends(get_training_service),
) -> TrainingPlanService:
    """Provide TrainingPlanService instance."""
    return TrainingPlanService(
        plan_repo=plan_repo,
        team_repo=team_repo,
        player_repo=player_repo,
        training_service=training_service,
    )


def get_improvement_tracking_service(
    plan_repo: TrainingPlanRepository = Depends(get_training_plan_repository),
    team_repo: TeamRepository = Depends(get_team_repository),
    player_repo: PlayerRepository = Depends(get_player_repository),
    perf_repo: PerformanceRepository = Depends(get_performance_repository),
    training_repo: TrainingRepository = Depends(get_training_repository),
) -> ImprovementTrackingService:
    """Provide ImprovementTrackingService instance."""
    engine = AnalysisEngineService(
        perf_repo=perf_repo,
        player_repo=player_repo,
        team_repo=team_repo,
        training_repo=training_repo,
    )
    return ImprovementTrackingService(
        plan_repo=plan_repo,
        team_repo=team_repo,
        player_repo=player_repo,
        perf_repo=perf_repo,
        training_repo=training_repo,
        analysis_engine=engine,
    )


@router.post(
    "/teams/{team_id}/training-plans",
    response_model=TrainingPlanResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[
        Depends(require_roles(UserRole.ADMIN, UserRole.MANAGER, UserRole.COACH)),
        Depends(require_csrf),
    ],
)
def create_training_plan(
    team_id: str,
    payload: TrainingPlanCreate,
    current_user: UserRecord = Depends(get_current_user),
    service: TrainingPlanService = Depends(get_training_plan_service),
) -> TrainingPlanResponse:
    """Save a draft personalized or group training plan."""
    return service.create_plan(team_id, payload, current_user=current_user)


@router.get("/teams/{team_id}/training-plans", response_model=list[TrainingPlanResponse])
def list_training_plans(
    team_id: str,
    player_id: str | None = Query(default=None, max_length=64),
    plan_status: TrainingPlanStatus | None = Query(default=None, alias="status"),
    current_user: UserRecord = Depends(get_current_user),
    service: TrainingPlanService = Depends(get_training_plan_service),
) -> list[TrainingPlanResponse]:
    """List saved training plans for an authorized team (Players see only plans targeting themselves)."""
    return service.list_plans(
        team_id,
        current_user=current_user,
        player_id=player_id,
        status=str(plan_status) if plan_status else None,
    )


@router.get("/training-plans/{plan_id}", response_model=TrainingPlanResponse)
def get_training_plan(
    plan_id: str,
    current_user: UserRecord = Depends(get_current_user),
    service: TrainingPlanService = Depends(get_training_plan_service),
) -> TrainingPlanResponse:
    """Get training plan details including approval metadata and linked sessions."""
    return service.get_plan(plan_id, current_user=current_user)


@router.put(
    "/training-plans/{plan_id}",
    response_model=TrainingPlanResponse,
    dependencies=[
        Depends(require_roles(UserRole.ADMIN, UserRole.MANAGER, UserRole.COACH)),
        Depends(require_csrf),
    ],
)
def update_training_plan(
    plan_id: str,
    payload: TrainingPlanUpdate,
    current_user: UserRecord = Depends(get_current_user),
    service: TrainingPlanService = Depends(get_training_plan_service),
) -> TrainingPlanResponse:
    """Adjust draft or approved training plan activities/objectives (bumps version)."""
    return service.update_plan(plan_id, payload, current_user=current_user)


@router.post(
    "/training-plans/{plan_id}/approve",
    response_model=TrainingPlanResponse,
    dependencies=[
        Depends(require_roles(UserRole.ADMIN, UserRole.MANAGER, UserRole.COACH)),
        Depends(require_csrf),
    ],
)
def approve_training_plan(
    plan_id: str,
    current_user: UserRecord = Depends(get_current_user),
    service: TrainingPlanService = Depends(get_training_plan_service),
) -> TrainingPlanResponse:
    """Approve a draft training plan for execution/scheduling."""
    return service.approve_plan(plan_id, current_user=current_user)


@router.post(
    "/training-plans/{plan_id}/complete",
    response_model=TrainingPlanResponse,
    dependencies=[
        Depends(require_roles(UserRole.ADMIN, UserRole.MANAGER, UserRole.COACH)),
        Depends(require_csrf),
    ],
)
def complete_training_plan(
    plan_id: str,
    current_user: UserRecord = Depends(get_current_user),
    service: TrainingPlanService = Depends(get_training_plan_service),
) -> TrainingPlanResponse:
    """Mark an approved or active training plan as completed."""
    return service.complete_plan(plan_id, current_user=current_user)


@router.post(
    "/training-plans/{plan_id}/cancel",
    response_model=TrainingPlanResponse,
    dependencies=[
        Depends(require_roles(UserRole.ADMIN, UserRole.MANAGER, UserRole.COACH)),
        Depends(require_csrf),
    ],
)
def cancel_training_plan(
    plan_id: str,
    current_user: UserRecord = Depends(get_current_user),
    service: TrainingPlanService = Depends(get_training_plan_service),
) -> TrainingPlanResponse:
    """Cancel a draft, approved, or active training plan."""
    return service.cancel_plan(plan_id, current_user=current_user)


@router.post(
    "/training-plans/{plan_id}/schedule",
    response_model=TrainingPlanScheduleResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[
        Depends(require_roles(UserRole.ADMIN, UserRole.MANAGER, UserRole.COACH)),
        Depends(require_csrf),
    ],
)
def schedule_training_plan_activity(
    plan_id: str,
    payload: TrainingPlanScheduleRequest,
    current_user: UserRecord = Depends(get_current_user),
    service: TrainingPlanService = Depends(get_training_plan_service),
) -> TrainingPlanScheduleResponse:
    """Schedule an approved/active plan activity into a real training session with conflict checks."""
    return service.schedule_plan_session(plan_id, payload, current_user=current_user)


@router.get(
    "/training-plans/{plan_id}/progress",
    response_model=TrainingPlanProgressReport,
)
def get_training_plan_progress(
    plan_id: str,
    match_format: MatchFormat | None = Query(default=None, alias="format"),
    end_date: str | None = Query(default=None, max_length=64),
    current_user: UserRecord = Depends(get_current_user),
    service: ImprovementTrackingService = Depends(get_improvement_tracking_service),
) -> TrainingPlanProgressReport:
    """Compare baseline evidence against post-plan performance and linked session attendance."""
    return service.evaluate_plan_progress(
        plan_id,
        current_user=current_user,
        match_format=str(match_format) if match_format else None,
        end_date=end_date,
    )


@router.get(
    "/players/{player_id}/progress",
    response_model=PlayerImprovementSummary,
)
def get_player_improvement_progress(
    player_id: str,
    match_format: MatchFormat | None = Query(default=None, alias="format"),
    baseline_start: str | None = Query(default=None, max_length=64),
    baseline_end: str | None = Query(default=None, max_length=64),
    recent_matches: int = Query(default=5, ge=2, le=20),
    current_user: UserRecord = Depends(get_current_user),
    service: ImprovementTrackingService = Depends(get_improvement_tracking_service),
) -> PlayerImprovementSummary:
    """Retrieve baseline vs recent/post-plan progression summary for an authorized player."""
    return service.track_player_progress(
        player_id,
        current_user=current_user,
        match_format=str(match_format) if match_format else None,
        baseline_start=baseline_start,
        baseline_end=baseline_end,
        recent_matches=recent_matches,
    )
