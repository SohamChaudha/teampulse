"""Deterministic side-by-side cricket player comparison service (Phase 6)."""

from collections import Counter

from app.core.exceptions import AuthorizationError, NotFoundError, ValidationDomainError
from app.models.domain import UserRecord, UserRole
from app.repositories.base import PlayerRepository, TeamRepository
from app.schemas.analysis import ComparedPlayerSummary, PlayerComparisonReport
from app.services.analysis_engine import AnalysisEngineService


class PlayerComparisonService:
    """Compare 2 to 5 players of the same team across consistent format and period rules."""

    def __init__(
        self,
        *,
        analysis_engine: AnalysisEngineService,
        player_repo: PlayerRepository,
        team_repo: TeamRepository,
    ) -> None:
        self._engine = analysis_engine
        self._player_repo = player_repo
        self._team_repo = team_repo

    def compare_players(
        self,
        team_id: str,
        *,
        player_ids: list[str],
        current_user: UserRecord,
        match_format: str | None = None,
        start_date: str | None = None,
        end_date: str | None = None,
        recent_matches: int = 5,
    ) -> PlayerComparisonReport:
        """Compare authorized team players without issuing automated select/drop rankings."""
        team = self._team_repo.get_by_id(team_id)
        if not team:
            raise NotFoundError("Team not found.")

        if current_user.role == UserRole.PLAYER:
            raise AuthorizationError("Players are not authorized to run squad comparisons.")
        if current_user.role != UserRole.ADMIN and not self._team_repo.is_user_team_member(
            team_id, current_user.user_id
        ):
            raise AuthorizationError("You do not have access to compare players on this team.")

        unique_ids = list(dict.fromkeys(pid.strip() for pid in player_ids if pid.strip()))
        if len(unique_ids) < 2 or len(unique_ids) > 5:
            raise ValidationDomainError("Provide between 2 and 5 distinct player_ids to compare.")

        players = []
        for pid in unique_ids:
            player = self._player_repo.get_by_id(pid, include_archived=True)
            if not player:
                raise NotFoundError(f"Player '{pid}' not found.")
            if player.team_id != team_id:
                raise AuthorizationError("Cannot compare players belonging to another team.")
            players.append(player)

        # Resolve consistent single format across all compared players when match_format is omitted
        caveats: list[str] = [
            "Comparison is a coaching aid only and does not automatically rank, select, or remove players."
        ]
        resolved_format = match_format
        if resolved_format is None:
            fmt_counts: Counter[str] = Counter()
            for p in players:
                probe = self._engine.analyze_player(
                    p.player_id,
                    current_user=current_user,
                    match_format=None,
                    start_date=start_date,
                    end_date=end_date,
                    recent_matches=recent_matches,
                )
                for fmt in probe.analysis_period.available_formats:
                    fmt_counts[fmt] += 1
            if fmt_counts:
                # Choose format shared by most players (tie-break alphabetically for determinism)
                resolved_format = sorted(fmt_counts.items(), key=lambda item: (-item[1], item[0]))[0][0]
                if len(fmt_counts) > 1:
                    caveats.append(
                        f"Comparison standardized on '{resolved_format}' so all players are evaluated under compatible match rules."
                    )

        analyses = [
            self._engine.analyze_player(
                p.player_id,
                current_user=current_user,
                match_format=resolved_format,
                start_date=start_date,
                end_date=end_date,
                recent_matches=recent_matches,
            )
            for p in players
        ]

        summaries: list[ComparedPlayerSummary] = []
        role_set = set()
        sample_counts: list[int] = []
        for a in analyses:
            role_set.add(a.playing_role)
            if a.playing_role == "bowler":
                sample_counts.append(a.bowling.innings_bowled)
            else:
                sample_counts.append(max(a.batting.innings_played, a.bowling.innings_bowled))

            summaries.append(
                ComparedPlayerSummary(
                    player_id=a.player_id,
                    full_name=a.full_name,
                    playing_role=a.playing_role,
                    status=a.status,
                    matches_played=a.batting.matches_played,
                    innings_batted=a.batting.innings_played,
                    innings_bowled=a.bowling.innings_bowled,
                    evidence_sufficiency=a.overall_sufficiency,
                    batting={
                        "total_runs": a.batting.total_runs,
                        "batting_average": a.batting.batting_average,
                        "strike_rate": a.batting.strike_rate,
                        "highest_score": a.batting.highest_score,
                        "boundary_percentage": a.batting.boundary_percentage,
                    },
                    bowling={
                        "total_wickets": a.bowling.total_wickets,
                        "overs_bowled": a.bowling.overs_bowled,
                        "economy_rate": a.bowling.economy_rate,
                        "bowling_average": a.bowling.bowling_average,
                        "bowling_strike_rate": a.bowling.bowling_strike_rate,
                    },
                    fielding={
                        "catches": a.fielding.catches,
                        "run_outs": a.fielding.run_outs,
                        "stumpings": a.fielding.stumpings,
                        "dismissals_per_match": a.fielding.dismissals_per_match,
                    },
                    recent_batting=a.batting.recent_window,
                    recent_bowling=a.bowling.recent_window,
                    attendance_percentage=a.training.overall_summary.get("attendance_percentage"),
                    eligible_training_sessions=a.training.overall_summary.get("eligible_sessions", 0),
                )
            )

        role_mismatch = len(role_set) > 1
        if role_mismatch:
            caveats.append(
                f"Players hold different playing roles ({', '.join(sorted(role_set))}); "
                "cross-role composite rankings are not valid."
            )

        min_s, max_s = (min(sample_counts), max(sample_counts)) if sample_counts else (0, 0)
        sample_mismatch = (max_s - min_s >= 3) or (min_s > 0 and max_s >= 2 * min_s) or (min_s == 0 and max_s > 0)
        if sample_mismatch:
            caveats.append(
                f"Sample sizes differ significantly across compared players (min={min_s}, max={max_s} innings/spells); "
                "interpret rate comparisons cautiously."
            )

        if resolved_format == "overall":
            caveats.append(
                "Cross-format comparison ('overall') mixes structurally distinct formats; specify a single format where possible."
            )

        coaching_notes: list[str] = []
        low_sample_names = [s.full_name for s in summaries if s.evidence_sufficiency == "insufficient"]
        if low_sample_names:
            coaching_notes.append(
                f"Insufficient sample warning for: {', '.join(low_sample_names)} (< 3 innings/spells in {resolved_format or 'period'})."
            )
        else:
            coaching_notes.append(
                f"All compared players meet minimum sample thresholds in {resolved_format or 'the selected period'}."
            )

        return PlayerComparisonReport(
            team_id=team.team_id,
            team_name=team.name,
            evaluated_format=resolved_format,
            format_separated=(resolved_format != "overall"),
            start_date=start_date,
            end_date=end_date,
            players=summaries,
            role_mismatch_warning=role_mismatch,
            sample_size_mismatch_warning=sample_mismatch,
            caveats=caveats,
            coaching_notes=coaching_notes,
        )
