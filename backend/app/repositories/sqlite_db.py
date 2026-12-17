"""SQLite database initialization, atomic migrations, and connection management."""

from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
import sqlite3
from typing import Iterator

PHASE3_STATEMENTS: tuple[str, ...] = (
    """
    CREATE TABLE IF NOT EXISTS users (
        user_id TEXT PRIMARY KEY,
        email TEXT NOT NULL UNIQUE,
        full_name TEXT NOT NULL,
        password_hash TEXT NOT NULL,
        role TEXT NOT NULL,
        player_id TEXT,
        is_active INTEGER NOT NULL DEFAULT 1,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS refresh_tokens (
        jti TEXT PRIMARY KEY,
        user_id TEXT NOT NULL,
        expires_at INTEGER NOT NULL,
        revoked INTEGER NOT NULL DEFAULT 0,
        created_at TEXT NOT NULL,
        FOREIGN KEY (user_id) REFERENCES users (user_id) ON DELETE CASCADE
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_refresh_tokens_user_id ON refresh_tokens (user_id)",
    """
    CREATE TABLE IF NOT EXISTS teams (
        team_id TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        club_or_academy TEXT,
        sport_type TEXT NOT NULL DEFAULT 'cricket',
        age_group_or_division TEXT,
        manager_user_id TEXT NOT NULL,
        season TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        FOREIGN KEY (manager_user_id) REFERENCES users (user_id)
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_teams_manager_user_id ON teams (manager_user_id)",
    """
    CREATE TABLE IF NOT EXISTS team_memberships (
        team_id TEXT NOT NULL,
        user_id TEXT NOT NULL,
        member_role TEXT NOT NULL,
        created_at TEXT NOT NULL,
        PRIMARY KEY (team_id, user_id),
        FOREIGN KEY (team_id) REFERENCES teams (team_id) ON DELETE CASCADE,
        FOREIGN KEY (user_id) REFERENCES users (user_id) ON DELETE CASCADE
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_team_memberships_user_id ON team_memberships (user_id)",
    """
    CREATE TABLE IF NOT EXISTS players (
        player_id TEXT PRIMARY KEY,
        team_id TEXT NOT NULL,
        linked_user_id TEXT,
        sport_type TEXT NOT NULL DEFAULT 'cricket',
        full_name TEXT NOT NULL,
        jersey_number INTEGER,
        date_of_birth TEXT,
        playing_role TEXT NOT NULL,
        batting_style TEXT,
        bowling_style TEXT,
        status TEXT NOT NULL DEFAULT 'active',
        career_summary TEXT NOT NULL,
        is_archived INTEGER NOT NULL DEFAULT 0,
        archived_at TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        FOREIGN KEY (team_id) REFERENCES teams (team_id) ON DELETE CASCADE,
        FOREIGN KEY (linked_user_id) REFERENCES users (user_id) ON DELETE SET NULL
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_players_team_id ON players (team_id)",
    """
    CREATE UNIQUE INDEX IF NOT EXISTS idx_players_active_jersey
        ON players (team_id, jersey_number)
        WHERE jersey_number IS NOT NULL AND is_archived = 0
    """,
)

MIGRATION_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS schema_migrations (
    version INTEGER PRIMARY KEY,
    description TEXT NOT NULL,
    applied_at TEXT NOT NULL
)
"""

PHASE4_STATEMENTS_V2: tuple[str, ...] = (
    """
    CREATE TABLE IF NOT EXISTS matches (
        match_id TEXT PRIMARY KEY,
        team_id TEXT NOT NULL,
        opponent_name TEXT NOT NULL,
        opponent_team_id TEXT,
        sport_type TEXT NOT NULL DEFAULT 'cricket',
        format TEXT NOT NULL CHECK (format IN ('T10', 'T20', 'ODI', 'Test', 'Custom')),
        custom_overs INTEGER CHECK (custom_overs IS NULL OR (custom_overs >= 1 AND custom_overs <= 100)),
        venue TEXT NOT NULL,
        start_time TEXT NOT NULL,
        end_time TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'scheduled'
            CHECK (status IN ('scheduled', 'in_progress', 'completed', 'cancelled', 'postponed')),
        result_type TEXT
            CHECK (result_type IS NULL OR result_type IN ('win', 'loss', 'draw', 'tie', 'no_result')),
        team_score INTEGER CHECK (team_score IS NULL OR team_score >= 0),
        team_wickets INTEGER CHECK (team_wickets IS NULL OR (team_wickets >= 0 AND team_wickets <= 10)),
        team_balls INTEGER CHECK (team_balls IS NULL OR team_balls >= 0),
        opponent_score INTEGER CHECK (opponent_score IS NULL OR opponent_score >= 0),
        opponent_wickets INTEGER CHECK (opponent_wickets IS NULL OR (opponent_wickets >= 0 AND opponent_wickets <= 10)),
        opponent_balls INTEGER CHECK (opponent_balls IS NULL OR opponent_balls >= 0),
        winning_margin TEXT,
        notes TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        CHECK (start_time < end_time),
        FOREIGN KEY (team_id) REFERENCES teams (team_id) ON DELETE CASCADE,
        FOREIGN KEY (opponent_team_id) REFERENCES teams (team_id) ON DELETE SET NULL
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_matches_team_time ON matches (team_id, start_time)",
    "CREATE INDEX IF NOT EXISTS idx_matches_opp_time ON matches (opponent_team_id, start_time)",
    "CREATE INDEX IF NOT EXISTS idx_matches_venue_time ON matches (venue, start_time)",
    "CREATE INDEX IF NOT EXISTS idx_matches_status_time ON matches (status, start_time)",
    """
    CREATE TABLE IF NOT EXISTS match_squads (
        match_id TEXT NOT NULL,
        player_id TEXT NOT NULL,
        is_playing_xi INTEGER NOT NULL DEFAULT 1,
        selection_role TEXT,
        created_at TEXT NOT NULL,
        PRIMARY KEY (match_id, player_id),
        FOREIGN KEY (match_id) REFERENCES matches (match_id) ON DELETE CASCADE,
        FOREIGN KEY (player_id) REFERENCES players (player_id) ON DELETE RESTRICT
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_match_squads_player_id ON match_squads (player_id, match_id)",
    """
    CREATE TABLE IF NOT EXISTS match_performances (
        performance_id TEXT PRIMARY KEY,
        match_id TEXT NOT NULL,
        player_id TEXT NOT NULL,
        team_id TEXT NOT NULL,
        innings_number INTEGER NOT NULL DEFAULT 1 CHECK (innings_number = 1),
        batting_status TEXT NOT NULL DEFAULT 'not_batted'
            CHECK (batting_status IN ('not_batted', 'batted', 'dnb', 'absent_hurt')),
        runs_scored INTEGER NOT NULL DEFAULT 0 CHECK (runs_scored >= 0),
        balls_faced INTEGER NOT NULL DEFAULT 0 CHECK (balls_faced >= 0),
        fours INTEGER NOT NULL DEFAULT 0 CHECK (fours >= 0),
        sixes INTEGER NOT NULL DEFAULT 0 CHECK (sixes >= 0),
        dismissal_status TEXT CHECK (
            dismissal_status IS NULL OR dismissal_status IN (
                'not_out', 'bowled', 'caught', 'lbw', 'run_out',
                'stumped', 'hit_wicket', 'retired_hurt', 'retired_out', 'other'
            )
        ),
        bowling_status TEXT NOT NULL DEFAULT 'did_not_bowl'
            CHECK (bowling_status IN ('did_not_bowl', 'bowled')),
        legal_deliveries INTEGER NOT NULL DEFAULT 0 CHECK (legal_deliveries >= 0),
        runs_conceded INTEGER NOT NULL DEFAULT 0 CHECK (runs_conceded >= 0),
        wickets_taken INTEGER NOT NULL DEFAULT 0 CHECK (wickets_taken >= 0 AND wickets_taken <= 10),
        maidens INTEGER NOT NULL DEFAULT 0 CHECK (maidens >= 0),
        catches INTEGER NOT NULL DEFAULT 0 CHECK (catches >= 0),
        run_outs INTEGER NOT NULL DEFAULT 0 CHECK (run_outs >= 0),
        stumpings INTEGER NOT NULL DEFAULT 0 CHECK (stumpings >= 0),
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        CHECK ((fours * 4 + sixes * 6) <= runs_scored),
        CHECK (
            batting_status = 'batted'
            OR (runs_scored = 0 AND balls_faced = 0 AND fours = 0 AND sixes = 0 AND dismissal_status IS NULL)
        ),
        CHECK (maidens * 6 <= legal_deliveries),
        CHECK (
            bowling_status = 'bowled'
            OR (legal_deliveries = 0 AND runs_conceded = 0 AND wickets_taken = 0 AND maidens = 0)
        ),
        UNIQUE (match_id, player_id, innings_number),
        FOREIGN KEY (match_id) REFERENCES matches (match_id) ON DELETE CASCADE,
        FOREIGN KEY (player_id) REFERENCES players (player_id) ON DELETE RESTRICT,
        FOREIGN KEY (team_id) REFERENCES teams (team_id) ON DELETE CASCADE
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_match_perf_player_id ON match_performances (player_id, match_id)",
    "CREATE INDEX IF NOT EXISTS idx_match_perf_team_id ON match_performances (team_id, match_id)",
    """
    CREATE TABLE IF NOT EXISTS training_sessions (
        session_id TEXT PRIMARY KEY,
        team_id TEXT NOT NULL,
        title TEXT NOT NULL,
        training_type TEXT NOT NULL CHECK (
            training_type IN (
                'batting', 'bowling', 'fielding', 'fitness', 'wicketkeeping', 'general_practice'
            )
        ),
        coach_user_id TEXT,
        venue TEXT NOT NULL,
        start_time TEXT NOT NULL,
        end_time TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'scheduled'
            CHECK (status IN ('scheduled', 'completed', 'cancelled')),
        description TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        CHECK (start_time < end_time),
        FOREIGN KEY (team_id) REFERENCES teams (team_id) ON DELETE CASCADE,
        FOREIGN KEY (coach_user_id) REFERENCES users (user_id) ON DELETE SET NULL
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_training_team_time ON training_sessions (team_id, start_time)",
    "CREATE INDEX IF NOT EXISTS idx_training_venue_time ON training_sessions (venue, start_time)",
    """
    CREATE TABLE IF NOT EXISTS training_attendance (
        session_id TEXT NOT NULL,
        player_id TEXT NOT NULL,
        team_id TEXT NOT NULL,
        is_scheduled INTEGER NOT NULL DEFAULT 1,
        status TEXT NOT NULL DEFAULT 'not_recorded'
            CHECK (status IN ('present', 'absent', 'excused', 'not_recorded')),
        remarks TEXT,
        marked_by TEXT,
        updated_at TEXT NOT NULL,
        PRIMARY KEY (session_id, player_id),
        FOREIGN KEY (session_id) REFERENCES training_sessions (session_id) ON DELETE CASCADE,
        FOREIGN KEY (player_id) REFERENCES players (player_id) ON DELETE RESTRICT,
        FOREIGN KEY (team_id) REFERENCES teams (team_id) ON DELETE CASCADE,
        FOREIGN KEY (marked_by) REFERENCES users (user_id) ON DELETE SET NULL
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_training_att_player_id ON training_attendance (player_id, session_id)",
)

PHASE5_STATEMENTS_V3: tuple[str, ...] = (
    """
    CREATE TABLE IF NOT EXISTS ai_conversations (
        conversation_id TEXT PRIMARY KEY,
        user_id TEXT NOT NULL,
        team_id TEXT NOT NULL,
        title TEXT NOT NULL,
        timezone TEXT NOT NULL DEFAULT 'UTC',
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        expires_at TEXT NOT NULL,
        is_deleted INTEGER NOT NULL DEFAULT 0,
        FOREIGN KEY (user_id) REFERENCES users (user_id) ON DELETE CASCADE,
        FOREIGN KEY (team_id) REFERENCES teams (team_id) ON DELETE CASCADE
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_ai_conv_user_team ON ai_conversations (user_id, team_id, updated_at)",
    """
    CREATE TABLE IF NOT EXISTS ai_messages (
        message_id TEXT PRIMARY KEY,
        conversation_id TEXT NOT NULL,
        role TEXT NOT NULL CHECK (role IN ('user', 'assistant', 'system')),
        content TEXT NOT NULL,
        structured_data_json TEXT,
        action_id TEXT,
        created_at TEXT NOT NULL,
        FOREIGN KEY (conversation_id) REFERENCES ai_conversations (conversation_id) ON DELETE CASCADE
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_ai_msg_conv_time ON ai_messages (conversation_id, created_at)",
    """
    CREATE TABLE IF NOT EXISTS ai_pending_actions (
        action_id TEXT PRIMARY KEY,
        conversation_id TEXT NOT NULL,
        user_id TEXT NOT NULL,
        team_id TEXT NOT NULL,
        action_type TEXT NOT NULL CHECK (action_type IN ('schedule_match', 'schedule_training')),
        summary TEXT NOT NULL,
        payload_json TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'pending'
            CHECK (status IN ('pending', 'executing', 'confirmed', 'rejected', 'expired', 'failed')),
        idempotency_key TEXT NOT NULL UNIQUE,
        created_at TEXT NOT NULL,
        expires_at TEXT NOT NULL,
        resolved_at TEXT,
        result_json TEXT,
        error_message TEXT,
        FOREIGN KEY (conversation_id) REFERENCES ai_conversations (conversation_id) ON DELETE CASCADE,
        FOREIGN KEY (user_id) REFERENCES users (user_id) ON DELETE CASCADE,
        FOREIGN KEY (team_id) REFERENCES teams (team_id) ON DELETE CASCADE
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_ai_actions_conv_status ON ai_pending_actions (conversation_id, status)",
    "CREATE INDEX IF NOT EXISTS idx_ai_actions_user_status ON ai_pending_actions (user_id, status)",
)

PHASE6_STATEMENTS_V4: tuple[str, ...] = (
    """
    CREATE TABLE ai_pending_actions_v4 (
        action_id TEXT PRIMARY KEY,
        conversation_id TEXT NOT NULL,
        user_id TEXT NOT NULL,
        team_id TEXT NOT NULL,
        action_type TEXT NOT NULL CHECK (
            action_type IN (
                'schedule_match',
                'schedule_training',
                'save_training_plan',
                'approve_training_plan',
                'schedule_training_plan'
            )
        ),
        summary TEXT NOT NULL,
        payload_json TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'pending'
            CHECK (status IN ('pending', 'executing', 'confirmed', 'rejected', 'expired', 'failed')),
        idempotency_key TEXT NOT NULL UNIQUE,
        created_at TEXT NOT NULL,
        expires_at TEXT NOT NULL,
        resolved_at TEXT,
        result_json TEXT,
        error_message TEXT,
        FOREIGN KEY (conversation_id) REFERENCES ai_conversations (conversation_id) ON DELETE CASCADE,
        FOREIGN KEY (user_id) REFERENCES users (user_id) ON DELETE CASCADE,
        FOREIGN KEY (team_id) REFERENCES teams (team_id) ON DELETE CASCADE
    )
    """,
    """
    INSERT INTO ai_pending_actions_v4 (
        action_id, conversation_id, user_id, team_id, action_type, summary,
        payload_json, status, idempotency_key, created_at, expires_at,
        resolved_at, result_json, error_message
    )
    SELECT
        action_id, conversation_id, user_id, team_id, action_type, summary,
        payload_json, status, idempotency_key, created_at, expires_at,
        resolved_at, result_json, error_message
    FROM ai_pending_actions
    """,
    "DROP TABLE ai_pending_actions",
    "ALTER TABLE ai_pending_actions_v4 RENAME TO ai_pending_actions",
    "CREATE INDEX IF NOT EXISTS idx_ai_actions_conv_status ON ai_pending_actions (conversation_id, status)",
    "CREATE INDEX IF NOT EXISTS idx_ai_actions_user_status ON ai_pending_actions (user_id, status)",
    """
    CREATE TABLE IF NOT EXISTS training_plans (
        plan_id TEXT PRIMARY KEY,
        team_id TEXT NOT NULL,
        target_type TEXT NOT NULL CHECK (target_type IN ('player', 'group')),
        player_id TEXT,
        target_player_ids_json TEXT NOT NULL DEFAULT '[]',
        title TEXT NOT NULL,
        plan_scope TEXT NOT NULL CHECK (plan_scope IN ('single_session', 'weekly', 'custom')),
        duration_days INTEGER NOT NULL CHECK (duration_days >= 1 AND duration_days <= 28),
        match_format TEXT,
        analysis_period_start TEXT,
        analysis_period_end TEXT,
        objectives TEXT NOT NULL,
        evidence_snapshot_json TEXT NOT NULL DEFAULT '{}',
        activities_json TEXT NOT NULL DEFAULT '[]',
        baseline_metrics_json TEXT NOT NULL DEFAULT '{}',
        status TEXT NOT NULL DEFAULT 'draft'
            CHECK (status IN ('draft', 'approved', 'active', 'completed', 'cancelled')),
        source TEXT NOT NULL DEFAULT 'ai_generated'
            CHECK (source IN ('ai_generated', 'manual')),
        version INTEGER NOT NULL DEFAULT 1,
        created_by TEXT NOT NULL,
        approved_by TEXT,
        approved_at TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        FOREIGN KEY (team_id) REFERENCES teams (team_id) ON DELETE CASCADE,
        FOREIGN KEY (player_id) REFERENCES players (player_id) ON DELETE SET NULL,
        FOREIGN KEY (created_by) REFERENCES users (user_id),
        FOREIGN KEY (approved_by) REFERENCES users (user_id)
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_training_plans_team_status ON training_plans (team_id, status, updated_at)",
    "CREATE INDEX IF NOT EXISTS idx_training_plans_player_status ON training_plans (player_id, status)",
    """
    CREATE TABLE IF NOT EXISTS training_plan_sessions (
        plan_id TEXT NOT NULL,
        session_id TEXT NOT NULL,
        activity_index INTEGER NOT NULL DEFAULT 0,
        created_at TEXT NOT NULL,
        PRIMARY KEY (plan_id, session_id),
        FOREIGN KEY (plan_id) REFERENCES training_plans (plan_id) ON DELETE CASCADE,
        FOREIGN KEY (session_id) REFERENCES training_sessions (session_id) ON DELETE CASCADE
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_training_plan_sessions_session_id ON training_plan_sessions (session_id)",
)


class SqliteDatabase:
    """Thread-safe SQLite database wrapper with atomic repeatable schema migrations."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)

    def initialize(self) -> None:
        """Create parent directories and apply schema migrations v1-v4 atomically."""
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as conn:
            conn.execute("PRAGMA journal_mode = WAL;")

        with self.connect(immediate=True) as conn:
            for stmt in PHASE3_STATEMENTS:
                conn.execute(stmt)
            conn.execute(MIGRATION_TABLE_SQL)

            applied = {
                row["version"]
                for row in conn.execute("SELECT version FROM schema_migrations").fetchall()
            }
            now = datetime.now(timezone.utc).isoformat()
            if 1 not in applied:
                conn.execute(
                    "INSERT INTO schema_migrations (version, description, applied_at) VALUES (?, ?, ?)",
                    (1, "Phase 3 core users, teams, players", now),
                )
            if 2 not in applied:
                for stmt in PHASE4_STATEMENTS_V2:
                    conn.execute(stmt)
                conn.execute(
                    "INSERT INTO schema_migrations (version, description, applied_at) VALUES (?, ?, ?)",
                    (2, "Phase 4 matches, squads, performances, training, attendance", now),
                )
            if 3 not in applied:
                for stmt in PHASE5_STATEMENTS_V3:
                    conn.execute(stmt)
                conn.execute(
                    "INSERT INTO schema_migrations (version, description, applied_at) VALUES (?, ?, ?)",
                    (3, "Phase 5 AI conversations, messages, and pending confirmations", now),
                )
            if 4 not in applied:
                for stmt in PHASE6_STATEMENTS_V4:
                    conn.execute(stmt)
                conn.execute(
                    "INSERT INTO schema_migrations (version, description, applied_at) VALUES (?, ?, ?)",
                    (4, "Phase 6 training plans, plan sessions bridge, and expanded AI actions", now),
                )

    @contextmanager
    def connect(self, *, immediate: bool = False) -> Iterator[sqlite3.Connection]:
        """Yield a configured SQLite connection with row access and transactional control."""
        conn = sqlite3.connect(
            self.db_path,
            timeout=10.0,
            check_same_thread=False,
            isolation_level=None if immediate else "",
        )
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        if immediate:
            conn.execute("BEGIN IMMEDIATE")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
