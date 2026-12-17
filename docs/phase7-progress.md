# TeamPulse – Phase 7 Progress Tracker

## Completed Phases
- **Phase 7.5 (DynamoDB Design)**: Completed & documented in [dynamodb-design.md](./dynamodb-design.md) (9-table hybrid design, atomic sentinels, `KEYS_ONLY` GSIs + strong `GetItem`, `token_version` refresh invalidation, >25 training saga, `IDEMP#` AI locks, ADK session persistence plan).
- **Phase 7.6 (AWS Infrastructure Provisioning)**: Provisioned and verified all 9 `teampulse_*` DynamoDB tables + 16 GSIs (`ACTIVE`, `PAY_PER_REQUEST`, deletion protection enabled, TTL enabled on `users` and `ai_conversations`) in `ap-southeast-2` (account `*9275`, profile `teampulse`) via `infrastructure/dynamodb/{create_tables.sh,verify_tables.sh}`.
- **Phase 7.7 (Boto3 & Configuration Integration)**:
  - Pinned `botocore[crt]==1.45.0` and `awscrt==0.38.0` in `backend/requirements.txt` for `aws login` profile support.
  - Updated `backend/app/core/config.py` and `.env.example` (`database_backend="sqlite"` default, `aws_region="ap-southeast-2"`, `aws_profile`, timeout/retry/startup verify settings).
  - Implemented `backend/app/repositories/dynamodb_client.py` (`DynamoDbClientManager`, `verify_connectivity`, `translate_dynamo_error`).
- **Phase 7.8 (DynamoDB Repository Implementation & Wiring)**:
  - Implemented shared utilities (`dynamodb_utils.py`, `dynamodb_schedule_manager.py`) and all 8 DynamoDB repositories under `backend/app/repositories/dynamodb/`.
  - Implemented unified `RepositoryBundle` factory (`backend/app/repositories/factory.py`), FastAPI DI (`backend/app/dependencies/repositories.py`, `backend/app/main.py` lifespan, `backend/app/scripts/bootstrap_admin.py`), `AgentExecutionContext.from_bundle`, and `anyio.to_thread.run_sync` off-loop Boto3 safety in `AiChatService`.
- **Phase 7.9 (SQLite-to-DynamoDB Migration)**:
  - Implemented `backend/app/services/migration_service.py` (`SqliteBackupManager`, `SqliteSnapshotReader`, `DynamoMigrationTransformer`, `DynamoMigrationLoader`, `MigrationVerifier`) and CLI `backend/app/scripts/migrate_sqlite_to_dynamodb.py` (`--dry-run`, `--execute`, `--resume`, selective checkpoint rollback).
  - Created verified SQLite backup (`backend/data/backups/teampulse_pre_migration_20261217T160044Z.db`), executed live migration of all 74 DynamoDB items to `ap-southeast-2`, and passed `MigrationVerifier` with zero discrepancies.
- **Phase 7.10 (Comprehensive Integration, Security, Concurrency & Reliability Testing)**:
  - Implemented `tests/test_migration_sqlite_to_dynamodb.py`, `tests/test_dynamodb_integration.py`, and `tests/test_dynamodb_concurrency_and_reliability.py`.
  - Documented backup, verification, `.env` cutover procedure, and SQLite rollback in [migration-and-cutover.md](./migration-and-cutover.md) and `README.md`.

## Remaining Developer Action (Cutover & Next Phase)
- Apply the `.env` variables documented in [migration-and-cutover.md](./migration-and-cutover.md) (`DATABASE_BACKEND=dynamodb`, `AWS_REGION=ap-southeast-2`, `AWS_PROFILE=teampulse`, blank `DYNAMODB_ENDPOINT_URL`) and smoke-test live UI flows.
- **Phase 8**: Docker configuration (`Dockerfile`s and `docker-compose.yml`).
