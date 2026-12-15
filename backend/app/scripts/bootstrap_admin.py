"""Secure CLI bootstrap to provision or promote an initial Admin, Manager, or Coach."""

import argparse
from datetime import datetime, timezone
import getpass
import sys
import uuid

from app.core.config import get_settings
from app.core.security import hash_password
from app.models.domain import UserRecord, UserRole
from app.repositories.sqlite_db import SqliteDatabase
from app.repositories.user_repository import SqliteUserRepository
from app.utils.sanitize import clean_text, normalize_email


def bootstrap_user(
    *,
    email: str,
    full_name: str,
    password: str,
    role: UserRole,
) -> UserRecord:
    """Create or promote a privileged user directly in the configured local store."""
    if len(password) < 8:
        raise ValueError("Password must be at least 8 characters long.")

    settings = get_settings()
    db = SqliteDatabase(settings.resolved_db_path)
    db.initialize()
    user_repo = SqliteUserRepository(db)

    normalized_email = normalize_email(email)
    existing = user_repo.get_by_email(normalized_email)
    if existing:
        updated = user_repo.update_role_and_status(existing.user_id, role=str(role), is_active=True)
        assert updated is not None
        return updated

    now = datetime.now(timezone.utc).isoformat()
    user = UserRecord(
        user_id=str(uuid.uuid4()),
        email=normalized_email,
        full_name=clean_text(full_name),
        password_hash=hash_password(password),
        role=role,
        team_ids=[],
        player_id=None,
        is_active=True,
        created_at=now,
        updated_at=now,
    )
    return user_repo.create_user(user)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Provision or promote an initial TeamPulse Admin, Manager, or Coach."
    )
    parser.add_argument("--email", required=True, help="Account email address")
    parser.add_argument("--name", required=True, help="Full name")
    parser.add_argument(
        "--role",
        choices=[UserRole.ADMIN.value, UserRole.MANAGER.value, UserRole.COACH.value],
        default=UserRole.ADMIN.value,
        help="Target privileged role (default: admin)",
    )
    args = parser.parse_args()

    password = getpass.getpass("Enter password (min 8 chars): ")
    confirm = getpass.getpass("Confirm password: ")
    if password != confirm:
        print("Error: Passwords do not match.", file=sys.stderr)
        return 1

    try:
        user = bootstrap_user(
            email=args.email,
            full_name=args.name,
            password=password,
            role=UserRole(args.role),
        )
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    print(f"Provisioned {user.role} account: {user.email} (user_id={user.user_id})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
