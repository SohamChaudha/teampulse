"""Deterministic team performance analysis and guarded AI team coaching insights."""

from collections import defaultdict
from datetime import datetime, timedelta, timezone
import json
import re
from typing import Any

from google import genai
from google.genai import types
from pydantic import BaseModel, Field

from app.core.analysis_config import DEFAULT_ANALYSIS_THRESHOLDS, AnalysisThresholds
from app.core.config import Settings
from app.core.exceptions import AuthorizationError, NotFoundError
from app.models.domain import MatchStatus, ResultType, SessionStatus, UserRecord, UserRole
from app.repositories.base import (
    MatchRepository,
    PerformanceRepository,
    TeamRepository,
    TrainingRepository,
)
from app.schemas.analysis import (
    FormatBreakdownEntry,
    TeamAnalysisReport,
    TeamInsightsResponse,
    TeamRecentMatchSummary,
)
from app.utils.cricket_stats import (
    aggregate_batting,
    aggregate_bowling,
    aggregate_fielding,
    compute_attendance_summary,
)

_UNSAFE_TEAM_CLAIMS = (
    re.compile(r"\b(guaranteed|scientifically proven|medical condition|diagnosed)\b", re.I),
    re.compile(r"\b(sole cause|proves defeat was caused by|must be dropped)\b", re.I),
)


class _GeminiTeamSummarySchema(BaseModel):
    summary: str = Field(min_length=15, max_length=1500)


