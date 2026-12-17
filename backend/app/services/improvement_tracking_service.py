"""Deterministic training plan progress and post-plan metric comparison service (Milestone 6.7)."""

from datetime import datetime, timezone
from typing import Any

from app.core.analysis_config import DEFAULT_ANALYSIS_THRESHOLDS, AnalysisThresholds
from app.core.exceptions import AuthorizationError, NotFoundError
from app.models.domain import (
    EvidenceSufficiency,
    PlayerRecord,
    SessionStatus,
    TrainingPlanRecord,
    TrainingPlanStatus,
    UserRecord,
    UserRole,
)
from app.repositories.base import (
    PerformanceRepository,
    PlayerRepository,
    TeamRepository,
    TrainingPlanRepository,
    TrainingRepository,
)
from app.schemas.training_plan import (
    MetricDeltaItem,
    PlanExecutionSummary,
    PlayerImprovementSummary,
    PlayerPlanProgressSummary,
    TrainingPlanProgressReport,
)
from app.services.analysis_engine import AnalysisEngineService
from app.utils.cricket_stats import aggregate_batting, aggregate_bowling, compute_attendance_summary

_CAUSALITY_DISCLAIMER = (
    "Observed metric changes and training attendance are descriptive only; post-plan match variations "
    "cannot be attributed solely to training activities without controlling for opposition, venue, and sample size."
)


def _compare_metric(
    name: str,
    *,
    baseline: float | None,
    post_plan: float | None,
    higher_is_better: bool,
    sufficient_sample: bool,
    note_if_missing: str,
) -> MetricDeltaItem:
    if baseline is None or post_plan is None or not sufficient_sample:
        reason = (
            "Insufficient post-plan match sample (< 3 innings/spells) for reliable delta."
            if not sufficient_sample and post_plan is not None
            else note_if_missing
        )
        return MetricDeltaItem(
            metric_name=name,
            baseline_value=baseline,
            post_plan_value=post_plan,
            delta=None,
            direction="insufficient_data",
            note=reason,
        )

    diff = round(post_plan - baseline, 2)
    if abs(diff) < 0.01:
        direction = "unchanged"
    elif (diff > 0 and higher_is_better) or (diff < 0 and not higher_is_better):
        direction = "improved"
    else:
        direction = "declined"

    sign = "+" if diff > 0 else ""
    return MetricDeltaItem(
        metric_name=name,
        baseline_value=round(baseline, 2),
        post_plan_value=round(post_plan, 2),
        delta=diff,
        direction=direction,
        note=f"{name} shifted from {round(baseline, 2)} to {round(post_plan, 2)} ({sign}{diff}).",
    )


