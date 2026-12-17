# TeamPulse – Phase 7.9 & 7.10 Migration & Cutover Runbook

## 1. Pre-Migration Backup & Restore

Before migrating live data to AWS DynamoDB, [migrate_sqlite_to_dynamodb.py](../backend/app/scripts/migrate_sqlite_to_dynamodb.py) uses Python's online `sqlite3.Connection.backup()` API (`SqliteBackupManager`) and verifies `PRAGMA integrity_check == ok` + SHA-256 checksums.

### Latest Verified Backup
- **Backup file**: `backend/data/backups/teampulse_pre_migration_20261217T160044Z.db`
- **Manifest JSON**: `backend/data/backups/teampulse_pre_migration_20261217T160044Z.manifest.json`
- **SHA-256**: `11c95ac027d96d38bbd961e64e9accb5effe9441c2b1c3a94562c198617a4a6c`
- **SQLite integrity check**: `ok`

### Restore SQLite Procedure
1. Stop any running FastAPI (`uvicorn`) process.
2. Restore the snapshot (replacing `backend/data/teampulse.db` and clearing `-wal`/`-shm` sidecars):
   ```bash
   cp backend/data/backups/teampulse_pre_migration_20261217T160044Z.db backend/data/teampulse.db
   rm -f backend/data/teampulse.db-wal backend/data/teampulse.db-shm
   ```
3. Verify integrity:
   ```bash
   python3 -c "import sqlite3; print(sqlite3.connect('backend/data/teampulse.db').execute('PRAGMA integrity_check;').fetchone()[0])"
   ```

---

## 2. Migration Execution & Verified Parity (`ap-southeast-2`, Profile `teampulse`)

Commands executed from `backend/` with `.venv` active (while `uvicorn` was stopped):

```bash
# Dry-run inspection (zero writes)
.venv/bin/python -m app.scripts.migrate_sqlite_to_dynamodb --aws-profile teampulse --aws-region ap-southeast-2

# Atomic backup, migration, checkpointing, and parity verification
.venv/bin/python -m app.scripts.migrate_sqlite_to_dynamodb --execute --aws-profile teampulse --aws-region ap-southeast-2
```

### Migrated Entity & Supporting Item Counts
- **Source SQLite rows (`schema_migrations=4`)**: `users=9`, `refresh_tokens=18` (all revoked), `teams=1`, `team_memberships=8`, `players=6`, `matches=1`, `match_squads=0`, `match_performances=0`, `training_sessions=0`, `training_attendance=0`, `ai_conversations=3`, `ai_messages=2`, `ai_pending_actions=0`, `training_plans=1`, `training_plan_sessions=0`.
- **Target DynamoDB items written (`total_planned_items=74`, `written_new_items=74`)**:
  - `teampulse_users`: `user_meta=9`, `email_sentinel=9`, `refresh_token_revoked=18`
  - `teampulse_teams`: `team_meta=1`, `team_member=8`
  - `teampulse_players`: `player_profile=6`, `jersey_sentinel=6`, `userlink_sentinel=6`
  - `teampulse_matches`: `match_meta=1`
  - `teampulse_schedules`: `schedule_header=2`, `schedule_event=2`
  - `teampulse_ai_conversations`: `conversation=3`, `message=2`
  - `teampulse_training_plans`: `training_plan=1`
- **Verification result**: `passed: true`, `discrepancies: []` across all `MigrationVerifier` checks.
- **Google ADK Sessions Note**: `backend/data/teampulse_adk_sessions.db` remains untouched outside DynamoDB as Google ADK's local session database (planned for shared EFS or cloud session persistence in Phase 10).

---

## 3. Cutover to DynamoDB & Safe Rollback to SQLite

### Switching `.env` to DynamoDB (Milestone 7.10.7)
Update these variables in your local `.env` file (never committed to GitHub):

```dotenv
DATABASE_BACKEND=dynamodb
AWS_REGION=ap-southeast-2
AWS_PROFILE=teampulse
DYNAMODB_TABLE_PREFIX=teampulse_
DYNAMODB_ENDPOINT_URL=
DYNAMODB_VERIFY_ON_STARTUP=true
```

> Leave `AWS_PROFILE` empty when deploying on AWS EC2 with an IAM Instance Profile in Phase 10. Leave `DYNAMODB_ENDPOINT_URL=` empty so Boto3 connects directly to AWS DynamoDB in `ap-southeast-2`.

### Rolling Back to SQLite
1. Stop FastAPI (`uvicorn`).
2. Change `DATABASE_BACKEND=sqlite` in `.env` and restart FastAPI.
3. Because the original `backend/data/teampulse.db` and timestamped backups are never deleted, pre-cutover state resumes immediately. If any post-cutover writes occurred in DynamoDB before rolling back, inspect/export new items from AWS (`teampulse_*`) before clearing or reconciling them.
