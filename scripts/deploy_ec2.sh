#!/usr/bin/env bash
# TeamPulse Production EC2 Deployment Script
# Executed on EC2 by Jenkins Stage 8 over SSH:
# - Acquires an exclusive deployment lock
# - Detects active Compose file (compose.yaml on first deploy, compose.prod.yaml thereafter)
# - Validates incoming immutable IMAGE_TAG and verifies EC2 IAM Role (TeamPulseEC2Role)
# - Pulls both target ECR images before touching running containers or .env
# - Validates compose.prod.yaml config before applying changes
# - Updates only IMAGE_TAG / ECR_REGISTRY in Compose .env (never modifies .env.production)
# - Recreates containers under project 'teampulse-production' preserving 'teampulse-production_backend-data'
# - Verifies backend, frontend, Nginx->FastAPI API routing (/api/v1/auth/me -> 401), and HTTPS
# - Automatically restores the previous working Compose file + IMAGE_TAG on any failure

set -euo pipefail

DEPLOY_DIR="/home/ubuntu/teampulse-production"
COMPOSE_PROJECT_NAME="teampulse-production"
EXPECTED_VOLUME_NAME="teampulse-production_backend-data"
STAGED_COMPOSE=""
IMAGE_TAG=""
ECR_REGISTRY="075521919275.dkr.ecr.ap-southeast-2.amazonaws.com"
AWS_REGION="ap-southeast-2"
AWS_ACCOUNT_ID="075521919275"
EXPECTED_ROLE="TeamPulseEC2Role"
PUBLIC_URL="https://teampulse.duckdns.org"

usage() {
    cat <<EOF
Usage: $0 --image-tag TAG [--deploy-dir DIR] [--compose-file PATH] [--ecr-registry REGISTRY] [--aws-region REGION] [--aws-account-id ID] [--expected-role ROLE] [--public-url URL]
EOF
}

while [ "$#" -gt 0 ]; do
    case "$1" in
        --deploy-dir)      DEPLOY_DIR="${2:?Missing value for --deploy-dir}"; shift 2 ;;
        --compose-file)    STAGED_COMPOSE="${2:?Missing value for --compose-file}"; shift 2 ;;
        --image-tag)       IMAGE_TAG="${2:?Missing value for --image-tag}"; shift 2 ;;
        --ecr-registry)    ECR_REGISTRY="${2:?Missing value for --ecr-registry}"; shift 2 ;;
        --aws-region)      AWS_REGION="${2:?Missing value for --aws-region}"; shift 2 ;;
        --aws-account-id)  AWS_ACCOUNT_ID="${2:?Missing value for --aws-account-id}"; shift 2 ;;
        --expected-role)   EXPECTED_ROLE="${2:?Missing value for --expected-role}"; shift 2 ;;
        --public-url)      PUBLIC_URL="${2:?Missing value for --public-url}"; shift 2 ;;
        -h|--help)         usage; exit 0 ;;
        *)                 echo "ERROR: Unknown argument: $1" >&2; usage; exit 1 ;;
    esac
done

# 1. Strict input validation
if ! printf '%s' "${IMAGE_TAG}" | grep -Eq '^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$'; then
    echo "ERROR: Invalid or missing IMAGE_TAG: '${IMAGE_TAG}'" >&2
    exit 1
fi
if ! printf '%s' "${ECR_REGISTRY}" | grep -Eq '^[0-9]{12}\.dkr\.ecr\.[a-z0-9-]+\.amazonaws\.com$'; then
    echo "ERROR: Invalid ECR_REGISTRY: '${ECR_REGISTRY}'" >&2
    exit 1
fi
if ! printf '%s' "${AWS_REGION}" | grep -Eq '^[a-z]{2}-[a-z]+-[0-9]+$'; then
    echo "ERROR: Invalid AWS_REGION: '${AWS_REGION}'" >&2
    exit 1
fi
if ! printf '%s' "${AWS_ACCOUNT_ID}" | grep -Eq '^[0-9]{12}$'; then
    echo "ERROR: Invalid AWS_ACCOUNT_ID: '${AWS_ACCOUNT_ID}'" >&2
    exit 1
fi
if ! printf '%s' "${EXPECTED_ROLE}" | grep -Eq '^[A-Za-z0-9+=,.@_-]+$'; then
    echo "ERROR: Invalid EXPECTED_ROLE: '${EXPECTED_ROLE}'" >&2
    exit 1
