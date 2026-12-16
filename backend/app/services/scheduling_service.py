"""Deterministic, privacy-safe scheduling conflict detection (reusable for Phase 5 ADK)."""

import sqlite3

from app.core.exceptions import ConflictError


class SchedulingService:
    """Check overlapping matches, training sessions, venues, and player schedules."""

    @staticmethod
    def _normalize_venue(venue: str) -> str:
        return " ".join(venue.strip().lower().split())

    def assert_no_conflicts(
        self,
        conn: sqlite3.Connection,
        *,
        team_ids: list[str],
        venue: str | None,
        start_time: str,
        end_time: str,
        player_ids: list[str] | None = None,
        exclude_match_id: str | None = None,
        exclude_session_id: str | None = None,
    ) -> None:
        """
        Verify no overlapping active matches, training sessions, venues, or player bookings.

        Adjacent events where existing.end_time == start_time or existing.start_time == end_time
        are treated as non-overlapping. Conflict messages never expose another team's details.
        """
        unique_teams = list(dict.fromkeys(t for t in team_ids if t))

        # 1. Team schedule conflicts (matches & training)
        for tid in unique_teams:
            match_row = conn.execute(
                """
                SELECT 1 FROM matches
                WHERE (team_id = ? OR opponent_team_id = ?)
                  AND status != 'cancelled'
                  AND start_time < ? AND end_time > ?
                  AND (? IS NULL OR match_id != ?)
                LIMIT 1
                """,
                (tid, tid, end_time, start_time, exclude_match_id, exclude_match_id),
            ).fetchone()
            if match_row:
                raise ConflictError(
                    "Scheduling conflict: a team already has an active match during this time window."
                )

            session_row = conn.execute(
                """
                SELECT 1 FROM training_sessions
                WHERE team_id = ?
                  AND status != 'cancelled'
                  AND start_time < ? AND end_time > ?
                  AND (? IS NULL OR session_id != ?)
                LIMIT 1
                """,
                (tid, end_time, start_time, exclude_session_id, exclude_session_id),
            ).fetchone()
            if session_row:
                raise ConflictError(
                    "Scheduling conflict: a team already has an active training session during this time window."
                )

        # 2. Venue conflicts recorded inside TeamPulse (privacy-safe: no external team info leaked)
        if venue is not None:
            norm_venue = self._normalize_venue(venue)
            venue_match = conn.execute(
                """
                SELECT 1 FROM matches
                WHERE LOWER(TRIM(venue)) = ?
                  AND status != 'cancelled'
                  AND start_time < ? AND end_time > ?
                  AND (? IS NULL OR match_id != ?)
                LIMIT 1
                """,
                (norm_venue, end_time, start_time, exclude_match_id, exclude_match_id),
            ).fetchone()
            if venue_match:
                raise ConflictError(
                    "Scheduling conflict: this venue is already booked in TeamPulse during this time window."
                )

            venue_session = conn.execute(
                """
                SELECT 1 FROM training_sessions
                WHERE LOWER(TRIM(venue)) = ?
                  AND status != 'cancelled'
                  AND start_time < ? AND end_time > ?
                  AND (? IS NULL OR session_id != ?)
                LIMIT 1
                """,
                (norm_venue, end_time, start_time, exclude_session_id, exclude_session_id),
            ).fetchone()
            if venue_session:
                raise ConflictError(
                    "Scheduling conflict: this venue is already booked for training in TeamPulse during this time window."
                )

        # 3. Player conflicts (match squads + scheduled/present training participants)
        if player_ids:
            unique_players = list(dict.fromkeys(player_ids))
            placeholders = ", ".join("?" for _ in unique_players)

            player_match = conn.execute(
                f"""
                SELECT 1 FROM match_squads ms
                INNER JOIN matches m ON ms.match_id = m.match_id
                WHERE ms.player_id IN ({placeholders})
                  AND m.status != 'cancelled'
                  AND m.start_time < ? AND m.end_time > ?
                  AND (? IS NULL OR m.match_id != ?)
                LIMIT 1
                """,
                unique_players + [end_time, start_time, exclude_match_id, exclude_match_id],
            ).fetchone()
            if player_match:
                raise ConflictError(
                    "Scheduling conflict: one or more selected players are already scheduled for another match."
                )

            player_training = conn.execute(
                f"""
                SELECT 1 FROM training_attendance ta
                INNER JOIN training_sessions ts ON ta.session_id = ts.session_id
                WHERE ta.player_id IN ({placeholders})
                  AND (ta.is_scheduled = 1 OR ta.status = 'present')
                  AND ts.status != 'cancelled'
                  AND ts.start_time < ? AND ts.end_time > ?
                  AND (? IS NULL OR ts.session_id != ?)
                LIMIT 1
                """,
                unique_players + [end_time, start_time, exclude_session_id, exclude_session_id],
            ).fetchone()
            if player_training:
                raise ConflictError(
                    "Scheduling conflict: one or more selected players have an overlapping training session."
                )
