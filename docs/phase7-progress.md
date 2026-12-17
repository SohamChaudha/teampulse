# TeamPulse – Phase 7 Progress Tracker

## Completed Phases
- **Phase 7.5 (DynamoDB Design)**: Completed & documented in [dynamodb-design.md](./dynamodb-design.md) (9-table hybrid design, atomic sentinels, `KEYS_ONLY` GSIs + strong `GetItem`, `token_version` refresh invalidation, >25 training saga, `IDEMP#` AI locks, ADK session persistence plan).
- **Phase 7.6 (AWS Infrastructure Provisioning)**: Provisioned and verified all 9 `teampulse_*` DynamoDB tables + 16 GSIs (`ACTIVE`, `PAY_PER_REQUEST`, deletion protection enabled, TTL enabled on `users` and `ai_conversations`) in `ap-southeast-2` (account `*9275`, profile `teampulse`) via `infrastructure/dynamodb/{create_tables.sh,verify_tables.sh}`.
- **Phase 7.7 (Boto3 & Configuration Integration)**:
  - Pinned `botocore[crt]==1.45.0` and `awscrt==0.38.0` in `backend/requirements.txt` for `aws login` profile support.
  - Updated `backend/app/core/config.py` and `.env.example` (`database_backend="sqlite"` default, `aws_region="ap-southeast-2"`, `aws_profile`, timeout/retry/startup verify settings).
  - Implemented `backend/app/repositories/dynamodb_client.py` (`DynamoDbClientManager`, `verify_connectivity`, `translate_dynamo_error`).
- **Phase 7.8 (DynamoDB Repository Implementation & Wiring)**:
  - Added `token_version` on `UserRecord`/`RefreshSessionRecord` and repository-level atomic methods eliminating raw SQLite `.db.connect()` leaks from domain services and ADK tools.
  - Implemented shared utilities (`dynamodb_utils.py`, `dynamodb_schedule_manager.py`) and all 8 DynamoDB repositories under `backend/app/repositories/dynamodb/`.
  - Implemented unified `RepositoryBundle` factory (`backend/app/repositories/factory.py`), FastAPI DI (`backend/app/dependencies/repositories.py`, `backend/app/main.py` lifespan, `backend/app/scripts/bootstrap_admin.py`), `AgentExecutionContext.from_bundle`, and `anyio.to_thread.run_sync` off-loop Boto3 safety in `AiChatService`.
  - Built in-memory DynamoDB emulator (`backend/tests/conftest_dynamodb.py`), unit tests (`tests/test_dynamodb_repositories.py`), dual-backend API contract parity tests + opt-in isolated AWS roundtrip (`tests/test_repository_contracts.py`).

## Next Pending Phase
- **Phase 7.9**: Controlled SQLite-to-DynamoDB data migration script, dry-run/row-count parity verification, and cutover configuration (`DATABASE_BACKEND=dynamodb`).
