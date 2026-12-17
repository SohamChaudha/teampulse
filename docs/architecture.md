# TeamPulse – System Architecture

## 1. Architectural Overview

TeamPulse follows a clean, modular three-tier architecture with an integrated AI agent layer:

```text
+-------------------+   HTTPS / REST JSON (HttpOnly Cookies + CSRF)   +-----------------------------------+
|   React.js SPA    | <---------------------------------------------> |          FastAPI Backend          |
|  (Vite + React)   |                                                 |  - Cookie JWT & CSRF Middleware   |
+-------------------+                                                 |  - RBAC & Ownership Dependencies  |
                                                                      |  - Pydantic v2 Input Validation   |
                                                                      |  - Domain Services & Repositories |
                                                                      |  - Google ADK Agent Orchestrator  |
                                                                      +---------+---------------+---------+
                                                                                |               |
                                                                 boto3 SDK      |               | HTTPS (API Key)
                                                                                v               v
                                                                      +---------------+   +---------------+
                                                                      | AWS DynamoDB  |   |  Gemini API   |
                                                                      | (Local/Cloud) |   | (via ADK)     |
                                                                      +---------------+   +---------------+
```

## 2. Core Components & Communication

### React Frontend (`frontend/`)
- Built with React and Vite.
- Communicates with FastAPI using JSON REST APIs (`credentials: "include"` so the browser sends `HttpOnly` auth cookies automatically).
- Reads the non-HttpOnly `csrf_token` cookie and attaches `X-CSRF-Token` on all mutating requests (`POST`, `PUT`, `PATCH`, `DELETE`).
- Never stores JWTs or refresh tokens in `localStorage` or `sessionStorage`.

### FastAPI Backend (`backend/`)
- Entry point for all client requests (`/api/v1/...`).
- Enforces authentication, CSRF validation, 4-role RBAC (`admin`, `manager`, `coach`, `player`), sliding-window rate limiting, and team-level ownership before any business logic or database read/write occurs.
- Isolates persistence behind abstract repository interfaces (`repositories/base.py`) and a unified `RepositoryBundle` factory (`repositories/factory.py`), selecting either SQLite (`backend/data/teampulse.db`, default) or AWS DynamoDB (`backend/app/repositories/dynamodb/*`) without mixing backends or altering router/service logic.
- Provides reusable domain services (`SchedulingService`, `AnalyticsService`, `cricket_stats.py`, `AnalysisEngineService`) for deterministic conflict detection, statistics, and Google ADK agent tools.
- Wraps synchronous Boto3 calls invoked inside `async def` chat routes (`AiChatService`) with `anyio.to_thread.run_sync(...)` so cloud DB I/O never blocks FastAPI's event loop.

### Google ADK Agent & Tools (`backend/app/agents/`)
- Orchestrated server-side by FastAPI endpoints (`/api/v1/ai/conversations/...`, `/api/v1/ai/actions/...`) using `google-adk` (`LlmAgent`, `Runner`, `SqliteSessionService`) and configurable `GEMINI_MODEL` (`gemini-3.8-flash` default).
- Tools call TeamPulse's own domain services via a request-scoped `ContextVar[AgentExecutionContext]` (never mutable global state), built cleanly from `RepositoryBundle` via `AgentExecutionContext.from_bundle(...)`.
- Security & Human Confirmation safeguards:
  - Caller identity, role, and active `team_id` are derived solely from the authenticated session; ADK `before_tool_callback` (`before_tool_security_guard`) blocks session mismatches, identity/role override args, unlisted tools, and unauthorized role actions.
  - Database-changing tools only create `pending` records (15-min TTL); mutations execute exclusively through CSRF-protected `POST /api/v1/ai/actions/{action_id}/confirm` with atomic claim + idempotency locks (`IDEMP#`) and permission/conflict revalidation.
  - No SQL execution, shell, or filesystem tools are exposed to the model; bounded message length (`1500` chars), `max_llm_calls=6`, recent session window (`20` events), timeout (`60s`), and per-user rate limits are enforced.

### AWS DynamoDB
- Target cloud database in `ap-southeast-2` (Sydney) using a 9-table hybrid design (`teampulse_users`, `teampulse_teams`, `teampulse_players`, `teampulse_matches`, `teampulse_performances`, `teampulse_training_sessions`, `teampulse_schedules`, `teampulse_ai_conversations`, `teampulse_training_plans`; see [dynamodb-design.md](./dynamodb-design.md)).
- Connection management (`DynamoDbClientManager`) uses `botocore[crt]` for local `aws login --profile teampulse` sessions and IAM Instance Profile credentials on EC2 (zero static AWS keys on disk), with adaptive retries, timeouts, startup connectivity verification, and safe error translation (`translate_dynamo_error`).
- Enforces data integrity using atomic `EMAIL#` / `JERSEY#` / `USERLINK#` / `IDEMP#` sentinels, `token_version` immediate session invalidation, `KEYS_ONLY` GSI -> strongly consistent `GetItem`/`BatchGetItem`, and versioned `HEADER` schedule locks (`teampulse_schedules`) plus Two-Phase Reservation Sagas for >20 training participants.

### Future Containerization, CI/CD & Hosting (Phases 8–10)
- **Docker (Phase 8)**: Separate multi-stage `Dockerfile`s for `backend/` and `frontend/`, plus `docker-compose.yml` for local stack verification (frontend + backend + DynamoDB Local).
- **Jenkins + Amazon ECR (Phase 9)**: GitHub push triggers Jenkins pipeline -> runs `pytest` and `npm run build` -> builds Docker images -> pushes tagged images to Amazon ECR -> triggers deployment to EC2.
- **AWS EC2 (Phase 10)**: Runs backend and frontend containers behind an HTTPS reverse proxy (Nginx) on a single cost-effective EC2 instance with an attached IAM Instance Profile scoped strictly to `teampulse_*` DynamoDB tables.

## 3. Authentication & Token Lifecycle

- **Password Hashing**: Argon2id (`pwdlib[argon2]`).
- **Access Token**: Short-lived JWT (`15 minutes`, `HttpOnly`, `SameSite=Lax`, `Secure=true` in production, `Path=/api`).
- **Refresh Token**: Rotating JWT (`7 days`, `HttpOnly`, `SameSite=Lax`, `Secure=true` in production, `Path=/api/v1/auth`) tracked server-side by `jti` in `teampulse_users` with DynamoDB TTL for revocation and reuse detection.
- **Refresh Flow**: When an API call returns `401`, the frontend calls `POST /api/v1/auth/refresh` (with cookie + `X-CSRF-Token`), rotates the refresh token, receives new cookies, and retries once; otherwise it clears session state and redirects to login.