fi

test -d "${DEPLOY_DIR}" || { echo "ERROR: Deployment directory not found: ${DEPLOY_DIR}" >&2; exit 1; }
test -f "${DEPLOY_DIR}/.env.production" || { echo "ERROR: Required runtime env file missing: ${DEPLOY_DIR}/.env.production" >&2; exit 1; }
command -v docker >/dev/null 2>&1 || { echo "ERROR: docker CLI not found." >&2; exit 1; }
docker compose version >/dev/null 2>&1 || { echo "ERROR: docker compose plugin not available." >&2; exit 1; }
command -v aws >/dev/null 2>&1 || { echo "ERROR: aws CLI not found." >&2; exit 1; }
command -v curl >/dev/null 2>&1 || { echo "ERROR: curl not found." >&2; exit 1; }
command -v flock >/dev/null 2>&1 || { echo "ERROR: flock not found." >&2; exit 1; }
command -v python3 >/dev/null 2>&1 || { echo "ERROR: python3 not found." >&2; exit 1; }

# 2. Exclusive deployment lock (prevents concurrent deployments on EC2)
LOCK_FILE="${DEPLOY_DIR}/.deploy.lock"
exec 9>"${LOCK_FILE}"
if ! flock -n 9; then
    echo "ERROR: Another TeamPulse deployment is currently running (lock held: ${LOCK_FILE})." >&2
    exit 1
fi

PROD_COMPOSE_FILE="${DEPLOY_DIR}/compose.prod.yaml"
INITIAL_COMPOSE_FILE="${DEPLOY_DIR}/compose.yaml"
ENV_FILE="${DEPLOY_DIR}/.env"
PREV_TAG_FILE="${DEPLOY_DIR}/.previous_image_tag"
CUR_TAG_FILE="${DEPLOY_DIR}/.deployed_image_tag"

TMP_DOCKER_CFG="$(mktemp -d "${DEPLOY_DIR}/.docker-ecr-auth.XXXXXX")"
chmod 700 "${TMP_DOCKER_CFG}"
ENV_BACKUP=""
COMPOSE_BACKUP=""
CANDIDATE_COMPOSE=""
CANDIDATE_ENV=""
HAD_ENV_FILE="false"
IS_FIRST_AUTOMATED_DEPLOY="false"
PREVIOUS_COMPOSE_FILE=""
PREVIOUS_IMAGE_TAG=""
ROLLBACK_ARMED="false"
ENV_PROD_HASH_BEFORE="$(sha256sum "${DEPLOY_DIR}/.env.production" | awk '{print $1}')"

cleanup_temp() {
    set +e
    if [ -n "${TMP_DOCKER_CFG:-}" ] && [ -d "${TMP_DOCKER_CFG}" ]; then
        DOCKER_CONFIG="${TMP_DOCKER_CFG}" docker logout "${ECR_REGISTRY}" >/dev/null 2>&1 || true
        rm -rf "${TMP_DOCKER_CFG}"
    fi
    rm -f "${ENV_BACKUP:-}" "${COMPOSE_BACKUP:-}" "${CANDIDATE_COMPOSE:-}" "${CANDIDATE_ENV:-}" >/dev/null 2>&1 || true
}
trap cleanup_temp EXIT

compose_with_file() {
    local file="$1"
    shift
    docker compose -p "${COMPOSE_PROJECT_NAME}" --project-directory "${DEPLOY_DIR}" -f "${file}" "$@"
}

detect_active_compose_file() {
    if [ -f "${PROD_COMPOSE_FILE}" ]; then
        IS_FIRST_AUTOMATED_DEPLOY="false"
        PREVIOUS_COMPOSE_FILE="${PROD_COMPOSE_FILE}"
        return 0
    fi

    local running_cfg=""
    running_cfg="$(docker ps --filter "label=com.docker.compose.project=${COMPOSE_PROJECT_NAME}" --format '{{.Label "com.docker.compose.project.config_files"}}' 2>/dev/null | head -n1 || true)"
    if [ -n "${running_cfg}" ] && [ -f "${running_cfg%%,*}" ]; then
        IS_FIRST_AUTOMATED_DEPLOY="true"
        PREVIOUS_COMPOSE_FILE="${running_cfg%%,*}"
        return 0
    fi

    if [ -f "${INITIAL_COMPOSE_FILE}" ]; then
        IS_FIRST_AUTOMATED_DEPLOY="true"
        PREVIOUS_COMPOSE_FILE="${INITIAL_COMPOSE_FILE}"
        return 0
    fi

    echo "ERROR: Neither ${PROD_COMPOSE_FILE} nor ${INITIAL_COMPOSE_FILE} found in ${DEPLOY_DIR}." >&2
    return 1
}

