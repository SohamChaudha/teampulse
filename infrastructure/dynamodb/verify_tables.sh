#!/usr/bin/env bash
# Read-only verification of TeamPulse DynamoDB tables in AWS Sydney (ap-southeast-2).

set -euo pipefail

readonly SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
readonly DEF_DIR="${SCRIPT_DIR}/definitions"
readonly PROFILE="teampulse"
readonly REGION="ap-southeast-2"
readonly EXPECTED_ACCOUNT_SUFFIX="9275"

unset AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY AWS_SESSION_TOKEN AWS_DEFAULT_PROFILE

log() {
  printf '[teampulse-verify] %s\n' "$*"
}

die() {
  printf '[teampulse-verify] ERROR: %s\n' "$*" >&2
  exit 1
}

main() {
  local account_id
  account_id="$(
    aws sts get-caller-identity \
      --profile "$PROFILE" \
      --region "$REGION" \
      --query 'Account' \
      --output text
  )" || die "AWS authentication invalid or expired. Run: aws login --profile ${PROFILE}"

  [[ "$account_id" == *"$EXPECTED_ACCOUNT_SUFFIX" ]] || die "Account mismatch: ${account_id}"
  log "Verified account=*${EXPECTED_ACCOUNT_SUFFIX}, region=${REGION}, profile=${PROFILE}"

  local tables=(
    "teampulse_users:ttl_epoch"
    "teampulse_teams:none"
    "teampulse_players:none"
    "teampulse_matches:none"
    "teampulse_performances:none"
    "teampulse_training_sessions:none"
    "teampulse_schedules:none"
    "teampulse_ai_conversations:ttl_epoch"
    "teampulse_training_plans:none"
  )

  for entry in "${tables[@]}"; do
    local table_name="${entry%%:*}"
    local expected_ttl="${entry##*:}"
    local def_file="${DEF_DIR}/${table_name}.json"

    local desc_json ttl_json backups_json tags_json table_arn
    desc_json="$(aws dynamodb describe-table --table-name "$table_name" --profile "$PROFILE" --region "$REGION" --output json)"
    table_arn="$(python3 -c 'import json,sys; print(json.loads(sys.argv[1])["Table"]["TableArn"])' "$desc_json")"
    ttl_json="$(aws dynamodb describe-time-to-live --table-name "$table_name" --profile "$PROFILE" --region "$REGION" --output json)"
    backups_json="$(aws dynamodb describe-continuous-backups --table-name "$table_name" --profile "$PROFILE" --region "$REGION" --output json)"
    tags_json="$(aws dynamodb list-tags-of-resource --resource-arn "$table_arn" --profile "$PROFILE" --region "$REGION" --output json)"

    python3 - "$def_file" "$desc_json" "$ttl_json" "$backups_json" "$tags_json" "$expected_ttl" <<'PY'
import json
import sys

with open(sys.argv[1], "r", encoding="utf-8") as f:
    expected = json.load(f)
tbl = json.loads(sys.argv[2])["Table"]
ttl = json.loads(sys.argv[3])["TimeToLiveDescription"]
backups = json.loads(sys.argv[4])["ContinuousBackupsDescription"]
tags = {t["Key"]: t["Value"] for t in json.loads(sys.argv[5]).get("Tags", [])}
expected_ttl = sys.argv[6]

errors = []
name = expected["TableName"]
arn = tbl.get("TableArn", "")
status = tbl.get("TableStatus")
billing = tbl.get("BillingModeSummary", {}).get("BillingMode")
del_prot = tbl.get("DeletionProtectionEnabled", False)
sse = tbl.get("SSEDescription")  # Absent or DEFAULT means AWS-owned default encryption
pitr = backups.get("PointInTimeRecoveryDescription", {}).get("PointInTimeRecoveryStatus")

if status != "ACTIVE":
    errors.append(f"TableStatus is {status}, expected ACTIVE")
if billing != "PAY_PER_REQUEST":
    errors.append(f"BillingMode is {billing}, expected PAY_PER_REQUEST")
if not del_prot:
    errors.append("DeletionProtectionEnabled is False")
if sse and sse.get("SSEType") == "KMS" and sse.get("KMSMasterKeyArn"):
    errors.append(f"Unexpected custom KMS SSE configured: {sse}")

def norm_keys(ks):
    return [(k["AttributeName"], k["KeyType"]) for k in ks]

if norm_keys(tbl.get("KeySchema", [])) != norm_keys(expected["KeySchema"]):
    errors.append("KeySchema mismatch")

live_gsis = {g["IndexName"]: (norm_keys(g["KeySchema"]), g["Projection"]["ProjectionType"], g.get("IndexStatus")) for g in tbl.get("GlobalSecondaryIndexes", [])}
exp_gsis = {g["IndexName"]: (norm_keys(g["KeySchema"]), g["Projection"]["ProjectionType"], "ACTIVE") for g in expected.get("GlobalSecondaryIndexes", [])}
if live_gsis != exp_gsis:
    errors.append(f"GSI mismatch: live={live_gsis} expected={exp_gsis}")

ttl_status = ttl.get("TimeToLiveStatus")
ttl_attr = ttl.get("AttributeName")
if expected_ttl == "none":
    if ttl_status not in ("DISABLED", None):
        errors.append(f"Unexpected TTL enabled: {ttl}")
else:
    if ttl_status not in ("ENABLED", "ENABLING") or ttl_attr != expected_ttl:
        errors.append(f"Expected TTL {expected_ttl} ENABLED, got {ttl}")

exp_tags = {t["Key"]: t["Value"] for t in expected.get("Tags", [])}
for k, v in exp_tags.items():
    if tags.get(k) != v:
        errors.append(f"Missing/mismatched tag {k}={tags.get(k)}")

enc_label = "AWS-OWNED-DEFAULT" if not sse else f"{sse.get('Status')}:{sse.get('SSEType')}"
print(
    f"OK {name} | Status={status} | Billing={billing} | GSIs={len(live_gsis)} | "
    f"Enc={enc_label} | TTL={ttl_status}({ttl_attr or '-'}) | DelProt={del_prot} | "
    f"PITR={pitr} | ARN={arn}"
)
if errors:
    for err in errors:
        print(f"  FAIL: {err}", file=sys.stderr)
    sys.exit(1)
PY
  done

  log "All 9 TeamPulse DynamoDB tables passed full configuration verification."
}

main "$@"
