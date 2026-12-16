"""Pure deterministic cricket statistics and overs conversion helpers (reusable for Phase 5 ADK)."""

from typing import Any

_DISMISSAL_EXCLUDED_FROM_OUTS = {"not_out", "retired_hurt"}


def overs_to_deliveries(overs: str | int | float) -> int:
    """Convert cricket overs notation (e.g. '3.4' or 3.4) into integer legal deliveries."""
    text = str(overs).strip()
    if "." not in text:
        whole = int(text)
        balls = 0
    else:
        whole_str, balls_str = text.split(".", 1)
        if len(balls_str) != 1 or not balls_str.isdigit():
            raise ValueError("Cricket overs decimal must specify a single ball digit (0-5).")
        whole = int(whole_str) if whole_str else 0
        balls = int(balls_str)
    if whole < 0 or balls < 0 or balls > 5:
        raise ValueError("Invalid cricket overs: balls component must be between 0 and 5.")
    return whole * 6 + balls


def deliveries_to_overs(legal_deliveries: int) -> str:
    """Format integer legal deliveries into cricket overs notation (e.g. 22 -> '3.4')."""
    if legal_deliveries < 0:
        raise ValueError("legal_deliveries cannot be negative.")
    return f"{legal_deliveries // 6}.{legal_deliveries % 6}"


def compute_batting_average(total_runs: int, dismissals: int) -> float | None:
    """Return batting average or None when dismissals is zero."""
    if dismissals <= 0:
        return None
    return round(total_runs / dismissals, 2)


def compute_strike_rate(total_runs: int, balls_faced: int) -> float | None:
    """Return batting strike rate or None when balls_faced is zero."""
    if balls_faced <= 0:
        return None
    return round((total_runs * 100) / balls_faced, 2)


def compute_bowling_economy(runs_conceded: int, legal_deliveries: int) -> float | None:
    """Return bowling economy rate (runs per over) or None when deliveries is zero."""
    if legal_deliveries <= 0:
        return None
    return round((runs_conceded * 6) / legal_deliveries, 2)


def compute_bowling_average(runs_conceded: int, wickets_taken: int) -> float | None:
    """Return bowling average or None when wickets_taken is zero."""
    if wickets_taken <= 0:
        return None
    return round(runs_conceded / wickets_taken, 2)


def compute_bowling_strike_rate(legal_deliveries: int, wickets_taken: int) -> float | None:
    """Return bowling strike rate (balls per wicket) or None when wickets_taken is zero."""
    if wickets_taken <= 0:
        return None
    return round(legal_deliveries / wickets_taken, 2)


def _get_attr(record: Any, key: str, default: Any = None) -> Any:
    if isinstance(record, dict):
        return record.get(key, default)
    return getattr(record, key, default)


def aggregate_batting(records: list[Any]) -> dict[str, Any]:
    """Aggregate batting totals and derived metrics from eligible performance records."""
    matches_played = len({str(_get_attr(r, "match_id")) for r in records if _get_attr(r, "match_id")})
    batted = [r for r in records if str(_get_attr(r, "batting_status")) == "batted"]

    innings_played = len(batted)
    total_runs = sum(int(_get_attr(r, "runs_scored", 0)) for r in batted)
    balls_faced = sum(int(_get_attr(r, "balls_faced", 0)) for r in batted)
    fours = sum(int(_get_attr(r, "fours", 0)) for r in batted)
    sixes = sum(int(_get_attr(r, "sixes", 0)) for r in batted)

    not_outs = sum(
        1
        for r in batted
        if str(_get_attr(r, "dismissal_status")) in _DISMISSAL_EXCLUDED_FROM_OUTS
    )
    dismissals = sum(
        1
        for r in batted
        if _get_attr(r, "dismissal_status") is not None
        and str(_get_attr(r, "dismissal_status")) not in _DISMISSAL_EXCLUDED_FROM_OUTS
    )
    highest_score = max((int(_get_attr(r, "runs_scored", 0)) for r in batted), default=0)
    centuries = sum(1 for r in batted if int(_get_attr(r, "runs_scored", 0)) >= 100)
    half_centuries = sum(1 for r in batted if 50 <= int(_get_attr(r, "runs_scored", 0)) < 100)
    ducks = sum(
        1
        for r in batted
        if int(_get_attr(r, "runs_scored", 0)) == 0
        and _get_attr(r, "dismissal_status") is not None
        and str(_get_attr(r, "dismissal_status")) not in _DISMISSAL_EXCLUDED_FROM_OUTS
    )

    return {
        "matches_played": matches_played,
        "innings_played": innings_played,
        "not_outs": not_outs,
        "dismissals": dismissals,
        "total_runs": total_runs,
        "balls_faced": balls_faced,
        "batting_average": compute_batting_average(total_runs, dismissals),
        "strike_rate": compute_strike_rate(total_runs, balls_faced),
        "highest_score": highest_score,
        "centuries": centuries,
        "half_centuries": half_centuries,
        "ducks": ducks,
        "total_fours": fours,
        "total_sixes": sixes,
        "total_boundaries": fours + sixes,
    }


