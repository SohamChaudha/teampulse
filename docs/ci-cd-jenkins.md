# TeamPulse Jenkins CI/CD Pipeline Guide

This guide documents the production-oriented **Declarative Pipeline** defined in [`Jenkinsfile`](../Jenkinsfile) for building, testing, scanning, publishing immutable TeamPulse Docker images to **Amazon ECR** (`ap-southeast-2`, AWS Account `075521919275`), and optionally deploying to production **AWS EC2** (`54.252.71.213`, `https://teampulse.duckdns.org`).

---

## 1. Pipeline Overview & Stages

| Stage | Purpose | Execution Environment |
|---|---|---|
| **1. Checkout GitHub Source** | Checks out `main` via SCM and computes `GIT_COMMIT_SHA`, 8-char `GIT_SHORT_SHA`, and unique `IMAGE_TAG = build-<BUILD_NUMBER>-<GIT_SHORT_SHA>`. | Jenkins workspace |
| **2. Environment & Structure Verification** | Verifies Docker daemon, `aws` CLI, required Dockerfiles/manifests, and fails if `.env*`, `*.pem`, `*.key`, or `credentials.json` files exist in checkout. | Jenkins workspace |
| **3. Backend Dependencies, Audit & Automated Tests** | Installs `backend/requirements.txt`, runs `pip check`, `pip-audit -r backend/requirements.prod.txt`, and executes offline `pytest` -> `reports/backend-junit.xml` (no DynamoDB/Gemini secrets). | Ephemeral `python:3.12-slim` container (`--user uid:gid`) |
| **4. Frontend Dependencies, Tests & Production Build** | Runs `npm ci`, Vitest suite -> `reports/frontend-junit.xml`, and `VITE_API_BASE_URL=/ npm run build` inside an isolated container copy. | Ephemeral `node:22-alpine` container (`--user uid:gid`) |
| **5. Build Docker Images & Runtime Smoke Check** | Builds backend and frontend images tagged strictly with `build-<BUILD_NUMBER>-<GIT_SHORT_SHA>`, verifies non-root users (`teampulse` / `nginx`), Python imports, and `nginx -t`. | Docker Engine |
| **6. Container Vulnerability Scan & Security Gate** | Uses pinned `aquasec/trivy:0.77.0` with `teampulse-trivy-db-cache`: archives full JSON/table audit reports and fails the build on any **fixable `CRITICAL` or `HIGH` CVE or embedded secret**. | Containerized Trivy |
| **7. Publish & Verify Immutable ECR Images** | Runs **only** when `PUBLISH_TO_ECR=true`, `CHANGE_ID` is empty, and branch is `main`/`origin/main`. Validates AWS account & `TeamPulseJenkinsECRRole`, checks tag non-existence on both repos, pushes via isolated `DOCKER_CONFIG`, verifies digests, and writes `reports/ecr-publish-manifest.json`. | Trusted `main` + `withCredentials` |
| **8. Deploy to EC2** | Runs **only** when both `PUBLISH_TO_ECR=true` and `DEPLOY_TO_EC2=true` on trusted `main`, after verifying `reports/ecr-publish-manifest.json`. Uses Jenkins `sshagent` (`teampulse-ec2-ssh`) with strict host key checking to stage [`compose.prod.yaml`](../compose.prod.yaml) and run [`scripts/deploy_ec2.sh`](../scripts/deploy_ec2.sh) on EC2. | EC2 `54.252.71.213` via SSH |

### Build Controls
- **`PUBLISH_TO_ECR` boolean parameter:** Disabled (`false`) by default so routine commits, verification builds, and manual test runs never push images to ECR unless explicitly enabled.
- **`DEPLOY_TO_EC2` boolean parameter:** Disabled (`false`) by default and requires `PUBLISH_TO_ECR=true` so only verified immutable ECR images from trusted `main` builds can deploy to EC2.
- **`disableConcurrentBuilds()` & `timeout(time: 45, unit: 'MINUTES')`:** Prevents concurrent workspace/push races and provides enough time for cold initial base pulls and Trivy DB downloads.

