"""Unified repository factory switching cleanly between SQLite and AWS DynamoDB."""

from dataclasses import dataclass
from typing import Literal

from app.core.config import Settings
from app.repositories.ai_repository import SqliteAiRepository
from app.repositories.base import (
    AiRepository,
    MatchRepository,
    PerformanceRepository,
    PlayerRepository,
    TeamRepository,
    TrainingPlanRepository,
    TrainingRepository,
    UserRepository,
)
from app.repositories.dynamodb import (
    DynamoAiRepository,
    DynamoMatchRepository,
    DynamoPerformanceRepository,
    DynamoPlayerRepository,
    DynamoTeamRepository,
    DynamoTrainingPlanRepository,
    DynamoTrainingRepository,
    DynamoUserRepository,
)
from app.repositories.dynamodb_client import DynamoDbClientManager, get_dynamo_manager
from app.repositories.match_repository import SqliteMatchRepository
from app.repositories.performance_repository import SqlitePerformanceRepository
from app.repositories.player_repository import SqlitePlayerRepository
from app.repositories.sqlite_db import SqliteDatabase
from app.repositories.team_repository import SqliteTeamRepository
from app.repositories.training_plan_repository import SqliteTrainingPlanRepository
from app.repositories.training_repository import SqliteTrainingRepository
from app.repositories.user_repository import SqliteUserRepository


@dataclass(slots=True)
class RepositoryBundle:
    """Cohesive set of all eight application repositories backed by one database engine."""

    backend: Literal["sqlite", "dynamodb"]
    user_repo: UserRepository
    team_repo: TeamRepository
    player_repo: PlayerRepository
    match_repo: MatchRepository
    performance_repo: PerformanceRepository
    training_repo: TrainingRepository
    ai_repo: AiRepository
    training_plan_repo: TrainingPlanRepository


def build_sqlite_bundle(db: SqliteDatabase) -> RepositoryBundle:
    """Instantiate all eight repositories backed by SQLite."""
    return RepositoryBundle(
        backend="sqlite",
        user_repo=SqliteUserRepository(db),
        team_repo=SqliteTeamRepository(db),
        player_repo=SqlitePlayerRepository(db),
        match_repo=SqliteMatchRepository(db),
        performance_repo=SqlitePerformanceRepository(db),
        training_repo=SqliteTrainingRepository(db),
        ai_repo=SqliteAiRepository(db),
        training_plan_repo=SqliteTrainingPlanRepository(db),
    )


def build_dynamo_bundle(manager: DynamoDbClientManager) -> RepositoryBundle:
    """Instantiate all eight repositories backed by AWS DynamoDB."""
    match_repo = DynamoMatchRepository(manager)
    player_repo = DynamoPlayerRepository(manager)
    return RepositoryBundle(
        backend="dynamodb",
        user_repo=DynamoUserRepository(manager),
        team_repo=DynamoTeamRepository(manager),
        player_repo=player_repo,
        match_repo=match_repo,
        performance_repo=DynamoPerformanceRepository(
            manager, match_repo=match_repo, player_repo=player_repo
        ),
        training_repo=DynamoTrainingRepository(manager),
        ai_repo=DynamoAiRepository(manager),
        training_plan_repo=DynamoTrainingPlanRepository(manager),
    )


def build_repository_bundle(
    settings: Settings,
    *,
    sqlite_db: SqliteDatabase | None = None,
    dynamo_manager: DynamoDbClientManager | None = None,
) -> RepositoryBundle:
    """Select the unified repository bundle configured by application settings."""
    if settings.database_backend == "dynamodb":
        manager = dynamo_manager or get_dynamo_manager(settings)
        return build_dynamo_bundle(manager)

    db = sqlite_db or SqliteDatabase(settings.resolved_db_path)
    if sqlite_db is None:
        db.initialize()
    return build_sqlite_bundle(db)
