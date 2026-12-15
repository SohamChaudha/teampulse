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

## 3. Teams (`/api/v1/teams`)
| Method | Endpoint | Purpose | Allowed Roles |
| :--- | :--- | :--- | :--- |
| `POST` | `/api/v1/teams` | Create a cricket team | `admin`, `manager` |
| `GET` | `/api/v1/teams` | List accessible teams | Authenticated |
| `GET` | `/api/v1/teams/{team_id}` | Get team metadata | Team Member, `admin` |
| `PUT` | `/api/v1/teams/{team_id}` | Update team metadata | Team `manager`, `admin` |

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
| `POST` | `/api/v1/teams/{team_id}/matches` | Schedule a match | Team `manager`, `admin` |
| `GET` | `/api/v1/teams/{team_id}/matches` | List matches chronologically | Team Member, `admin` |
| `GET` | `/api/v1/matches/{match_id}` | Get match details and scores | Team Member, `admin` |
| `PUT` | `/api/v1/matches/{match_id}` | Reschedule match or record final result | Team `manager`, `admin` |
| `DELETE` | `/api/v1/matches/{match_id}` | Cancel/delete match | Team `manager`, `admin` |

## 6. Statistics
| Method | Endpoint | Purpose | Allowed Roles |
| :--- | :--- | :--- | :--- |
| `PUT` | `/api/v1/matches/{match_id}/stats/{player_id}` | Record/update player match stats | Team `manager`, `admin` |
| `GET` | `/api/v1/matches/{match_id}/stats` | Get match scorecard | Team Member, `admin` |
| `GET` | `/api/v1/players/{player_id}/stats` | Get player match-by-match & career stats | Team Member, `admin` |
| `GET` | `/api/v1/teams/{team_id}/stats/leaderboard` | Get team batting/bowling leaderboards | Team Member, `admin` |

## 7. Training & Attendance
| Method | Endpoint | Purpose | Allowed Roles |
| :--- | :--- | :--- | :--- |
| `POST` | `/api/v1/teams/{team_id}/training/sessions` | Schedule training session | Team `manager`, `admin` |
| `GET` | `/api/v1/teams/{team_id}/training/sessions` | List team training sessions | Team Member, `admin` |
| `PUT` | `/api/v1/training/sessions/{session_id}/attendance` | Mark attendance for session | Team `manager`, `admin` |
| `GET` | `/api/v1/training/sessions/{session_id}/attendance` | View session attendance roster | Team Member, `admin` |
| `GET` | `/api/v1/players/{player_id}/attendance` | View player attendance history & rate | Team Member, `admin` |

## 8. AI Agent (`/api/v1/ai`)
| Method | Endpoint | Purpose | Allowed Roles |
| :--- | :--- | :--- | :--- |
| `POST` | `/api/v1/ai/players/{player_id}/analyze` | Generate AI performance analysis & training plan | Team `manager`, `admin` |
| `GET` | `/api/v1/ai/players/{player_id}/recommendations` | Get saved AI recommendations | Team `manager`, `admin`, Self (`player`) |
| `POST` | `/api/v1/ai/teams/{team_id}/insights` | Scoped team analytics insight query | Team `manager`, `admin` |
