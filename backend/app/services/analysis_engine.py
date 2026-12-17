"""Reusable deterministic Python cricket performance analysis engine (Phase 6)."""

from collections import defaultdict
from datetime import datetime, timedelta, timezone
import statistics
from typing import Any

from app.core.analysis_config import DEFAULT_ANALYSIS_THRESHOLDS, AnalysisThresholds
from app.core.exceptions import AuthorizationError, NotFoundError
from app.models.domain import EvidenceSufficiency, PlayerRecord, UserRecord, UserRole
from app.repositories.base import (
    PerformanceRepository,
    PlayerRepository,
    TeamRepository,
    TrainingRepository,
)
from app.schemas.analysis import (
    AnalysisPeriodSummary,
    BattingAnalysis,
    BowlingAnalysis,
    DeterministicPlayerAnalysis,
    FieldingAnalysis,
    FormatBreakdownEntry,
    TrainingAnalysis,
)
from app.utils.cricket_stats import (
    aggregate_batting,
    aggregate_bowling,
    aggregate_fielding,
    compute_attendance_summary,
)

_DISMISSAL_EXCLUDED = {"not_out", "retired_hurt"}


def _sufficiency_from_count(
    count: int, *, low_min: int, sufficient_min: int
) -> EvidenceSufficiency:
    if count >= sufficient_min:
        return EvidenceSufficiency.SUFFICIENT
    if count >= low_min:
        return EvidenceSufficiency.LOW_CONFIDENCE
    return EvidenceSufficiency.INSUFFICIENT


def _pct_change(recent: float | None, baseline: float | None) -> float | None:
    if recent is None or baseline is None or baseline == 0:
        return None
    return round(((recent - baseline) / abs(baseline)) * 100, 2)


def _sample_iqr(values: list[float]) -> float | None:
    if len(values) < 4:
        return None
    ordered = sorted(values)
    n = len(ordered)
    mid = n // 2
    lower = ordered[:mid]
    upper = ordered[mid:] if n % 2 == 0 else ordered[mid + 1 :]
    if not lower or not upper:
        return None
    return round(statistics.median(upper) - statistics.median(lower), 2)


def _rank_sufficiency(level: EvidenceSufficiency) -> int:
    if level == EvidenceSufficiency.SUFFICIENT:
        return 2
    if level == EvidenceSufficiency.LOW_CONFIDENCE:
        return 1
    return 0


