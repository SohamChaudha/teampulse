"""SQLite implementation of UserRepository."""

from datetime import datetime, timezone
import sqlite3

from app.core.exceptions import ConflictError
from app.models.domain import RefreshSessionRecord, UserRecord, UserRole
from app.repositories.base import UserRepository
from app.repositories.sqlite_db import SqliteDatabase


class SqliteUserRepository(UserRepository):
    """Persist user accounts, atomic email uniqueness, and refresh token sessions."""

    def __init__(self, db: SqliteDatabase) -> None:
        self._db = db

    def _row_to_user(self, conn: sqlite3.Connection, row: sqlite3.Row) -> UserRecord:
        team_rows = conn.execute(
            "SELECT team_id FROM team_memberships WHERE user_id = ? ORDER BY created_at ASC",
            (row["user_id"],),
        ).fetchall()
        managed_rows = conn.execute(
            "SELECT team_id FROM teams WHERE manager_user_id = ? ORDER BY created_at ASC",
            (row["user_id"],),
        ).fetchall()
        team_ids = list(dict.fromkeys([r["team_id"] for r in managed_rows] + [r["team_id"] for r in team_rows]))

        return UserRecord(
            user_id=row["user_id"],
            email=row["email"],
            full_name=row["full_name"],
            password_hash=row["password_hash"],
            role=UserRole(row["role"]),
            team_ids=team_ids,
            player_id=row["player_id"],
            is_active=bool(row["is_active"]),
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def create_user(self, user: UserRecord) -> UserRecord:
        with self._db.connect() as conn:
            try:
                conn.execute(
                    """
                    INSERT INTO users (
                        user_id, email, full_name, password_hash, role, player_id, is_active, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        user.user_id,
                        user.email,
                        user.full_name,
                        user.password_hash,
                        str(user.role),
                        user.player_id,
                        int(user.is_active),
                        user.created_at,
                        user.updated_at,
                    ),
                )
            except sqlite3.IntegrityError as exc:
                raise ConflictError("An account with this email already exists.") from exc
        return user

    def get_by_id(self, user_id: str) -> UserRecord | None:
        with self._db.connect() as conn:
            row = conn.execute("SELECT * FROM users WHERE user_id = ?", (user_id,)).fetchone()
            if not row:
                return None
            return self._row_to_user(conn, row)

    def get_by_email(self, email: str) -> UserRecord | None:
        with self._db.connect() as conn:
            row = conn.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
            if not row:
                return None
            return self._row_to_user(conn, row)

    def list_users(
        self, *, role: str | None = None, is_active: bool | None = None
    ) -> list[UserRecord]:
        where_clauses: list[str] = []
        params: list[object] = []
        if role is not None:
            where_clauses.append("role = ?")
            params.append(role)
        if is_active is not None:
            where_clauses.append("is_active = ?")
            params.append(int(is_active))
        where_sql = f"WHERE {' AND '.join(where_clauses)}" if where_clauses else ""
        with self._db.connect() as conn:
            rows = conn.execute(
                f"SELECT * FROM users {where_sql} ORDER BY full_name COLLATE NOCASE ASC",
                params,
            ).fetchall()
            return [self._row_to_user(conn, row) for row in rows]

    def update_role_and_status(
        self,
        user_id: str,
        *,
        role: str | None = None,
        is_active: bool | None = None,
    ) -> UserRecord | None:
        now = datetime.now(timezone.utc).isoformat()
        with self._db.connect() as conn:
            existing = conn.execute("SELECT * FROM users WHERE user_id = ?", (user_id,)).fetchone()
            if not existing:
                return None
            next_role = role if role is not None else existing["role"]
            next_active = int(is_active) if is_active is not None else existing["is_active"]
            conn.execute(
                "UPDATE users SET role = ?, is_active = ?, updated_at = ? WHERE user_id = ?",
                (next_role, next_active, now, user_id),
            )
            updated = conn.execute("SELECT * FROM users WHERE user_id = ?", (user_id,)).fetchone()
            return self._row_to_user(conn, updated)

    def link_player_profile(self, user_id: str, *, player_id: str, team_id: str) -> None:
        now = datetime.now(timezone.utc).isoformat()
        with self._db.connect() as conn:
            conn.execute(
                "UPDATE users SET player_id = ?, updated_at = ? WHERE user_id = ?",
                (player_id, now, user_id),
            )
            conn.execute(
                """
                INSERT INTO team_memberships (team_id, user_id, member_role, created_at)
                VALUES (?, ?, 'player', ?)
                ON CONFLICT (team_id, user_id) DO UPDATE SET member_role = excluded.member_role
                """,
                (team_id, user_id, now),
            )

    def unlink_player_profile(self, user_id: str, *, team_id: str | None = None) -> None:
        now = datetime.now(timezone.utc).isoformat()
        with self._db.connect() as conn:
            conn.execute(
                "UPDATE users SET player_id = NULL, updated_at = ? WHERE user_id = ?",
                (now, user_id),
            )
            if team_id:
                conn.execute(
                    "DELETE FROM team_memberships WHERE team_id = ? AND user_id = ? AND member_role = 'player'",
                    (team_id, user_id),
                )
            else:
                conn.execute(
                    "DELETE FROM team_memberships WHERE user_id = ? AND member_role = 'player'",
                    (user_id,),
                )

    def save_refresh_session(self, session: RefreshSessionRecord) -> None:
        with self._db.connect() as conn:
            conn.execute(
                """
                INSERT INTO refresh_tokens (jti, user_id, expires_at, revoked, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (session.jti, session.user_id, session.expires_at, int(session.revoked), session.created_at),
            )

    def get_refresh_session(self, jti: str) -> RefreshSessionRecord | None:
        with self._db.connect() as conn:
            row = conn.execute("SELECT * FROM refresh_tokens WHERE jti = ?", (jti,)).fetchone()
            if not row:
                return None
            return RefreshSessionRecord(
                jti=row["jti"],
                user_id=row["user_id"],
                expires_at=row["expires_at"],
                revoked=bool(row["revoked"]),
                created_at=row["created_at"],
            )

    def revoke_refresh_session(self, jti: str) -> None:
        with self._db.connect() as conn:
            conn.execute("UPDATE refresh_tokens SET revoked = 1 WHERE jti = ?", (jti,))

    def revoke_all_user_refresh_sessions(self, user_id: str) -> None:
        with self._db.connect() as conn:
            conn.execute("UPDATE refresh_tokens SET revoked = 1 WHERE user_id = ?", (user_id,))

    def rotate_refresh_session(self, old_jti: str, new_session: RefreshSessionRecord) -> None:
        with self._db.connect() as conn:
            conn.execute("UPDATE refresh_tokens SET revoked = 1 WHERE jti = ?", (old_jti,))
            conn.execute(
                """
                INSERT INTO refresh_tokens (jti, user_id, expires_at, revoked, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    new_session.jti,
                    new_session.user_id,
                    new_session.expires_at,
                    int(new_session.revoked),
                    new_session.created_at,
                ),
            )
