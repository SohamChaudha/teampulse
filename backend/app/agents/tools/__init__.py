"""Google ADK function tools package for TeamPulse."""

from collections.abc import Callable
from typing import Any

from app.agents.tools.action_tools import (
    ACTION_TOOLS,
    check_scheduling_availability,
    execute_confirmed_schedule_action,
    propose_schedule_match,
    propose_schedule_training,
)
from app.agents.tools.coaching_tools import (
    COACHING_TOOLS,
    analyze_player_performance,
    analyze_team_performance,
    compare_team_players,
    propose_approve_training_plan,
    propose_schedule_training_plan,
    propose_training_plan,
    track_training_progress,
)
from app.agents.tools.read_tools import (
    READ_ONLY_TOOLS,
    get_player_details_and_stats,
    get_team_overview,
    list_or_get_matches,
    list_team_players,
    list_training_and_attendance,
)

ALL_AGENT_TOOLS: list[Callable[..., Any]] = [*READ_ONLY_TOOLS, *ACTION_TOOLS, *COACHING_TOOLS]

__all__ = [
    "ACTION_TOOLS",
    "ALL_AGENT_TOOLS",
    "COACHING_TOOLS",
    "READ_ONLY_TOOLS",
    "analyze_player_performance",
    "analyze_team_performance",
    "check_scheduling_availability",
    "compare_team_players",
    "execute_confirmed_schedule_action",
    "get_player_details_and_stats",
    "get_team_overview",
    "list_or_get_matches",
    "list_team_players",
    "list_training_and_attendance",
    "propose_approve_training_plan",
    "propose_schedule_match",
    "propose_schedule_training",
    "propose_schedule_training_plan",
    "propose_training_plan",
    "track_training_progress",
]
