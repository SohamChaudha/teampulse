"""FastAPI application entrypoint for TeamPulse."""

from contextlib import asynccontextmanager
from typing import AsyncIterator

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1.router import api_v1_router
from app.core.config import get_settings, validate_jwt_secret
from app.core.exceptions import register_exception_handlers
from app.repositories.dynamodb_client import get_dynamo_manager
from app.repositories.sqlite_db import SqliteDatabase


@asynccontextmanager
async def lifespan(application: FastAPI) -> AsyncIterator[None]:
    """Initialize configured database backend and validate production security settings."""
    settings_provider = application.dependency_overrides.get(get_settings, get_settings)
    settings = settings_provider()
    if settings.app_env == "production":
        validate_jwt_secret(settings.jwt_secret_key)
    if settings.database_backend == "dynamodb":
        manager = get_dynamo_manager(settings)
        if settings.dynamodb_verify_on_startup:
            manager.verify_connectivity(check_all_tables=True)
        try:
            yield
        finally:
            manager.close()
    else:
        db = SqliteDatabase(settings.resolved_db_path)
        db.initialize()
        yield


def create_app() -> FastAPI:
    """Create and configure the FastAPI application."""
    settings = get_settings()

    application = FastAPI(
        title=settings.app_name,
        version="0.3.0",
        debug=settings.app_debug,
        lifespan=lifespan,
    )

    application.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins_list,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Content-Type", "X-CSRF-Token"],
    )

    register_exception_handlers(application)

    @application.get("/health", tags=["System"])
    def health_check() -> dict[str, str]:
        """Basic liveness endpoint."""
        return {
            "status": "ok",
            "app": settings.app_name,
            "environment": settings.app_env,
        }

    application.include_router(api_v1_router, prefix=settings.api_v1_prefix)

    return application


app = create_app()
