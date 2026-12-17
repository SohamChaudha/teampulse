"""Phase 7.9 SQLite-to-AWS-DynamoDB migration, backup, idempotent loader, and parity verifier."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import random
import sqlite3
import time
from typing import Any

from boto3.dynamodb.conditions import Key
from botocore.exceptions import ClientError

from app.core.exceptions import ConflictError, ValidationDomainError
from app.repositories.dynamodb_client import DynamoDbClientManager, translate_dynamo_error
from app.repositories.dynamodb_schedule_manager import (
    event_sk,
    player_schedule_pk,
    team_schedule_pk,
    venue_schedule_pk,
)
from app.repositories.dynamodb_utils import (
    from_dynamo_value,
    get_item_strong,
    iso_to_epoch,
    query_all,
    to_dynamo_item,
)
from app.repositories.factory import build_dynamo_bundle

_EPOCH_FALLBACK = "1970-01-01T00:00:00+00:00"
_ACTION_IDEMP_RETENTION_SECONDS = 86400
_TRANSIENT_THROTTLE_CODES = {
    "ProvisionedThroughputExceededException",
    "ThrottlingException",
    "RequestLimitExceeded",
    "InternalServerError",
    "ServiceUnavailable",
}

MIGRATION_TABLE_ORDER: tuple[str, ...] = (
    "users",
    "teams",
    "players",
    "matches",
    "performances",
    "training_sessions",
    "schedules",
    "ai_conversations",
    "training_plans",
)


@dataclass
class BackupManifest:
    """Integrity metadata for an atomic pre-migration SQLite backup."""

    source_path: str
    backup_path: str
    manifest_path: str
    sha256: str
    integrity_check: str
    created_at: str
    row_counts: dict[str, int]


@dataclass
class SqliteSnapshot:
    """Validated point-in-time relational snapshot extracted from SQLite."""

    schema_version: int
    row_counts: dict[str, int]
    users: list[dict[str, Any]]
    refresh_tokens: list[dict[str, Any]]
    teams: list[dict[str, Any]]
    team_memberships: list[dict[str, Any]]
    players: list[dict[str, Any]]
    matches: list[dict[str, Any]]
    match_squads: list[dict[str, Any]]
    match_performances: list[dict[str, Any]]
    training_sessions: list[dict[str, Any]]
    training_attendance: list[dict[str, Any]]
    ai_conversations: list[dict[str, Any]]
    ai_messages: list[dict[str, Any]]
    ai_pending_actions: list[dict[str, Any]]
    training_plans: list[dict[str, Any]]
    training_plan_sessions: list[dict[str, Any]]


@dataclass
class PlannedItem:
    """Single target DynamoDB item produced deterministically from SQLite state."""

    table_suffix: str
    category: str
    item: dict[str, Any]

    @property
    def checkpoint_id(self) -> str:
        return f"{self.table_suffix}::{self.item['pk']}::{self.item['sk']}"


@dataclass
class MigrationPlan:
    """Complete ordered DynamoDB write plan and expected verification totals."""

    items: list[PlannedItem] = field(default_factory=list)
    expected_counts: dict[str, dict[str, int]] = field(default_factory=dict)
    policy_adjustments: dict[str, int] = field(default_factory=dict)
    adk_session_db_note: str = (
        "Google ADK SqliteSessionService database (teampulse_adk_sessions.db) is "
        "intentionally retained outside DynamoDB for local session history."
    )


class SqliteBackupManager:
    """Create and verify atomic online SQLite backups via sqlite3 Connection.backup()."""

    @staticmethod
    def create_backup(
        sqlite_path: Path, backup_dir: Path, *, timestamp_tag: str | None = None
    ) -> BackupManifest:
        if not sqlite_path.exists():
            raise ValidationDomainError(f"Source SQLite database does not exist: {sqlite_path}")

        backup_dir.mkdir(parents=True, exist_ok=True)
        now = datetime.now(timezone.utc)
        tag = timestamp_tag or now.strftime("%Y%m%dT%H%M%SZ")
        backup_path = backup_dir / f"teampulse_pre_migration_{tag}.db"
        manifest_path = backup_dir / f"teampulse_pre_migration_{tag}.manifest.json"

        src_conn = sqlite3.connect(f"file:{sqlite_path}?mode=ro", uri=True, timeout=10.0)
        dst_conn = sqlite3.connect(str(backup_path), timeout=10.0)
        try:
            src_conn.backup(dst_conn)
            dst_conn.commit()
        finally:
            dst_conn.close()
            src_conn.close()

        # Verify integrity and collect exact row counts on the backup file itself
        verify_conn = sqlite3.connect(f"file:{backup_path}?mode=ro", uri=True, timeout=10.0)
        verify_conn.row_factory = sqlite3.Row
        try:
            chk_row = verify_conn.execute("PRAGMA integrity_check;").fetchone()
            integrity = str(chk_row[0]) if chk_row else "failed"
            if integrity.lower() != "ok":
                raise ValidationDomainError(
                    f"Backup SQLite integrity check failed ({integrity}). Aborting migration."
                )

            tables = [
                r["name"]
                for r in verify_conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
                ).fetchall()
            ]
            row_counts = {
                tbl: int(verify_conn.execute(f'SELECT COUNT(*) FROM "{tbl}"').fetchone()[0])
                for tbl in tables
            }
        finally:
            verify_conn.close()

        sha = hashlib.sha256(backup_path.read_bytes()).hexdigest()
        manifest = BackupManifest(
            source_path=str(sqlite_path),
            backup_path=str(backup_path),
            manifest_path=str(manifest_path),
            sha256=sha,
            integrity_check=integrity,
            created_at=now.isoformat(),
            row_counts=row_counts,
        )
        manifest_path.write_text(
            json.dumps(
                {
                    "source_path": manifest.source_path,
                    "backup_path": manifest.backup_path,
                    "sha256": manifest.sha256,
                    "integrity_check": manifest.integrity_check,
                    "created_at": manifest.created_at,
                    "row_counts": manifest.row_counts,
                },
                indent=2,
                sort_keys=True,
            ),
            encoding="utf-8",
        )
        return manifest


class SqliteSnapshotReader:
    """Extract and strictly validate relational invariants from a source SQLite database."""

    @staticmethod
    def _rows(conn: sqlite3.Connection, sql: str) -> list[dict[str, Any]]:
        return [dict(r) for r in conn.execute(sql).fetchall()]

    @classmethod
    def read_and_validate(cls, sqlite_path: Path) -> SqliteSnapshot:
        if not sqlite_path.exists():
            raise ValidationDomainError(f"Source SQLite database does not exist: {sqlite_path}")

        conn = sqlite3.connect(f"file:{sqlite_path}?mode=ro", uri=True, timeout=10.0)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("BEGIN")
            migrations = [
                int(r["version"])
                for r in conn.execute(
                    "SELECT version FROM schema_migrations ORDER BY version ASC"
                ).fetchall()
            ]
            if not migrations or max(migrations) < 4:
                raise ValidationDomainError(
                    f"SQLite schema version must be >= 4 (found {migrations}). Run backend init first."
                )

            users = cls._rows(conn, "SELECT * FROM users ORDER BY created_at ASC, user_id ASC")
            refresh_tokens = cls._rows(
                conn, "SELECT * FROM refresh_tokens ORDER BY created_at ASC, jti ASC"
            )
            teams = cls._rows(conn, "SELECT * FROM teams ORDER BY created_at ASC, team_id ASC")
            memberships = cls._rows(
                conn, "SELECT * FROM team_memberships ORDER BY team_id ASC, user_id ASC"
            )
            players = cls._rows(
                conn, "SELECT * FROM players ORDER BY team_id ASC, player_id ASC"
            )
            matches = cls._rows(
                conn, "SELECT * FROM matches ORDER BY start_time ASC, match_id ASC"
            )
            match_squads = cls._rows(
                conn, "SELECT * FROM match_squads ORDER BY match_id ASC, created_at ASC, player_id ASC"
            )
            performances = cls._rows(
                conn,
                "SELECT * FROM match_performances ORDER BY match_id ASC, innings_number ASC, player_id ASC",
            )
            training_sessions = cls._rows(
                conn, "SELECT * FROM training_sessions ORDER BY start_time ASC, session_id ASC"
            )
            training_attendance = cls._rows(
                conn,
                "SELECT * FROM training_attendance ORDER BY session_id ASC, player_id ASC",
            )
            ai_conversations = cls._rows(
                conn, "SELECT * FROM ai_conversations ORDER BY created_at ASC, conversation_id ASC"
            )
            ai_messages = cls._rows(
                conn, "SELECT * FROM ai_messages ORDER BY created_at ASC, message_id ASC"
            )
            ai_actions = cls._rows(
                conn, "SELECT * FROM ai_pending_actions ORDER BY created_at ASC, action_id ASC"
            )
            training_plans = cls._rows(
                conn, "SELECT * FROM training_plans ORDER BY created_at ASC, plan_id ASC"
            )
            plan_sessions = cls._rows(
                conn,
                "SELECT * FROM training_plan_sessions ORDER BY plan_id ASC, activity_index ASC, created_at ASC",
            )

            tables = [
                r["name"]
                for r in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
                ).fetchall()
            ]
            row_counts = {
                tbl: int(conn.execute(f'SELECT COUNT(*) FROM "{tbl}"').fetchone()[0])
                for tbl in tables
            }
            conn.rollback()
        finally:
            conn.close()

        snap = SqliteSnapshot(
            schema_version=max(migrations),
            row_counts=row_counts,
            users=users,
            refresh_tokens=refresh_tokens,
            teams=teams,
            team_memberships=memberships,
            players=players,
            matches=matches,
            match_squads=match_squads,
            match_performances=performances,
            training_sessions=training_sessions,
            training_attendance=training_attendance,
            ai_conversations=ai_conversations,
            ai_messages=ai_messages,
            ai_pending_actions=ai_actions,
            training_plans=training_plans,
            training_plan_sessions=plan_sessions,
        )
        cls._validate_invariants(snap)
        return snap

    @staticmethod
    def _validate_invariants(snap: SqliteSnapshot) -> None:
        user_ids = {u["user_id"] for u in snap.users}
        team_ids = {t["team_id"] for t in snap.teams}
        player_ids = {p["player_id"] for p in snap.players}
        match_ids = {m["match_id"] for m in snap.matches}
        session_ids = {s["session_id"] for s in snap.training_sessions}
        conv_ids = {c["conversation_id"] for c in snap.ai_conversations}
        plan_ids = {p["plan_id"] for p in snap.training_plans}

        # Case-insensitive email uniqueness
        seen_emails: set[str] = set()
        for u in snap.users:
            norm = str(u["email"]).strip().lower()
            if not norm or norm in seen_emails:
                raise ValidationDomainError(
                    f"Duplicate or blank normalized email detected for user_id={u['user_id']}."
                )
            seen_emails.add(norm)

        # Active jersey & linked_user_id uniqueness + user ref integrity
        active_jerseys: set[tuple[str, int]] = set()
        linked_users: set[str] = set()
        for p in snap.players:
            if p["team_id"] not in team_ids:
                raise ValidationDomainError(f"Orphan player team_id={p['team_id']}.")
            if not p["is_archived"] and p["jersey_number"] is not None:
                jk = (p["team_id"], int(p["jersey_number"]))
                if jk in active_jerseys:
                    raise ValidationDomainError(
                        f"Duplicate active jersey number #{jk[1]} in team_id={jk[0]}."
                    )
                active_jerseys.add(jk)
            luid = p.get("linked_user_id")
            if luid is not None:
                if luid not in user_ids:
                    raise ValidationDomainError(f"Orphan linked_user_id on player_id={p['player_id']}.")
                if not p["is_archived"]:
                    if luid in linked_users:
                        raise ValidationDomainError(
                            f"Duplicate active linked_user_id detected for player_id={p['player_id']}."
                        )
                    linked_users.add(luid)

        for t in snap.teams:
            if t["manager_user_id"] not in user_ids:
                raise ValidationDomainError(f"Team {t['team_id']} references missing manager_user_id.")
        for m in snap.team_memberships:
            if m["team_id"] not in team_ids or m["user_id"] not in user_ids:
                raise ValidationDomainError("Orphan team_membership detected.")

        for m in snap.matches:
            if m["team_id"] not in team_ids:
                raise ValidationDomainError(f"Orphan match team_id={m['team_id']}.")
            if m.get("opponent_team_id") and m["opponent_team_id"] not in team_ids:
                raise ValidationDomainError(f"Orphan opponent_team_id on match_id={m['match_id']}.")
            if str(m["start_time"]) >= str(m["end_time"]):
                raise ValidationDomainError(f"Invalid match time window on match_id={m['match_id']}.")

        for sq in snap.match_squads:
            if sq["match_id"] not in match_ids or sq["player_id"] not in player_ids:
                raise ValidationDomainError(f"Orphan match_squad row for match_id={sq['match_id']}.")

        for pf in snap.match_performances:
            if (
                pf["match_id"] not in match_ids
                or pf["player_id"] not in player_ids
                or pf["team_id"] not in team_ids
            ):
                raise ValidationDomainError(
                    f"Orphan match_performance row performance_id={pf['performance_id']}."
                )

        for ts in snap.training_sessions:
            if ts["team_id"] not in team_ids:
                raise ValidationDomainError(f"Orphan training_session team_id={ts['team_id']}.")
            if str(ts["start_time"]) >= str(ts["end_time"]):
                raise ValidationDomainError(f"Invalid time window on session_id={ts['session_id']}.")

        for ta in snap.training_attendance:
            if ta["session_id"] not in session_ids or ta["player_id"] not in player_ids:
                raise ValidationDomainError(f"Orphan training_attendance on session_id={ta['session_id']}.")

        for ac in snap.ai_conversations:
            if ac["user_id"] not in user_ids or ac["team_id"] not in team_ids:
                raise ValidationDomainError(f"Orphan ai_conversation={ac['conversation_id']}.")
        for am in snap.ai_messages:
            if am["conversation_id"] not in conv_ids:
                raise ValidationDomainError(f"Orphan ai_message={am['message_id']}.")
        for aa in snap.ai_pending_actions:
            if aa["conversation_id"] not in conv_ids or aa["user_id"] not in user_ids:
                raise ValidationDomainError(f"Orphan ai_pending_action={aa['action_id']}.")

        for tp in snap.training_plans:
            if tp["team_id"] not in team_ids:
                raise ValidationDomainError(f"Orphan training_plan={tp['plan_id']}.")
        for link in snap.training_plan_sessions:
            if link["plan_id"] not in plan_ids or link["session_id"] not in session_ids:
                raise ValidationDomainError(
                    f"Orphan training_plan_session link plan={link['plan_id']}."
                )


class DynamoMigrationTransformer:
    """Transform a validated SQLite snapshot into exact TeamPulse DynamoDB items."""

    @staticmethod
    def _json_load(raw: str | None, default: Any) -> Any:
        if raw is None or raw == "":
            return default
        return json.loads(raw)

    @classmethod
    def build_plan(
        cls,
        snap: SqliteSnapshot,
        *,
        now_dt: datetime | None = None,
    ) -> MigrationPlan:
        now = now_dt or datetime.now(timezone.utc)
        now_epoch = int(now.timestamp())
        now_iso = now.isoformat()

        plan = MigrationPlan()
        counts: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
        adjustments: dict[str, int] = defaultdict(int)

        user_teams_map: dict[str, list[str]] = defaultdict(list)
        team_coaches_map: dict[str, list[str]] = defaultdict(list)
        for mem in snap.team_memberships:
            tid = mem["team_id"]
            uid = mem["user_id"]
            if tid not in user_teams_map[uid]:
                user_teams_map[uid].append(tid)
            if mem["member_role"] == "coach" and uid not in team_coaches_map[tid]:
                team_coaches_map[tid].append(uid)

        # 1. Users + EMAIL# + unexpired REFRESH#
        for u in snap.users:
            uid = u["user_id"]
            norm_email = str(u["email"]).strip().lower()
            user_item = to_dynamo_item(
                {
                    "pk": f"USER#{uid}",
                    "sk": "META",
                    "user_id": uid,
                    "email": norm_email,
                    "full_name": u["full_name"],
                    "password_hash": u["password_hash"],
                    "role": u["role"],
                    "team_ids": sorted(user_teams_map.get(uid, [])),
                    "player_id": u.get("player_id"),
                    "is_active": bool(u["is_active"]),
                    "token_version": 1,
                    "entity_type": "USER",
                    "directory_sort_key": f"{str(u['full_name']).strip().lower()}#{uid}",
                    "created_at": u["created_at"],
                    "updated_at": u["updated_at"],
                }
            )
            plan.items.append(PlannedItem("users", "user_meta", user_item))
            counts["users"]["user_meta"] += 1

            email_item = to_dynamo_item(
                {
                    "pk": f"EMAIL#{norm_email}",
                    "sk": "META",
                    "user_id": uid,
                    "created_at": u["created_at"],
                }
            )
            plan.items.append(PlannedItem("users", "email_sentinel", email_item))
            counts["users"]["email_sentinel"] += 1

        for rt in snap.refresh_tokens:
            exp = int(rt["expires_at"])
            if exp <= now_epoch:
                adjustments["refresh_tokens_expired_skipped"] += 1
                continue
            rt_item = to_dynamo_item(
                {
                    "pk": f"REFRESH#{rt['jti']}",
                    "sk": "META",
                    "jti": rt["jti"],
                    "refresh_user_id": rt["user_id"],
                    "expires_at": exp,
                    "ttl_epoch": exp,
                    "revoked": bool(rt["revoked"]),
                    "token_version": 1,
                    "created_at": rt["created_at"],
                }
            )
            plan.items.append(PlannedItem("users", "refresh_token", rt_item))
            if bool(rt["revoked"]):
                counts["users"]["refresh_token_revoked"] += 1
            else:
                counts["users"]["refresh_token_active"] += 1

        # 2. Teams + MEMBER#
        for t in snap.teams:
            tid = t["team_id"]
            team_item = to_dynamo_item(
                {
                    "pk": f"TEAM#{tid}",
                    "sk": "META",
                    "team_id": tid,
                    "name": t["name"],
                    "club_or_academy": t.get("club_or_academy"),
                    "sport_type": t["sport_type"],
                    "age_group_or_division": t.get("age_group_or_division"),
                    "manager_user_id": t["manager_user_id"],
                    "coach_user_ids": sorted(team_coaches_map.get(tid, [])),
                    "season": t.get("season"),
                    "created_at": t["created_at"],
                    "updated_at": t["updated_at"],
                }
            )
            plan.items.append(PlannedItem("teams", "team_meta", team_item))
            counts["teams"]["team_meta"] += 1

        for mem in snap.team_memberships:
            mem_item = to_dynamo_item(
                {
                    "pk": f"TEAM#{mem['team_id']}",
                    "sk": f"MEMBER#{mem['user_id']}",
                    "team_id": mem["team_id"],
                    "member_user_id": mem["user_id"],
                    "member_role": mem["member_role"],
                    "created_at": mem["created_at"],
                }
            )
            plan.items.append(PlannedItem("teams", "team_member", mem_item))
            counts["teams"]["team_member"] += 1

        # 3. Players + JERSEY# + USERLINK#
        players_by_id: dict[str, dict[str, Any]] = {}
        for p in snap.players:
            pid = p["player_id"]
            players_by_id[pid] = p
            archived = bool(p["is_archived"])
            player_item = to_dynamo_item(
                {
                    "pk": f"TEAM#{p['team_id']}",
                    "sk": f"PLAYER#{pid}",
                    "player_id": pid,
                    "team_id": p["team_id"],
                    "linked_user_id": p.get("linked_user_id"),
                    "sport_type": p["sport_type"],
                    "full_name": p["full_name"],
                    "jersey_number": int(p["jersey_number"]) if p.get("jersey_number") is not None else None,
                    "date_of_birth": p.get("date_of_birth"),
                    "playing_role": p["playing_role"],
                    "batting_style": p.get("batting_style"),
                    "bowling_style": p.get("bowling_style"),
                    "status": p["status"],
                    "career_summary": cls._json_load(p.get("career_summary"), {}),
                    "is_archived": archived,
                    "archived_at": p.get("archived_at"),
                    "created_at": p["created_at"],
                    "updated_at": p["updated_at"],
                }
            )
            plan.items.append(PlannedItem("players", "player_profile", player_item))
            counts["players"]["player_profile"] += 1

            if p.get("jersey_number") is not None and not archived:
                jersey_item = to_dynamo_item(
                    {
                        "pk": f"TEAM#{p['team_id']}",
                        "sk": f"JERSEY#{int(p['jersey_number'])}",
                        "owner_player_id": pid,
                        "created_at": p["created_at"],
                    }
                )
                plan.items.append(PlannedItem("players", "jersey_sentinel", jersey_item))
                counts["players"]["jersey_sentinel"] += 1

            if p.get("linked_user_id") and not archived:
                luid = p["linked_user_id"]
                link_item = to_dynamo_item(
                    {
                        "pk": f"USERLINK#{luid}",
                        "sk": "META",
                        "user_id": luid,
                        "linked_player_id": pid,
                        "team_id": p["team_id"],
                        "updated_at": p["updated_at"],
                    }
                )
                plan.items.append(PlannedItem("players", "userlink_sentinel", link_item))
                counts["players"]["userlink_sentinel"] += 1

        # 4. Matches + embedded squads (and track schedules)
        squad_by_match: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for sq in snap.match_squads:
            squad_by_match[sq["match_id"]].append(
                to_dynamo_item(
                    {
                        "player_id": sq["player_id"],
                        "is_playing_xi": bool(sq["is_playing_xi"]),
                        "selection_role": sq.get("selection_role"),
                        "created_at": sq["created_at"],
                    }
                )
            )

        schedule_events_by_pk: dict[str, dict[str, dict[str, Any]]] = defaultdict(dict)

        matches_by_id: dict[str, dict[str, Any]] = {}
        for m in snap.matches:
            mid = m["match_id"]
            matches_by_id[mid] = m
            squad_list = squad_by_match.get(mid, [])
            match_item = to_dynamo_item(
                {
                    "pk": f"MATCH#{mid}",
                    "sk": "META",
                    "match_id": mid,
                    "team_id": m["team_id"],
                    "opponent_name": m["opponent_name"],
                    "opponent_team_id": m.get("opponent_team_id"),
                    "sport_type": m["sport_type"],
                    "format": m["format"],
                    "custom_overs": m.get("custom_overs"),
                    "venue": m["venue"],
                    "start_time": m["start_time"],
                    "end_time": m["end_time"],
                    "status": m["status"],
                    "result_type": m.get("result_type"),
                    "team_score": m.get("team_score"),
                    "team_wickets": m.get("team_wickets"),
                    "team_balls": m.get("team_balls"),
                    "opponent_score": m.get("opponent_score"),
                    "opponent_wickets": m.get("opponent_wickets"),
                    "opponent_balls": m.get("opponent_balls"),
                    "winning_margin": m.get("winning_margin"),
                    "notes": m.get("notes"),
                    "squad": squad_list,
                    "created_at": m["created_at"],
                    "updated_at": m["updated_at"],
                }
            )
            plan.items.append(PlannedItem("matches", "match_meta", match_item))
            counts["matches"]["match_meta"] += 1
            counts["matches"]["embedded_squad_members"] += len(squad_list)

            if m["status"] != "cancelled":
                pks = [team_schedule_pk(m["team_id"])]
                if m.get("opponent_team_id"):
                    pks.append(team_schedule_pk(m["opponent_team_id"]))
                if m.get("venue") and str(m["venue"]).strip():
                    pks.append(venue_schedule_pk(m["venue"]))
                for sq_entry in squad_list:
                    pks.append(player_schedule_pk(sq_entry["player_id"]))
                sk = event_sk(m["start_time"], "match", mid)
                for spk in dict.fromkeys(pks):
                    schedule_events_by_pk[spk][sk] = to_dynamo_item(
                        {
                            "pk": spk,
                            "sk": sk,
                            "event_id": mid,
                            "event_type": "match",
                            "team_id": m["team_id"],
                            "start_time": m["start_time"],
                            "end_time": m["end_time"],
                            "status": m["status"],
                        }
                    )

        # 5. Match performances (with denormalized match + player attributes)
        for pf in snap.match_performances:
            m = matches_by_id[pf["match_id"]]
            p = players_by_id[pf["player_id"]]
            innings_num = int(pf["innings_number"])
            perf_item = to_dynamo_item(
                {
                    "pk": f"MATCH#{pf['match_id']}",
                    "sk": f"PERF#{innings_num:03d}#{pf['player_id']}",
                    "performance_id": pf["performance_id"],
                    "match_id": pf["match_id"],
                    "player_id": pf["player_id"],
                    "team_id": pf["team_id"],
                    "innings_number": innings_num,
                    "batting_status": pf["batting_status"],
                    "runs_scored": int(pf["runs_scored"]),
                    "balls_faced": int(pf["balls_faced"]),
                    "fours": int(pf["fours"]),
                    "sixes": int(pf["sixes"]),
                    "dismissal_status": pf.get("dismissal_status"),
                    "bowling_status": pf["bowling_status"],
                    "legal_deliveries": int(pf["legal_deliveries"]),
                    "runs_conceded": int(pf["runs_conceded"]),
                    "wickets_taken": int(pf["wickets_taken"]),
                    "maidens": int(pf["maidens"]),
                    "catches": int(pf["catches"]),
                    "run_outs": int(pf["run_outs"]),
                    "stumpings": int(pf["stumpings"]),
                    "created_at": pf["created_at"],
                    "updated_at": pf["updated_at"],
                    "match_format": m["format"],
                    "match_start_time": m["start_time"],
                    "match_status": m["status"],
                    "opponent_name": m["opponent_name"],
                    "result_type": m.get("result_type"),
                    "venue": m["venue"],
                    "player_name": p["full_name"],
                    "playing_role": p["playing_role"],
                    "is_archived": bool(p["is_archived"]),
                    "perf_sort_key": f"{m['start_time']}#{m['match_id']}#{innings_num:03d}",
                    "team_perf_sort_key": (
                        f"{m['start_time']}#{m['match_id']}#{pf['player_id']}#{innings_num:03d}"
                    ),
                }
            )
            plan.items.append(PlannedItem("performances", "performance", perf_item))
            counts["performances"]["performance"] += 1

        # 6. Training sessions & attendance (+ schedules)
        sessions_by_id: dict[str, dict[str, Any]] = {}
        scheduled_players_by_session: dict[str, list[str]] = defaultdict(list)

        for ts in snap.training_sessions:
            sid = ts["session_id"]
            sessions_by_id[sid] = ts
            sess_item = to_dynamo_item(
                {
                    "pk": f"SESSION#{sid}",
                    "sk": "META",
                    "session_id": sid,
                    "team_id": ts["team_id"],
                    "title": ts["title"],
                    "training_type": ts["training_type"],
                    "coach_user_id": ts.get("coach_user_id"),
                    "venue": ts["venue"],
                    "start_time": ts["start_time"],
                    "end_time": ts["end_time"],
                    "status": ts["status"],
                    "description": ts.get("description"),
                    "scheduling_state": "ACTIVE",
                    "created_at": ts["created_at"],
                    "updated_at": ts["updated_at"],
                }
            )
            plan.items.append(PlannedItem("training_sessions", "session_meta", sess_item))
            counts["training_sessions"]["session_meta"] += 1

        for ta in snap.training_attendance:
            sid = ta["session_id"]
            ts = sessions_by_id[sid]
            is_sched = bool(ta["is_scheduled"])
            if is_sched:
                scheduled_players_by_session[sid].append(ta["player_id"])
            att_item = to_dynamo_item(
                {
                    "pk": f"SESSION#{sid}",
                    "sk": f"ATT#{ta['player_id']}",
                    "session_id": sid,
                    "player_id": ta["player_id"],
                    "team_id": ta["team_id"],
                    "is_scheduled": is_sched,
                    "status": ta["status"],
                    "remarks": ta.get("remarks"),
                    "marked_by": ta.get("marked_by"),
                    "updated_at": ta["updated_at"],
                    "session_title": ts["title"],
                    "training_type": ts["training_type"],
                    "venue": ts["venue"],
                    "session_start_time": ts["start_time"],
                    "session_end_time": ts["end_time"],
                    "session_status": ts["status"],
                    "att_sort_key": f"{ts['start_time']}#{sid}",
                }
            )
            plan.items.append(PlannedItem("training_sessions", "attendance", att_item))
            counts["training_sessions"]["attendance"] += 1

        for sid, ts in sessions_by_id.items():
            if ts["status"] == "cancelled":
                continue
            pks = [team_schedule_pk(ts["team_id"])]
            if ts.get("venue") and str(ts["venue"]).strip():
                pks.append(venue_schedule_pk(ts["venue"]))
            pks.extend(player_schedule_pk(pid) for pid in scheduled_players_by_session.get(sid, []))
            sk = event_sk(ts["start_time"], "training", sid)
            for spk in dict.fromkeys(pks):
                schedule_events_by_pk[spk][sk] = to_dynamo_item(
                    {
                        "pk": spk,
                        "sk": sk,
                        "event_id": sid,
                        "event_type": "training",
                        "team_id": ts["team_id"],
                        "start_time": ts["start_time"],
                        "end_time": ts["end_time"],
                        "status": ts["status"],
                    }
                )

        # 7. Schedules (EVT# + HEADER.schedule_version)
        for spk in sorted(schedule_events_by_pk):
            events_map = schedule_events_by_pk[spk]
            hdr_item = to_dynamo_item(
                {
                    "pk": spk,
                    "sk": "HEADER",
                    "schedule_version": max(1, len(events_map)),
                }
            )
            plan.items.append(PlannedItem("schedules", "schedule_header", hdr_item))
            counts["schedules"]["schedule_header"] += 1

            for sk in sorted(events_map):
                plan.items.append(PlannedItem("schedules", "schedule_event", events_map[sk]))
                counts["schedules"]["schedule_event"] += 1

        # 8. AI Conversations, Messages & Pending Actions
        for conv in snap.ai_conversations:
            cid = conv["conversation_id"]
            exp_iso = conv.get("expires_at") or _EPOCH_FALLBACK
            conv_item = to_dynamo_item(
                {
                    "pk": f"CONV#{cid}",
                    "sk": "META",
                    "conversation_id": cid,
                    "user_id": conv["user_id"],
                    "team_id": conv["team_id"],
                    "title": conv["title"],
                    "timezone": conv.get("timezone") or "UTC",
                    "created_at": conv["created_at"],
                    "updated_at": conv["updated_at"],
                    "conv_updated_at": conv["updated_at"],
                    "expires_at": exp_iso,
                    "is_deleted": bool(conv["is_deleted"]),
                    "ttl_epoch": iso_to_epoch(exp_iso),
                }
            )
            plan.items.append(PlannedItem("ai_conversations", "conversation", conv_item))
            counts["ai_conversations"]["conversation"] += 1

        for msg in snap.ai_messages:
            msg_item = to_dynamo_item(
                {
                    "pk": f"CONV#{msg['conversation_id']}",
                    "sk": f"MSG#{msg['created_at']}#{msg['message_id']}",
                    "message_id": msg["message_id"],
                    "conversation_id": msg["conversation_id"],
                    "role": msg["role"],
                    "content": msg["content"],
                    "structured_data": cls._json_load(msg.get("structured_data_json"), None),
                    "linked_action_id": msg.get("action_id"),
                    "created_at": msg["created_at"],
                }
            )
            plan.items.append(PlannedItem("ai_conversations", "message", msg_item))
            counts["ai_conversations"]["message"] += 1

        for act in snap.ai_pending_actions:
            aid = act["action_id"]
            status = str(act["status"])
            exp_iso = act.get("expires_at") or _EPOCH_FALLBACK
            resolved_at = act.get("resolved_at")
            err_msg = act.get("error_message")

            # Safe action migration policy: stale pending or interrupted executing cannot become runnable
            if status == "executing":
                status = "expired"
                resolved_at = resolved_at or exp_iso
                err_msg = err_msg or "Expired during database migration (was mid-execution)."
                adjustments["ai_actions_coerced_expired"] += 1
            elif status == "pending" and exp_iso <= now_iso:
                status = "expired"
                resolved_at = resolved_at or exp_iso
                adjustments["ai_actions_coerced_expired"] += 1

            ttl_epoch = iso_to_epoch(exp_iso) + _ACTION_IDEMP_RETENTION_SECONDS
            act_item = to_dynamo_item(
                {
                    "pk": f"CONV#{act['conversation_id']}",
                    "sk": f"ACTION#{aid}",
                    "action_id": aid,
                    "conversation_id": act["conversation_id"],
                    "user_id": act["user_id"],
                    "team_id": act["team_id"],
                    "action_type": act["action_type"],
                    "summary": act["summary"],
                    "payload": cls._json_load(act.get("payload_json"), {}),
                    "status": status,
                    "idempotency_key": act["idempotency_key"],
                    "created_at": act["created_at"],
                    "expires_at": exp_iso,
                    "resolved_at": resolved_at,
                    "result": cls._json_load(act.get("result_json"), None),
                    "error_message": err_msg,
                    "ttl_epoch": ttl_epoch,
                }
            )
            plan.items.append(PlannedItem("ai_conversations", "pending_action", act_item))
            counts["ai_conversations"]["pending_action"] += 1

            if status == "confirmed":
                idemp_item = to_dynamo_item(
                    {
                        "pk": f"IDEMP#{act['idempotency_key']}",
                        "sk": "META",
                        "target_action_id": aid,
                        "user_id": act["user_id"],
                        "created_at": act["created_at"],
                        "ttl_epoch": ttl_epoch,
                    }
                )
                plan.items.append(PlannedItem("ai_conversations", "idemp_sentinel", idemp_item))
                counts["ai_conversations"]["idemp_sentinel"] += 1

        # 9. Training Plans + embedded linked_sessions
        links_by_plan: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for lnk in snap.training_plan_sessions:
            links_by_plan[lnk["plan_id"]].append(
                to_dynamo_item(
                    {
                        "session_id": lnk["session_id"],
                        "activity_index": int(lnk["activity_index"]),
                        "created_at": lnk["created_at"],
                    }
                )
            )

        for tp in snap.training_plans:
            pid = tp["plan_id"]
            links = links_by_plan.get(pid, [])
            plan_item = to_dynamo_item(
                {
                    "pk": f"TEAM#{tp['team_id']}",
                    "sk": f"PLAN#{pid}",
                    "plan_id": pid,
                    "team_id": tp["team_id"],
                    "target_type": tp["target_type"],
                    "player_id": tp.get("player_id"),
                    "target_player_ids": cls._json_load(tp.get("target_player_ids_json"), []),
                    "title": tp["title"],
                    "plan_scope": tp["plan_scope"],
                    "duration_days": int(tp["duration_days"]),
                    "match_format": tp.get("match_format"),
                    "analysis_period_start": tp.get("analysis_period_start"),
                    "analysis_period_end": tp.get("analysis_period_end"),
                    "objectives": tp["objectives"],
                    "evidence_snapshot": cls._json_load(tp.get("evidence_snapshot_json"), {}),
                    "activities": cls._json_load(tp.get("activities_json"), []),
                    "baseline_metrics": cls._json_load(tp.get("baseline_metrics_json"), {}),
                    "status": tp["status"],
                    "source": tp["source"],
                    "version": int(tp["version"]),
                    "created_by": tp["created_by"],
                    "approved_by": tp.get("approved_by"),
                    "approved_at": tp.get("approved_at"),
                    "created_at": tp["created_at"],
                    "updated_at": tp["updated_at"],
                    "linked_sessions": links,
                }
            )
            plan.items.append(PlannedItem("training_plans", "training_plan", plan_item))
            counts["training_plans"]["training_plan"] += 1
            counts["training_plans"]["linked_sessions"] += len(links)

        plan.expected_counts = {k: dict(v) for k, v in counts.items()}
        plan.policy_adjustments = dict(adjustments)
        return plan


@dataclass
class MigrationExecutionReport:
    """Sanitized execution and checkpoint summary."""

    mode: str
    total_planned_items: int
    written_new_items: int
    skipped_existing_idempotent: int
    checkpoint_path: str | None
    expected_counts: dict[str, dict[str, int]]
    policy_adjustments: dict[str, int]
    adk_session_db_note: str


class DynamoMigrationLoader:
    """Idempotent, checkpointed, retry-safe loader for DynamoDB tables."""

    def __init__(self, manager: DynamoDbClientManager) -> None:
        self._manager = manager

    @staticmethod
    def _items_equivalent(planned: dict[str, Any], live: dict[str, Any]) -> bool:
        return from_dynamo_value(planned) == from_dynamo_value(live)

    def _put_idempotent_with_retry(
        self, table: Any, entry: PlannedItem, *, max_attempts: int = 5
    ) -> str:
        """
        Put item only when absent (`attribute_not_exists(pk) AND attribute_not_exists(sk)`).

        Returns `'written'` if newly created, `'skipped_idempotent'` if exact record already
        existed, or raises ConflictError if an unrelated non-matching item already holds that key.
        """
        for attempt in range(max_attempts):
            try:
                table.put_item(
                    Item=entry.item,
                    ConditionExpression="attribute_not_exists(pk) AND attribute_not_exists(sk)",
                )
                return "written"
            except ClientError as exc:
                code = str(exc.response.get("Error", {}).get("Code", ""))
                if code == "ConditionalCheckFailedException":
                    existing = get_item_strong(
                        table, pk=entry.item["pk"], sk=entry.item["sk"]
                    )
                    if existing is not None and self._items_equivalent(entry.item, existing):
                        return "skipped_idempotent"
                    raise ConflictError(
                        f"Target DynamoDB key already occupied by non-matching data ({entry.checkpoint_id})."
                    ) from exc
                if code in _TRANSIENT_THROTTLE_CODES and attempt + 1 < max_attempts:
                    time.sleep(min(0.05 * (2**attempt) + random.uniform(0, 0.04), 1.5))
                    continue
                raise translate_dynamo_error(
                    exc, operation=f"migrate_put:{entry.table_suffix}"
                ) from exc
            except Exception as exc:
                raise translate_dynamo_error(
                    exc, operation=f"migrate_put:{entry.table_suffix}"
                ) from exc
        raise ConflictError(f"Exhausted retries writing {entry.checkpoint_id}.")

    @staticmethod
    def _save_checkpoint(
        checkpoint_path: Path,
        *,
        completed_ids: list[str],
        created_entries: list[dict[str, str]],
        status: str,
        last_table: str | None,
    ) -> None:
        checkpoint_path.parent.mkdir(parents=True, exist_ok=True)
        checkpoint_path.write_text(
            json.dumps(
                {
                    "status": status,
                    "last_table": last_table,
                    "updated_at": datetime.now(timezone.utc).isoformat(),
                    "completed_ids": completed_ids,
                    "created_entries": created_entries,
                },
                indent=2,
            ),
            encoding="utf-8",
        )

    def execute(
        self,
        plan: MigrationPlan,
        *,
        dry_run: bool = True,
        checkpoint_path: Path | None = None,
        resume: bool = False,
    ) -> MigrationExecutionReport:
        if dry_run:
            return MigrationExecutionReport(
                mode="dry_run",
                total_planned_items=len(plan.items),
                written_new_items=0,
                skipped_existing_idempotent=0,
                checkpoint_path=str(checkpoint_path) if checkpoint_path else None,
                expected_counts=plan.expected_counts,
                policy_adjustments=plan.policy_adjustments,
                adk_session_db_note=plan.adk_session_db_note,
            )

        completed_ids: set[str] = set()
        created_entries: list[dict[str, str]] = []
        if resume and checkpoint_path and checkpoint_path.exists():
            raw_ckpt = json.loads(checkpoint_path.read_text(encoding="utf-8"))
            completed_ids = set(raw_ckpt.get("completed_ids", []))
            created_entries = list(raw_ckpt.get("created_entries", []))

        written_new = 0
        skipped_existing = 0

        items_by_table: dict[str, list[PlannedItem]] = defaultdict(list)
        for entry in plan.items:
            items_by_table[entry.table_suffix].append(entry)

        for table_suffix in MIGRATION_TABLE_ORDER:
            entries = items_by_table.get(table_suffix, [])
            if not entries:
                continue
            table = self._manager.table(table_suffix)
            for entry in entries:
                cid = entry.checkpoint_id
                if cid in completed_ids:
                    skipped_existing += 1
                    continue

                outcome = self._put_idempotent_with_retry(table, entry)
                if outcome == "written":
                    written_new += 1
                    created_entries.append(
                        {
                            "table_suffix": entry.table_suffix,
                            "pk": str(entry.item["pk"]),
                            "sk": str(entry.item["sk"]),
                        }
                    )
                else:
                    skipped_existing += 1
                completed_ids.add(cid)

            if checkpoint_path:
                self._save_checkpoint(
                    checkpoint_path,
                    completed_ids=sorted(completed_ids),
                    created_entries=created_entries,
                    status="in_progress",
                    last_table=table_suffix,
                )

        if checkpoint_path:
            self._save_checkpoint(
                checkpoint_path,
                completed_ids=sorted(completed_ids),
                created_entries=created_entries,
                status="completed",
                last_table="training_plans",
            )

        return MigrationExecutionReport(
            mode="execute",
            total_planned_items=len(plan.items),
            written_new_items=written_new,
            skipped_existing_idempotent=skipped_existing,
            checkpoint_path=str(checkpoint_path) if checkpoint_path else None,
            expected_counts=plan.expected_counts,
            policy_adjustments=plan.policy_adjustments,
            adk_session_db_note=plan.adk_session_db_note,
        )

    def rollback_from_checkpoint(self, checkpoint_path: Path) -> int:
        """Delete ONLY items created by this migration run listed in `created_entries`."""
        if not checkpoint_path.exists():
            return 0
        raw_ckpt = json.loads(checkpoint_path.read_text(encoding="utf-8"))
        entries = list(raw_ckpt.get("created_entries", []))
        removed = 0
        for rec in reversed(entries):
            tbl = self._manager.table(rec["table_suffix"])
            try:
                tbl.delete_item(Key={"pk": rec["pk"], "sk": rec["sk"]})
                removed += 1
            except Exception as exc:
                raise translate_dynamo_error(
                    exc, operation=f"rollback_delete:{rec['table_suffix']}"
                ) from exc
        raw_ckpt["status"] = "rolled_back"
        raw_ckpt["rolled_back_at"] = datetime.now(timezone.utc).isoformat()
        raw_ckpt["created_entries"] = []
        raw_ckpt["completed_ids"] = []
        checkpoint_path.write_text(json.dumps(raw_ckpt, indent=2), encoding="utf-8")
        return removed


@dataclass
class VerificationReport:
    """Parity verification outcome across all entity types, GSIs, and relationships."""

    passed: bool
    checked_entities: dict[str, int]
    discrepancies: list[str]


class MigrationVerifier:
    """Verify count reconciliation and field/relationship parity without full-table scans."""

    def __init__(self, manager: DynamoDbClientManager) -> None:
        self._manager = manager
        self._bundle = build_dynamo_bundle(manager)

    def verify(self, snap: SqliteSnapshot, plan: MigrationPlan) -> VerificationReport:
        discrepancies: list[str] = []
        checked: dict[str, int] = defaultdict(int)

        # 1. Verify Users, EMAIL# sentinels & active team_ids
        users_table = self._manager.table("users")
        for u in snap.users:
            uid = u["user_id"]
            d_user = self._bundle.user_repo.get_by_id(uid)
            if d_user is None:
                discrepancies.append(f"Missing Dynamo user user_id={uid}")
                continue
            by_email = self._bundle.user_repo.get_by_email(u["email"])
            if by_email is None or by_email.user_id != uid:
                discrepancies.append(f"EMAIL# sentinel lookup failed for user_id={uid}")
            if d_user.password_hash != u["password_hash"] or str(d_user.role) != u["role"]:
                discrepancies.append(f"User attribute mismatch for user_id={uid}")
            checked["users"] += 1

        # Verify user-directory-index count >= migrated users
        dir_rows = query_all(
            users_table,
            IndexName="user-directory-index",
            KeyConditionExpression=Key("entity_type").eq("USER"),
        )
        dir_ids = {r["user_id"] for r in dir_rows}
        for u in snap.users:
            if u["user_id"] not in dir_ids:
                discrepancies.append(f"User missing from user-directory-index: {u['user_id']}")

        # Verify refresh tokens match expected policy
        now_epoch = int(datetime.now(timezone.utc).timestamp())
        for rt in snap.refresh_tokens:
            exp = int(rt["expires_at"])
            if exp <= now_epoch:
                continue
            got_rt = self._bundle.user_repo.get_refresh_session(rt["jti"])
            if got_rt is None or bool(got_rt.revoked) != bool(rt["revoked"]):
                discrepancies.append(f"Refresh token mismatch jti={rt['jti']}")
            checked["refresh_tokens"] += 1

        # 2. Teams + Memberships
        team_mem_counts: dict[str, int] = defaultdict(int)
        for mem in snap.team_memberships:
            team_mem_counts[mem["team_id"]] += 1
        for t in snap.teams:
            tid = t["team_id"]
            d_team = self._bundle.team_repo.get_by_id(tid)
            if d_team is None or d_team.name != t["name"]:
                discrepancies.append(f"Missing or mismatched team_id={tid}")
                continue
            mems = query_all(
                self._manager.table("teams"),
                ConsistentRead=True,
                KeyConditionExpression=Key("pk").eq(f"TEAM#{tid}")
                & Key("sk").begins_with("MEMBER#"),
            )
            if len(mems) != team_mem_counts[tid]:
                discrepancies.append(
                    f"Team {tid} membership count mismatch: expected={team_mem_counts[tid]} got={len(mems)}"
                )
            checked["teams"] += 1

        for mem in snap.team_memberships:
            if not self._bundle.team_repo.is_user_team_member(mem["team_id"], mem["user_id"]):
                discrepancies.append(
                    f"Team membership check failed team={mem['team_id']} user={mem['user_id']}"
                )
            checked["team_memberships"] += 1

        # 3. Players + JERSEY# + USERLINK#
        players_table = self._manager.table("players")
        for p in snap.players:
            pid = p["player_id"]
            d_player = self._bundle.player_repo.get_by_id(pid, include_archived=True)
            if d_player is None:
                discrepancies.append(f"Missing player_id={pid}")
                continue
            if d_player.full_name != p["full_name"] or bool(d_player.is_archived) != bool(p["is_archived"]):
                discrepancies.append(f"Player field mismatch player_id={pid}")
            if not p["is_archived"] and p.get("jersey_number") is not None:
                j_item = get_item_strong(
                    players_table,
                    pk=f"TEAM#{p['team_id']}",
                    sk=f"JERSEY#{int(p['jersey_number'])}",
                )
                if not j_item or j_item.get("owner_player_id") != pid:
                    discrepancies.append(f"Missing JERSEY# lock for player_id={pid}")
            if not p["is_archived"] and p.get("linked_user_id"):
                ul_item = get_item_strong(
                    players_table, pk=f"USERLINK#{p['linked_user_id']}", sk="META"
                )
                if not ul_item or ul_item.get("linked_player_id") != pid:
                    discrepancies.append(f"Missing USERLINK# lock for player_id={pid}")
            checked["players"] += 1

        # 4. Matches & Squads
        squads_by_match: dict[str, int] = defaultdict(int)
        for sq in snap.match_squads:
            squads_by_match[sq["match_id"]] += 1
        for m in snap.matches:
            mid = m["match_id"]
            d_match = self._bundle.match_repo.get_by_id(mid)
            if d_match is None or d_match.opponent_name != m["opponent_name"]:
                discrepancies.append(f"Missing or mismatched match_id={mid}")
                continue
            d_squad = self._bundle.match_repo.get_squad(mid)
            if len(d_squad) != squads_by_match[mid]:
                discrepancies.append(f"Squad count mismatch on match_id={mid}")
            checked["matches"] += 1

        # 5. Performances
        perfs_by_match: dict[str, int] = defaultdict(int)
        for pf in snap.match_performances:
            perfs_by_match[pf["match_id"]] += 1
        for mid, expected_cnt in perfs_by_match.items():
            d_perfs = self._bundle.performance_repo.list_by_match(mid)
            if len(d_perfs) != expected_cnt:
                discrepancies.append(
                    f"Performances mismatch on match_id={mid}: expected={expected_cnt} got={len(d_perfs)}"
                )
            checked["performances"] += len(d_perfs)

        # 6. Training Sessions & Attendance
        att_by_session: dict[str, int] = defaultdict(int)
        for ta in snap.training_attendance:
            att_by_session[ta["session_id"]] += 1
        for ts in snap.training_sessions:
            sid = ts["session_id"]
            d_sess = self._bundle.training_repo.get_by_id(sid)
            if d_sess is None or d_sess.title != ts["title"]:
                discrepancies.append(f"Missing or mismatched session_id={sid}")
                continue
            d_att = self._bundle.training_repo.get_attendance(sid)
            if len(d_att) != att_by_session[sid]:
                discrepancies.append(f"Attendance count mismatch on session_id={sid}")
            checked["training_sessions"] += 1

        # 7. Schedule Items (query exact expected partitions without Scan)
        sched_table = self._manager.table("schedules")
        expected_sched_items = [it for it in plan.items if it.table_suffix == "schedules"]
        sched_pks = sorted({it.item["pk"] for it in expected_sched_items})
        for spk in sched_pks:
            hdr = get_item_strong(sched_table, pk=spk, sk="HEADER")
            if not hdr or int(hdr.get("schedule_version", 0)) < 1:
                discrepancies.append(f"Missing schedule HEADER for {spk}")
            checked["schedule_partitions"] += 1
        for it in expected_sched_items:
            if it.category == "schedule_event":
                got_evt = get_item_strong(
                    sched_table, pk=it.item["pk"], sk=it.item["sk"]
                )
                if got_evt is None:
                    discrepancies.append(
                        f"Missing schedule event {it.item['pk']} / {it.item['sk']}"
                    )
                checked["schedule_events"] += 1

        # 8. AI Conversations, Messages & Pending Actions
        msgs_by_conv: dict[str, int] = defaultdict(int)
        acts_by_conv: dict[str, int] = defaultdict(int)
        for msg in snap.ai_messages:
            msgs_by_conv[msg["conversation_id"]] += 1
        for act in snap.ai_pending_actions:
            acts_by_conv[act["conversation_id"]] += 1

        for conv in snap.ai_conversations:
            cid = conv["conversation_id"]
            d_conv = self._bundle.ai_repo.get_conversation(cid, include_deleted=True)
            if d_conv is None or d_conv.title != conv["title"]:
                discrepancies.append(f"Missing or mismatched conversation_id={cid}")
                continue
            d_msgs = self._bundle.ai_repo.list_messages(cid, limit=max(50, msgs_by_conv[cid] + 5))
            if len(d_msgs) != msgs_by_conv[cid]:
                discrepancies.append(f"AI messages count mismatch on conversation_id={cid}")
            d_acts = self._bundle.ai_repo.list_pending_actions(cid)
            if len(d_acts) != acts_by_conv[cid]:
                discrepancies.append(f"AI pending actions mismatch on conversation_id={cid}")
            checked["ai_conversations"] += 1

        for act in snap.ai_pending_actions:
            aid = act["action_id"]
            d_act = self._bundle.ai_repo.get_pending_action(aid)
            if d_act is None:
                discrepancies.append(f"action-id-index lookup failed for action_id={aid}")
            checked["ai_pending_actions"] += 1

        # 9. Training Plans & Linked Sessions
        plan_links: dict[str, int] = defaultdict(int)
        for lnk in snap.training_plan_sessions:
            plan_links[lnk["plan_id"]] += 1
        for tp in snap.training_plans:
            pid = tp["plan_id"]
            d_plan = self._bundle.training_plan_repo.get_by_id(pid)
            if d_plan is None or d_plan.title != tp["title"]:
                discrepancies.append(f"Missing or mismatched training_plan plan_id={pid}")
                continue
            if len(d_plan.linked_session_ids) != plan_links[pid]:
                discrepancies.append(f"Training plan linked session count mismatch plan_id={pid}")
            checked["training_plans"] += 1

        return VerificationReport(
            passed=len(discrepancies) == 0,
            checked_entities=dict(checked),
            discrepancies=discrepancies,
        )
