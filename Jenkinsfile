pipeline {
    agent any

    parameters {
        booleanParam(
            name: 'PUBLISH_TO_ECR',
            defaultValue: false,
            description: 'Publish verified backend & frontend images to Amazon ECR (disabled by default; permitted only on trusted main builds, never PRs).'
        )
        booleanParam(
            name: 'DEPLOY_TO_EC2',
            defaultValue: false,
            description: 'Deploy verified immutable ECR images to production EC2 (disabled by default; requires PUBLISH_TO_ECR=true on trusted main builds).'
        )
    }

    options {
        disableConcurrentBuilds()
        timeout(time: 45, unit: 'MINUTES')
        buildDiscarder(logRotator(numToKeepStr: '15', artifactNumToKeepStr: '10'))
        timestamps()
    }

    environment {
        AWS_REGION             = 'ap-southeast-2'
        AWS_ACCOUNT_ID         = '075521919275'
        EXPECTED_IAM_ROLE      = 'TeamPulseJenkinsECRRole'
        ECR_REGISTRY           = '075521919275.dkr.ecr.ap-southeast-2.amazonaws.com'
        BACKEND_ECR_REPO       = 'teampulse-backend'
        FRONTEND_ECR_REPO      = 'teampulse-frontend'
        TRIVY_IMAGE            = 'aquasec/trivy:0.77.0'
        TRIVY_CACHE_VOLUME     = 'teampulse-trivy-db-cache'
        PYTHON_CI_IMAGE        = 'python:3.12-slim'
        NODE_CI_IMAGE          = 'node:22-alpine'
        PYTHONDONTWRITEBYTECODE = '1'
        PYTHONUNBUFFERED       = '1'
        EC2_HOST               = '54.252.71.213'
        EC2_USER               = 'ubuntu'
        EC2_SSH_CRED_ID        = 'teampulse-ec2-ssh'
        EC2_DEPLOY_DIR         = '/home/ubuntu/teampulse-production'
        EXPECTED_EC2_ROLE      = 'TeamPulseEC2Role'
        PUBLIC_HTTPS_URL       = 'https://teampulse.duckdns.org'
    }

    stages {
        stage('1. Checkout GitHub Source') {
            steps {
                checkout scm
                script {
                    env.GIT_COMMIT_SHA = sh(script: 'git rev-parse HEAD', returnStdout: true).trim()
                    env.GIT_SHORT_SHA  = sh(script: 'git rev-parse --short=8 HEAD', returnStdout: true).trim()
                    env.IMAGE_TAG      = "build-${env.BUILD_NUMBER}-${env.GIT_SHORT_SHA}"
                    env.CI_BACKEND_IMAGE  = "${env.ECR_REGISTRY}/${env.BACKEND_ECR_REPO}:${env.IMAGE_TAG}"
                    env.CI_FRONTEND_IMAGE = "${env.ECR_REGISTRY}/${env.FRONTEND_ECR_REPO}:${env.IMAGE_TAG}"
                    env.RESOLVED_BRANCH   = env.BRANCH_NAME ?: env.GIT_BRANCH ?: sh(
                        script: 'git rev-parse --abbrev-ref HEAD',
                        returnStdout: true
                    ).trim()
                }
                sh '''#!/usr/bin/env bash
                    set -euo pipefail
                    echo "=== Build Metadata ==="
                    echo "Build Number   : ${BUILD_NUMBER}"
                    echo "Branch         : ${RESOLVED_BRANCH}"
                    echo "Commit SHA     : ${GIT_COMMIT_SHA}"
                    echo "Immutable Tag  : ${IMAGE_TAG}"
                    echo "Publish to ECR : ${PUBLISH_TO_ECR}"
                    echo "Deploy to EC2  : ${DEPLOY_TO_EC2}"
                '''
            }
        }

        stage('2. Environment & Project Structure Verification') {
            steps {
                sh '''#!/usr/bin/env bash
                    set -euo pipefail
                    rm -rf reports .ci-tmp
                    mkdir -p reports .ci-tmp

                    echo "=== Verifying Host CI Dependencies ==="
                    docker --version
                    docker info >/dev/null
                    aws --version

                    echo "=== Verifying Repository Structure ==="
                    for required_file in \
                        backend/Dockerfile \
                        backend/.dockerignore \
                        backend/pyproject.toml \
                        backend/requirements.txt \
                        backend/requirements.prod.txt \
                        frontend/Dockerfile \
                        frontend/.dockerignore \
                        frontend/nginx.conf \
                        frontend/package.json \
                        frontend/package-lock.json \
                        compose.prod.yaml \
                        scripts/deploy_ec2.sh
                    do
                        test -f "${required_file}" || { echo "ERROR: Missing required file ${required_file}"; exit 1; }
                    done

                    echo "=== Verifying No Secrets Committed in Checkout ==="
                    for forbidden in .env .env.docker .env.docker-test backend/.env frontend/.env credentials.json; do
                        if [ -e "${forbidden}" ]; then
                            echo "ERROR: Forbidden secret/environment file present in SCM workspace: ${forbidden}"
                            exit 1
                        fi
                    done
                    if find . -maxdepth 3 \\( -name '*.pem' -o -name '*.key' -o -name '*.p12' \\) -print -quit | grep -q .; then
                        echo "ERROR: Forbidden private key/certificate file detected in checkout."
                        exit 1
                    fi
                '''
            }
        }

        stage('3. Backend Dependencies, Audit & Automated Tests') {
            steps {
                sh '''#!/usr/bin/env bash
                    set -euo pipefail
                    echo "=== Running Offline Backend Checks in ${PYTHON_CI_IMAGE} ==="
                    docker run --rm \
                        --user "$(id -u):$(id -g)" \
                        -e HOME=/tmp \
                        -e PYTHONDONTWRITEBYTECODE=1 \
                        -e PYTHONUNBUFFERED=1 \
                        -v "${WORKSPACE}:/workspace" \
                        "${PYTHON_CI_IMAGE}" \
                        bash -c '
                            set -euo pipefail
                            python -m venv /tmp/ci-venv
                            /tmp/ci-venv/bin/pip install --no-cache-dir --upgrade pip
                            /tmp/ci-venv/bin/pip install --no-cache-dir -r /workspace/backend/requirements.txt
                            /tmp/ci-venv/bin/pip check
                            /tmp/ci-venv/bin/pip-audit -r /workspace/backend/requirements.prod.txt
                            cd /workspace/backend
                            unset RUN_LIVE_DYNAMODB_TESTS RUN_LIVE_GEMINI_SMOKE RUN_DOCKER_E2E \
                                  GOOGLE_API_KEY AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY AWS_SESSION_TOKEN AWS_PROFILE
                            /tmp/ci-venv/bin/pytest -v \
                                -o cache_dir=/tmp/pytest_cache \
                                --junitxml=/workspace/reports/backend-junit.xml
                        '
                '''
            }
        }

        stage('4. Frontend Dependencies, Tests & Production Build') {
            steps {
                sh '''#!/usr/bin/env bash
                    set -euo pipefail
                    echo "=== Running Offline Frontend Tests & Build Verification in ${NODE_CI_IMAGE} ==="
                    docker run --rm \
                        --user "$(id -u):$(id -g)" \
                        -e HOME=/tmp \
                        -v "${WORKSPACE}:/workspace" \
                        "${NODE_CI_IMAGE}" \
                        sh -c '
                            set -eu
                            mkdir -p /tmp/fe-work
                            cp -a /workspace/frontend/. /tmp/fe-work/
                            rm -rf /tmp/fe-work/node_modules /tmp/fe-work/dist
                            cd /tmp/fe-work
                            npm ci --cache /tmp/npm-cache
                            npm test -- --reporter=default --reporter=junit --outputFile=/workspace/reports/frontend-junit.xml
                            VITE_API_BASE_URL=/ npm run build
                            test -f /tmp/fe-work/dist/index.html
                            ls -la /tmp/fe-work/dist/assets
                        '
                '''
            }
        }

        stage('5. Build Docker Images & Runtime Smoke Check') {
            steps {
                sh '''#!/usr/bin/env bash
                    set -euo pipefail
                    echo "=== Building Production Docker Images ==="
                    docker build --pull \
                        --label "org.opencontainers.image.revision=${GIT_COMMIT_SHA}" \
                        --label "org.opencontainers.image.version=${IMAGE_TAG}" \
                        -t "${CI_BACKEND_IMAGE}" \
                        ./backend

                    docker build --pull \
                        --build-arg VITE_API_BASE_URL=/ \
                        --label "org.opencontainers.image.revision=${GIT_COMMIT_SHA}" \
                        --label "org.opencontainers.image.version=${IMAGE_TAG}" \
                        -t "${CI_FRONTEND_IMAGE}" \
                        ./frontend

                    echo "=== Offline Container Smoke Checks ==="
                    docker run --rm --entrypoint "" "${CI_BACKEND_IMAGE}" sh -c '
                        set -eu
                        test "$(id -un)" = "teampulse"
                        python -c "import fastapi, uvicorn, pydantic, boto3, awscrt, jwt, pwdlib, google.adk, google.genai, httpx"
                        echo "BACKEND_IMAGE_SMOKE_OK"
                    '
                    
                    docker run --rm --entrypoint "" "${CI_FRONTEND_IMAGE}" sh -c '
                        set -eu
                        test "$(id -un)" = "nginx"
                        nginx -t
                        test -f /usr/share/nginx/html/index.html
                        echo "FRONTEND_IMAGE_SMOKE_OK"
                    '
                '''
            }
        }

        stage('6. Container Vulnerability Scan & Security Gate') {
            steps {
                sh '''#!/usr/bin/env bash
                    set -euo pipefail
                    echo "=== Scanning Built Images with Pinned ${TRIVY_IMAGE} ==="
                    docker pull "${TRIVY_IMAGE}" >/dev/null

                    # Pre-refresh Trivy DB into dedicated CI cache volume (does not touch running app volumes)
                    docker run --rm \
                        -v "${TRIVY_CACHE_VOLUME}:/root/.cache/" \
                        "${TRIVY_IMAGE}" image --download-db-only

                    echo "=== Full Vulnerability Visibility Audit (All Severities -> Archived Reports) ==="
                    docker run --rm \
                        -v /var/run/docker.sock:/var/run/docker.sock \
                        -v "${TRIVY_CACHE_VOLUME}:/root/.cache/" \
                        "${TRIVY_IMAGE}" image --skip-db-update --scanners vuln --severity CRITICAL,HIGH,MEDIUM,LOW --format json --quiet \
                        "${CI_BACKEND_IMAGE}" > reports/trivy-backend.json

                    docker run --rm \
                        -v /var/run/docker.sock:/var/run/docker.sock \
                        -v "${TRIVY_CACHE_VOLUME}:/root/.cache/" \
                        "${TRIVY_IMAGE}" image --skip-db-update --scanners vuln --severity CRITICAL,HIGH,MEDIUM,LOW --format json --quiet \
                        "${CI_FRONTEND_IMAGE}" > reports/trivy-frontend.json

                    docker run --rm \
                        -v /var/run/docker.sock:/var/run/docker.sock \
                        -v "${TRIVY_CACHE_VOLUME}:/root/.cache/" \
                        "${TRIVY_IMAGE}" image --skip-db-update --scanners vuln --severity CRITICAL,HIGH --format table --quiet \
                        "${CI_BACKEND_IMAGE}" > reports/trivy-backend-unfixed-summary.txt || true

                    docker run --rm \
                        -v /var/run/docker.sock:/var/run/docker.sock \
                        -v "${TRIVY_CACHE_VOLUME}:/root/.cache/" \
                        "${TRIVY_IMAGE}" image --skip-db-update --scanners vuln --severity CRITICAL,HIGH --format table --quiet \
                        "${CI_FRONTEND_IMAGE}" > reports/trivy-frontend-unfixed-summary.txt || true

                    cat reports/trivy-backend-unfixed-summary.txt
                    cat reports/trivy-frontend-unfixed-summary.txt

                    echo "=== Security Gate: Block Any Fixable CRITICAL/HIGH CVE or Embedded Secret ==="
                    docker run --rm \
                        -v /var/run/docker.sock:/var/run/docker.sock \
                        -v "${TRIVY_CACHE_VOLUME}:/root/.cache/" \
                        "${TRIVY_IMAGE}" image --skip-db-update --scanners vuln,secret --severity CRITICAL,HIGH --ignore-unfixed --exit-code 1 \
                        "${CI_BACKEND_IMAGE}"

                    docker run --rm \
                        -v /var/run/docker.sock:/var/run/docker.sock \
                        -v "${TRIVY_CACHE_VOLUME}:/root/.cache/" \
                        "${TRIVY_IMAGE}" image --skip-db-update --scanners vuln,secret --severity CRITICAL,HIGH --ignore-unfixed --exit-code 1 \
                        "${CI_FRONTEND_IMAGE}"
                '''
            }
        }

        stage('7. Publish & Verify Immutable ECR Images') {
            when {
                allOf {
                    expression { return params.PUBLISH_TO_ECR == true }
                    expression { return !env.CHANGE_ID }
                    expression {
                        def b = env.BRANCH_NAME ?: env.GIT_BRANCH ?: ''
                        return (b == 'main' || b == 'origin/main')
                    }
                }
            }
            steps {
                script {
                    if (env.CHANGE_ID) {
                        error("Security block: Pull Request / untrusted pipeline executions cannot publish to ECR.")
                    }
                }
                withCredentials([file(credentialsId: 'teampulse-aws-credentials', variable: 'TP_AWS_CREDS_FILE')]) {
                    sh '''#!/usr/bin/env bash
                        set -euo pipefail

                        # 1. Defense-in-depth trusted branch & commit check before loading AWS credentials
                        if [ -n "${CHANGE_ID:-}" ]; then
                            echo "ERROR: Untrusted PR context detected (CHANGE_ID=${CHANGE_ID})."
                            exit 1
                        fi
                        if ! git branch -r --contains "${GIT_COMMIT_SHA}" | grep -Eq '^[[:space:]]*origin/main$'; then
                            echo "ERROR: Commit ${GIT_COMMIT_SHA} is not on origin/main. Refusing ECR publish."
                            exit 1
                        fi

                        # 2. Clear any conflicting host/job AWS variables before binding Jenkins secret file
                        unset AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY AWS_SESSION_TOKEN \
                              AWS_PROFILE AWS_DEFAULT_PROFILE AWS_ROLE_ARN AWS_WEB_IDENTITY_TOKEN_FILE \
                              AWS_CONFIG_FILE AWS_SHARED_CREDENTIALS_FILE AWS_SDK_LOAD_CONFIG

                        export AWS_SHARED_CREDENTIALS_FILE="${TP_AWS_CREDS_FILE}"
                        export AWS_CONFIG_FILE="/dev/null"
                        export AWS_SDK_LOAD_CONFIG="0"
                        export AWS_EC2_METADATA_DISABLED="true"
                        export AWS_DEFAULT_REGION="${AWS_REGION}"

                        test -s "${AWS_SHARED_CREDENTIALS_FILE}" || {
                            echo "ERROR: Jenkins secret file teampulse-aws-credentials is missing or empty."
                            exit 1
                        }

                        # 3. Verify AWS Account ID and assumed IAM role (catches expired temporary credentials safely)
                        echo "=== Verifying AWS Caller Identity ==="
                        if ! CALLER_JSON="$(aws sts get-caller-identity --output json 2>&1)"; then
                            echo "ERROR: AWS STS authentication failed (temporary credentials in teampulse-aws-credentials may be expired)."
                            exit 1
                        fi

                        CALLER_ACCOUNT="$(printf '%s' "${CALLER_JSON}" | python3 -c 'import json,sys; print(json.load(sys.stdin)["Account"])')"
                        CALLER_ARN="$(printf '%s' "${CALLER_JSON}" | python3 -c 'import json,sys; print(json.load(sys.stdin)["Arn"])')"
                        echo "Authenticated Account : ${CALLER_ACCOUNT}"
                        echo "Authenticated ARN     : ${CALLER_ARN}"

                        if [ "${CALLER_ACCOUNT}" != "${AWS_ACCOUNT_ID}" ]; then
                            echo "ERROR: Expected AWS Account ${AWS_ACCOUNT_ID}, got ${CALLER_ACCOUNT}."
                            exit 1
                        fi
                        case "${CALLER_ARN}" in
                            *"${EXPECTED_IAM_ROLE}"*) ;;
                            *)
                                echo "ERROR: Expected IAM role ${EXPECTED_IAM_ROLE}, got ${CALLER_ARN}."
                                exit 1
                                ;;
                        esac

                        # 4. Pre-publish immutable tag collision check on BOTH repositories before pushing either
                        echo "=== Checking Immutable ECR Tag Availability (${IMAGE_TAG}) ==="
                        for repo in "${BACKEND_ECR_REPO}" "${FRONTEND_ECR_REPO}"; do
                            if aws ecr describe-images \
                                --region "${AWS_REGION}" \
                                --repository-name "${repo}" \
                                --image-ids "imageTag=${IMAGE_TAG}" >/dev/null 2>&1; then
                                echo "ERROR: Immutable tag ${IMAGE_TAG} already exists in ${repo}. Aborting before push to prevent partial release."
                                exit 1
                            fi
                        done

                        # 5. Isolated temporary Docker config so ECR auth tokens never persist on Jenkins host
                        TMP_DOCKER_CFG="$(mktemp -d "${WORKSPACE}/.ci-tmp/docker-auth.XXXXXX")"
                        chmod 700 "${TMP_DOCKER_CFG}"
                        export DOCKER_CONFIG="${TMP_DOCKER_CFG}"
                        cleanup_docker_auth() {
                            DOCKER_CONFIG="${TMP_DOCKER_CFG}" docker logout "${ECR_REGISTRY}" >/dev/null 2>&1 || true
                            rm -rf "${TMP_DOCKER_CFG}"
                        }
                        trap cleanup_docker_auth EXIT

                        aws ecr get-login-password --region "${AWS_REGION}" \
                            | docker login --username AWS --password-stdin "${ECR_REGISTRY}"

                        # 6. Push images & track state so any partial failure is explicitly surfaced & recorded
                        BACKEND_PUSHED=false
                        FRONTEND_PUSHED=false
                        BACKEND_DIGEST=""
                        FRONTEND_DIGEST=""
                        PUSH_RC=0

                        echo "=== Pushing Backend Image: ${CI_BACKEND_IMAGE} ==="
                        if docker push "${CI_BACKEND_IMAGE}"; then
                            BACKEND_PUSHED=true
                            BACKEND_DIGEST="$(aws ecr describe-images \
                                --region "${AWS_REGION}" \
                                --repository-name "${BACKEND_ECR_REPO}" \
                                --image-ids "imageTag=${IMAGE_TAG}" \
                                --query 'imageDetails[0].imageDigest' \
                                --output text)"
                        else
                            PUSH_RC=1
                        fi

                        if [ "${PUSH_RC}" -eq 0 ]; then
                            echo "=== Pushing Frontend Image: ${CI_FRONTEND_IMAGE} ==="
                            if docker push "${CI_FRONTEND_IMAGE}"; then
                                FRONTEND_PUSHED=true
                                FRONTEND_DIGEST="$(aws ecr describe-images \
                                    --region "${AWS_REGION}" \
                                    --repository-name "${FRONTEND_ECR_REPO}" \
                                    --image-ids "imageTag=${IMAGE_TAG}" \
                                    --query 'imageDetails[0].imageDigest' \
                                    --output text)"
                            else
                                PUSH_RC=1
                            fi
                        fi

                        cat > reports/ecr-publish-manifest.json <<EOF
{
  "image_tag": "${IMAGE_TAG}",
  "git_commit": "${GIT_COMMIT_SHA}",
  "region": "${AWS_REGION}",
  "registry": "${ECR_REGISTRY}",
  "backend": {
    "repository": "${BACKEND_ECR_REPO}",
    "pushed": ${BACKEND_PUSHED},
    "digest": "${BACKEND_DIGEST}"
  },
  "frontend": {
    "repository": "${FRONTEND_ECR_REPO}",
    "pushed": ${FRONTEND_PUSHED},
    "digest": "${FRONTEND_DIGEST}"
  },
  "partial_failure": $( [ "${BACKEND_PUSHED}" != "${FRONTEND_PUSHED}" ] && echo true || echo false )
}
EOF

                        if [ "${PUSH_RC}" -ne 0 ]; then
                            echo "=================================================================="
                            echo "ERROR: ECR publishing did not complete cleanly."
                            echo "Backend  (${BACKEND_ECR_REPO}:${IMAGE_TAG}) pushed=${BACKEND_PUSHED} digest=${BACKEND_DIGEST:-none}"
                            echo "Frontend (${FRONTEND_ECR_REPO}:${IMAGE_TAG}) pushed=${FRONTEND_PUSHED} digest=${FRONTEND_DIGEST:-none}"
                            if [ "${BACKEND_PUSHED}" = "true" ] && [ "${FRONTEND_PUSHED}" = "false" ]; then
                                echo "PARTIAL FAILURE: Backend was pushed under immutable tag ${IMAGE_TAG}, while Frontend failed."
                                echo "Do NOT deploy ${IMAGE_TAG}. Fix the failure cause and trigger a new build (new BUILD_NUMBER creates paired immutable tags)."
                            fi
                            echo "=================================================================="
                            exit 1
                        fi

                        # 7. Verify remote digests match local pushed RepoDigests
                        LOCAL_BE_DIGEST="$(docker inspect --format='{{range .RepoDigests}}{{println .}}{{end}}' "${CI_BACKEND_IMAGE}" | grep "^${ECR_REGISTRY}/${BACKEND_ECR_REPO}@" | head -n1 | awk -F@ '{print $2}')"
                        LOCAL_FE_DIGEST="$(docker inspect --format='{{range .RepoDigests}}{{println .}}{{end}}' "${CI_FRONTEND_IMAGE}" | grep "^${ECR_REGISTRY}/${FRONTEND_ECR_REPO}@" | head -n1 | awk -F@ '{print $2}')"
                        test -n "${BACKEND_DIGEST}" && test "${BACKEND_DIGEST}" = "${LOCAL_BE_DIGEST}" || {
                            echo "ERROR: Backend digest mismatch (local=${LOCAL_BE_DIGEST}, ecr=${BACKEND_DIGEST})."; exit 1;
                        }
                        test -n "${FRONTEND_DIGEST}" && test "${FRONTEND_DIGEST}" = "${LOCAL_FE_DIGEST}" || {
                            echo "ERROR: Frontend digest mismatch (local=${LOCAL_FE_DIGEST}, ecr=${FRONTEND_DIGEST})."; exit 1;
                        }

                        echo "=== Verified Immutable ECR Publish ==="
                        echo "Backend  : ${ECR_REGISTRY}/${BACKEND_ECR_REPO}:${IMAGE_TAG} (${BACKEND_DIGEST})"
                        echo "Frontend : ${ECR_REGISTRY}/${FRONTEND_ECR_REPO}:${IMAGE_TAG} (${FRONTEND_DIGEST})"
                    '''
                }
            }
        }

        stage('8. Deploy to EC2') {
            when {
                allOf {
                    expression { return params.PUBLISH_TO_ECR == true }
                    expression { return params.DEPLOY_TO_EC2 == true }
                    expression { return !env.CHANGE_ID }
                    expression {
                        def b = env.BRANCH_NAME ?: env.GIT_BRANCH ?: ''
                        return (b == 'main' || b == 'origin/main')
                    }
                }
            }
            steps {
                script {
                    if (env.CHANGE_ID) {
                        error("Security block: Pull Request / untrusted pipeline executions cannot deploy to EC2.")
                    }
                    if (!params.PUBLISH_TO_ECR) {
                        error("Security block: DEPLOY_TO_EC2 requires PUBLISH_TO_ECR=true so only verified immutable ECR images are deployed.")
                    }
                }
                sh '''#!/usr/bin/env bash
                    set -euo pipefail
                    test -f reports/ecr-publish-manifest.json || {
                        echo "ERROR: Missing reports/ecr-publish-manifest.json. Refusing EC2 deployment."
                        exit 1
                    }
                    python3 - "${IMAGE_TAG}" <<'PY'
import json, sys
expected_tag = sys.argv[1]
with open("reports/ecr-publish-manifest.json", "r", encoding="utf-8") as fh:
    manifest = json.load(fh)
assert manifest.get("image_tag") == expected_tag, f"Tag mismatch: {manifest.get('image_tag')} != {expected_tag}"
assert manifest.get("partial_failure") is False, "Refusing EC2 deploy after partial ECR publish."
assert manifest.get("backend", {}).get("pushed") is True and manifest["backend"].get("digest"), "Backend ECR push not verified."
assert manifest.get("frontend", {}).get("pushed") is True and manifest["frontend"].get("digest"), "Frontend ECR push not verified."
print(f"Verified paired ECR publish manifest for EC2 deploy: {expected_tag}")
PY
                '''
                sshagent(credentials: ['teampulse-ec2-ssh']) {
                    sh '''#!/usr/bin/env bash
                        set -euo pipefail

                        # Defense-in-depth trusted branch & PR check before opening SSH session
                        if [ -n "${CHANGE_ID:-}" ]; then
                            echo "ERROR: Untrusted PR context detected (CHANGE_ID=${CHANGE_ID})."
                            exit 1
                        fi
                        if ! git branch -r --contains "${GIT_COMMIT_SHA}" | grep -Eq '^[[:space:]]*origin/main$'; then
                            echo "ERROR: Commit ${GIT_COMMIT_SHA} is not on origin/main. Refusing EC2 deploy."
                            exit 1
                        fi

                        # Strict SSH host key verification (never disable StrictHostKeyChecking)
                        SSH_OPTS=(
                            -o BatchMode=yes
                            -o StrictHostKeyChecking=yes
                            -o ConnectTimeout=15
                            -o ServerAliveInterval=15
                            -o ServerAliveCountMax=3
                        )
                        REMOTE="${EC2_USER}@${EC2_HOST}"
                        STAGED_COMPOSE="/tmp/compose.prod.${IMAGE_TAG}.yaml"
                        STAGED_SCRIPT="/tmp/deploy_ec2.${IMAGE_TAG}.sh"

                        cleanup_remote_staging() {
                            ssh "${SSH_OPTS[@]}" "${REMOTE}" rm -f "${STAGED_COMPOSE}" "${STAGED_SCRIPT}" >/dev/null 2>&1 || true
                        }
                        trap cleanup_remote_staging EXIT

                        echo "=== Staging Deployment Files on ${EC2_HOST} ==="
                        scp "${SSH_OPTS[@]}" compose.prod.yaml "${REMOTE}:${STAGED_COMPOSE}"
                        scp "${SSH_OPTS[@]}" scripts/deploy_ec2.sh "${REMOTE}:${STAGED_SCRIPT}"

                        echo "=== Executing Production EC2 Deployment (${IMAGE_TAG}) ==="
                        ssh "${SSH_OPTS[@]}" "${REMOTE}" bash "${STAGED_SCRIPT}" \
                            --deploy-dir "${EC2_DEPLOY_DIR}" \
                            --compose-file "${STAGED_COMPOSE}" \
                            --image-tag "${IMAGE_TAG}" \
                            --ecr-registry "${ECR_REGISTRY}" \
                            --aws-region "${AWS_REGION}" \
                            --aws-account-id "${AWS_ACCOUNT_ID}" \
                            --expected-role "${EXPECTED_EC2_ROLE}" \
                            --public-url "${PUBLIC_HTTPS_URL}"
                    '''
                }
            }
        }
    }

    post {
        always {
            junit allowEmptyResults: true, testResults: 'reports/*-junit.xml'
            archiveArtifacts artifacts: 'reports/**', allowEmptyArchive: true, fingerprint: true
            sh '''
                set +e
                # Remove ONLY build-specific CI image tags & temp directories.
                # NEVER prune or remove running app containers, :1.0/:1.1 images, or app volumes.
                if [ -n "${CI_BACKEND_IMAGE:-}" ]; then
                    docker rmi "${CI_BACKEND_IMAGE}" >/dev/null 2>&1 || true
                fi
                if [ -n "${CI_FRONTEND_IMAGE:-}" ]; then
                    docker rmi "${CI_FRONTEND_IMAGE}" >/dev/null 2>&1 || true
                fi
                rm -rf .ci-tmp
            '''
        }
    }
}
