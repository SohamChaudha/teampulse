"""AWS DynamoDB repository implementations for TeamPulse."""

from app.repositories.dynamodb.ai_repository import DynamoAiRepository
from app.repositories.dynamodb.match_repository import DynamoMatchRepository
from app.repositories.dynamodb.performance_repository import DynamoPerformanceRepository
from app.repositories.dynamodb.player_repository import DynamoPlayerRepository
from app.repositories.dynamodb.team_repository import DynamoTeamRepository
from app.repositories.dynamodb.training_plan_repository import DynamoTrainingPlanRepository
from app.repositories.dynamodb.training_repository import DynamoTrainingRepository
from app.repositories.dynamodb.user_repository import DynamoUserRepository

__all__ = [
    "DynamoAiRepository",
    "DynamoMatchRepository",
    "DynamoPerformanceRepository",
    "DynamoPlayerRepository",
    "DynamoTeamRepository",
    "DynamoTrainingPlanRepository",
    "DynamoTrainingRepository",
    "DynamoUserRepository",
]
