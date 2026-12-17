"""Database and repository dependency providers."""

from functools import lru_cache
from fastapi import Depends

from app.core.config import Settings, get_settings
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
from app.repositories.match_repository import SqliteMatchRepository
from app.repositories.performance_repository import SqlitePerformanceRepository
from app.repositories.player_repository import SqlitePlayerRepository
from app.repositories.sqlite_db import SqliteDatabase
from app.repositories.team_repository import SqliteTeamRepository
from app.repositories.training_plan_repository import SqliteTrainingPlanRepository
from app.repositories.training_repository import SqliteTrainingRepository
from app.repositories.user_repository import SqliteUserRepository


@lru_cache
def _get_sqlite_db(db_path: str) -> SqliteDatabase:
    db = SqliteDatabase(db_path)
    db.initialize()
    return db


def get_database(settings: Settings = Depends(get_settings)) -> SqliteDatabase:
    """Provide initialized SQLite database instance."""
    return _get_sqlite_db(str(settings.resolved_db_path))


def get_user_repository(db: SqliteDatabase = Depends(get_database)) -> UserRepository:
    """Provide UserRepository instance."""
    return SqliteUserRepository(db)


def get_team_repository(db: SqliteDatabase = Depends(get_database)) -> TeamRepository:
    """Provide TeamRepository instance."""
    return SqliteTeamRepository(db)


def get_player_repository(db: SqliteDatabase = Depends(get_database)) -> PlayerRepository:
    """Provide PlayerRepository instance."""
    return SqlitePlayerRepository(db)


def get_match_repository(db: SqliteDatabase = Depends(get_database)) -> MatchRepository:
    """Provide MatchRepository instance."""
    return SqliteMatchRepository(db)


def get_performance_repository(
    db: SqliteDatabase = Depends(get_database),
) -> PerformanceRepository:
    """Provide PerformanceRepository instance."""
    return SqlitePerformanceRepository(db)


def get_training_repository(db: SqliteDatabase = Depends(get_database)) -> TrainingRepository:
    """Provide TrainingRepository instance."""
    return SqliteTrainingRepository(db)


def get_ai_repository(db: SqliteDatabase = Depends(get_database)) -> AiRepository:
    """Provide AiRepository instance."""
    return SqliteAiRepository(db)


def get_training_plan_repository(
    db: SqliteDatabase = Depends(get_database),
) -> TrainingPlanRepository:
    """Provide TrainingPlanRepository instance."""
    return SqliteTrainingPlanRepository(db)