def aggregate_bowling(records: list[Any]) -> dict[str, Any]:
    """Aggregate bowling totals and derived metrics from eligible performance records."""
    bowled = [r for r in records if str(_get_attr(r, "bowling_status")) == "bowled"]

    innings_bowled = len(bowled)
    legal_deliveries = sum(int(_get_attr(r, "legal_deliveries", 0)) for r in bowled)
    runs_conceded = sum(int(_get_attr(r, "runs_conceded", 0)) for r in bowled)
    total_wickets = sum(int(_get_attr(r, "wickets_taken", 0)) for r in bowled)
    maidens = sum(int(_get_attr(r, "maidens", 0)) for r in bowled)

    best_bowling: str | None = None
    if bowled:
        best = max(
            bowled,
            key=lambda r: (
                int(_get_attr(r, "wickets_taken", 0)),
                -int(_get_attr(r, "runs_conceded", 0)),
            ),
        )
        best_bowling = f"{int(_get_attr(best, 'wickets_taken', 0))}/{int(_get_attr(best, 'runs_conceded', 0))}"

    return {
        "innings_bowled": innings_bowled,
        "legal_deliveries": legal_deliveries,
        "overs_bowled": deliveries_to_overs(legal_deliveries),
        "maidens": maidens,
        "runs_conceded": runs_conceded,
        "total_wickets": total_wickets,
        "economy_rate": compute_bowling_economy(runs_conceded, legal_deliveries),
        "bowling_average": compute_bowling_average(runs_conceded, total_wickets),
        "bowling_strike_rate": compute_bowling_strike_rate(legal_deliveries, total_wickets),
        "best_bowling": best_bowling,
    }


def aggregate_fielding(records: list[Any]) -> dict[str, int]:
    """Aggregate fielding totals from eligible performance records."""
    catches = sum(int(_get_attr(r, "catches", 0)) for r in records)
    run_outs = sum(int(_get_attr(r, "run_outs", 0)) for r in records)
    stumpings = sum(int(_get_attr(r, "stumpings", 0)) for r in records)
    return {
        "catches": catches,
        "run_outs": run_outs,
        "stumpings": stumpings,
        "total_dismissals": catches + run_outs + stumpings,
    }


def compute_attendance_summary(records: list[Any]) -> dict[str, Any]:
    """
    Calculate training attendance percentage over eligible sessions.

    Denominator rule: eligible = present + absent (excused and not_recorded excluded).
    Returns attendance_percentage=None when eligible == 0.
    """
    present = sum(1 for r in records if str(_get_attr(r, "status")) == "present")
    absent = sum(1 for r in records if str(_get_attr(r, "status")) == "absent")
    excused = sum(1 for r in records if str(_get_attr(r, "status")) == "excused")
    not_recorded = sum(1 for r in records if str(_get_attr(r, "status")) == "not_recorded")
    eligible = present + absent
    pct = round((present / eligible) * 100, 2) if eligible > 0 else None
    return {
        "total_sessions": len(records),
        "eligible_sessions": eligible,
        "present": present,
        "absent": absent,
        "excused": excused,
        "not_recorded": not_recorded,
        "attendance_percentage": pct,
    }