---

## 2. Security Architecture & Credential Management

### Scoped AWS Credential Binding
- The Jenkins Secret file `teampulse-aws-credentials` is bound **only** inside Stage 7 (`withCredentials([file(...)])`).
- Before reading the secret file, the stage explicitly runs:
  ```bash
  unset AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY AWS_SESSION_TOKEN \
        AWS_PROFILE AWS_DEFAULT_PROFILE AWS_ROLE_ARN AWS_WEB_IDENTITY_TOKEN_FILE \
        AWS_CONFIG_FILE AWS_SHARED_CREDENTIALS_FILE AWS_SDK_LOAD_CONFIG
  ```
  and forces `AWS_CONFIG_FILE=/dev/null`, `AWS_SDK_LOAD_CONFIG=0`, and `AWS_EC2_METADATA_DISABLED=true` so ambient host or `~/.aws` profiles cannot override Jenkins credentials.
- `aws sts get-caller-identity` verifies `Account == 075521919275` and `Arn` contains `TeamPulseJenkinsECRRole` before ECR authentication or pushing. If temporary credentials have expired, the stage fails cleanly with an explicit rotation message.
- ECR `docker login` credentials are stored in a per-build `mktemp -d` directory (`DOCKER_CONFIG`) with `chmod 700` and cleaned via `trap cleanup_docker_auth EXIT` + `docker logout`.

### Preventing Untrusted Pipeline Definitions from Accessing AWS Credentials
Because `Jenkinsfile` lives in a public GitHub repository (`https://github.com/SohamChaudha/teampulse.git`), external contributors must **never** be able to trigger builds with a modified `Jenkinsfile` that binds `teampulse-aws-credentials`:
1. In the pipeline itself, Stage 7 enforces both `when` (`PUBLISH_TO_ECR == true`, `!env.CHANGE_ID`, `main`/`origin/main`) and a shell verification (`git branch -r --contains HEAD` on `origin/main`).
2. **Mandatory Jenkins Controller Configuration:** Configure TeamPulse as a **Pipeline** job (`Pipeline script from SCM`) pinned exclusively to `https://github.com/SohamChaudha/teampulse.git` and `*/main` (do **not** configure unauthenticated PR discovery / forked PR builds sharing `teampulse-aws-credentials`). If you later adopt Multibranch Pipeline, move `teampulse-aws-credentials` into a trusted `main`-only folder/branch scope or enable untrusted PR build restrictions without credential access.

---

## 3. Immutable Tagging & Partial Failure Handling

- Both `teampulse-backend` and `teampulse-frontend` ECR repositories enforce **immutable tags**. The pipeline never pushes `latest` or overwrites existing tags.
- Every build uses `build-${BUILD_NUMBER}-${GIT_SHORT_SHA}`.
- Before pushing either image, Stage 7 queries `aws ecr describe-images` on **both** repositories to ensure `${IMAGE_TAG}` does not already exist.
- If `teampulse-backend` pushes successfully and `teampulse-frontend` fails mid-run, Stage 7 records exact per-repository status and digests in `reports/ecr-publish-manifest.json`, logs a `[PARTIAL FAILURE]` banner instructing operators **not** to deploy that half-published tag, and exits `1`. Re-running the pipeline automatically issues a fresh `BUILD_NUMBER` paired tag across both repositories without deleting immutable audit history.

---

## 4. Vulnerability Scanning Policy (Trivy `0.77.0`)