read_previous_tag() {
    local active_file="$1"
    local tag=""

    if [ -f "${ENV_FILE}" ]; then
        tag="$(grep -E '^IMAGE_TAG=' "${ENV_FILE}" | tail -n1 | cut -d= -f2- | tr -d '"' | tr -d "'" | tr -d '\r' | tr -d '[:space:]' || true)"
    fi

    if [ -z "${tag}" ]; then
        local running_img=""
        running_img="$(docker ps --filter "label=com.docker.compose.project=${COMPOSE_PROJECT_NAME}" --filter 'label=com.docker.compose.service=backend' --format '{{.Image}}' 2>/dev/null | head -n1 || true)"
        case "${running_img}" in
            *:*) tag="${running_img##*:}" ;;
        esac
    fi

    if [ -z "${tag}" ] && [ -n "${active_file}" ] && [ -f "${active_file}" ]; then
        local cid=""
        cid="$(compose_with_file "${active_file}" ps -q backend 2>/dev/null | head -n1 || true)"
        if [ -n "${cid}" ]; then
            local img=""
            img="$(docker inspect --format '{{.Config.Image}}' "${cid}" 2>/dev/null || true)"
            case "${img}" in
                *:*) tag="${img##*:}" ;;
            esac
        fi
    fi

    if [ -z "${tag}" ] && [ -f "${CUR_TAG_FILE}" ]; then
        tag="$(head -n1 "${CUR_TAG_FILE}" | tr -d '[:space:]' || true)"
    fi

    printf '%s' "${tag}"
}

build_compose_env_file() {
    local target_file="$1"
    local target_tag="$2"
    if [ -f "${ENV_FILE}" ]; then
        grep -Ev '^(IMAGE_TAG|ECR_REGISTRY)=' "${ENV_FILE}" > "${target_file}" || true
    else
        : > "${target_file}"
    fi
    {
        echo "ECR_REGISTRY=${ECR_REGISTRY}"
        echo "IMAGE_TAG=${target_tag}"
    } >> "${target_file}"
}

write_compose_env() {
    local target_tag="$1"
    local tmp_env
    tmp_env="$(mktemp "${DEPLOY_DIR}/.env.tmp.XXXXXX")"
    build_compose_env_file "${tmp_env}" "${target_tag}"
    chmod 600 "${tmp_env}"
    mv "${tmp_env}" "${ENV_FILE}"
}

wait_for_container_health() {
    local compose_file="$1"
    local service="$2"
    local timeout_seconds="${3:-90}"
    local elapsed=0
    local step=3

    while [ "${elapsed}" -lt "${timeout_seconds}" ]; do
        local cid=""
        cid="$(compose_with_file "${compose_file}" ps -q "${service}" 2>/dev/null | head -n1 || true)"
        if [ -n "${cid}" ]; then
            local status_pair=""
            status_pair="$(docker inspect --format '{{.State.Status}}:{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}' "${cid}" 2>/dev/null || true)"
            case "${status_pair}" in
                running:healthy)
                    echo "Service '${service}' is running and healthy."
                    return 0
                    ;;
                exited:*|dead:*|*:unhealthy)
                    echo "ERROR: Service '${service}' entered failure state (${status_pair})." >&2
                    compose_with_file "${compose_file}" logs --tail=50 "${service}" || true
                    return 1
                    ;;
            esac
        fi
        sleep "${step}"
        elapsed=$((elapsed + step))
    done

    echo "ERROR: Timed out after ${timeout_seconds}s waiting for '${service}' health." >&2
    compose_with_file "${compose_file}" logs --tail=50 "${service}" || true
    return 1
}