class TeamAnalysisService:
    """Compute evidence-based team performance trends, contributor profiles, and coaching focus."""

    def __init__(
        self,
        *,
        team_repo: TeamRepository,
        match_repo: MatchRepository,
        perf_repo: PerformanceRepository,
        training_repo: TrainingRepository,
        settings: Settings | None = None,
        thresholds: AnalysisThresholds = DEFAULT_ANALYSIS_THRESHOLDS,
    ) -> None:
        self._team_repo = team_repo
        self._match_repo = match_repo
        self._perf_repo = perf_repo
        self._training_repo = training_repo
        self._settings = settings
        self._thresholds = thresholds

    def _require_team_member(self, team_id: str, current_user: UserRecord):
        team = self._team_repo.get_by_id(team_id)
        if not team:
            raise NotFoundError("Team not found.")
        if current_user.role != UserRole.ADMIN and not self._team_repo.is_user_team_member(
            team_id, current_user.user_id
        ):
            raise AuthorizationError("You do not have access to this team's performance analysis.")
        return team

    def _require_staff_member(self, team_id: str, current_user: UserRecord):
        team = self._require_team_member(team_id, current_user)
        if current_user.role == UserRole.PLAYER:
            raise AuthorizationError("Players cannot trigger AI team coaching insights.")
        if current_user.role == UserRole.MANAGER and team.manager_user_id != current_user.user_id:
            raise AuthorizationError("Managers may only request coaching insights for teams they manage.")
        return team

    @staticmethod
    def _tally_outcomes(matches: list[Any], *, team_id: str) -> dict[str, Any]:
        won = lost = tied = drawn = nr = 0
        for m in matches:
            is_primary = m.team_id == team_id
            if m.result_type == ResultType.WIN:
                if is_primary:
                    won += 1
                else:
                    lost += 1
            elif m.result_type == ResultType.LOSS:
                if is_primary:
                    lost += 1
                else:
                    won += 1
            elif m.result_type == ResultType.TIE:
                tied += 1
            elif m.result_type == ResultType.DRAW:
                drawn += 1
            elif m.result_type == ResultType.NO_RESULT:
                nr += 1
        decided = won + lost
        return {
            "matches_played": len(matches),
            "won": won,
            "lost": lost,
            "tied": tied,
            "drawn": drawn,
            "no_result": nr,
            "decided": decided,
            "win_percentage": round((won / decided) * 100, 2) if decided > 0 else None,
        }

    def analyze_team(
        self,
        team_id: str,
        *,
        current_user: UserRecord,
        match_format: str | None = None,
        start_date: str | None = None,
        end_date: str | None = None,
        recent_matches: int = 5,
    ) -> TeamAnalysisReport:
        """Analyze completed team matches, player contributions, attendance trends, and coaching focus."""
        team = self._require_team_member(team_id, current_user)

        all_completed = [
            m
            for m in self._match_repo.list_by_team(
                team_id, match_format=None, start_date=start_date, end_date=end_date
            )
            if m.status == MatchStatus.COMPLETED
        ]
        all_completed.sort(key=lambda m: m.start_time)

        all_perf_rows = self._perf_repo.list_eligible_for_team(
            team_id, match_format=None, start_date=start_date, end_date=end_date
        )

        rows_by_fmt: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for r in all_perf_rows:
            rows_by_fmt[str(r["format"])].append(r)

        matches_by_fmt: dict[str, list[Any]] = defaultdict(list)
        for m in all_completed:
            matches_by_fmt[str(m.format)].append(m)

        available_formats = sorted(set(matches_by_fmt.keys()) | set(rows_by_fmt.keys()))
        format_breakdown = {
            fmt: FormatBreakdownEntry(
                match_format=fmt,
                matches_played=len(matches_by_fmt.get(fmt, [])),
                batting=aggregate_batting(rows_by_fmt.get(fmt, [])),
                bowling=aggregate_bowling(rows_by_fmt.get(fmt, [])),
                fielding=aggregate_fielding(rows_by_fmt.get(fmt, [])),
            )
            for fmt in available_formats
        }

        caveats: list[str] = []
        allow_cross = match_format == "overall"
        if match_format and not allow_cross:
            evaluated_format: str | None = match_format
            eval_matches = matches_by_fmt.get(match_format, [])
            eval_rows = rows_by_fmt.get(match_format, [])
            format_separated = True
        elif allow_cross:
            evaluated_format = "overall"
            eval_matches = all_completed
            eval_rows = all_perf_rows
            format_separated = len(available_formats) <= 1
            if len(available_formats) > 1:
                caveats.append(
                    f"Cross-format aggregation requested across {', '.join(available_formats)}; "
                    "scoring and economy benchmarks vary by format."
                )
        else:
            format_separated = True
            if len(available_formats) == 1:
                evaluated_format = available_formats[0]
                eval_matches = matches_by_fmt.get(evaluated_format, [])
                eval_rows = rows_by_fmt.get(evaluated_format, [])
            elif len(available_formats) > 1:
                evaluated_format = max(
                    available_formats,
                    key=lambda f: (
                        len(matches_by_fmt.get(f, [])),
                        matches_by_fmt[f][-1].start_time if matches_by_fmt.get(f) else "",
                    ),
                )
                eval_matches = matches_by_fmt.get(evaluated_format, [])
                eval_rows = rows_by_fmt.get(evaluated_format, [])
                caveats.append(
                    f"Team played across multiple formats ({', '.join(available_formats)}); "
                    f"primary trend analysis is scoped to {evaluated_format}."
                )
            else:
                evaluated_format = None
                eval_matches = []
                eval_rows = []

        if evaluated_format == "Test":
            caveats.append(
                "Test format analytics reflect single-innings records only; multi-innings Test scoring is unsupported."
            )

        outcomes = self._tally_outcomes(eval_matches, team_id=team_id)
        recent_slice = eval_matches[-recent_matches:] if recent_matches > 0 else []
        baseline_slice = (
            eval_matches[:-recent_matches]
            if recent_matches > 0 and len(eval_matches) > recent_matches
            else []
        )
        outcomes["recent_window"] = self._tally_outcomes(recent_slice, team_id=team_id)
        outcomes["baseline_window"] = (
            self._tally_outcomes(baseline_slice, team_id=team_id) if baseline_slice else None
        )

        recent_results = [
            TeamRecentMatchSummary(
                match_id=m.match_id,
                format=str(m.format),
                opponent_name=m.opponent_name,
                venue=m.venue,
                start_time=m.start_time,
                result_type=str(m.result_type) if m.result_type else None,
                team_score=m.team_score if m.team_id == team_id else m.opponent_score,
                team_wickets=m.team_wickets if m.team_id == team_id else m.opponent_wickets,
                opponent_score=m.opponent_score if m.team_id == team_id else m.team_score,
                opponent_wickets=m.opponent_wickets if m.team_id == team_id else m.team_wickets,
            )
            for m in reversed(recent_slice)
        ]

        bat_totals = aggregate_batting(eval_rows)
        bowl_totals = aggregate_bowling(eval_rows)
        fld_totals = aggregate_fielding(eval_rows)

        # Player contributions (grounded totals & share without implying single cause)
        by_player: dict[str, list[dict[str, Any]]] = defaultdict(list)
        names: dict[str, str] = {}
        roles: dict[str, str] = {}
        for r in eval_rows:
            pid = r["player_id"]
            by_player[pid].append(r)
            names[pid] = r["player_name"]
            roles[pid] = r["playing_role"]

        bat_contribs = []
        bowl_contribs = []
        for pid, p_rows in by_player.items():
            b = aggregate_batting(p_rows)
            bw = aggregate_bowling(p_rows)
            if b["innings_played"] > 0:
                bat_contribs.append(
                    {
                        "player_id": pid,
                        "full_name": names[pid],
                        "playing_role": roles[pid],
                        "runs": b["total_runs"],
                        "average": b["batting_average"],
                        "strike_rate": b["strike_rate"],
                    }
                )
            if bw["innings_bowled"] > 0:
                bowl_contribs.append(
                    {
                        "player_id": pid,
                        "full_name": names[pid],
                        "playing_role": roles[pid],
                        "wickets": bw["total_wickets"],
                        "economy": bw["economy_rate"],
                        "overs_bowled": bw["overs_bowled"],
                    }
                )

        bat_contribs.sort(key=lambda x: (-x["runs"], -(x["strike_rate"] or 0.0)))
        bowl_contribs.sort(
            key=lambda x: (-x["wickets"], x["economy"] if x["economy"] is not None else 999.0)
        )
        top2_run_share = (
            round(sum(c["runs"] for c in bat_contribs[:2]) * 100 / bat_totals["total_runs"], 2)
            if bat_totals["total_runs"] > 0 and bat_contribs
            else None
        )
        top2_wicket_share = (
            round(
                sum(c["wickets"] for c in bowl_contribs[:2]) * 100 / bowl_totals["total_wickets"],
                2,
            )
            if bowl_totals["total_wickets"] > 0 and bowl_contribs
            else None
        )

        # Training attendance trends across team sessions
        sessions = [
            s
            for s in self._training_repo.list_by_team(team_id, start_date=start_date, end_date=end_date)
            if s.status != SessionStatus.CANCELLED
        ]
        cutoff = (
            datetime.now(timezone.utc) - timedelta(days=self._thresholds.attendance_window_days)
        ).isoformat()
        recent_att = []
        baseline_att = []
        for s in sessions:
            recs = self._training_repo.get_attendance(s.session_id)
            if s.start_time >= cutoff:
                recent_att.extend(recs)
            else:
                baseline_att.extend(recs)
        overall_att = compute_attendance_summary(recent_att + baseline_att)
        recent_att_summary = compute_attendance_summary(recent_att)
        baseline_att_summary = compute_attendance_summary(baseline_att)
        att_delta = (
            round(
                recent_att_summary["attendance_percentage"]
                - baseline_att_summary["attendance_percentage"],
                2,
            )
            if recent_att_summary["attendance_percentage"] is not None
            and baseline_att_summary["attendance_percentage"] is not None
            else None
        )

        # Grounded strengths, improvement areas, coaching focus
        insufficient = len(eval_matches) < self._thresholds.min_innings_low_confidence
        strengths: list[str] = []
        improvements: list[str] = []
        coaching_recs: list[str] = []

        if insufficient:
            caveats.append(
                f"Fewer than {self._thresholds.min_innings_low_confidence} completed matches recorded in "
                f"{evaluated_format or 'team history'}; team trend conclusions are limited."
            )
            coaching_recs.append(
                "Continue recording completed match scorecards and training attendance to unlock trend-level coaching insights."
            )
        else:
            win_pct = outcomes.get("win_percentage")
            if win_pct is not None and win_pct >= 60.0:
                strengths.append(
                    f"Strong win record ({outcomes['won']} wins in {outcomes['decided']} decided matches, {win_pct}%)."
                )
            elif win_pct is not None and win_pct < 40.0:
                improvements.append(
                    f"Low win conversion ({outcomes['won']} wins in {outcomes['decided']} decided matches, {win_pct}%); "
                    "multiple contributing factors may be involved."
                )

            rec_win = outcomes["recent_window"].get("win_percentage")
            base_win = (
                outcomes["baseline_window"].get("win_percentage")
                if outcomes.get("baseline_window")
                else None
            )
            if rec_win is not None and base_win is not None:
                if rec_win - base_win >= 15.0:
                    strengths.append(f"Upward win-rate trend ({base_win}% baseline -> {rec_win}% recent).")
                elif base_win - rec_win >= 15.0:
                    improvements.append(
                        f"Downward win-rate trend ({base_win}% baseline -> {rec_win}% recent)."
                    )

            if top2_run_share is not None and top2_run_share >= 65.0 and len(bat_contribs) >= 3:
                improvements.append(
                    f"Batting runs are concentrated in the top 2 scorers ({top2_run_share}% of {bat_totals['total_runs']} team runs)."
                )
                coaching_recs.append(
                    "Schedule middle-order scenario batting sessions to distribute scoring contributions across the lineup."
                )

            if top2_wicket_share is not None and top2_wicket_share >= 70.0 and len(bowl_contribs) >= 3:
                improvements.append(
                    f"Wicket-taking relies heavily on the top 2 bowlers ({top2_wicket_share}% of {bowl_totals['total_wickets']} wickets)."
                )
                coaching_recs.append(
                    "Run role-clarity and partnership-bowling drills for supporting bowlers."
                )

            if bowl_totals["economy_rate"] is not None:
                if evaluated_format == "T20" and bowl_totals["economy_rate"] > 8.5:
                    improvements.append(
                        f"Team T20 bowling economy is elevated at {bowl_totals['economy_rate']} RPO."
                    )
                    coaching_recs.append(
                        "Prioritize channel-bowling and wide-yorker containment drills in upcoming training."
                    )
                elif evaluated_format == "T20" and bowl_totals["economy_rate"] <= 7.0:
                    strengths.append(
                        f"Disciplined T20 bowling economy at {bowl_totals['economy_rate']} RPO."
                    )

        att_pct = overall_att.get("attendance_percentage")
        if (
            overall_att.get("eligible_sessions", 0) >= self._thresholds.min_attendance_sessions_pattern
            and att_pct is not None
        ):
            if att_pct < self._thresholds.low_attendance_threshold_pct:
                improvements.append(f"Team training attendance averages {att_pct}% (< 70%).")
                coaching_recs.append("Coordinate session timings with squad availability to improve attendance.")
            elif att_pct >= 85.0:
                strengths.append(f"High squad training participation ({att_pct}% attendance).")

        if not coaching_recs:
            coaching_recs.append(
                "Maintain balanced skill blocks across batting, bowling containment, and fielding fundamentals."
            )

        return TeamAnalysisReport(
            team_id=team.team_id,
            team_name=team.name,
            evaluated_format=evaluated_format,
            format_separated=format_separated,
            available_formats=available_formats,
            matches_analyzed=len(eval_matches),
            recent_window_matches=recent_matches,
            outcomes=outcomes,
            recent_results=recent_results,
            batting_totals=bat_totals,
            bowling_totals=bowl_totals,
            fielding_totals=fld_totals,
            player_contributions={
                "top_batters": bat_contribs[:5],
                "top_bowlers": bowl_contribs[:5],
                "top2_run_share_pct": top2_run_share,
                "top2_wicket_share_pct": top2_wicket_share,
            },
            training_attendance_trends={
                "overall": overall_att,
                "recent_30d": recent_att_summary,
                "baseline": baseline_att_summary,
                "attendance_delta_pct": att_delta,
            },
            format_breakdown=format_breakdown,
            team_strengths=strengths,
            improvement_areas=improvements,
            coaching_recommendations=coaching_recs,
            insufficient_data=insufficient,
            caveats=caveats,
        )

    def answer_team_insight_question(
        self,
        team_id: str,
        *,
        question: str,
        current_user: UserRecord,
        match_format: str | None = None,
        start_date: str | None = None,
        end_date: str | None = None,
        recent_matches: int = 5,
    ) -> TeamInsightsResponse:
        """Produce deterministic team analysis + optional Gemini answer grounded in verified metrics."""
        self._require_staff_member(team_id, current_user)
        analysis = self.analyze_team(
            team_id,
            current_user=current_user,
            match_format=match_format,
            start_date=start_date,
            end_date=end_date,
            recent_matches=recent_matches,
        )

        if analysis.insufficient_data:
            fallback = (
                f"{analysis.team_name} currently has {analysis.matches_analyzed} completed matches "
                f"in format '{analysis.evaluated_format or 'N/A'}', which is insufficient for deep "
                "trend analysis. Record at least 3 completed matches to establish reliable patterns."
            )
            return TeamInsightsResponse(
                team_id=team_id,
                team_name=analysis.team_name,
                question=question,
                summary=fallback,
                generation_source="deterministic",
                analysis=analysis,
            )

        summary_bits = [
            f"{analysis.team_name} ({analysis.evaluated_format}): "
            f"{analysis.outcomes.get('won', 0)}W-{analysis.outcomes.get('lost', 0)}L "
            f"(Win%: {analysis.outcomes.get('win_percentage')}); "
            f"Team Runs={analysis.batting_totals.get('total_runs', 0)} "
            f"(Avg {analysis.batting_totals.get('batting_average')}, SR {analysis.batting_totals.get('strike_rate')}); "
            f"Team Bowling={analysis.bowling_totals.get('total_wickets', 0)} wkts "
            f"(Econ {analysis.bowling_totals.get('economy_rate')})."
        ]
        if analysis.team_strengths:
            summary_bits.append("Strengths: " + " ".join(analysis.team_strengths))
        if analysis.improvement_areas:
            summary_bits.append("Improvement areas: " + " ".join(analysis.improvement_areas))
        if analysis.coaching_recommendations:
            summary_bits.append("Coaching focus: " + " ".join(analysis.coaching_recommendations))
        fallback_summary = " ".join(summary_bits)

        if not self._settings or not self._settings.has_valid_gemini_credentials:
            return TeamInsightsResponse(
                team_id=team_id,
                team_name=analysis.team_name,
                question=question,
                summary=fallback_summary,
                generation_source="deterministic",
                analysis=analysis,
            )

        prompt = (
            "Answer the coach's cricket team question strictly from the verified analytics JSON below.\n"
            "Rules:\n"
            "1. Use ONLY the exact numbers from JSON; never invent players, matches, or causation.\n"
            "2. Distinguish observations from coaching suggestions.\n"
            "3. Return JSON {\"summary\": \"...\"}.\n\n"
            f"QUESTION: {question}\n"
            f"DATA: {json.dumps(analysis.model_dump())}"
        )
        try:
            client = genai.Client(
                api_key=self._settings.google_api_key.strip(),
                http_options=types.HttpOptions(timeout=20000),
            )
            resp = client.models.generate_content(
                model=self._settings.gemini_model,
                contents=prompt,
                config=types.GenerateContentConfig(
                    temperature=0.2,
                    max_output_tokens=700,
                    response_mime_type="application/json",
                ),
            )
            parsed = _GeminiTeamSummarySchema.model_validate_json((resp.text or "").strip())
            if any(pat.search(parsed.summary) for pat in _UNSAFE_TEAM_CLAIMS):
                return TeamInsightsResponse(
                    team_id=team_id,
                    team_name=analysis.team_name,
                    question=question,
                    summary=fallback_summary,
                    generation_source="deterministic",
                    analysis=analysis,
                )
            return TeamInsightsResponse(
                team_id=team_id,
                team_name=analysis.team_name,
                question=question,
                summary=parsed.summary.strip(),
                generation_source="gemini",
                analysis=analysis,
            )
        except Exception:
            return TeamInsightsResponse(
                team_id=team_id,
                team_name=analysis.team_name,
                question=question,
                summary=fallback_summary,
                generation_source="deterministic",
                analysis=analysis,
            )
