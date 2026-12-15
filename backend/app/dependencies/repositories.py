"""Database and repository dependency providers."""

from functools import lru_cache
from fastapi import Depends

from app.core.config import Settings, get_settings
from app.repositories.base import PlayerRepository, TeamRepository, UserRepository
from app.repositories.player_repository import SqlitePlayerRepository
from app.repositories.sqlite_db import SqliteDatabase
from app.repositories.team_repository import SqliteTeamRepository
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
