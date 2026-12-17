#!/usr/bin/env bash
# Idempotent AWS DynamoDB table provisioning for TeamPulse (Phase 7.6).
# Enforces profile `teampulse` (account *9275) and region `ap-southeast-2`.

set -euo pipefail

readonly SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
readonly DEF_DIR="${SCRIPT_DIR}/definitions"
readonly PROFILE="teampulse"
readonly REGION="ap-southeast-2"
readonly EXPECTED_ACCOUNT_SUFFIX="9275"

# Never inherit ambient credentials that could bypass the explicit profile
unset AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY AWS_SESSION_TOKEN AWS_DEFAULT_PROFILE

log() {
  printf '[teampulse-dynamodb] %s\n' "$*"
}

die() {
  printf '[teampulse-dynamodb] ERROR: %s\n' "$*" >&2
  exit 1
}

preflight_check() {
  command -v aws >/dev/null 2>&1 || die "AWS CLI is not installed."
  command -v python3 >/dev/null 2>&1 || die "python3 is required for schema comparison."

  local account_id
  account_id="$(
    aws sts get-caller-identity \
      --profile "$PROFILE" \
      --region "$REGION" \
      --query 'Account' \
      --output text
  )" || die "Failed to verify AWS identity. Renew session with: aws login --profile ${PROFILE}"

  if [[ "$account_id" != *"$EXPECTED_ACCOUNT_SUFFIX" ]]; then
    die "Authenticated account (${account_id}) does not match expected suffix '*${EXPECTED_ACCOUNT_SUFFIX}'."
  fi

  log "Preflight OK: profile=${PROFILE}, region=${REGION}, account=*${EXPECTED_ACCOUNT_SUFFIX}"
}

compare_existing_table() {
  local def_file="$1"
  local live_json="$2"
  python3 - "$def_file" "$live_json" <<'PY'
import json
import sys

with open(sys.argv[1], "r", encoding="utf-8") as f:
    expected = json.load(f)
live = json.loads(sys.argv[2])["Table"]

diffs = []

def norm_keys(ks):
    return [(k["AttributeName"], k["KeyType"]) for k in ks]

if norm_keys(live.get("KeySchema", [])) != norm_keys(expected.get("KeySchema", [])):
    diffs.append(f"KeySchema mismatch: live={live.get('KeySchema')} vs expected={expected.get('KeySchema')}")

live_gsis = {
    g["IndexName"]: (
        norm_keys(g.get("KeySchema", [])),
        g.get("Projection", {}).get("ProjectionType"),
    )
    for g in live.get("GlobalSecondaryIndexes", [])
}
exp_gsis = {
    g["IndexName"]: (
        norm_keys(g.get("KeySchema", [])),
        g.get("Projection", {}).get("ProjectionType"),
    )
    for g in expected.get("GlobalSecondaryIndexes", [])
}
if live_gsis != exp_gsis:
    diffs.append(f"GSIs mismatch: live={live_gsis} vs expected={exp_gsis}")

live_bm = live.get("BillingModeSummary", {}).get("BillingMode", "PROVISIONED")
if live_bm != expected.get("BillingMode"):
    diffs.append(f"BillingMode mismatch: live={live_bm} vs expected={expected.get('BillingMode')}")

if bool(live.get("DeletionProtectionEnabled", False)) != bool(expected.get("DeletionProtectionEnabled", False)):
    diffs.append(
        f"DeletionProtectionEnabled mismatch: live={live.get('DeletionProtectionEnabled')} vs expected={expected.get('DeletionProtectionEnabled')}"
    )

if diffs:
    for d in diffs:
        print(d, file=sys.stderr)
    sys.exit(2)
PY
}

wait_for_active_table_and_gsis() {
  local table_name="$1"
  aws dynamodb wait table-exists \
    --table-name "$table_name" \
    --profile "$PROFILE" \
    --region "$REGION"

  local attempts=0
  local max_attempts=36
  while (( attempts < max_attempts )); do
    local status_info
    status_info="$(
      aws dynamodb describe-table \
        --table-name "$table_name" \
        --profile "$PROFILE" \
        --region "$REGION" \
        --output json
    )"
    local ready
    ready="$(python3 - "$status_info" <<'PY'
import json, sys
tbl = json.loads(sys.argv[1])["Table"]
if tbl.get("TableStatus") != "ACTIVE":
    print("WAIT")
    sys.exit(0)
for gsi in tbl.get("GlobalSecondaryIndexes", []):
    if gsi.get("IndexStatus") != "ACTIVE":
        print("WAIT")
        sys.exit(0)
print("READY")
PY
)"
    if [[ "$ready" == "READY" ]]; then
      return 0
    fi
    attempts=$((attempts + 1))
    sleep 5
  done
  die "Timed out waiting for table '${table_name}' and all GSIs to become ACTIVE."
}

ensure_ttl_enabled() {
  local table_name="$1"
  local ttl_attr="$2"
  local ttl_status
  ttl_status="$(
    aws dynamodb describe-time-to-live \
      --table-name "$table_name" \
      --profile "$PROFILE" \
      --region "$REGION" \
      --query 'TimeToLiveDescription.TimeToLiveStatus' \
      --output text
  )"
  if [[ "$ttl_status" == "ENABLED" || "$ttl_status" == "ENABLING" ]]; then
    log "TTL already ${ttl_status} on ${table_name} (${ttl_attr})."
    return 0
  fi

  log "Enabling TTL (${ttl_attr}) on ${table_name}..."
  aws dynamodb update-time-to-live \
    --table-name "$table_name" \
    --time-to-live-specification "Enabled=true,AttributeName=${ttl_attr}" \
    --profile "$PROFILE" \
    --region "$REGION" >/dev/null
}

main() {
  preflight_check

  local tables=(
    "teampulse_users"
    "teampulse_teams"
    "teampulse_players"
    "teampulse_matches"
    "teampulse_performances"
    "teampulse_training_sessions"
    "teampulse_schedules"
    "teampulse_ai_conversations"
    "teampulse_training_plans"
  )

  for table_name in "${tables[@]}"; do
    local def_file="${DEF_DIR}/${table_name}.json"
    [[ -f "$def_file" ]] || die "Missing table definition: ${def_file}"

    python3 -m json.tool "$def_file" >/dev/null || die "Invalid JSON in ${def_file}"

    local live_json=""
    if live_json="$(
      aws dynamodb describe-table \
        --table-name "$table_name" \
        --profile "$PROFILE" \
        --region "$REGION" \
        --output json 2>/dev/null
    )"; then
      log "Table '${table_name}' already exists; validating configuration..."
      if ! compare_existing_table "$def_file" "$live_json"; then
        die "Existing table '${table_name}' differs from approved design. Halting without modifying or deleting."
      fi
      log "Table '${table_name}' matches approved design."
    else
      log "Creating table '${table_name}'..."
      aws dynamodb create-table \
        --cli-input-json "file://${def_file}" \
        --profile "$PROFILE" \
        --region "$REGION" >/dev/null
    fi

    wait_for_active_table_and_gsis "$table_name"
    log "Table '${table_name}' and all GSIs are ACTIVE."
  done

  ensure_ttl_enabled "teampulse_users" "ttl_epoch"
  ensure_ttl_enabled "teampulse_ai_conversations" "ttl_epoch"

  log "All 9 TeamPulse DynamoDB tables provisioned and verified ACTIVE in ${REGION}."
}

main "$@"
