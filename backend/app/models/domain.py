"""Internal domain entities and enumerations for TeamPulse."""

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any


class UserRole(StrEnum):
    """Supported application roles."""

    ADMIN = "admin"
    MANAGER = "manager"
    COACH = "coach"
    PLAYER = "player"


class PlayingRole(StrEnum):
    """Cricket playing roles."""

    BATSMAN = "batsman"
    BOWLER = "bowler"
    ALL_ROUNDER = "all_rounder"
    WICKET_KEEPER = "wicket_keeper"


class PlayerStatus(StrEnum):
    """Player squad availability status."""

    ACTIVE = "active"
    INJURED = "injured"
    INACTIVE = "inactive"


def default_career_summary() -> dict[str, int | float]:
    """Return initialized cricket career statistics summary."""
    return {
        "matches": 0,
        "runs": 0,
        "balls_faced": 0,
        "fours": 0,
        "sixes": 0,
        "not_outs": 0,
        "overs_bowled": 0.0,
        "wickets": 0,
        "runs_conceded": 0,
        "catches": 0,
    }


@dataclass
class UserRecord:
    """Domain representation of an application user."""

    user_id: str
    email: str
    full_name: str
    password_hash: str
    role: UserRole
    team_ids: list[str] = field(default_factory=list)
    player_id: str | None = None
    is_active: bool = True
    created_at: str = ""
    updated_at: str = ""


@dataclass
class RefreshSessionRecord:
    """Domain representation of a tracked refresh token."""

    jti: str
    user_id: str
    expires_at: int
    revoked: bool = False
    created_at: str = ""


@dataclass
class TeamRecord:
    """Domain representation of a cricket team."""

    team_id: str
    name: str
    club_or_academy: str | None
    sport_type: str
    age_group_or_division: str | None
    manager_user_id: str
    coach_user_ids: list[str] = field(default_factory=list)
    season: str | None = None
    created_at: str = ""
    updated_at: str = ""


@dataclass
class PlayerRecord:
    """Domain representation of a cricket player profile."""

    player_id: str
    team_id: str
    full_name: str
    playing_role: PlayingRole
    status: PlayerStatus = PlayerStatus.ACTIVE
    linked_user_id: str | None = None
    sport_type: str = "cricket"
    jersey_number: int | None = None
    date_of_birth: str | None = None
    batting_style: str | None = None
    bowling_style: str | None = None
    career_summary: dict[str, Any] = field(default_factory=default_career_summary)
    is_archived: bool = False
    archived_at: str | None = None
    created_at: str = ""
    updated_at: str = ""