check_http_endpoint() {
    local url="$1"
    local expected_code="$2"
    local expected_substring="${3:-}"
    local max_time="${4:-15}"
    local body_file
    body_file="$(mktemp "${DEPLOY_DIR}/.http-check.XXXXXX")"

    local code=""
    if ! code="$(curl -sS --max-time "${max_time}" -o "${body_file}" -w '%{http_code}' "${url}")"; then
        rm -f "${body_file}"
        return 1
    fi

    if [ "${code}" != "${expected_code}" ]; then
        echo "ERROR: ${url} returned HTTP ${code} (expected ${expected_code})." >&2
        rm -f "${body_file}"
        return 1
    fi

    if [ -n "${expected_substring}" ] && ! grep -qF "${expected_substring}" "${body_file}"; then
        echo "ERROR: ${url} response did not contain expected marker '${expected_substring}'." >&2
        rm -f "${body_file}"
        return 1
    fi

    rm -f "${body_file}"
    return 0
}

verify_endpoints() {
    echo "=== Verifying Local Frontend & Backend Proxy (127.0.0.1:3000) ==="
    check_http_endpoint "http://127.0.0.1:3000/nginx-health" "200" "ok" 10
    check_http_endpoint "http://127.0.0.1:3000/" "200" "TeamPulse" 10
    check_http_endpoint "http://127.0.0.1:3000/health" "200" '"status":"ok"' 10
    check_http_endpoint "http://127.0.0.1:3000/api/v1/auth/me" "401" "Authentication required." 10
    echo "Local Nginx + FastAPI proxy checks passed."

    echo "=== Verifying Public HTTPS Endpoint (${PUBLIC_URL}) ==="
    local ok="false"
    for attempt in 1 2 3 4 5 6; do
        if check_http_endpoint "${PUBLIC_URL}/" "200" "TeamPulse" 15 && \
           check_http_endpoint "${PUBLIC_URL}/api/v1/auth/me" "401" "Authentication required." 15; then
            ok="true"
            break
        fi
        echo "Waiting for public HTTPS verification (attempt ${attempt}/6)..."
        sleep 5
    done

    if [ "${ok}" != "true" ]; then
        echo "ERROR: Public HTTPS verification failed at ${PUBLIC_URL}." >&2
        return 1
    fi
    echo "Public HTTPS endpoint verified (strict TLS, SPA + backend API routing): ${PUBLIC_URL}"
}

rollback_deployment() {
    if [ "${ROLLBACK_ARMED}" != "true" ]; then
        return 0
    fi
    set +e
    echo "==================================================================" >&2
    echo "DEPLOYMENT FAILED — INITIATING AUTOMATIC ROLLBACK" >&2
    echo "==================================================================" >&2

    local rollback_compose="${PREVIOUS_COMPOSE_FILE}"

    if [ "${IS_FIRST_AUTOMATED_DEPLOY}" = "true" ]; then
        rm -f "${PROD_COMPOSE_FILE}"
        echo "First automated deployment failed; keeping original Compose file active: ${rollback_compose}" >&2
    elif [ -n "${COMPOSE_BACKUP}" ] && [ -f "${COMPOSE_BACKUP}" ]; then
        cp -p "${COMPOSE_BACKUP}" "${PROD_COMPOSE_FILE}"
        rollback_compose="${PROD_COMPOSE_FILE}"
        echo "Restored previous ${PROD_COMPOSE_FILE}." >&2
    fi

    if [ "${HAD_ENV_FILE}" = "true" ] && [ -n "${ENV_BACKUP}" ] && [ -f "${ENV_BACKUP}" ]; then
        cp -p "${ENV_BACKUP}" "${ENV_FILE}"
        echo "Restored previous ${ENV_FILE}." >&2
    elif [ -n "${PREVIOUS_IMAGE_TAG}" ]; then
        write_compose_env "${PREVIOUS_IMAGE_TAG}"
        echo "Restored IMAGE_TAG=${PREVIOUS_IMAGE_TAG} in ${ENV_FILE}." >&2
    else
        echo "CRITICAL: No previous IMAGE_TAG or .env backup available for rollback." >&2
        return 1
    fi

    if [ -n "${PREVIOUS_IMAGE_TAG}" ]; then
        docker pull "${ECR_REGISTRY}/teampulse-backend:${PREVIOUS_IMAGE_TAG}" >/dev/null 2>&1 || true
        docker pull "${ECR_REGISTRY}/teampulse-frontend:${PREVIOUS_IMAGE_TAG}" >/dev/null 2>&1 || true
    fi

    if [ -n "${rollback_compose}" ] && [ -f "${rollback_compose}" ]; then
        compose_with_file "${rollback_compose}" up -d --remove-orphans
        if wait_for_container_health "${rollback_compose}" backend 90 && \
           wait_for_container_health "${rollback_compose}" frontend 60 && \
           check_http_endpoint "http://127.0.0.1:3000/nginx-health" "200" "ok" 10 && \
           check_http_endpoint "http://127.0.0.1:3000/api/v1/auth/me" "401" "Authentication required." 10 && \
           check_http_endpoint "${PUBLIC_URL}/api/v1/auth/me" "401" "Authentication required." 15; then
            echo "ROLLBACK SUCCEEDED: previous deployment (${PREVIOUS_IMAGE_TAG:-from backup}) is running and healthy." >&2
            echo "Note: image rollback restores application containers only and does not revert DynamoDB writes." >&2
        else
            echo "CRITICAL: Automatic rollback ran, but health/HTTPS verification failed. Manual recovery on EC2 is required." >&2
        fi
    else
        echo "CRITICAL: Rollback Compose file missing (${rollback_compose}); manual recovery on EC2 is required." >&2
    fi
}

