"""CLI to safely backup SQLite, dry-run/execute DynamoDB migration, resume, and verify parity."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sys

from app.core.config import Settings, get_settings
from app.repositories.dynamodb_client import DynamoDbClientManager
from app.services.migration_service import (
    DynamoMigrationLoader,
    DynamoMigrationTransformer,
    MigrationVerifier,
    SqliteBackupManager,
    SqliteSnapshotReader,
)


def run_migration_cli(
    *,
    sqlite_path: Path,
    execute: bool,
    resume: bool,
    skip_verify_aws: bool,
    backup_dir: Path,
    checkpoint_path: Path,
    settings: Settings,
    manager: DynamoDbClientManager | None = None,
) -> dict:
    """Execute preflight, backup, dry-run/execute load, and parity verification cleanly."""
    snap = SqliteSnapshotReader.read_and_validate(sqlite_path)
    plan = DynamoMigrationTransformer.build_plan(snap)

    backup_manifest = None
    if execute:
        backup_manifest = SqliteBackupManager.create_backup(sqlite_path, backup_dir)

    own_manager = manager is None
    if manager is None:
        manager = DynamoDbClientManager(
            region=settings.aws_region,
            table_prefix=settings.dynamodb_table_prefix,
            aws_profile=settings.normalized_aws_profile,
            endpoint_url=(settings.dynamodb_endpoint_url or "").strip() or None,
            connect_timeout=settings.dynamodb_connect_timeout_seconds,
            read_timeout=settings.dynamodb_read_timeout_seconds,
            max_retries=settings.dynamodb_max_retries,
        )

    try:
        connectivity = None
        if not skip_verify_aws:
            connectivity = manager.verify_connectivity(
                expected_account_suffix="9275",
                check_all_tables=True,
            )

        loader = DynamoMigrationLoader(manager)
        exec_report = loader.execute(
            plan,
            dry_run=not execute,
            checkpoint_path=checkpoint_path,
            resume=resume,
        )

        verification = None
        if execute:
            verifier = MigrationVerifier(manager)
            verification = verifier.verify(snap, plan)
            if not verification.passed:
                raise RuntimeError(
                    f"Post-migration verification failed with {len(verification.discrepancies)} issues: "
                    + "; ".join(verification.discrepancies[:10])
                )

        return {
            "mode": "execute" if execute else "dry_run",
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "sqlite_schema_version": snap.schema_version,
            "sqlite_row_counts": snap.row_counts,
            "connectivity": (
                {
                    "account_suffix": connectivity.account_suffix,
                    "region": connectivity.region,
                    "verified_tables_count": len(connectivity.verified_tables),
                    "all_active": connectivity.all_active,
                }
                if connectivity
                else None
            ),
            "backup": (
                {
                    "backup_path": backup_manifest.backup_path,
                    "manifest_path": backup_manifest.manifest_path,
                    "sha256": backup_manifest.sha256,
                    "integrity_check": backup_manifest.integrity_check,
                }
                if backup_manifest
                else None
            ),
            "execution": {
                "total_planned_items": exec_report.total_planned_items,
                "written_new_items": exec_report.written_new_items,
                "skipped_existing_idempotent": exec_report.skipped_existing_idempotent,
                "expected_counts": exec_report.expected_counts,
                "policy_adjustments": exec_report.policy_adjustments,
                "adk_session_db_note": exec_report.adk_session_db_note,
            },
            "verification": (
                {
                    "passed": verification.passed,
                    "checked_entities": verification.checked_entities,
                    "discrepancies": verification.discrepancies,
                }
                if verification
                else None
            ),
        }
    finally:
        if own_manager:
            manager.close()


def main() -> int:
    settings = get_settings()
    parser = argparse.ArgumentParser(
        description="Migrate TeamPulse SQLite database safely to AWS DynamoDB (defaults to --dry-run)."
    )
    parser.add_argument(
        "--execute",
        action="store_true",
        help="Perform actual DynamoDB writes after creating an atomic SQLite backup.",
    )
    parser.add_argument(
        "--resume",
        action="store_true",
        help="Resume an interrupted --execute run using the checkpoint manifest.",
    )
    parser.add_argument(
        "--sqlite-path",
        default=str(settings.resolved_db_path),
        help="Override source SQLite database file path.",
    )
    parser.add_argument(
        "--backup-dir",
        default=str(settings.resolved_db_path.parent / "backups"),
        help="Directory for pre-migration SQLite backup files and manifests.",
    )
    parser.add_argument(
        "--checkpoint-file",
        default=str(settings.resolved_db_path.parent / "backups" / "migration_checkpoint.json"),
        help="Path to idempotent checkpoint/rollback manifest JSON.",
    )
    parser.add_argument(
        "--aws-region",
        default="ap-southeast-2",
        help="Target AWS region (default: ap-southeast-2).",
    )
    parser.add_argument(
        "--aws-profile",
        default="teampulse",
        help="AWS CLI named profile (default: teampulse).",
    )
    parser.add_argument(
        "--endpoint-url",
        default=None,
        help="Optional custom DynamoDB endpoint URL (omit to target AWS cloud directly).",
    )
    args = parser.parse_args()

    effective_settings = settings.model_copy(
        update={
            "aws_region": args.aws_region,
            "aws_profile": args.aws_profile,
            "dynamodb_endpoint_url": args.endpoint_url,
        }
    )

    try:
        summary = run_migration_cli(
            sqlite_path=Path(args.sqlite_path),
            execute=bool(args.execute),
            resume=bool(args.resume),
            skip_verify_aws=False,
            backup_dir=Path(args.backup_dir),
            checkpoint_path=Path(args.checkpoint_file),
            settings=effective_settings,
        )
    except Exception as exc:
        print(f"[teampulse-migrate] ERROR: {exc}", file=sys.stderr)
        return 1

    print(json.dumps(summary, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
