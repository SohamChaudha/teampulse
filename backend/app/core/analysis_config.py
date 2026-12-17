"""Documented, configurable thresholds and evidence rules for Phase 6 cricket analytics."""

from dataclasses import dataclass


@dataclass(frozen=True)
class AnalysisThresholds:
    """
    Documented statistical sufficiency and pattern-detection thresholds.

    All thresholds are deterministic team-coaching heuristics for TeamPulse and are
    never presented as universal cricket laws or medical/injury indicators.
    """

    # Sample-size and evidence sufficiency rules
    default_recent_matches: int = 5
    min_innings_low_confidence: int = 3
    min_innings_sufficient: int = 5
    min_innings_per_window_for_trend: int = 3
    min_dismissals_for_average: int = 2
    min_attendance_sessions_pattern: int = 4
    min_attendance_sessions_sufficient: int = 5
    min_post_plan_matches_sufficient: int = 2
    attendance_window_days: int = 30

    # Training plan duration bounds
    plan_min_duration_days: int = 1
    plan_max_duration_days: int = 28

    # Batting pattern thresholds
    batting_avg_decline_pct: float = 20.0
    batting_avg_decline_min_runs: float = 5.0
    t10_t20_strike_rate_decline: float = 15.0
    odi_custom_strike_rate_decline: float = 10.0
    batting_inconsistency_cv: float = 0.85
    single_digit_dismissal_ratio: float = 0.40
    inconsistency_low_score_cutoff: int = 10

    # Bowling pattern thresholds
    bowling_economy_increase_rpo: float = 1.0
    bowling_sr_worsening_pct: float = 25.0
    wicketless_min_spells: int = 3
    wicketless_min_deliveries: int = 36

    # Training attendance and positive trend thresholds
    low_attendance_threshold_pct: float = 70.0
    improving_form_gain_pct: float = 15.0


DEFAULT_ANALYSIS_THRESHOLDS = AnalysisThresholds()