- Pinned scanner: `aquasec/trivy:0.77.0` (verified compatible with Alpine `3.24.4`, Debian `13.8`, and Docker `29.8.1`).
- Blocking gate (`--exit-code 1`): blocks any **fixable** `CRITICAL` or `HIGH` OS/language vulnerability or embedded secret (`--scanners vuln,secret --ignore-unfixed`).
- Non-blocking full audit: writes full `CRITICAL,HIGH,MEDIUM,LOW` JSON reports and `CRITICAL,HIGH` unfixed summary tables to `reports/` (archived on every build).
- **No silent exceptions:** No `.trivyignore` file is included. Upstream unfixed OS findings remain visible in archived reports until Debian/Alpine publish fixes or an explicit, time-boxed exception is approved.

---

## 5. Manual Jenkins Setup & Safe Cleanup

### Required Jenkins Plugins & Tools
- Pipeline / Declarative Pipeline plugins, Git plugin, JUnit plugin (`junit`), Credentials Binding plugin (`withCredentials`), SSH Agent plugin (`sshagent`), Timestamper (`timestamps()`).
- Verify `jenkins` user (`uid=113`) remains in the `docker` group (`973`) and `aws` CLI (`/usr/local/bin/aws`) is on `$PATH`.
- Pre-populate EC2 host key `54.252.71.213` into `/var/lib/jenkins/.ssh/known_hosts` and configure Jenkins SSH Username with private key credential `teampulse-ec2-ssh` (username `ubuntu`). Strict host key verification (`StrictHostKeyChecking=yes`) is enforced.

### Local vs. Production Compose Environments

| Aspect | Local Development (`compose.yaml`) | EC2 Production (`compose.prod.yaml`) |
|---|---|---|
| **Compose Project Name** | `teampulse` | `teampulse-production` |
| **Persistent Volume** | `teampulse_backend-data` | `teampulse-production_backend-data` |
| **Runtime Env File** | `.env.docker` + exported host STS creds | `.env.production` + EC2 IAM role (`TeamPulseEC2Role`) |
| **Image Selection** | Local `:1.1` builds | Immutable ECR `${IMAGE_TAG}` via EC2 `.env` |
| **Exposed Ports** | Backend `127.0.0.1:8000:8000`, Frontend `127.0.0.1:3000:8080` | Backend internal `expose: ["8000"]`, Frontend `127.0.0.1:3000:8080` |
| **Security & Limits** | `read_only`, `tmpfs`, `mem_limit`, `cpus`, `cap_drop: ALL`, `no-new-privileges:true` | Matches existing EC2 `compose.yaml` (`cap_drop: ALL`, `no-new-privileges:true`) |

### First vs. Subsequent Automated EC2 Deployments (`scripts/deploy_ec2.sh`)
- **First automated deployment:** EC2 initially runs from `/home/ubuntu/teampulse-production/compose.yaml`. `scripts/deploy_ec2.sh` acquires `.deploy.lock` (`flock`), detects `compose.yaml` as the active configuration, reads the currently running `IMAGE_TAG`, backs up `compose.yaml` and `.env`, verifies `TeamPulseEC2Role` (`075521919275`), pulls both new ECR images, validates `compose.prod.yaml` via `docker compose -p teampulse-production ... config`, installs `compose.prod.yaml` without deleting the original `compose.yaml`, and updates only `ECR_REGISTRY` and `IMAGE_TAG` in `.env` (preserving `.env.production` verified by SHA-256).
- **Subsequent automated deployments:** Detect `compose.prod.yaml` as active, back up both `compose.prod.yaml` and `.env`, validate the updated `compose.prod.yaml`, pull immutable images, recreate `backend` and `frontend` under project `teampulse-production` (reusing `teampulse-production_backend-data`), and record `.previous_image_tag` / `.deployed_image_tag`.

