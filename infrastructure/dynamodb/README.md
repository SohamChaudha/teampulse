# TeamPulse DynamoDB Infrastructure (Phase 7.6)

Version-controlled AWS CLI definitions and idempotent provisioning scripts for the **9-table TeamPulse DynamoDB architecture** in `ap-southeast-2` (Sydney), AWS account `*9275`.

## Prerequisites
- **AWS CLI v2** installed and authenticated via `aws login --profile teampulse`.
- **Profile**: `teampulse` (do **not** use `default`).
- **Region**: `ap-southeast-2` (`ap-south-1` is blocked by an SCP).
- **Python 3** (used by scripts for JSON validation and schema drift detection).

## Tables Provisioned & Verified (`ap-southeast-2`, Account `*9275`)
1. `teampulse_users` (`TTL: ttl_epoch`, GSIs: 2, `PAY_PER_REQUEST`, DelProt=True) — `arn:aws:dynamodb:ap-southeast-2:075521919275:table/teampulse_users`
2. `teampulse_teams` (GSIs: 2, `PAY_PER_REQUEST`, DelProt=True) — `arn:aws:dynamodb:ap-southeast-2:075521919275:table/teampulse_teams`
3. `teampulse_players` (GSIs: 2, `PAY_PER_REQUEST`, DelProt=True) — `arn:aws:dynamodb:ap-southeast-2:075521919275:table/teampulse_players`
4. `teampulse_matches` (GSIs: 2, `PAY_PER_REQUEST`, DelProt=True) — `arn:aws:dynamodb:ap-southeast-2:075521919275:table/teampulse_matches`
5. `teampulse_performances` (GSIs: 2, `PAY_PER_REQUEST`, DelProt=True) — `arn:aws:dynamodb:ap-southeast-2:075521919275:table/teampulse_performances`
6. `teampulse_training_sessions` (GSIs: 2, `PAY_PER_REQUEST`, DelProt=True) — `arn:aws:dynamodb:ap-southeast-2:075521919275:table/teampulse_training_sessions`
7. `teampulse_schedules` (GSIs: 0, `PAY_PER_REQUEST`, DelProt=True) — `arn:aws:dynamodb:ap-southeast-2:075521919275:table/teampulse_schedules`
8. `teampulse_ai_conversations` (`TTL: ttl_epoch`, GSIs: 2, `PAY_PER_REQUEST`, DelProt=True) — `arn:aws:dynamodb:ap-southeast-2:075521919275:table/teampulse_ai_conversations`
9. `teampulse_training_plans` (GSIs: 2, `PAY_PER_REQUEST`, DelProt=True) — `arn:aws:dynamodb:ap-southeast-2:075521919275:table/teampulse_training_plans`

## Usage
```bash
# 1. Authenticate or renew expired `teampulse` session
aws login --profile teampulse

# 2. Verify active identity (*9275 in ap-southeast-2)
aws sts get-caller-identity --profile teampulse --region ap-southeast-2

# 3. Provision or idempotently verify tables (safe to re-run)
bash infrastructure/dynamodb/create_tables.sh

# 4. Run full read-only configuration audit
bash infrastructure/dynamodb/verify_tables.sh
```

## Security, Cost & Operational Notes
- **Encryption**: Uses DynamoDB's default **AWS-owned key** (`SSESpecification` omitted) with `$0.00` KMS fees.
- **Capacity Mode**: `PAY_PER_REQUEST` (On-Demand) — `$0.00` idle compute cost, zero GSI throttling, billed proportionally to actual dev/prod WRUs/RRUs and covered by account credits.
- **Deletion Protection**: Enabled on all 9 tables to guard against accidental `DeleteTable`.
- **PITR (Continuous Backups)**: Disabled during Phase 7.6 development to avoid recurring continuous backup charges; enable via `aws dynamodb update-continuous-backups` before live academy/club production launch.
- **Schema Drift Handling**: If a table already exists with differing keys, GSIs, or billing mode, `create_tables.sh` **aborts without deleting or altering the table** for manual review.

## Recovery Procedures
- **Expired Auth**: Run `aws login --profile teampulse`, confirm `aws sts get-caller-identity --profile teampulse --region ap-southeast-2`, then re-run `create_tables.sh`.
- **Interrupted Run**: Re-running `bash infrastructure/dynamodb/create_tables.sh` automatically skips already-`ACTIVE` matching tables and creates only remaining ones.

## Upcoming Phase 7.7 (Boto3 Integration) Notes
- Configure `.env` with `AWS_REGION=ap-southeast-2` and `DYNAMODB_TABLE_PREFIX=teampulse_` (updating the older `ap-south-1` placeholder before switching repositories from SQLite to Boto3).
- Do not assume DynamoDB GSIs are strongly consistent; follow the `KEYS_ONLY` -> `GetItem(ConsistentRead=True)` and `teampulse_schedules` transaction patterns specified in [docs/dynamodb-design.md](../../docs/dynamodb-design.md).
- For Google ADK (`AI_SESSIONS_DB_PATH`), mount persistent storage for single-node EC2 or replace `SqliteSessionService` with a DynamoDB-backed session service before multi-node scaling.
