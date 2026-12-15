"""Top-level API v1 router."""

from fastapi import APIRouter

from app.api.v1.auth import router as auth_router
from app.api.v1.players import router as players_router
from app.api.v1.teams import router as teams_router

api_v1_router = APIRouter()
api_v1_router.include_router(auth_router)
api_v1_router.include_router(teams_router)
api_v1_router.include_router(players_router)