### Health Verification Endpoints
- **Backend & Frontend Container Health:** Bounded wait for `backend` (`running:healthy` via Dockerfile `HEALTHCHECK` on `http://127.0.0.1:8000/health`) and `frontend` (`running:healthy` via `http://127.0.0.1:8080/nginx-health`).
- **Local EC2 Proxy Verification (`127.0.0.1:3000`):**
  - `GET /nginx-health` -> HTTP `200` (`ok`)
  - `GET /` -> HTTP `200` containing `TeamPulse`
  - `GET /health` -> HTTP `200` JSON containing `"status":"ok"`
  - `GET /api/v1/auth/me` -> HTTP `401` (`Authentication required.`), proving live Nginx-to-FastAPI `/api/` routing (cannot be satisfied by an SPA fallback `200`).
- **Public HTTPS Verification (`https://teampulse.duckdns.org`, strict TLS):**
  - `GET /` -> HTTP `200` (`TeamPulse`)
  - `GET /api/v1/auth/me` -> HTTP `401` (`Authentication required.`), verifying public HTTPS -> host reverse proxy -> frontend -> backend API without assuming host Nginx routes `/health`.

### Automatic Rollback & Manual Recovery
- If validation after mutating state, container health, local proxy checks, or public HTTPS checks fail, `scripts/deploy_ec2.sh` restores `.env` and the previous active Compose file (removing the newly introduced `compose.prod.yaml` and falling back to `compose.yaml` on a failed first automated deployment), recreates containers under `-p teampulse-production`, verifies `/nginx-health` and `/api/v1/auth/me` (`401`), and still exits non-zero so Jenkins marks Stage 8 **FAILED**.
- **Scope limitation:** Image rollback restores containers and Compose configuration only; it does not revert DynamoDB writes or incompatible schema changes made after startup.
- **Manual recovery if automatic rollback fails:**
  1. SSH into `ubuntu@54.252.71.213` and inspect `/home/ubuntu/teampulse-production`: check `.previous_image_tag`, `.env`, `compose.yaml` / `compose.prod.yaml`, and container logs (`docker compose -p teampulse-production logs --tail=100`).
  2. Set `IMAGE_TAG=<last-known-good-tag>` in `/home/ubuntu/teampulse-production/.env` (never modify `.env.production` or remove `teampulse-production_backend-data`).
  3. Re-authenticate ECR if needed via EC2 IAM role (`aws ecr get-login-password --region ap-southeast-2 | docker login --username AWS --password-stdin 075521919275.dkr.ecr.ap-southeast-2.amazonaws.com`) and run `docker compose -p teampulse-production -f <compose.yaml|compose.prod.yaml> up -d`.
  4. Re-verify `curl -i http://127.0.0.1:3000/api/v1/auth/me` and `curl -i https://teampulse.duckdns.org/api/v1/auth/me` return HTTP `401`.

### Jenkins Job Configuration (`Pipeline script from SCM`)
1. **New Item:** Create a **Pipeline** job named `teampulse-ci` (disable automatic GitHub triggers for now).
2. **General:** Check **Do not allow concurrent builds** (also enforced by `Jenkinsfile`).
3. **Pipeline Definition:** **Pipeline script from SCM** -> **Git**:
   - Repository URL: `https://github.com/SohamChaudha/teampulse.git`
   - Branch Specifier: `*/main`
   - Script Path: `Jenkinsfile`
   - Uncheck **Lightweight checkout** (ensures `checkout scm` populates full Git history/remote refs).
4. **Credentials:** Keep `teampulse-aws-credentials` (Secret file) containing current temporary credentials in standard `[default]` AWS shared credentials format. Refresh this secret file whenever temporary STS credentials expire before running with `PUBLISH_TO_ECR=true`.

### Safe Cleanup & Rollback
- The `post { always }` block deletes **only** `CI_BACKEND_IMAGE`, `CI_FRONTEND_IMAGE`, and `.ci-tmp`. Running Compose containers, local `:1.0`/`:1.1` rollback images, `teampulse_backend-data`, and `teampulse-trivy-db-cache` are never modified or pruned.
- To roll back an ECR release, reference the previous verified `build-<N>-<SHA>` tag or `sha256` digest from its archived `ecr-publish-manifest.json`.
