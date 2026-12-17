"""Database and repository dependency providers."""

from functools import lru_cache

from fastapi import Depends

from app.core.config import Settings, get_settings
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
from app.repositories.dynamodb_client import get_dynamo_manager
from app.repositories.factory import (
    RepositoryBundle,
    build_dynamo_bundle,
    build_sqlite_bundle,
)
from app.repositories.sqlite_db import SqliteDatabase


@lru_cache
def _get_sqlite_db(db_path: str) -> SqliteDatabase:
    db = SqliteDatabase(db_path)
    db.initialize()
    return db


def get_database(settings: Settings = Depends(get_settings)) -> SqliteDatabase:
    """Provide initialized SQLite database instance (legacy helper / SQLite test support)."""
    return _get_sqlite_db(str(settings.resolved_db_path))


def get_repository_bundle(settings: Settings = Depends(get_settings)) -> RepositoryBundle:
    """Provide unified repository bundle configured by `DATABASE_BACKEND` without mixing backends."""
    if settings.database_backend == "dynamodb":
        return build_dynamo_bundle(get_dynamo_manager(settings))
    return build_sqlite_bundle(_get_sqlite_db(str(settings.resolved_db_path)))


def get_user_repository(
    bundle: RepositoryBundle = Depends(get_repository_bundle),
) -> UserRepository:
    """Provide UserRepository instance."""
    return bundle.user_repo


def get_team_repository(
    bundle: RepositoryBundle = Depends(get_repository_bundle),
) -> TeamRepository:
    """Provide TeamRepository instance."""
    return bundle.team_repo


def get_player_repository(
    bundle: RepositoryBundle = Depends(get_repository_bundle),
) -> PlayerRepository:
    """Provide PlayerRepository instance."""
    return bundle.player_repo


def get_match_repository(
    bundle: RepositoryBundle = Depends(get_repository_bundle),
) -> MatchRepository:
    """Provide MatchRepository instance."""
    return bundle.match_repo


def get_performance_repository(
    bundle: RepositoryBundle = Depends(get_repository_bundle),
) -> PerformanceRepository:
    """Provide PerformanceRepository instance."""
    return bundle.performance_repo


def get_training_repository(
    bundle: RepositoryBundle = Depends(get_repository_bundle),
) -> TrainingRepository:
    """Provide TrainingRepository instance."""
    return bundle.training_repo


def get_ai_repository(
    bundle: RepositoryBundle = Depends(get_repository_bundle),
) -> AiRepository:
    """Provide AiRepository instance."""
    return bundle.ai_repo


def get_training_plan_repository(
    bundle: RepositoryBundle = Depends(get_repository_bundle),
) -> TrainingPlanRepository:
    """Provide TrainingPlanRepository instance."""
    return bundle.training_plan_repo
