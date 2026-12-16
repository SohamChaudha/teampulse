"""Deterministic player and team analytics service (reusable for Phase 5 ADK tools)."""

from collections import defaultdict
from datetime import datetime, timezone
from typing import Any

from app.core.exceptions import AuthorizationError, NotFoundError
from app.models.domain import MatchStatus, PlayerStatus, ResultType, SessionStatus, UserRecord, UserRole
from app.repositories.base import (
    MatchRepository,
    PerformanceRepository,
    PlayerRepository,
    TeamRepository,
    TrainingRepository,
)
from app.schemas.analytics import (
    LeaderboardEntryBatting,
    LeaderboardEntryBowling,
    PlayerAnalyticsResponse,
    RecentPerformanceItem,
    TeamAnalyticsResponse,
    TeamLeaderboardResponse,
)
from app.utils.cricket_stats import (
    aggregate_batting,
    aggregate_bowling,
    aggregate_fielding,
    compute_attendance_summary,
    deliveries_to_overs,
)


class AnalyticsService:
    """Compute deterministic cricket analytics strictly from persisted records."""

    def __init__(
        self,
        perf_repo: PerformanceRepository,
        match_repo: MatchRepository,
        player_repo: PlayerRepository,
        team_repo: TeamRepository,
        training_repo: TrainingRepository,
    ) -> None:
        self._perf_repo = perf_repo
        self._match_repo = match_repo
        self._player_repo = player_repo
        self._team_repo = team_repo
        self._training_repo = training_repo

    def _require_team_member(self, team_id: str, current_user: UserRecord):
        team = self._team_repo.get_by_id(team_id)
        if not team:
            raise NotFoundError("Team not found.")
        if current_user.role != UserRole.ADMIN and not self._team_repo.is_user_team_member(
            team_id, current_user.user_id
        ):
            raise AuthorizationError("You do not have access to this team's analytics.")
        return team

    def get_player_analytics(
        self,
        player_id: str,
        *,
        current_user: UserRecord,
        match_format: str | None = None,
        start_date: str | None = None,
        end_date: str | None = None,
        recent_innings: int = 5,
    ) -> PlayerAnalyticsResponse:
        """Compute player career, format-specific, recent-form, and attendance analytics."""
        player = self._player_repo.get_by_id(player_id, include_archived=True)
        if not player:
            raise NotFoundError("Player not found.")

        self._require_team_member(player.team_id, current_user)

        # Enforce self-only privacy for Player role using trusted DB relationship.
        if current_user.role == UserRole.PLAYER:
            is_self = (
                player.linked_user_id is not None
                and player.linked_user_id == current_user.user_id
                and current_user.player_id == player.player_id
            )
            if not is_self:
                raise AuthorizationError("Players may only view their own detailed analytics.")

        rows = self._perf_repo.list_eligible_for_player(
            player_id, match_format=match_format, start_date=start_date, end_date=end_date
        )

        batting = aggregate_batting(rows)
        bowling = aggregate_bowling(rows)
        fielding = aggregate_fielding(rows)

        by_format: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for row in rows:
            by_format[row["format"]].append(row)

        format_breakdown = {
            fmt: {
                "batting": aggregate_batting(fmt_rows),
                "bowling": aggregate_bowling(fmt_rows),
                "fielding": aggregate_fielding(fmt_rows),
            }
            for fmt, fmt_rows in by_format.items()
        }

        recent_slice = rows[-recent_innings:] if recent_innings > 0 else []
        recent_form = {
            "window_matches": len(recent_slice),
            "batting": aggregate_batting(recent_slice),
            "bowling": aggregate_bowling(recent_slice),
        }

        recent_performances = [
            RecentPerformanceItem(
                match_id=r["match_id"],
                format=r["format"],
                start_time=r["start_time"],
                opponent_name=r["opponent_name"],
                result_type=r["result_type"],
                batting_status=r["batting_status"],
                runs_scored=r["runs_scored"],
                balls_faced=r["balls_faced"],
                fours=r["fours"],
                sixes=r["sixes"],
                dismissal_status=r["dismissal_status"],
                bowling_status=r["bowling_status"],
                overs_bowled=deliveries_to_overs(r["legal_deliveries"]),
                legal_deliveries=r["legal_deliveries"],
                runs_conceded=r["runs_conceded"],
                wickets_taken=r["wickets_taken"],
                catches=r["catches"],
                run_outs=r["run_outs"],
                stumpings=r["stumpings"],
            )
            for r in reversed(rows)
        ]

        attendance_rows = self._training_repo.list_player_attendance(
            player_id, start_date=start_date, end_date=end_date
        )
        attendance_summary = compute_attendance_summary(attendance_rows)

        return PlayerAnalyticsResponse(
            player_id=player.player_id,
            team_id=player.team_id,
            full_name=player.full_name,
            playing_role=str(player.playing_role),
            status=str(player.status),
            is_archived=player.is_archived,
            matches_played=batting["matches_played"],
            batting=batting,
            bowling=bowling,
            fielding=fielding,
            format_breakdown=format_breakdown,
            recent_form=recent_form,
            recent_performances=recent_performances,
            attendance=attendance_summary,
        )

    def _build_leaderboards(
        self,
        team_id: str,
        *,
        match_format: str | None = None,
        start_date: str | None = None,
        end_date: str | None = None,
    ) -> TeamLeaderboardResponse:
        rows = self._perf_repo.list_eligible_for_team(
            team_id, match_format=match_format, start_date=start_date, end_date=end_date
        )
        grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
        player_meta: dict[str, tuple[str, str]] = {}
        for row in rows:
            pid = row["player_id"]
            grouped[pid].append(row)
            player_meta[pid] = (row["player_name"], row["playing_role"])

        batting_board: list[LeaderboardEntryBatting] = []
        bowling_board: list[LeaderboardEntryBowling] = []

        for pid, p_rows in grouped.items():
            full_name, role = player_meta[pid]
            bat = aggregate_batting(p_rows)
            bowl = aggregate_bowling(p_rows)
            if bat["innings_played"] > 0 or bat["matches_played"] > 0:
                batting_board.append(
                    LeaderboardEntryBatting(
                        player_id=pid,
                        full_name=full_name,
                        playing_role=role,
                        matches=bat["matches_played"],
                        innings_played=bat["innings_played"],
                        runs=bat["total_runs"],
                        balls_faced=bat["balls_faced"],
                        not_outs=bat["not_outs"],
                        average=bat["batting_average"],
                        strike_rate=bat["strike_rate"],
                        highest_score=bat["highest_score"],
                    )
                )
            if bowl["innings_bowled"] > 0:
                bowling_board.append(
                    LeaderboardEntryBowling(
                        player_id=pid,
                        full_name=full_name,
                        playing_role=role,
                        matches=bat["matches_played"],
                        innings_bowled=bowl["innings_bowled"],
                        overs_bowled=bowl["overs_bowled"],
                        legal_deliveries=bowl["legal_deliveries"],
                        runs_conceded=bowl["runs_conceded"],
                        wickets=bowl["total_wickets"],
                        economy=bowl["economy_rate"],
                        bowling_average=bowl["bowling_average"],
                        best_bowling=bowl["best_bowling"],
                    )
                )

        batting_board.sort(
            key=lambda x: (-x.runs, -(x.strike_rate or 0.0), x.full_name.lower())
        )
        bowling_board.sort(
            key=lambda x: (-x.wickets, x.economy if x.economy is not None else 999.0, x.full_name.lower())
        )
        return TeamLeaderboardResponse(
            team_id=team_id, batting=batting_board, bowling=bowling_board
        )

    def get_team_leaderboard(
        self,
        team_id: str,
        *,
        current_user: UserRecord,
        match_format: str | None = None,
        start_date: str | None = None,
        end_date: str | None = None,
    ) -> TeamLeaderboardResponse:
        """Return team batting and bowling leaderboards from completed matches."""
        self._require_team_member(team_id, current_user)
        return self._build_leaderboards(
            team_id, match_format=match_format, start_date=start_date, end_date=end_date
        )

    def get_team_analytics(
        self,
        team_id: str,
        *,
        current_user: UserRecord,
        match_format: str | None = None,
        start_date: str | None = None,
        end_date: str | None = None,
    ) -> TeamAnalyticsResponse:
        """Compute deterministic team roster, match outcome, attendance, and top-performer analytics."""
        team = self._require_team_member(team_id, current_user)
        players, _ = self._player_repo.list_by_team(team_id, limit=500, offset=0)

        active_players = sum(1 for p in players if p.status == PlayerStatus.ACTIVE)
        injured_players = sum(1 for p in players if p.status == PlayerStatus.INJURED)
        inactive_players = sum(1 for p in players if p.status == PlayerStatus.INACTIVE)

        matches = self._match_repo.list_by_team(
            team_id, match_format=match_format, start_date=start_date, end_date=end_date
        )
        completed = [m for m in matches if m.status == MatchStatus.COMPLETED]

        won = 0
        lost = 0
        tied = 0
        drawn = 0
        no_result = 0
        for m in completed:
            # If team_id is opponent_team_id on an internal match, flip win/loss perspective.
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
                no_result += 1

        # Win percentage denominator: decided matches (wins + losses), excluding ties/draws/no_result.
        decided = won + lost
        win_pct = round((won / decided) * 100, 2) if decided > 0 else None

        now_iso = datetime.now(timezone.utc).isoformat()
        upcoming_matches = sum(
            1 for m in matches if m.status == MatchStatus.SCHEDULED and m.end_time >= now_iso
        )

        sessions = self._training_repo.list_by_team(
            team_id, start_date=start_date, end_date=end_date
        )
        upcoming_sessions = sum(
            1 for s in sessions if s.status == SessionStatus.SCHEDULED and s.end_time >= now_iso
        )

        all_att_records = []
        for s in sessions:
            if s.status != SessionStatus.CANCELLED:
                all_att_records.extend(self._training_repo.get_attendance(s.session_id))
        att_summary = compute_attendance_summary(all_att_records)

        leaderboards = self._build_leaderboards(
            team_id, match_format=match_format, start_date=start_date, end_date=end_date
        )

        return TeamAnalyticsResponse(
            team_id=team.team_id,
            team_name=team.name,
            total_players=len(players),
            active_players=active_players,
            injured_players=injured_players,
            inactive_players=inactive_players,
            matches_played=len(completed),
            matches_won=won,
            matches_lost=lost,
            matches_tied=tied,
            matches_drawn=drawn,
            matches_no_result=no_result,
            decided_matches=decided,
            win_percentage=win_pct,
            upcoming_matches=upcoming_matches,
            upcoming_training_sessions=upcoming_sessions,
            training_attendance_summary=att_summary,
            top_run_scorers=leaderboards.batting[:5],
            leading_wicket_takers=leaderboards.bowling[:5],
        )