class AnalysisEngineService:
    """Compute statistically sound, format-aware deterministic cricket analytics in Python."""

    def __init__(
        self,
        *,
        perf_repo: PerformanceRepository,
        player_repo: PlayerRepository,
        team_repo: TeamRepository,
        training_repo: TrainingRepository,
        thresholds: AnalysisThresholds = DEFAULT_ANALYSIS_THRESHOLDS,
    ) -> None:
        self._perf_repo = perf_repo
        self._player_repo = player_repo
        self._team_repo = team_repo
        self._training_repo = training_repo
        self._thresholds = thresholds

    def _require_team_member(self, team_id: str, current_user: UserRecord) -> None:
        team = self._team_repo.get_by_id(team_id)
        if not team:
            raise NotFoundError("Team not found.")
        if current_user.role != UserRole.ADMIN and not self._team_repo.is_user_team_member(
            team_id, current_user.user_id
        ):
            raise AuthorizationError("You do not have access to this team's analytics.")

    @staticmethod
    def _enforce_player_privacy(player: PlayerRecord, current_user: UserRecord) -> None:
        if current_user.role == UserRole.PLAYER:
            is_self = (
                player.linked_user_id is not None
                and player.linked_user_id == current_user.user_id
                and current_user.player_id == player.player_id
            )
            if not is_self:
                raise AuthorizationError("Players may only analyze their own performance records.")

    def compute_batting_analysis(
        self, rows: list[dict[str, Any]], *, recent_matches: int
    ) -> BattingAnalysis:
        agg = aggregate_batting(rows)
        batted = [r for r in rows if r.get("batting_status") == "batted"]
        innings = len(batted)
        sufficiency = _sufficiency_from_count(
            innings,
            low_min=self._thresholds.min_innings_low_confidence,
            sufficient_min=self._thresholds.min_innings_sufficient,
        )

        total_runs = agg["total_runs"]
        boundary_runs = agg["total_fours"] * 4 + agg["total_sixes"] * 6
        boundary_pct = round((boundary_runs * 100) / total_runs, 2) if total_runs > 0 else None

        scores = [int(r["runs_scored"]) for r in batted]
        single_digit_outs = sum(
            1
            for r in batted
            if int(r["runs_scored"]) < self._thresholds.inconsistency_low_score_cutoff
            and r.get("dismissal_status") is not None
            and r.get("dismissal_status") not in _DISMISSAL_EXCLUDED
        )
        twenty_five_plus = sum(1 for s in scores if s >= 25)

        if innings >= self._thresholds.min_innings_sufficient:
            mean_runs = statistics.mean(scores)
            std_runs = round(statistics.stdev(scores), 2)
            cv = round(std_runs / mean_runs, 2) if mean_runs > 0 else None
            consistency = {
                "sufficient_sample": True,
                "runs_std_dev": std_runs,
                "runs_iqr": _sample_iqr([float(s) for s in scores]),
                "coefficient_of_variation": cv,
                "pct_scores_25_plus": round((twenty_five_plus / innings) * 100, 2),
                "single_digit_dismissal_ratio": (
                    round(single_digit_outs / agg["dismissals"], 2)
                    if agg["dismissals"] > 0
                    else None
                ),
            }
        else:
            consistency = {
                "sufficient_sample": False,
                "runs_std_dev": None,
                "runs_iqr": None,
                "coefficient_of_variation": None,
                "pct_scores_25_plus": (
                    round((twenty_five_plus / innings) * 100, 2) if innings > 0 else None
                ),
                "single_digit_dismissal_ratio": (
                    round(single_digit_outs / agg["dismissals"], 2)
                    if agg["dismissals"] > 0
                    else None
                ),
            }

        recent_rows = batted[-recent_matches:] if recent_matches > 0 else []
        baseline_rows = batted[:-recent_matches] if recent_matches > 0 and len(batted) > recent_matches else []
        recent_agg = aggregate_batting(recent_rows)
        baseline_agg = aggregate_batting(baseline_rows) if baseline_rows else None

        min_win = self._thresholds.min_innings_per_window_for_trend
        if len(recent_rows) >= min_win and len(baseline_rows) >= min_win and baseline_agg:
            avg_delta = (
                round(recent_agg["batting_average"] - baseline_agg["batting_average"], 2)
                if recent_agg["batting_average"] is not None
                and baseline_agg["batting_average"] is not None
                else None
            )
            sr_delta = (
                round(recent_agg["strike_rate"] - baseline_agg["strike_rate"], 2)
                if recent_agg["strike_rate"] is not None
                and baseline_agg["strike_rate"] is not None
                else None
            )
            trends: dict[str, Any] = {
                "available": True,
                "recent_innings": len(recent_rows),
                "baseline_innings": len(baseline_rows),
                "average_delta": avg_delta,
                "average_pct_change": _pct_change(
                    recent_agg["batting_average"], baseline_agg["batting_average"]
                ),
                "strike_rate_delta": sr_delta,
                "strike_rate_pct_change": _pct_change(
                    recent_agg["strike_rate"], baseline_agg["strike_rate"]
                ),
            }
        else:
            trends = {
                "available": False,
                "recent_innings": len(recent_rows),
                "baseline_innings": len(baseline_rows),
                "reason": (
                    f"At least {min_win} batted innings in both recent and baseline windows "
                    "are required for batting trend analysis."
                ),
            }

        return BattingAnalysis(
            **agg,
            boundary_percentage=boundary_pct,
            consistency=consistency,
            recent_window=recent_agg,
            baseline_window=baseline_agg,
            trends=trends,
            evidence_sufficiency=sufficiency,
        )

    def compute_bowling_analysis(
        self, rows: list[dict[str, Any]], *, recent_matches: int
    ) -> BowlingAnalysis:
        agg = aggregate_bowling(rows)
        bowled = [r for r in rows if r.get("bowling_status") == "bowled" and int(r.get("legal_deliveries", 0)) > 0]
        spells = len(bowled)
        sufficiency = _sufficiency_from_count(
            spells,
            low_min=self._thresholds.min_innings_low_confidence,
            sufficient_min=self._thresholds.min_innings_sufficient,
        )

        spell_economies = [
            (int(r["runs_conceded"]) * 6) / int(r["legal_deliveries"]) for r in bowled
        ]
        wicket_spells = sum(1 for r in bowled if int(r["wickets_taken"]) >= 1)
        wicketless_spells = sum(1 for r in bowled if int(r["wickets_taken"]) == 0)

        if spells >= self._thresholds.min_innings_sufficient:
            econ_std = round(statistics.stdev(spell_economies), 2)
            consistency: dict[str, Any] = {
                "sufficient_sample": True,
                "economy_std_dev": econ_std,
                "wicket_taking_spell_pct": round((wicket_spells / spells) * 100, 2),
                "wicketless_spells": wicketless_spells,
            }
        else:
            consistency = {
                "sufficient_sample": False,
                "economy_std_dev": None,
                "wicket_taking_spell_pct": (
                    round((wicket_spells / spells) * 100, 2) if spells > 0 else None
                ),
                "wicketless_spells": wicketless_spells,
            }

        recent_rows = bowled[-recent_matches:] if recent_matches > 0 else []
        baseline_rows = bowled[:-recent_matches] if recent_matches > 0 and len(bowled) > recent_matches else []
        recent_agg = aggregate_bowling(recent_rows)
        baseline_agg = aggregate_bowling(baseline_rows) if baseline_rows else None

        min_win = self._thresholds.min_innings_per_window_for_trend
        if len(recent_rows) >= min_win and len(baseline_rows) >= min_win and baseline_agg:
            econ_delta = (
                round(recent_agg["economy_rate"] - baseline_agg["economy_rate"], 2)
                if recent_agg["economy_rate"] is not None
                and baseline_agg["economy_rate"] is not None
                else None
            )
            sr_delta = (
                round(recent_agg["bowling_strike_rate"] - baseline_agg["bowling_strike_rate"], 2)
                if recent_agg["bowling_strike_rate"] is not None
                and baseline_agg["bowling_strike_rate"] is not None
                else None
            )
            avg_delta = (
                round(recent_agg["bowling_average"] - baseline_agg["bowling_average"], 2)
                if recent_agg["bowling_average"] is not None
                and baseline_agg["bowling_average"] is not None
                else None
            )
            trends = {
                "available": True,
                "recent_spells": len(recent_rows),
                "baseline_spells": len(baseline_rows),
                "economy_delta": econ_delta,
                "bowling_strike_rate_delta": sr_delta,
                "bowling_strike_rate_pct_change": _pct_change(
                    recent_agg["bowling_strike_rate"], baseline_agg["bowling_strike_rate"]
                ),
                "bowling_average_delta": avg_delta,
            }
        else:
            trends = {
                "available": False,
                "recent_spells": len(recent_rows),
                "baseline_spells": len(baseline_rows),
                "reason": (
                    f"At least {min_win} bowling spells in both recent and baseline windows "
                    "are required for bowling trend analysis."
                ),
            }

        return BowlingAnalysis(
            **agg,
            consistency=consistency,
            recent_window=recent_agg,
            baseline_window=baseline_agg,
            trends=trends,
            evidence_sufficiency=sufficiency,
        )

    def compute_fielding_analysis(
        self, rows: list[dict[str, Any]], *, recent_matches: int
    ) -> FieldingAnalysis:
        agg = aggregate_fielding(rows)
        matches = len({str(r["match_id"]) for r in rows if r.get("match_id")})
        dpm = round(agg["total_dismissals"] / matches, 2) if matches > 0 else None

        recent_rows = rows[-recent_matches:] if recent_matches > 0 else []
        baseline_rows = rows[:-recent_matches] if recent_matches > 0 and len(rows) > recent_matches else []
        min_win = self._thresholds.min_innings_per_window_for_trend

        if len(recent_rows) >= min_win and len(baseline_rows) >= min_win:
            rec_agg = aggregate_fielding(recent_rows)
            base_agg = aggregate_fielding(baseline_rows)
            rec_dpm = round(rec_agg["total_dismissals"] / len(recent_rows), 2)
            base_dpm = round(base_agg["total_dismissals"] / len(baseline_rows), 2)
            trends: dict[str, Any] = {
                "available": True,
                "recent_dismissals_per_match": rec_dpm,
                "baseline_dismissals_per_match": base_dpm,
                "dismissals_per_match_delta": round(rec_dpm - base_dpm, 2),
            }
        else:
            trends = {
                "available": False,
                "reason": (
                    f"At least {min_win} matches in both recent and baseline windows "
                    "are required for fielding trend analysis."
                ),
            }

        return FieldingAnalysis(
            matches_played=matches,
            **agg,
            dismissals_per_match=dpm,
            trends=trends,
        )

    def compute_training_analysis(
        self, player: PlayerRecord, attendance_rows: list[dict[str, Any]]
    ) -> TrainingAnalysis:
        overall = compute_attendance_summary(attendance_rows)

        cutoff_iso = (
            datetime.now(timezone.utc) - timedelta(days=self._thresholds.attendance_window_days)
        ).isoformat()
        recent_rows = [r for r in attendance_rows if str(r.get("start_time", "")) >= cutoff_iso]
        baseline_rows = [r for r in attendance_rows if str(r.get("start_time", "")) < cutoff_iso]

        recent_summary = compute_attendance_summary(recent_rows)
        baseline_summary = compute_attendance_summary(baseline_rows)

        delta: float | None = None
        if (
            recent_summary["attendance_percentage"] is not None
            and baseline_summary["attendance_percentage"] is not None
        ):
            delta = round(
                recent_summary["attendance_percentage"] - baseline_summary["attendance_percentage"],
                2,
            )

        by_type: dict[str, dict[str, int]] = {}
        for row in attendance_rows:
            ttype = str(row.get("training_type") or "general_practice")
            bucket = by_type.setdefault(
                ttype, {"total": 0, "present": 0, "absent": 0, "excused": 0, "not_recorded": 0}
            )
            bucket["total"] += 1
            st = str(row.get("status") or "not_recorded")
            if st in bucket:
                bucket[st] += 1

        sufficiency = _sufficiency_from_count(
            overall["eligible_sessions"],
            low_min=self._thresholds.min_attendance_sessions_pattern,
            sufficient_min=self._thresholds.min_attendance_sessions_sufficient,
        )
        return TrainingAnalysis(
            availability_status=str(player.status),
            overall_summary=overall,
            recent_summary=recent_summary,
            baseline_summary=baseline_summary,
            attendance_delta_pct=delta,
            participation_by_type=by_type,
            evidence_sufficiency=sufficiency,
        )

    def analyze_player(
        self,
        player_id: str,
        *,
        current_user: UserRecord,
        match_format: str | None = None,
        start_date: str | None = None,
        end_date: str | None = None,
        recent_matches: int | None = None,
        include_archived: bool = True,
    ) -> DeterministicPlayerAnalysis:
        """Produce full deterministic format-aware player analysis grounded in DB records."""
        player = self._player_repo.get_by_id(player_id, include_archived=include_archived)
        if not player:
            raise NotFoundError("Player not found.")

        self._require_team_member(player.team_id, current_user)
        self._enforce_player_privacy(player, current_user)

        window = recent_matches or self._thresholds.default_recent_matches
        all_rows = self._perf_repo.list_eligible_for_player(
            player_id, match_format=None, start_date=start_date, end_date=end_date
        )

        rows_by_format: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for row in all_rows:
            rows_by_format[str(row["format"])].append(row)

        format_breakdown = {
            fmt: FormatBreakdownEntry(
                match_format=fmt,
                matches_played=len({str(r["match_id"]) for r in fmt_rows if r.get("match_id")}),
                batting=aggregate_batting(fmt_rows),
                bowling=aggregate_bowling(fmt_rows),
                fielding=aggregate_fielding(fmt_rows),
            )
            for fmt, fmt_rows in rows_by_format.items()
        }

        available_formats = list(rows_by_format.keys())
        caveats: list[str] = []
        allow_cross_format = match_format == "overall"

        if match_format and not allow_cross_format:
            evaluated_format: str | None = match_format
            eval_rows = rows_by_format.get(match_format, [])
            format_separated = True
        elif allow_cross_format:
            evaluated_format = "overall"
            eval_rows = all_rows
            format_separated = len(available_formats) <= 1
            if len(available_formats) > 1:
                caveats.append(
                    f"Cross-format aggregation requested across {', '.join(available_formats)}; "
                    "strike rates and economy rates differ structurally between formats."
                )
        else:
            format_separated = True
            if len(available_formats) == 1:
                evaluated_format = available_formats[0]
                eval_rows = rows_by_format[evaluated_format]
            elif len(available_formats) > 1:
                # Choose the format with the largest sample (tie-break by most recent match) so formats are not mixed silently.
                evaluated_format = max(
                    available_formats,
                    key=lambda fmt: (len(rows_by_format[fmt]), rows_by_format[fmt][-1]["start_time"]),
                )
                eval_rows = rows_by_format[evaluated_format]
                caveats.append(
                    f"Player has matches across multiple formats ({', '.join(available_formats)}). "
                    f"Detailed trends are scoped to {evaluated_format} to keep formats separated."
                )
            else:
                evaluated_format = None
                eval_rows = []

        if evaluated_format == "Test" or ("Test" in available_formats and allow_cross_format):
            caveats.append(
                "Test format metrics reflect single-innings (innings 1) records only; "
                "multi-innings Test scoring is not supported."
            )

        batting = self.compute_batting_analysis(eval_rows, recent_matches=window)
        bowling = self.compute_bowling_analysis(eval_rows, recent_matches=window)
        fielding = self.compute_fielding_analysis(eval_rows, recent_matches=window)

        attendance_rows = self._training_repo.list_player_attendance(
            player_id, start_date=start_date, end_date=end_date
        )
        training = self.compute_training_analysis(player, attendance_rows)

        # Overall sufficiency honors the player's primary playing role while never blocking secondary insights.
        role = str(player.playing_role)
        if role in {"batsman", "wicket_keeper"}:
            overall_sufficiency = batting.evidence_sufficiency
        elif role == "bowler":
            overall_sufficiency = bowling.evidence_sufficiency
        else:
            overall_sufficiency = (
                batting.evidence_sufficiency
                if _rank_sufficiency(batting.evidence_sufficiency)
                >= _rank_sufficiency(bowling.evidence_sufficiency)
                else bowling.evidence_sufficiency
            )
        if _rank_sufficiency(overall_sufficiency) < _rank_sufficiency(
            max(batting.evidence_sufficiency, bowling.evidence_sufficiency, key=_rank_sufficiency)
        ):
            overall_sufficiency = max(
                batting.evidence_sufficiency, bowling.evidence_sufficiency, key=_rank_sufficiency
            )

        insufficient = overall_sufficiency == EvidenceSufficiency.INSUFFICIENT
        if insufficient:
            caveats.append(
                f"Insufficient completed match data (fewer than {self._thresholds.min_innings_low_confidence} "
                "completed innings in the evaluated format); reliability is limited."
            )

        completed_matches = len({str(r["match_id"]) for r in eval_rows if r.get("match_id")})
        period_start = start_date or (eval_rows[0]["start_time"] if eval_rows else None)
        period_end = end_date or (eval_rows[-1]["start_time"] if eval_rows else None)

        return DeterministicPlayerAnalysis(
            player_id=player.player_id,
            team_id=player.team_id,
            full_name=player.full_name,
            playing_role=role,
            status=str(player.status),
            is_archived=player.is_archived,
            analysis_period=AnalysisPeriodSummary(
                start_date=period_start,
                end_date=period_end,
                evaluated_format=evaluated_format,
                format_separated=format_separated,
                available_formats=available_formats,
                recent_window_matches=window,
                total_completed_matches=completed_matches,
                caveats=caveats,
            ),
            overall_sufficiency=overall_sufficiency,
            insufficient_data=insufficient,
            batting=batting,
            bowling=bowling,
            fielding=fielding,
            training=training,
            format_breakdown=format_breakdown,
        )
