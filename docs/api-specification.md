# TeamPulse – API Specification (Phase 1 Contract)

Base prefix for application endpoints: `/api/v1`

## Security Rules
- **Authentication**: `HttpOnly`, `SameSite=Lax`, `Secure` (in HTTPS production) cookies (`access_token`, `refresh_token`). Never store tokens in `localStorage`.
- **CSRF**: All state-changing requests (`POST`, `PUT`, `PATCH`, `DELETE`) require header `X-CSRF-Token` matching the `csrf_token` cookie.
- **Authorization**: Every team/player/match/training/AI route verifies both role (`admin`, `manager`, `coach`, `player`) and team ownership/membership.

---

## 1. System
| Method | Endpoint | Purpose | Allowed Roles |
| :--- | :--- | :--- | :--- |
| `GET` | `/health` | Service health and environment status | Public |

## 2. Authentication (`/api/v1/auth`)
| Method | Endpoint | Purpose | Allowed Roles |
| :--- | :--- | :--- | :--- |
| `POST` | `/api/v1/auth/register` | Register user (atomic email uniqueness + Argon2id hash; defaults to `player`) | Public + Rate Limit |
| `POST` | `/api/v1/auth/login` | Authenticate user; return `{ user }` and set `access_token`, `refresh_token`, and `csrf_token` cookies | Public + Brute-Force Limit |
| `POST` | `/api/v1/auth/refresh` | Validate & rotate refresh cookie; issue new `access_token` + `csrf_token` | Refresh Cookie + CSRF |
| `POST` | `/api/v1/auth/logout` | Revoke refresh `jti` and clear auth/CSRF cookies | Authenticated + CSRF |
| `GET` | `/api/v1/auth/me` | Return current user profile, role, and `team_ids` | Authenticated |

## 3. Users & Teams (`/api/v1/users`, `/api/v1/teams`)
| Method | Endpoint | Purpose | Allowed Roles |
| :--- | :--- | :--- | :--- |
| `GET` | `/api/v1/users` | List active user accounts by `role` (`admin` sees all roles; `manager` scoped to `coach` and `player`) | `admin`, `manager` |
| `POST` | `/api/v1/teams` | Create a cricket team (with optional `manager_user_id` and `coach_user_ids`) | `admin`, `manager` |
| `GET` | `/api/v1/teams` | List accessible teams | Authenticated |
| `GET` | `/api/v1/teams/{team_id}` | Get team metadata | Team Member, `admin` |
| `PUT` | `/api/v1/teams/{team_id}` | Update team metadata, `manager_user_id` (`admin` only), and `coach_user_ids` | Team `manager`, `admin` |

## 4. Players
| Method | Endpoint | Purpose | Allowed Roles |
| :--- | :--- | :--- | :--- |
| `POST` | `/api/v1/teams/{team_id}/players` | Add player to team roster | Team `manager`, `admin` |
| `GET` | `/api/v1/teams/{team_id}/players` | List/search/filter/paginate active squad players (`{ items, total, limit, offset }`) | Team Member, `admin` |
| `GET` | `/api/v1/players/{player_id}` | Get player profile | Team Member, `admin` |
| `PUT` | `/api/v1/players/{player_id}` | Update player profile (`manager`/`admin`) or availability `status` only (`coach`) | Team `manager`, `coach` (status), `admin` |
| `DELETE` | `/api/v1/players/{player_id}` | Soft-archive player (`is_archived=True`, `status="inactive"`) | Team `manager`, `admin` |

## 5. Matches
| Method | Endpoint | Purpose | Allowed Roles |
| :--- | :--- | :--- | :--- |
| `POST` | `/api/v1/teams/{team_id}/matches` | Schedule a match (`T10`, `T20`, `ODI`, `Test`, `Custom`) with conflict checks | Team `manager`, `admin` |
| `GET` | `/api/v1/teams/{team_id}/matches` | List matches chronologically (`status`, `format`, `start_date`, `end_date`) | Team Member, `admin` |
| `GET` | `/api/v1/matches/{match_id}` | Get match details and scores | Team Member, `admin` |
| `PUT` | `/api/v1/matches/{match_id}` | Update schedule, status, or single-innings result (Test multi-innings scoring restricted) | Team `manager`, `admin` |
| `DELETE` | `/api/v1/matches/{match_id}` | Cancel scheduled/in-progress/postponed match | Team `manager`, `admin` |
| `GET` | `/api/v1/matches/{match_id}/squad` | View selected match playing squad | Team Member, `admin` |
| `PUT` | `/api/v1/matches/{match_id}/squad` | Set/replace match squad (checks availability, XI limit, player conflicts) | Team `manager`, `admin` |

