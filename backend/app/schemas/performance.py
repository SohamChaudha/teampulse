"""Cricket match performance schemas with strict validation."""

from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.models.domain import BattingStatus, BowlingStatus, DismissalStatus


class PerformanceUpsertRequest(BaseModel):
    """Create or update a player's single-innings batting, bowling, and fielding record."""

    model_config = ConfigDict(extra="forbid")

    innings_number: Literal[1] = 1

    batting_status: BattingStatus = BattingStatus.NOT_BATTED
    runs_scored: int = Field(default=0, ge=0, le=500)
    balls_faced: int = Field(default=0, ge=0, le=500)
    fours: int = Field(default=0, ge=0, le=100)
    sixes: int = Field(default=0, ge=0, le=100)
    dismissal_status: DismissalStatus | None = None

    bowling_status: BowlingStatus = BowlingStatus.DID_NOT_BOWL
    legal_deliveries: int = Field(default=0, ge=0, le=600)
    runs_conceded: int = Field(default=0, ge=0, le=500)
    wickets_taken: int = Field(default=0, ge=0, le=10)
    maidens: int = Field(default=0, ge=0, le=100)

    catches: int = Field(default=0, ge=0, le=15)
    run_outs: int = Field(default=0, ge=0, le=15)
    stumpings: int = Field(default=0, ge=0, le=15)

    @model_validator(mode="after")
    def validate_cricket_consistency(self) -> "PerformanceUpsertRequest":
        if self.batting_status != BattingStatus.BATTED:
            if (
                self.runs_scored != 0
                or self.balls_faced != 0
                or self.fours != 0
                or self.sixes != 0
                or self.dismissal_status is not None
            ):
                raise ValueError(
                    "Batting stats and dismissal_status must be zero/null unless batting_status is 'batted'."
                )
        else:
            if self.dismissal_status is None:
                raise ValueError("dismissal_status is required when batting_status is 'batted'.")
            if (self.fours * 4 + self.sixes * 6) > self.runs_scored:
                raise ValueError("Boundary runs (4s and 6s) cannot exceed total runs_scored.")
            if self.runs_scored > 0 and self.balls_faced == 0:
                raise ValueError("runs_scored cannot be positive when balls_faced is 0.")

        if self.bowling_status == BowlingStatus.DID_NOT_BOWL:
            if (
                self.legal_deliveries != 0
                or self.runs_conceded != 0
                or self.wickets_taken != 0
                or self.maidens != 0
            ):
                raise ValueError(
                    "Bowling stats must be zero when bowling_status is 'did_not_bowl'."
                )
        else:
            if self.legal_deliveries <= 0:
                raise ValueError("legal_deliveries must be positive when bowling_status is 'bowled'.")
            if self.maidens * 6 > self.legal_deliveries:
                raise ValueError("Maiden overs cannot exceed total overs bowled.")

        return self


class PerformanceResponse(BaseModel):
    """Serialized player performance record with backend-computed match rates."""

    performance_id: str
    match_id: str
    player_id: str
    player_name: str | None = None
    team_id: str
    innings_number: int

    batting_status: BattingStatus
    runs_scored: int
    balls_faced: int
    fours: int
    sixes: int
    dismissal_status: DismissalStatus | None = None
    strike_rate: float | None = None

    bowling_status: BowlingStatus
    legal_deliveries: int
    overs_bowled: str
    runs_conceded: int
    wickets_taken: int
    maidens: int
    economy_rate: float | None = None

    catches: int
    run_outs: int
    stumpings: int
    created_at: str
    updated_at: str
