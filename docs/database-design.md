# TeamPulse – DynamoDB Database Design (Phase 1 Draft — Superseded by Phase 7.5)

> [!IMPORTANT]
> This Phase 1 architectural sketch has been superseded by the finalized Phases 1–6 aligned **9-table DynamoDB specification** in [dynamodb-design.md](file:///home/soham28/Teampulse/docs/dynamodb-design.md), including `teampulse_schedules`, `teampulse_ai_conversations`, `teampulse_training_plans`, atomic uniqueness sentinels, and `KEYS_ONLY` strongly consistent lookup rules.

## 1. Design Philosophy

TeamPulse uses an **8-table domain-entity design** rather than an overloaded single-table layout. This keeps the schema beginner-friendly, transparent in the AWS DynamoDB Console, and straightforward for IAM table-level scoping—while still supporting every planned query with **zero `Scan` operations**, atomic email uniqueness, immutable sort keys where items are mutable, and strict team-ownership validation.

- **Future Multi-Sport Readiness**: Core domain tables include `sport_type` (default `"cricket"`) and structured stat maps without implementing multi-sport features now.
- **Capacity Mode**: On-Demand (`PAY_PER_REQUEST`) for zero idle compute cost, or Provisioned within the AWS Always-Free Tier (25 GB + 25 RCU + 25 WCU total).
- **Phase 3–5 Local SQLite Schema Alignment**: Until Phase 7 DynamoDB cutover, `teampulse.db` stores the core domain via atomic `schema_migrations` (`v1`: `users`, `refresh_tokens`, `teams`, `team_memberships`, `players`; `v2`: `matches`, `match_squads`, `match_performances` with single-innings `innings_number = 1` and integer `legal_deliveries`, `training_sessions`, `training_attendance` distinguishing `is_scheduled` participation from `status` attendance; `v3`: `ai_conversations`, `ai_messages`, `ai_pending_actions` for conversation ownership, structured history, and atomic single-execution confirmations). ADK internal session events persist separately via `SqliteSessionService` in `AI_SESSIONS_DB_PATH` (`backend/data/teampulse_adk_sessions.db`).

---

## 2. Table Definitions

### 1. `teampulse_users`
Stores user accounts, atomic email-uniqueness locks, and refresh-token revocation records.

- **Primary Key**: `PK = pk` (String)
  - User profile item: `pk = "USER#<user_id>"`
    - Attributes: `user_id`, `email` (lowercase), `full_name`, `password_hash` (Argon2id), `role` (`admin` | `manager` | `coach` | `player`), `team_ids` (List[String]), `player_id` (Optional String), `is_active` (Bool), `created_at`, `updated_at`
  - Email uniqueness lock item: `pk = "EMAIL#<normalized_email>"`
    - Attributes: `user_id`, `created_at`
  - Refresh session item: `pk = "REFRESH#<jti>"`
    - Attributes: `user_id`, `expires_at` (Epoch TTL), `revoked` (Bool), `created_at`
- **GSI**: `role-index` (`PK = role`, `SK = created_at`)
- **Key Guarantees & Queries**:
  - **Atomic Email Uniqueness**: Registration executes `TransactWriteItems` putting both `EMAIL#<email>` and `USER#<user_id>` with `ConditionExpression="attribute_not_exists(pk)"`. DynamoDB GSIs do not enforce uniqueness; this sentinel pattern prevents duplicate registrations under concurrency.
  - **Strongly Consistent Login**: `GetItem(pk="EMAIL#<email>")` -> `GetItem(pk="USER#<user_id>")`.
  - **Admin User Listing**: `Query` on `role-index`.

---

### 2. `teampulse_teams`
Stores cricket teams/squads.

- **Primary Key**: `PK = team_id` (String, UUID)
- **GSIs**:
  - `manager-index` (`PK = manager_user_id`, `SK = created_at`)
  - `sport-index` (`PK = sport_type`, `SK = created_at`)
- **Attributes**: `team_id`, `name`, `club_or_academy`, `sport_type` (`"cricket"`), `age_group_or_division`, `manager_user_id`, `coach_user_ids` (List[String]), `season`, `created_at`, `updated_at`
- **Queries & Ownership**:
  - Get team & verify ownership: `GetItem(team_id)` -> verify `manager_user_id == current_user.user_id` or `role == "admin"`.
  - Manager's teams: `Query(manager-index, manager_user_id)`.
  - Admin all cricket teams: `Query(sport-index, sport_type="cricket")`.

---

### 3. `teampulse_players`
Stores cricket player profiles and pre-aggregated career summaries.

- **Primary Key**: `PK = team_id` (String), `SK = player_id` (String, UUID)
- **GSIs**:
  - `player-id-index` (`PK = player_id`, Projection: `ALL`)
  - `user-id-index` (`PK = linked_user_id`, Projection: `ALL`, sparse)
- **Attributes**: `team_id`, `player_id`, `linked_user_id` (optional), `sport_type` (`"cricket"`), `full_name`, `jersey_number`, `date_of_birth`, `playing_role` (`batsman` | `bowler` | `all_rounder` | `wicket_keeper`), `batting_style`, `bowling_style`, `status` (`active` | `injured` | `inactive`), `career_summary` (Map: `matches`, `runs`, `balls_faced`, `fours`, `sixes`, `not_outs`, `overs_bowled`, `wickets`, `runs_conceded`, `catches`), `created_at`, `updated_at`
- **Queries & Ownership**:
  - Squad roster & team leaderboard: `Query(PK = team_id)` (sorts squad `career_summary` in memory; avoids `Scan`).
  - Lookup by `player_id`: `Query(player-id-index)` -> verify caller owns/belongs to returned `team_id`.

---

### 4. `teampulse_matches`
Stores scheduled and completed matches. `SK` is immutable so rescheduling a match updates `match_date` in place without key recreation.

- **Primary Key**: `PK = team_id` (String), `SK = match_id` (String, UUID)
- **GSIs**:
  - `team-date-index` (`PK = team_id`, `SK = match_date`)
  - `match-id-index` (`PK = match_id`, Projection: `ALL`)
- **Attributes**: `team_id`, `match_id`, `sport_type` (`"cricket"`), `opponent_name`, `venue`, `match_date` (ISO-8601 UTC), `format` (`T20` | `ODI` | `Test` | `Practice`), `status` (`scheduled` | `completed` | `cancelled`), `result` (`won` | `lost` | `draw` | `no_result` | null), `team_score`, `opponent_score`, `notes`, `created_at`, `updated_at`
- **Queries**:
  - Chronological / date-range schedule: `Query(team-date-index, team_id, match_date BETWEEN start AND end)`.
  - Lookup by `match_id`: `Query(match-id-index)` -> verify `team_id` ownership.

---

### 5. `teampulse_match_stats`
Stores per-player performance inside a specific match.

- **Primary Key**: `PK = match_id` (String), `SK = player_id` (String)
- **GSI**: `player-stats-index` (`PK = player_id`, `SK = match_date#match_id`)
- **Attributes**: `match_id`, `player_id`, `team_id`, `match_date`, `sport_type` (`"cricket"`), `batting` (`runs`, `balls`, `fours`, `sixes`, `not_out`, `dismissal`), `bowling` (`overs`, `maidens`, `runs_conceded`, `wickets`, `wides`, `no_balls`), `fielding` (`catches`, `run_outs`, `stumpings`), `updated_at`
- **Queries & Validation**:
  - Match scorecard: `Query(PK = match_id)`.
  - Player match-by-match stats: `Query(player-stats-index, player_id)`.
  - **Cross-Entity Check**: Before writing, verify `match` belongs to caller's team and `GetItem(teampulse_players, PK=match.team_id, SK=player_id)` exists.

---

### 6. `teampulse_training_sessions`
Stores team training sessions with immutable `SK` so session rescheduling works cleanly via `UpdateItem`.

- **Primary Key**: `PK = team_id` (String), `SK = session_id` (String, UUID)
- **GSIs**:
  - `team-session-date-index` (`PK = team_id`, `SK = session_date`)
  - `session-id-index` (`PK = session_id`, Projection: `ALL`)
- **Attributes**: `team_id`, `session_id`, `sport_type` (`"cricket"`), `title`, `focus_area` (`batting` | `bowling` | `fielding` | `fitness` | `match_prep`), `session_date` (ISO-8601 UTC), `location`, `coach_notes`, `created_by`, `created_at`, `updated_at`

---

### 7. `teampulse_training_attendance`
Stores per-player attendance for a training session.

- **Primary Key**: `PK = session_id` (String), `SK = player_id` (String)
- **GSI**: `player-attendance-index` (`PK = player_id`, `SK = session_date#session_id`)
- **Attributes**: `session_id`, `player_id`, `team_id`, `session_date`, `status` (`present` | `absent` | `excused` | `late`), `remarks`, `marked_by`, `updated_at`
- **Queries & Validation**:
  - Session attendance sheet: `Query(PK = session_id)`.
  - Player attendance history: `Query(player-attendance-index, player_id)`.
  - **Cross-Entity Check**: Verify `session` belongs to caller's team and `player_id` belongs to `session.team_id`.

---

### 8. `teampulse_ai_recommendations`
Stores AI-generated player analyses and personalized training plans.

- **Primary Key**: `PK = player_id` (String), `SK = created_at#recommendation_id`
- **GSI**: `team-recommendations-index` (`PK = team_id`, `SK = created_at`)
- **Attributes**: `player_id`, `recommendation_key`, `recommendation_id`, `team_id`, `sport_type` (`"cricket"`), `requested_by_user_id`, `analysis_summary`, `strengths` (List), `weaknesses` (List), `drills` (List), `focus_timeframe`, `model_used`, `created_at`
- **Queries**:
  - Player recommendations (newest first): `Query(PK = player_id, ScanIndexForward=False)`.
  - Recent team recommendations: `Query(team-recommendations-index, team_id, ScanIndexForward=False)`.