## 6. Statistics & Analytics
| Method | Endpoint | Purpose | Allowed Roles |
| :--- | :--- | :--- | :--- |
| `PUT` | `/api/v1/matches/{match_id}/stats/{player_id}` | Record/update single-innings batting, bowling (`legal_deliveries`) & fielding stats | Team `manager`, `coach`, `admin` |
| `GET` | `/api/v1/matches/{match_id}/stats` | Get match scorecard | Team Member, `admin` |
| `GET` | `/api/v1/players/{player_id}/stats` | Get player career/format stats, recent form & history (`format`, date range) | Team `manager`, `coach`, `admin`, Self (`player`) |
| `GET` | `/api/v1/teams/{team_id}/stats/leaderboard` | Get team batting/bowling leaderboards (`format`, date range) | Team Member, `admin` |
| `GET` | `/api/v1/teams/{team_id}/analytics` | Get deterministic team analytics (outcomes, win %, attendance, top performers) | Team Member, `admin` |

## 7. Training & Attendance
| Method | Endpoint | Purpose | Allowed Roles |
| :--- | :--- | :--- | :--- |
| `POST` | `/api/v1/teams/{team_id}/training/sessions` | Schedule training session with conflict checks & scheduled participants | Team `manager`, `coach`, `admin` |
| `GET` | `/api/v1/teams/{team_id}/training/sessions` | List team training sessions (`status`, `training_type`, date range) | Team Member, `admin` |
| `PUT` | `/api/v1/training/sessions/{session_id}` | Update, complete, or cancel training session with conflict checks | Team `manager`, `coach`, `admin` |
| `PUT` | `/api/v1/training/sessions/{session_id}/attendance` | Mark attendance (`present`, `absent`, `excused`, `not_recorded`) | Team `manager`, `coach`, `admin` |
| `GET` | `/api/v1/training/sessions/{session_id}/attendance` | View session attendance roster | Team Member, `admin` |
| `GET` | `/api/v1/players/{player_id}/attendance` | View player attendance history & percentage | Team `manager`, `coach`, `admin`, Self (`player`) |

## 8. AI Agent & Assistant (`/api/v1/ai`)

### Phase 5 — Conversational ADK Assistant & Confirmation (Implemented)
| Method | Endpoint | Purpose | Allowed Roles |
| :--- | :--- | :--- | :--- |
| `POST` | `/api/v1/ai/conversations` | Create team-scoped AI conversation (`team_id`, optional `title`, IANA `timezone`) | Team Member, `admin` (+ CSRF) |
| `GET` | `/api/v1/ai/conversations` | List caller's own active conversations (`?team_id=...`) | Authenticated (Owner-only) |
| `GET` | `/api/v1/ai/conversations/{conversation_id}` | Get messages, structured tool outputs, and pending/resolved actions | Owner + Active Team Member |
| `POST` | `/api/v1/ai/conversations/{conversation_id}/messages` | Send chat message to ADK assistant; returns reply & any pending action | Owner + Team Member (+ CSRF + Rate Limit) |
| `DELETE` | `/api/v1/ai/conversations/{conversation_id}` | Delete conversation and expire pending proposals | Owner (+ CSRF) |
| `POST` | `/api/v1/ai/actions/{action_id}/confirm` | Atomically confirm & execute pending match/training proposal | Owner + Live Role/Team Recheck (+ CSRF) |
| `POST` | `/api/v1/ai/actions/{action_id}/reject` | Reject/cancel pending proposal without mutating domain records | Owner (+ CSRF) |

### Phase 6 — Personalized AI Performance Analysis & Insights (Pending Phase 6)
| Method | Endpoint | Purpose | Allowed Roles |
| :--- | :--- | :--- | :--- |
| `POST` | `/api/v1/ai/players/{player_id}/analyze` | Generate AI performance analysis & training plan | Team `manager`, `admin` |
| `GET` | `/api/v1/ai/players/{player_id}/recommendations` | Get saved AI recommendations | Team `manager`, `admin`, Self (`player`) |
| `POST` | `/api/v1/ai/teams/{team_id}/insights` | Scoped team analytics insight query | Team `manager`, `admin` |