# 3. Inspect active EC2 deployment before modifying anything
detect_active_compose_file
PREVIOUS_IMAGE_TAG="$(read_previous_tag "${PREVIOUS_COMPOSE_FILE}")"

echo "=== Current EC2 Production State ==="
echo "Compose project         : ${COMPOSE_PROJECT_NAME}"
echo "Active Compose file     : ${PREVIOUS_COMPOSE_FILE}"
echo "First automated deploy  : ${IS_FIRST_AUTOMATED_DEPLOY}"
echo "Previous deployed tag   : ${PREVIOUS_IMAGE_TAG:-<none>}"
echo "Target immutable tag    : ${IMAGE_TAG}"

if docker volume inspect "${EXPECTED_VOLUME_NAME}" >/dev/null 2>&1; then
    echo "Persistent volume       : ${EXPECTED_VOLUME_NAME} (present, will be preserved)"
else
    echo "WARNING: Expected volume ${EXPECTED_VOLUME_NAME} does not exist yet; Compose will initialize it under ${COMPOSE_PROJECT_NAME}."
fi

if [ -f "${ENV_FILE}" ]; then
    HAD_ENV_FILE="true"
    ENV_BACKUP="$(mktemp "${DEPLOY_DIR}/.env.bak.XXXXXX")"
    cp -p "${ENV_FILE}" "${ENV_BACKUP}"
fi
COMPOSE_BACKUP="$(mktemp "${DEPLOY_DIR}/.compose.bak.XXXXXX")"
cp -p "${PREVIOUS_COMPOSE_FILE}" "${COMPOSE_BACKUP}"

# 4. Authenticate to ECR using EC2 IAM Instance Profile (TeamPulseEC2Role)
unset AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY AWS_SESSION_TOKEN \
      AWS_PROFILE AWS_DEFAULT_PROFILE AWS_ROLE_ARN AWS_WEB_IDENTITY_TOKEN_FILE \
      AWS_SHARED_CREDENTIALS_FILE AWS_CONFIG_FILE AWS_EC2_METADATA_DISABLED
export AWS_DEFAULT_REGION="${AWS_REGION}"

echo "=== Verifying EC2 IAM Role Identity ==="
CALLER_JSON="$(aws sts get-caller-identity --output json)"
CALLER_ACCOUNT="$(printf '%s' "${CALLER_JSON}" | python3 -c 'import json,sys; print(json.load(sys.stdin)["Account"])')"
CALLER_ARN="$(printf '%s' "${CALLER_JSON}" | python3 -c 'import json,sys; print(json.load(sys.stdin)["Arn"])')"
echo "Authenticated Account   : ${CALLER_ACCOUNT}"
echo "Authenticated ARN       : ${CALLER_ARN}"

if [ "${CALLER_ACCOUNT}" != "${AWS_ACCOUNT_ID}" ]; then
    echo "ERROR: Expected AWS Account ${AWS_ACCOUNT_ID}, got ${CALLER_ACCOUNT}." >&2
    exit 1
fi
case "${CALLER_ARN}" in
    *"${EXPECTED_ROLE}"*) ;;
    *)
        echo "ERROR: Expected EC2 IAM role ${EXPECTED_ROLE}, got ${CALLER_ARN}." >&2
        exit 1
        ;;
