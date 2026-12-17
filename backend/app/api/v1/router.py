"""Top-level API v1 router."""

from fastapi import APIRouter

from app.api.v1.ai import router as ai_router
from app.api.v1.auth import router as auth_router
from app.api.v1.matches import router as matches_router
from app.api.v1.players import router as players_router
from app.api.v1.stats import router as stats_router
from app.api.v1.teams import router as teams_router
from app.api.v1.training import router as training_router
from app.api.v1.training_plans import router as training_plans_router
from app.api.v1.users import router as users_router

api_v1_router = APIRouter()
api_v1_router.include_router(auth_router)
api_v1_router.include_router(users_router)
api_v1_router.include_router(teams_router)
api_v1_router.include_router(players_router)
api_v1_router.include_router(matches_router)
api_v1_router.include_router(stats_router)
api_v1_router.include_router(training_router)
api_v1_router.include_router(training_plans_router)
api_v1_router.include_router(ai_router)
