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
- Isolates persistence behind abstract repository classes (`repositories/base.py`), using local SQLite (`backend/data/teampulse.db` with atomic `schema_migrations`) in Phases 3–6 prior to the Phase 7 AWS DynamoDB cutover.
- Provides reusable domain services (`SchedulingService`, `AnalyticsService`, `cricket_stats.py`) for deterministic conflict detection and cricket calculations ahead of Phase 5 Google ADK agent tools.

### Google ADK Agent & Tools (`backend/app/agents/`)
- Orchestrated by FastAPI endpoints (`/api/v1/ai/...`), never exposed directly to the client.
- Tools call TeamPulse's own authorized service/repository methods using server-injected caller context (`user_id`, `role`, `team_ids`).
- Prompt-injection safeguards:
  - Caller identity and `team_id` scope are injected server-side—never parsed from user prompt text.
  - No shell, filesystem, or arbitrary query execution tools are exposed to the agent.
  - AI outputs are validated against strict Pydantic schemas before persistence.

### AWS DynamoDB
- Primary persistent data store across restarts (8 domain tables; see [database-design.md](./database-design.md)).
- Uses `boto3` with IAM Instance Profile credentials in AWS EC2 (zero static AWS keys on disk).

### Future Containerization, CI/CD & Hosting (Phases 8–10)
- **Docker (Phase 8)**: Separate multi-stage `Dockerfile`s for `backend/` and `frontend/`, plus `docker-compose.yml` for local stack verification (frontend + backend + DynamoDB Local).
- **Jenkins + Amazon ECR (Phase 9)**: GitHub push triggers Jenkins pipeline -> runs `pytest` and `npm run build` -> builds Docker images -> pushes tagged images to Amazon ECR -> triggers deployment to EC2.
- **AWS EC2 (Phase 10)**: Runs backend and frontend containers behind an HTTPS reverse proxy (Nginx) on a single cost-effective EC2 instance with an attached IAM Instance Profile scoped strictly to `teampulse_*` DynamoDB tables.

## 3. Authentication & Token Lifecycle

- **Password Hashing**: Argon2id (`pwdlib[argon2]`).
- **Access Token**: Short-lived JWT (`15 minutes`, `HttpOnly`, `SameSite=Lax`, `Secure=true` in production, `Path=/api`).
- **Refresh Token**: Rotating JWT (`7 days`, `HttpOnly`, `SameSite=Lax`, `Secure=true` in production, `Path=/api/v1/auth`) tracked server-side by `jti` in `teampulse_users` with DynamoDB TTL for revocation and reuse detection.
- **Refresh Flow**: When an API call returns `401`, the frontend calls `POST /api/v1/auth/refresh` (with cookie + `X-CSRF-Token`), rotates the refresh token, receives new cookies, and retries once; otherwise it clears session state and redirects to login.