esac

export DOCKER_CONFIG="${TMP_DOCKER_CFG}"
aws ecr get-login-password --region "${AWS_REGION}" \
    | docker login --username AWS --password-stdin "${ECR_REGISTRY}"

# 5. Pull both immutable images BEFORE changing Compose files, .env, or running containers
BACKEND_IMAGE="${ECR_REGISTRY}/teampulse-backend:${IMAGE_TAG}"
FRONTEND_IMAGE="${ECR_REGISTRY}/teampulse-frontend:${IMAGE_TAG}"
echo "=== Pulling Verified Immutable ECR Images ==="
docker pull "${BACKEND_IMAGE}"
docker pull "${FRONTEND_IMAGE}"

# 6. Validate candidate compose.prod.yaml BEFORE mutating production files
CANDIDATE_COMPOSE="$(mktemp "${DEPLOY_DIR}/.compose.prod.candidate.XXXXXX.yaml")"
if [ -n "${STAGED_COMPOSE}" ]; then
    test -f "${STAGED_COMPOSE}" || { echo "ERROR: Staged compose file not found: ${STAGED_COMPOSE}" >&2; exit 1; }
    cp "${STAGED_COMPOSE}" "${CANDIDATE_COMPOSE}"
elif [ -f "${PROD_COMPOSE_FILE}" ]; then
    cp "${PROD_COMPOSE_FILE}" "${CANDIDATE_COMPOSE}"
else
    echo "ERROR: No compose.prod.yaml provided or present in ${DEPLOY_DIR}." >&2
    exit 1
fi

CANDIDATE_ENV="$(mktemp "${DEPLOY_DIR}/.env.candidate.XXXXXX")"
build_compose_env_file "${CANDIDATE_ENV}" "${IMAGE_TAG}"

echo "=== Validating New Compose Configuration ==="
docker compose -p "${COMPOSE_PROJECT_NAME}" --project-directory "${DEPLOY_DIR}" --env-file "${CANDIDATE_ENV}" -f "${CANDIDATE_COMPOSE}" config >/dev/null

# 7. Arm rollback and apply validated compose.prod.yaml + Compose .env IMAGE_TAG
ROLLBACK_ARMED="true"
trap 'rc=$?; if [ "$rc" -ne 0 ]; then rollback_deployment; fi; cleanup_temp; exit "$rc"' EXIT

install -m 0644 "${CANDIDATE_COMPOSE}" "${PROD_COMPOSE_FILE}"
echo "=== Updating Compose .env IMAGE_TAG (preserving .env.production and original compose.yaml) ==="
write_compose_env "${IMAGE_TAG}"

ENV_PROD_HASH_AFTER="$(sha256sum "${DEPLOY_DIR}/.env.production" | awk '{print $1}')"
if [ "${ENV_PROD_HASH_BEFORE}" != "${ENV_PROD_HASH_AFTER}" ]; then
    echo "CRITICAL: Unexpected modification detected in .env.production!" >&2
    exit 1
fi

# 8. Recreate containers under 'teampulse-production' and wait for health
echo "=== Recreating Production Containers (${COMPOSE_PROJECT_NAME}) ==="
compose_with_file "${PROD_COMPOSE_FILE}" up -d --remove-orphans
wait_for_container_health "${PROD_COMPOSE_FILE}" backend 90
wait_for_container_health "${PROD_COMPOSE_FILE}" frontend 60

# 9. Verify local proxy and public HTTPS endpoints
verify_endpoints

# 10. Success — disarm rollback and record previous/current immutable tags
ROLLBACK_ARMED="false"
if [ -n "${PREVIOUS_IMAGE_TAG}" ] && [ "${PREVIOUS_IMAGE_TAG}" != "${IMAGE_TAG}" ]; then
    printf '%s\n' "${PREVIOUS_IMAGE_TAG}" > "${PREV_TAG_FILE}"
fi
printf '%s\n' "${IMAGE_TAG}" > "${CUR_TAG_FILE}"

echo "=== EC2 Production Deployment Succeeded ==="
echo "Project      : ${COMPOSE_PROJECT_NAME}"
echo "Active Tag   : ${IMAGE_TAG}"
echo "Previous Tag : ${PREVIOUS_IMAGE_TAG:-<none>}"
echo "Public URL   : ${PUBLIC_URL}"