class ImprovementTrackingService:
    """Compare baseline evidence snapshots against post-plan matches and training execution."""

    def __init__(
        self,
        *,
        plan_repo: TrainingPlanRepository,
        team_repo: TeamRepository,
        player_repo: PlayerRepository,
        perf_repo: PerformanceRepository,
        training_repo: TrainingRepository,
        analysis_engine: AnalysisEngineService,
        thresholds: AnalysisThresholds = DEFAULT_ANALYSIS_THRESHOLDS,
    ) -> None:
        self._plan_repo = plan_repo
        self._team_repo = team_repo
        self._player_repo = player_repo
        self._perf_repo = perf_repo
        self._training_repo = training_repo
        self._engine = analysis_engine
        self._thresholds = thresholds

    def _require_team_member(self, team_id: str, current_user: UserRecord) -> None:
        team = self._team_repo.get_by_id(team_id)
        if not team:
            raise NotFoundError("Team not found.")
        if current_user.role != UserRole.ADMIN and not self._team_repo.is_user_team_member(
            team_id, current_user.user_id
        ):
            raise AuthorizationError("You do not have access to this team's progress tracking.")

    def _resolve_self_player_id(self, team_id: str, current_user: UserRecord) -> str | None:
        players, _ = self._player_repo.list_by_team(team_id, limit=250)
        for p in players:
            if p.linked_user_id == current_user.user_id:
                return p.player_id
        return None

    def _compute_execution_summary(
        self, plan: TrainingPlanRecord, *, player_id: str, anchor_iso: str
    ) -> PlanExecutionSummary:
        linked = self._plan_repo.list_linked_session_links(plan.plan_id)
        if linked:
            completed = sum(1 for s in linked if s["session_status"] == str(SessionStatus.COMPLETED))
            scheduled = sum(1 for s in linked if s["session_status"] == str(SessionStatus.SCHEDULED))
            cancelled = sum(1 for s in linked if s["session_status"] == str(SessionStatus.CANCELLED))
            att_records = []
            for s in linked:
                if s["session_status"] == str(SessionStatus.CANCELLED):
                    continue
                recs = self._training_repo.get_attendance(s["session_id"])
                for r in recs:
                    if r.player_id == player_id:
                        att_records.append(r)
            att_sum = compute_attendance_summary(att_records)
            return PlanExecutionSummary(
                linked_sessions_total=len(linked),
                linked_sessions_completed=completed,
                linked_sessions_scheduled=scheduled,
                linked_sessions_cancelled=cancelled,
                attendance_eligible_sessions=att_sum["eligible_sessions"],
                present_count=att_sum["present"],
                absent_count=att_sum["absent"],
                excused_count=att_sum["excused"],
                not_recorded_count=att_sum["not_recorded"],
                attendance_percentage=att_sum["attendance_percentage"],
            )

        # Fallback when plan has not directly linked sessions yet: inspect player's sessions since plan anchor
        rows = self._training_repo.list_player_attendance(player_id, start_date=anchor_iso)
        att_sum = compute_attendance_summary(rows)
        return PlanExecutionSummary(
            linked_sessions_total=0,
            linked_sessions_completed=0,
            linked_sessions_scheduled=0,
            linked_sessions_cancelled=0,
            attendance_eligible_sessions=att_sum["eligible_sessions"],
            present_count=att_sum["present"],
            absent_count=att_sum["absent"],
            excused_count=att_sum["excused"],
            not_recorded_count=att_sum["not_recorded"],
            attendance_percentage=att_sum["attendance_percentage"],
        )

    def _build_player_progress_entry(
        self,
        plan: TrainingPlanRecord,
        *,
        player: PlayerRecord,
        anchor_iso: str,
        evaluated_format: str | None,
        end_date: str | None,
    ) -> PlayerPlanProgressSummary:
        all_rows = self._perf_repo.list_eligible_for_player(
            player.player_id,
            match_format=evaluated_format,
            start_date=None,
            end_date=end_date,
        )
        pre_rows = [r for r in all_rows if r["start_time"] < anchor_iso]
        post_rows = [r for r in all_rows if r["start_time"] >= anchor_iso]

        post_bat = aggregate_batting(post_rows)
        post_bowl = aggregate_bowling(post_rows)

        # Use saved baseline_metrics for single-player AI plans when available, else compute strictly prior to anchor_iso
        use_saved_baseline = (
            plan.target_type == "player"
            and plan.player_id == player.player_id
            and isinstance(plan.baseline_metrics, dict)
            and any(
                plan.baseline_metrics.get(k) is not None
                for k in ("batting_average", "strike_rate", "economy_rate", "bowling_average", "attendance_percentage")
            )
            and (evaluated_format is None or evaluated_format == plan.baseline_metrics.get("evaluated_format"))
        )
        if use_saved_baseline:
            baseline_snap = dict(plan.baseline_metrics)
            baseline_matches = int(baseline_snap.get("matches_played") or len(pre_rows))
        else:
            pre_bat = aggregate_batting(pre_rows)
            pre_bowl = aggregate_bowling(pre_rows)
            pre_att = compute_attendance_summary(
                self._training_repo.list_player_attendance(player.player_id, end_date=anchor_iso)
            )
            baseline_matches = len(pre_rows)
            baseline_snap = {
                "evaluated_format": evaluated_format,
                "matches_played": baseline_matches,
                "batting_average": pre_bat["batting_average"],
                "strike_rate": pre_bat["strike_rate"],
                "bowling_average": pre_bowl["bowling_average"],
                "economy_rate": pre_bowl["economy_rate"],
                "total_wickets": pre_bowl["total_wickets"],
                "attendance_percentage": pre_att["attendance_percentage"],
            }

        execution = self._compute_execution_summary(
            plan, player_id=player.player_id, anchor_iso=anchor_iso
        )

        post_snap = {
            "evaluated_format": evaluated_format,
            "matches_played": len(post_rows),
            "runs_scored": post_bat["total_runs"],
            "batting_average": post_bat["batting_average"],
            "strike_rate": post_bat["strike_rate"],
            "wickets_taken": post_bowl["total_wickets"],
            "bowling_average": post_bowl["bowling_average"],
            "economy_rate": post_bowl["economy_rate"],
            "attendance_percentage": execution.attendance_percentage,
        }

        min_sample = self._thresholds.min_innings_low_confidence
        relevant_post_count = (
            post_bowl["innings_bowled"]
            if str(player.playing_role) == "bowler"
            else max(post_bat["innings_played"], post_bowl["innings_bowled"])
        )
        post_sufficient_for_delta = relevant_post_count >= min_sample
        if relevant_post_count >= self._thresholds.min_innings_sufficient:
            suff = str(EvidenceSufficiency.SUFFICIENT)
        elif relevant_post_count >= min_sample:
            suff = str(EvidenceSufficiency.LOW_CONFIDENCE)
        else:
            suff = str(EvidenceSufficiency.INSUFFICIENT)

        deltas = [
            _compare_metric(
                "batting_average",
                baseline=baseline_snap.get("batting_average"),
                post_plan=post_snap.get("batting_average"),
                higher_is_better=True,
                sufficient_sample=post_bat["innings_played"] >= min_sample,
                note_if_missing="Baseline or post-plan batting average unavailable (no dismissals or innings).",
            ),
            _compare_metric(
                "strike_rate",
                baseline=baseline_snap.get("strike_rate"),
                post_plan=post_snap.get("strike_rate"),
                higher_is_better=True,
                sufficient_sample=post_bat["innings_played"] >= min_sample,
                note_if_missing="Baseline or post-plan strike rate unavailable.",
            ),
            _compare_metric(
                "economy_rate",
                baseline=baseline_snap.get("economy_rate"),
                post_plan=post_snap.get("economy_rate"),
                higher_is_better=False,
                sufficient_sample=post_bowl["innings_bowled"] >= min_sample,
                note_if_missing="Baseline or post-plan bowling economy unavailable.",
            ),
            _compare_metric(
                "bowling_average",
                baseline=baseline_snap.get("bowling_average"),
                post_plan=post_snap.get("bowling_average"),
                higher_is_better=False,
                sufficient_sample=post_bowl["innings_bowled"] >= min_sample,
                note_if_missing="Baseline or post-plan bowling average unavailable (no wickets taken).",
            ),
            _compare_metric(
                "attendance_percentage",
                baseline=baseline_snap.get("attendance_percentage"),
                post_plan=execution.attendance_percentage,
                higher_is_better=True,
                sufficient_sample=execution.attendance_eligible_sessions >= 1,
                note_if_missing="Attendance baseline or post-plan eligible training attendance not yet recorded.",
            ),
        ]

        return PlayerPlanProgressSummary(
            player_id=player.player_id,
            full_name=player.full_name,
            playing_role=str(player.playing_role),
            evaluated_format=evaluated_format,
            baseline_matches=baseline_matches,
            post_plan_matches=len(post_rows),
            post_plan_innings_batted=post_bat["innings_played"],
            post_plan_innings_bowled=post_bowl["innings_bowled"],
            post_plan_sufficiency=suff,
            insufficient_post_plan_data=not post_sufficient_for_delta,
            baseline_snapshot=baseline_snap,
            post_plan_snapshot=post_snap,
            metric_deltas=deltas,
            training_execution=execution,
        )

    def evaluate_plan_progress(
        self,
        plan_id: str,
        *,
        current_user: UserRecord,
        match_format: str | None = None,
        end_date: str | None = None,
    ) -> TrainingPlanProgressReport:
        """Evaluate training execution, attendance, and baseline vs post-plan metric changes for a plan."""
        plan = self._plan_repo.get_by_id(plan_id)
        if not plan:
            raise NotFoundError("Training plan not found.")
        self._require_team_member(plan.team_id, current_user)

        if current_user.role == UserRole.PLAYER:
            own_id = self._resolve_self_player_id(plan.team_id, current_user)
            if not own_id or (plan.player_id != own_id and own_id not in plan.target_player_ids):
                raise AuthorizationError("Players may only view progress for their own training plans.")

        target_ids = (
            [plan.player_id]
            if plan.target_type == "player" and plan.player_id
            else list(plan.target_player_ids)
        )
        players = []
        for pid in target_ids:
            p = self._player_repo.get_by_id(pid, include_archived=True)
            if p and p.team_id == plan.team_id:
                players.append(p)

        anchor_iso = plan.approved_at or plan.created_at
        evaluated_format = match_format or plan.match_format

        progress_entries = [
            self._build_player_progress_entry(
                plan,
                player=p,
                anchor_iso=anchor_iso,
                evaluated_format=evaluated_format,
                end_date=end_date,
            )
            for p in players
        ]

        overall_insufficient = not progress_entries or all(
            entry.insufficient_post_plan_data for entry in progress_entries
        )

        observations: list[str] = []
        for entry in progress_entries:
            if entry.insufficient_post_plan_data:
                observations.append(
                    f"{entry.full_name}: {entry.post_plan_matches} completed matches recorded since "
                    f"{anchor_iso[:10]} (requires >= {self._thresholds.min_innings_low_confidence} for delta evaluation)."
                )
            else:
                improved = [d.metric_name for d in entry.metric_deltas if d.direction == "improved"]
                declined = [d.metric_name for d in entry.metric_deltas if d.direction == "declined"]
                observations.append(
                    f"{entry.full_name}: post-plan sample={entry.post_plan_matches} matches; "
                    f"improved={improved or ['none']}; declined={declined or ['none']}."
                )

            if entry.training_execution.linked_sessions_total > 0:
                observations.append(
                    f"{entry.full_name} linked training sessions: "
                    f"{entry.training_execution.linked_sessions_completed}/"
                    f"{entry.training_execution.linked_sessions_total} completed; "
                    f"attendance={entry.training_execution.attendance_percentage}%."
                )

        return TrainingPlanProgressReport(
            plan_id=plan.plan_id,
            team_id=plan.team_id,
            title=plan.title,
            plan_status=plan.status,
            target_type=plan.target_type,
            evaluated_format=evaluated_format,
            plan_anchor_time=anchor_iso,
            evaluation_end_time=end_date or datetime.now(timezone.utc).isoformat(),
            overall_insufficient_data=overall_insufficient,
            player_progress=progress_entries,
            observations=observations,
            disclaimers=[_CAUSALITY_DISCLAIMER],
        )

    def track_player_progress(
        self,
        player_id: str,
        *,
        current_user: UserRecord,
        match_format: str | None = None,
        baseline_start: str | None = None,
        baseline_end: str | None = None,
        recent_matches: int = 5,
    ) -> PlayerImprovementSummary:
        """Summarize player progression across linked plans and recent vs earlier baseline windows."""
        analysis = self._engine.analyze_player(
            player_id,
            current_user=current_user,
            match_format=match_format,
            start_date=baseline_start,
            end_date=baseline_end,
            recent_matches=recent_matches,
        )

        plans = [
            p
            for p in self._plan_repo.list_by_team(analysis.team_id, player_id=player_id)
            if p.status in {TrainingPlanStatus.APPROVED, TrainingPlanStatus.ACTIVE, TrainingPlanStatus.COMPLETED}
        ]
        latest_progress: TrainingPlanProgressReport | None = None
        if plans:
            latest_progress = self.evaluate_plan_progress(
                plans[0].plan_id,
                current_user=current_user,
                match_format=match_format or analysis.analysis_period.evaluated_format,
            )

        min_sample = self._thresholds.min_innings_low_confidence
        recent_bat = analysis.batting.recent_window or {}
        base_bat = analysis.batting.baseline_window or {}
        recent_bowl = analysis.bowling.recent_window or {}
        base_bowl = analysis.bowling.baseline_window or {}

        deltas = [
            _compare_metric(
                "recent_batting_average",
                baseline=base_bat.get("batting_average"),
                post_plan=recent_bat.get("batting_average"),
                higher_is_better=True,
                sufficient_sample=(
                    (recent_bat.get("innings_played") or 0) >= min_sample
                    and (base_bat.get("innings_played") or 0) >= 1
                ),
                note_if_missing="Insufficient recent/baseline batting sample for window comparison.",
            ),
            _compare_metric(
                "recent_strike_rate",
                baseline=base_bat.get("strike_rate"),
                post_plan=recent_bat.get("strike_rate"),
                higher_is_better=True,
                sufficient_sample=(
                    (recent_bat.get("innings_played") or 0) >= min_sample
                    and (base_bat.get("innings_played") or 0) >= 1
                ),
                note_if_missing="Insufficient recent/baseline strike rate sample.",
            ),
            _compare_metric(
                "recent_economy_rate",
                baseline=base_bowl.get("economy_rate"),
                post_plan=recent_bowl.get("economy_rate"),
                higher_is_better=False,
                sufficient_sample=(
                    (recent_bowl.get("innings_bowled") or 0) >= min_sample
                    and (base_bowl.get("innings_bowled") or 0) >= 1
                ),
                note_if_missing="Insufficient recent/baseline bowling economy sample.",
            ),
        ]

        insufficient = analysis.overall_sufficiency == EvidenceSufficiency.INSUFFICIENT
        observations: list[str] = []
        if latest_progress:
            observations.extend(latest_progress.observations)
        else:
            observations.append(
                "No approved, active, or completed training plans recorded yet; showing recent vs baseline match window comparison."
            )

        return PlayerImprovementSummary(
            player_id=analysis.player_id,
            team_id=analysis.team_id,
            full_name=analysis.full_name,
            playing_role=analysis.playing_role,
            evaluated_format=analysis.analysis_period.evaluated_format,
            active_or_completed_plans_count=len(plans),
            latest_plan_progress=latest_progress,
            recent_vs_baseline_deltas=deltas,
            recent_matches_analyzed=analysis.analysis_period.total_completed_matches,
            insufficient_data=insufficient,
            observations=observations,
            disclaimers=[_CAUSALITY_DISCLAIMER],
        )
