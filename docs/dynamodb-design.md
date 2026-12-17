# TeamPulse – Phase 7.5 DynamoDB Database Design (Phases 1–6 Parity)

> **Status**: Finalized Phase 7.5 specification covering all 15 SQLite tables from Migrations `v1`–`v4` (`backend/app/repositories/sqlite_db.py`) and all repository contracts in `backend/app/repositories/base.py`.
> **Target AWS Account & Region**: Account ending in `9275` (`ap-southeast-2` — Sydney). Do not use `ap-south-1` (restricted by SCP) or the `default` CLI profile.

---

## 1. Architecture Overview & Decision Justification

TeamPulse uses a **Hybrid Domain-Partitioned 9-Table Design** with the consistent table prefix `teampulse_`:

1. `teampulse_users` — User accounts, atomic `EMAIL#` uniqueness locks, and `REFRESH#` sessions (with TTL + strongly consistent `token_version` revocation)
2. `teampulse_teams` — Teams (`META`) and team memberships (`MEMBER#<user_id>`)
3. `teampulse_players` — Player profiles, active `JERSEY#<num>` uniqueness sentinels, and `USERLINK#<user_id>` 1-to-1 links
4. `teampulse_matches` — Matches (`META` including bounded ≤15-player `squad` list)
5. `teampulse_performances` — Match scorecards with synced denormalized match/player metadata for format-separated analytics
6. `teampulse_training_sessions` — Training sessions (`META`) and participant/attendance rows (`ATT#<player_id>`)
7. `teampulse_schedules` — Dedicated **strongly consistent** active calendar & concurrency-lock table (`HEADER` version + `EVT#` pointers) for teams, venues, and players
8. `teampulse_ai_conversations` — Conversations (`META`), messages (`MSG#`), pending/resolved actions (`ACTION#`), and idempotency sentinels (`IDEMP#`) with TTL
9. `teampulse_training_plans` — Saved/approved/active/completed training plans (`PLAN#<plan_id>`) with embedded `linked_sessions`

### Comparison of Alternatives

| Criterion | Pure Single-Table (1 Table) | Naive 1-to-1 Multi-Table (15 Tables) | Hybrid Domain-Partitioned (9 Tables — Selected) |
| :--- | :--- | :--- | :--- |
| **Complexity** | High (`GSI1PK`..`GSI5PK` overloading) | Low per table, high join/sync sprawl | Clear domain boundaries; low-to-moderate |
| **Zero-Scan Querying** | Possible, complex key math | Weak; missing join/conflict indexes | **100% Query / GetItem** (`0` Scans) |
| **Atomic Transactions** | Single partition easy | Cross-table boilerplate on 15 entities | Co-locates tightly coupled aggregates (`teams+members`, `sessions+att`, `conv+msg+action`, `plans+linked_sessions`) |
| **Scheduling Conflict Consistency** | Complex | Prone to eventual-GSI race bugs | Solved cleanly via dedicated `teampulse_schedules` (`ConsistentRead=True` + `HEADER` version locks) |
| **IAM & Console Clarity** | Opaque in AWS Console | Clear per table | Clear per domain table; supports fine-grained IAM |
| **AWS Cost (`ap-southeast-2`)** | Minimal | Slightly higher GSI count | Near-zero idle (`PAY_PER_REQUEST`, `KEYS_ONLY` security GSIs, AWS-owned encryption `$0`) |

---

## 2. Existing SQLite-to-DynamoDB Mapping

| SQLite Table (`sqlite_db.py`) | Target DynamoDB Table | PK / SK Pattern |
| :--- | :--- | :--- |
| `users` | `teampulse_users` | `PK = USER#<user_id>`, `SK = META` |
| *(SQLite `UNIQUE(email)`)* | `teampulse_users` | `PK = EMAIL#<lower_email>`, `SK = META` (sentinel lock) |
| `refresh_tokens` | `teampulse_users` | `PK = REFRESH#<jti>`, `SK = META` (with `ttl_epoch`) |
| `teams` | `teampulse_teams` | `PK = TEAM#<team_id>`, `SK = META` |
| `team_memberships` | `teampulse_teams` | `PK = TEAM#<team_id>`, `SK = MEMBER#<user_id>` |
| `players` | `teampulse_players` | `PK = TEAM#<team_id>`, `SK = PLAYER#<player_id>` |
| *(SQLite `idx_players_active_jersey`)* | `teampulse_players` | `PK = TEAM#<team_id>`, `SK = JERSEY#<jersey_number>` (sentinel lock) |
| *(1-to-1 player–user link)* | `teampulse_players` | `PK = USERLINK#<user_id>`, `SK = META` (sentinel lock) |
| `matches` + `match_squads` | `teampulse_matches` | `PK = MATCH#<match_id>`, `SK = META` (`squad` list embedded; max 15) |
| `match_performances` | `teampulse_performances` | `PK = MATCH#<match_id>`, `SK = PERF#<03d_innings>#<player_id>` |
| `training_sessions` | `teampulse_training_sessions` | `PK = SESSION#<session_id>`, `SK = META` |
| `training_attendance` | `teampulse_training_sessions` | `PK = SESSION#<session_id>`, `SK = ATT#<player_id>` |
| *(SQLite conflict JOINs)* | `teampulse_schedules` | `PK = TEAM#<id> \| VENUE#<norm> \| PLAYER#<id>`, `SK = HEADER \| EVT#<start>#<type>#<id>` |
| `ai_conversations` | `teampulse_ai_conversations` | `PK = CONV#<conversation_id>`, `SK = META` (`ttl_epoch`) |
| `ai_messages` | `teampulse_ai_conversations` | `PK = CONV#<conversation_id>`, `SK = MSG#<created_at>#<message_id>` |
| `ai_pending_actions` | `teampulse_ai_conversations` | `PK = CONV#<conversation_id>`, `SK = ACTION#<action_id>` + `PK = IDEMP#<key>, SK = META` |
| `training_plans` + `training_plan_sessions` | `teampulse_training_plans` | `PK = TEAM#<team_id>`, `SK = PLAN#<plan_id>` (embedded `linked_sessions` list) |
| `schema_migrations` | *(Retired in DynamoDB)* | N/A (schema-less attributes; version fields on records where needed) |

> **Google ADK Internal Session Store (`AI_SESSIONS_DB_PATH`)**:
> `AiChatService` uses Google ADK's `SqliteSessionService` (`backend/data/teampulse_adk_sessions.db`) exclusively as LLM runner scratch context. Authoritative conversations, messages, structured tool outputs, and pending confirmations reside in `teampulse_ai_conversations`. For future Phases 8–10 AWS EC2 / container deployment: mount persistent EBS/Docker volume storage for `AI_SESSIONS_DB_PATH` on single-node EC2, or implement an ADK `BaseSessionService` backed by DynamoDB / rehydrated from `teampulse_ai_conversations` before enabling multi-instance horizontal scaling.

---

## 3. Complete Access Pattern Matrix (Zero `Scan`)

| # | Operation | `base.py` Method(s) | Inputs | DynamoDB Operation & Table | Key / Index | Consistency Rule |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| 1 | Register user + unique email | `create_user` | `UserRecord` | `TransactWriteItems` on `teampulse_users` | `EMAIL#<email>` + `USER#<id>` (`attribute_not_exists`) | Atomic |
| 2 | Login by email | `get_by_email` | `email` | `GetItem` -> `GetItem` on `teampulse_users` | `EMAIL#<email>` -> `USER#<id>` | `ConsistentRead=True` |
| 3 | Auth lookup by user ID | `get_by_id` | `user_id` | `GetItem` on `teampulse_users` | `USER#<user_id>/META` | `ConsistentRead=True` |
| 4 | List / filter users | `list_users` | `role`, `is_active` | `Query` on `teampulse_users` | `user-directory-index` (`entity_type="USER"`) | Eventual (admin directory) |
| 5 | Update user role / active | `update_role_and_status` | `user_id`, `role`, `is_active` | `UpdateItem` (+ increment `token_version`) | `USER#<user_id>/META` | Strong atomic |
| 6 | Link / unlink player account | `link_player_profile` / `unlink_player_profile` | `user_id`, `player_id`, `team_id` | `TransactWriteItems` (`users`, `players`, `teams`) | `USER#`, `USERLINK#`, `PLAYER#`, `MEMBER#` | Atomic |
| 7 | Refresh session get/save/revoke/rotate | `save/get/revoke/rotate_refresh_session` | `jti`, `RefreshSessionRecord` | `GetItem` (`USER#` + `REFRESH#`), `TransactWriteItems` | `REFRESH#<jti>` + `USER#<user_id>.token_version` | **Strong** (`ConsistentRead=True` + `token_version` check) |
| 8 | Revoke all user refresh tokens | `revoke_all_user_refresh_sessions` | `user_id` | `UpdateItem` incrementing `USER#<id>.token_version` + `Query(user-refresh-index)` cleanup | `USER#<user_id>/META` + `user-refresh-index` (`KEYS_ONLY`) | **Immediate strong revocation** via `token_version` |
| 9 | Create / update team + memberships | `create_team` / `update_team` | `TeamRecord` / `updates` | `TransactWriteItems` (`teams` + `users` `team_ids`) | `TEAM#<id>/META`, `MEMBER#<uid>`, `USER#<uid>` | Atomic |
| 10 | Get team / check membership | `get_by_id` / `is_user_team_member` | `team_id`, `user_id` | `GetItem` / `Query` on `teampulse_teams` | `PK=TEAM#<team_id>` (`META` / `MEMBER#<uid>`) | `ConsistentRead=True` |
| 11 | List all teams (Admin) | `list_all` | `—` | `Query` on `teampulse_teams` | `sport-index` (`sport_type="cricket"`) | Eventual |
| 12 | List caller's teams | `list_for_user` | `user_id` | `Query(user-teams-index)` -> `BatchGetItem` (`TEAM#<id>/META`) | `user-teams-index` (`KEYS_ONLY`) | Strong on `BatchGetItem` |
| 13 | Create / update / archive player | `create_player` / `update_player` / `archive_player` | `PlayerRecord`, `updates` | `TransactWriteItems` on `teampulse_players` (+ perf sync) | `TEAM#<id>` (`PLAYER#` + `JERSEY#` + `USERLINK#`) | Atomic |
| 14 | Get player by ID | `get_by_id` | `player_id`, `include_archived` | `Query(player-id-index)` -> `GetItem(ConsistentRead=True)` | `player-id-index` (`KEYS_ONLY`) -> base item | **Strong** |
| 15 | List / search / filter squad | `list_by_team` | `team_id`, filters, pagination | `Query` on `teampulse_players` | `PK=TEAM#<team_id>, SK begins_with("PLAYER#")` | `ConsistentRead=True` |
| 16 | Schedule / update match + conflicts | `create_match` / `update_match` | `MatchRecord`, updates | `Query(ConsistentRead=True)` on `schedules` -> `TransactWriteItems` | `matches`, `schedules` (`HEADER` locks), `performances` sync | **Strong + Atomic (`409` on race)** |
| 17 | List matches by team | `list_by_team` | `team_id`, status, format, dates | `Query` `team-match-time-index` + `opp-match-time-index` | GSIs merged & sorted by `start_time` | Eventual |
| 18 | Get match & squad | `get_by_id` / `get_squad` | `match_id` | `GetItem` on `teampulse_matches` | `PK=MATCH#<match_id>, SK=META` | `ConsistentRead=True` |
| 19 | Replace match squad (≤15) | `replace_squad` | `match_id`, `members` | `Query(ConsistentRead=True)` `schedules` -> `TransactWriteItems` | `matches` + `schedules` (`PLAYER#` `EVT#` & `HEADER`) | **Strong + Atomic** |
| 20 | Upsert match performance | `upsert_performance` | `MatchPerformanceRecord` | `PutItem` / `UpdateItem` on `teampulse_performances` | `PK=MATCH#<match_id>, SK=PERF#<03d_inn>#<pid>` | Strong |
| 21 | List match scorecard | `list_by_match` | `match_id` | `Query` on `teampulse_performances` | `PK=MATCH#<match_id>, SK begins_with("PERF#")` | `ConsistentRead=True` |
| 22 | Player eligible stats | `list_eligible_for_player` | `player_id`, format, dates | `Query` `player-perf-index` (`Filter: match_status="completed"`) | `PK=player_id, SK=perf_sort_key` | Eventual |
| 23 | Team eligible stats / analytics | `list_eligible_for_team` | `team_id`, format, dates | `Query` `team-perf-index` (`Filter: match_status="completed"`) | `PK=team_id, SK=team_perf_sort_key` | Eventual |
| 24 | Create / update training session | `create_session` / `update_session` | `TrainingSessionRecord`, participants | `Query(ConsistentRead=True)` `schedules` -> `TransactWriteItems` / Saga (`<=25` single txn; `>25` chunked reservation) | `training_sessions` + `schedules` (`HEADER` locks) | **Strong + Atomic** |
| 25 | Get / list training sessions | `get_by_id` / `list_by_team` | `session_id` / `team_id`, filters | `GetItem` / `Query(team-session-time-index)` | Base PK / GSI | Strong / Eventual |
| 26 | Get / mark session attendance | `get_attendance` / `upsert_attendance` | `session_id`, `records` | `Query` / chunked idempotent `TransactWriteItems` | `PK=SESSION#<id>, SK=ATT#<pid>` | Strong |
| 27 | Player attendance history | `list_player_attendance` | `player_id`, dates | `Query` `player-attendance-index` (`Filter: session_status!="cancelled"`) | `PK=player_id, SK=att_sort_key` | Eventual |
| 28 | AI conversations & messages | `create/get/list/touch/soft_delete_conversation`, `add_message`, `list_messages` | `conversation_id`, `user_id` | `Get`/`Put`/`Query` (`user-conv-index`, `PK=CONV#<id>`) | `CONV#<id>/META`, `MSG#<ts>#<id>` | Strong on detail |
| 29 | AI action claim / confirm / reject | `get/list/claim/complete/reject_pending_action` | `action_id`, `user_id`, `now_iso` | `Query(action-id-index, KEYS_ONLY)` -> `TransactWriteItems` (`Update` `ACTION#` + `Put` `IDEMP#`) | `PK=CONV#<id>, SK=ACTION#<id>` + `IDEMP#<key>` | **Strong single-execution guarantee** |
| 30 | Training plans CRUD, approval, scheduling | `TrainingPlanRepository` (all 6 methods) | `plan_id`, `team_id`, `player_id`, `status` | `Query(plan-id-index, KEYS_ONLY)` -> `GetItem(ConsistentRead=True)`; `TransactWriteItems` on `schedule_plan_session` | `TEAM#<team_id>/PLAN#<plan_id>` + `sessions` + `schedules` | **Strong + Atomic** |

---

## 4. Detailed Table Specifications & Synthetic Examples

### Table 1: `teampulse_users`
- **Primary Key**: `pk (S)`, `sk (S)` (`META`)
- **GSIs**:
  - `user-directory-index`: `PK = entity_type (S)`, `SK = directory_sort_key (S)` (`ProjectionType = ALL`; populated only on `USER#` items, format `<full_name_lower>#<user_id>`)
  - `user-refresh-index`: `PK = refresh_user_id (S)`, `SK = expires_at (N)` (`ProjectionType = KEYS_ONLY`; populated only on `REFRESH#` items)
- **TTL**: `ttl_epoch (N)` enabled on `teampulse_users` (only `REFRESH#` items carry `ttl_epoch`)
- **Item Variants (Synthetic)**:
  - User: `{"pk": "USER#u-101", "sk": "META", "user_id": "u-101", "email": "coach@example.com", "full_name": "Head Coach", "password_hash": "$argon2id$...", "role": "coach", "team_ids": ["t-1"], "player_id": null, "is_active": true, "token_version": 1, "entity_type": "USER", "directory_sort_key": "head coach#u-101", "created_at": "2026-12-01T10:00:00+00:00", "updated_at": "2026-12-01T10:00:00+00:00"}`
  - Email Sentinel: `{"pk": "EMAIL#coach@example.com", "sk": "META", "user_id": "u-101", "created_at": "2026-12-01T10:00:00+00:00"}`
  - Refresh Token: `{"pk": "REFRESH#jti-99", "sk": "META", "jti": "jti-99", "refresh_user_id": "u-101", "token_version": 1, "revoked": false, "expires_at": 1798000000, "ttl_epoch": 1798000000, "created_at": "2026-12-01T10:00:00+00:00"}`

### Table 2: `teampulse_teams`
- **Primary Key**: `pk (S)` (`TEAM#<team_id>`), `sk (S)` (`META` \| `MEMBER#<user_id>`)
- **GSIs**:
  - `sport-index`: `PK = sport_type (S)`, `SK = created_at (S)` (`ProjectionType = ALL`; only `META`)
  - `user-teams-index`: `PK = member_user_id (S)`, `SK = team_id (S)` (`ProjectionType = KEYS_ONLY`; only `MEMBER#`)
- **Synthetic Items**:
  - Team Meta: `{"pk": "TEAM#t-1", "sk": "META", "team_id": "t-1", "name": "Strikers XI", "sport_type": "cricket", "manager_user_id": "u-100", "coach_user_ids": ["u-101"], "season": "2026-27", "created_at": "2026-12-01T09:00:00+00:00", "updated_at": "2026-12-01T09:00:00+00:00"}`
  - Membership: `{"pk": "TEAM#t-1", "sk": "MEMBER#u-101", "team_id": "t-1", "member_user_id": "u-101", "member_role": "coach", "created_at": "2026-12-01T09:00:00+00:00"}`

### Table 3: `teampulse_players`
- **Primary Key**: `pk (S)` (`TEAM#<team_id>` \| `USERLINK#<user_id>`), `sk (S)` (`PLAYER#<player_id>` \| `JERSEY#<num>` \| `META`)
- **GSIs**:
  - `player-id-index`: `PK = player_id (S)` (`ProjectionType = KEYS_ONLY`)
  - `user-id-index`: `PK = linked_user_id (S)` (`ProjectionType = KEYS_ONLY`, sparse)
- **Synthetic Items**:
  - Player: `{"pk": "TEAM#t-1", "sk": "PLAYER#p-1", "player_id": "p-1", "team_id": "t-1", "linked_user_id": "u-201", "sport_type": "cricket", "full_name": "Aarav Sharma", "jersey_number": 18, "playing_role": "batsman", "status": "active", "career_summary": {"matches": 5, "runs": 210}, "is_archived": false, "created_at": "2026-12-01T09:30:00+00:00", "updated_at": "2026-12-01T09:30:00+00:00"}`
  - Jersey Sentinel: `{"pk": "TEAM#t-1", "sk": "JERSEY#18", "player_id": "p-1", "created_at": "2026-12-01T09:30:00+00:00"}`
  - User Link Sentinel: `{"pk": "USERLINK#u-201", "sk": "META", "player_id": "p-1", "team_id": "t-1"}`

### Table 4: `teampulse_matches`
- **Primary Key**: `pk (S)` (`MATCH#<match_id>`), `sk (S)` (`META`)
- **GSIs**:
  - `team-match-time-index`: `PK = team_id (S)`, `SK = start_time (S)` (`ProjectionType = ALL`)
  - `opp-match-time-index`: `PK = opponent_team_id (S)`, `SK = start_time (S)` (`ProjectionType = ALL`, sparse)
- **Synthetic Item**:
  - `{"pk": "MATCH#m-1", "sk": "META", "match_id": "m-1", "team_id": "t-1", "opponent_name": "Harbor XI", "sport_type": "cricket", "format": "T20", "venue": "Central Oval", "start_time": "2026-12-22T14:00:00+00:00", "end_time": "2026-12-22T18:00:00+00:00", "status": "scheduled", "squad": [{"player_id": "p-1", "is_playing_xi": true, "selection_role": "Captain", "created_at": "2026-12-21T10:00:00+00:00"}], "created_at": "2026-12-10T10:00:00+00:00", "updated_at": "2026-12-10T10:00:00+00:00"}`

### Table 5: `teampulse_performances`
- **Primary Key**: `pk (S)` (`MATCH#<match_id>`), `sk (S)` (`PERF#001#<player_id>`)
- **GSIs**:
  - `player-perf-index`: `PK = player_id (S)`, `SK = perf_sort_key (S)` (`<match_start_time>#<match_id>#001`, `ProjectionType = ALL`)
  - `team-perf-index`: `PK = team_id (S)`, `SK = team_perf_sort_key (S)` (`<match_start_time>#<match_id>#<player_id>#001`, `ProjectionType = ALL`)
- **Synthetic Item** (denormalized match & player fields synced cleanly on match/player mutation):
  - `{"pk": "MATCH#m-1", "sk": "PERF#001#p-1", "performance_id": "pf-1", "match_id": "m-1", "player_id": "p-1", "team_id": "t-1", "innings_number": 1, "batting_status": "batted", "runs_scored": 68, "balls_faced": 44, "fours": 7, "sixes": 2, "dismissal_status": "caught", "bowling_status": "did_not_bowl", "legal_deliveries": 0, "runs_conceded": 0, "wickets_taken": 0, "maidens": 0, "catches": 1, "run_outs": 0, "stumpings": 0, "match_format": "T20", "match_start_time": "2026-12-22T14:00:00+00:00", "match_status": "completed", "opponent_name": "Harbor XI", "result_type": "win", "venue": "Central Oval", "player_name": "Aarav Sharma", "playing_role": "batsman", "is_archived": false, "perf_sort_key": "2026-12-22T14:00:00+00:00#m-1#001", "team_perf_sort_key": "2026-12-22T14:00:00+00:00#m-1#p-1#001", "created_at": "2026-12-22T18:10:00+00:00", "updated_at": "2026-12-22T18:10:00+00:00"}`

### Table 6: `teampulse_training_sessions`
- **Primary Key**: `pk (S)` (`SESSION#<session_id>`), `sk (S)` (`META` \| `ATT#<player_id>`)
- **GSIs**:
  - `team-session-time-index`: `PK = team_id (S)`, `SK = start_time (S)` (`ProjectionType = ALL`; only `META`)
  - `player-attendance-index`: `PK = player_id (S)`, `SK = att_sort_key (S)` (`<session_start_time>#<session_id>`, `ProjectionType = ALL`; only `ATT#`)
- **Synthetic Items**:
  - Meta: `{"pk": "SESSION#s-1", "sk": "META", "session_id": "s-1", "team_id": "t-1", "title": "Powerplay Nets", "training_type": "batting", "coach_user_id": "u-101", "venue": "Academy Nets", "start_time": "2026-12-18T16:00:00+00:00", "end_time": "2026-12-18T18:00:00+00:00", "status": "scheduled", "scheduling_state": "ACTIVE", "created_at": "2026-12-15T10:00:00+00:00", "updated_at": "2026-12-15T10:00:00+00:00"}`
  - Attendance: `{"pk": "SESSION#s-1", "sk": "ATT#p-1", "session_id": "s-1", "player_id": "p-1", "team_id": "t-1", "is_scheduled": true, "status": "present", "marked_by": "u-101", "session_title": "Powerplay Nets", "training_type": "batting", "venue": "Academy Nets", "session_start_time": "2026-12-18T16:00:00+00:00", "session_end_time": "2026-12-18T18:00:00+00:00", "session_status": "scheduled", "att_sort_key": "2026-12-18T16:00:00+00:00#s-1", "updated_at": "2026-12-18T18:05:00+00:00"}`

### Table 7: `teampulse_schedules`
- **Primary Key**: `pk (S)` (`TEAM#<id>` \| `VENUE#<norm_venue>` \| `PLAYER#<id>`), `sk (S)` (`HEADER` \| `EVT#<start_time>#<type>#<event_id>`)
- **GSIs**: None (base table queried strictly with `ConsistentRead=True`).
- **Synthetic Items**:
  - Header Lock: `{"pk": "VENUE#academy nets", "sk": "HEADER", "schedule_version": 3}`
  - Event Entry: `{"pk": "VENUE#academy nets", "sk": "EVT#2026-12-18T16:00:00+00:00#training#s-1", "event_id": "s-1", "event_type": "training", "team_id": "t-1", "start_time": "2026-12-18T16:00:00+00:00", "end_time": "2026-12-18T18:00:00+00:00", "status": "scheduled"}`

### Table 8: `teampulse_ai_conversations`
- **Primary Key**: `pk (S)` (`CONV#<conversation_id>` \| `IDEMP#<key>`), `sk (S)` (`META` \| `MSG#<created_at>#<msg_id>` \| `ACTION#<action_id>`)
- **GSIs**:
  - `user-conv-index`: `PK = user_id (S)`, `SK = conv_updated_at (S)` (`ProjectionType = ALL`; only `CONV# META`)
  - `action-id-index`: `PK = action_id (S)` (`ProjectionType = KEYS_ONLY`; only `ACTION#`)
- **TTL**: `ttl_epoch (N)` enabled on `teampulse_ai_conversations`.
- **Synthetic Items**:
  - Conv Meta: `{"pk": "CONV#c-1", "sk": "META", "conversation_id": "c-1", "user_id": "u-101", "team_id": "t-1", "title": "Pace Plan", "timezone": "Australia/Sydney", "is_deleted": false, "conv_updated_at": "2026-12-16T10:00:00+00:00", "expires_at": "2026-12-30T10:00:00+00:00", "ttl_epoch": 1798624800, "created_at": "2026-12-16T10:00:00+00:00", "updated_at": "2026-12-16T10:00:00+00:00"}`
  - Action + Idempotency Lock: `{"pk": "CONV#c-1", "sk": "ACTION#act-1", "action_id": "act-1", "conversation_id": "c-1", "user_id": "u-101", "team_id": "t-1", "action_type": "schedule_training_plan", "summary": "Schedule activity...", "payload": {"plan_id": "pl-1"}, "status": "pending", "idempotency_key": "idk-1", "created_at": "2026-12-16T10:00:00+00:00", "expires_at": "2026-12-16T10:15:00+00:00", "ttl_epoch": 1797416100}` + `{"pk": "IDEMP#idk-1", "sk": "META", "action_id": "act-1", "ttl_epoch": 1797502500}`

### Table 9: `teampulse_training_plans`
- **Primary Key**: `pk (S)` (`TEAM#<team_id>`), `sk (S)` (`PLAN#<plan_id>`)
- **GSIs**:
  - `plan-id-index`: `PK = plan_id (S)` (`ProjectionType = KEYS_ONLY`)
  - `player-plans-index`: `PK = player_id (S)`, `SK = updated_at (S)` (`ProjectionType = KEYS_ONLY`, sparse)
- **Synthetic Item**:
  - `{"pk": "TEAM#t-1", "sk": "PLAN#pl-1", "plan_id": "pl-1", "team_id": "t-1", "target_type": "player", "player_id": "p-1", "target_player_ids": ["p-1"], "title": "Weekly Bowling Control", "plan_scope": "weekly", "duration_days": 7, "match_format": "T20", "objectives": "Tighten death overs lines", "evidence_snapshot": {"overall_sufficiency": "sufficient"}, "activities": [{"drill_name": "Yorker Box Drill", "training_type": "bowling", "duration_minutes": 60, "intensity": "moderate"}], "baseline_metrics": {"economy_rate": "8.45"}, "status": "active", "source": "ai_generated", "version": 2, "created_by": "u-101", "approved_by": "u-101", "approved_at": "2026-12-16T11:00:00+00:00", "linked_sessions": [{"session_id": "s-1", "activity_index": 0, "created_at": "2026-12-16T11:05:00+00:00"}], "created_at": "2026-12-16T10:30:00+00:00", "updated_at": "2026-12-16T11:05:00+00:00"}`

---

## 5. Data Integrity, Transaction Limits, & Security Mechanisms

1. **Resolving DynamoDB's 100-Item / 4 MB `TransactWriteItems` Limit Atomically**:
   - Standard operations (`create_user`, `create_team`, `create_player`, `replace_squad` ≤15 players embedded in `MATCH#META` + ≤30 schedule diffs, `create_session` ≤25 scheduled players, `schedule_plan_session`) stay well under **85 items** in **one** `TransactWriteItems` call.
   - Bulk operations (`participant_player_ids > 25` or `AttendanceBulkUpdate` up to 60 records):
     - **Two-Phase Reservation Saga for Large Training Sessions**:
       1. Atomically lock Team & Venue (`teampulse_schedules`) and insert `SESSION#<id>/META` with `scheduling_state = "COMMITTING"` (excluded from conflict/confirmed views if incomplete).
       2. Process player `ATT#<pid>` + `PLAYER#<pid>` `EVT#` + `HEADER` version checks in atomic `TransactWriteItems` batches (`≤ 25` players / `≤ 75` items per batch). If any batch raises `ConditionalCheckFailed` (`409`), compensating cleanup removes the `COMMITTING` session's newly created items cleanly before raising `ConflictError`.
       3. Final conditional `UpdateItem` promotes `scheduling_state` from `"COMMITTING"` -> `"ACTIVE"`.
     - **Attendance Marking (`<= 60` records)**: Chunked atomic `TransactWriteItems` (`<= 50` `UpdateItem` writes per batch), each re-reading/checking `SESSION#<id>` existence.
2. **Atomic Training Plan Scheduling**:
   - `schedule_plan_session` executes in **one** `TransactWriteItems` combining: creating `SESSION#<id>/META` (+ `ATT#` items), claiming `teampulse_schedules` (`TEAM#`, `VENUE#`, `PLAYER#` `EVT#` + `HEADER` locks), and updating `PLAN#<plan_id>` (`linked_sessions` + `status="active"` with `ConditionExpression="(#st = :approved OR #st = :active) AND version = :expected_v"`). Zero orphaned sessions or partial states.
3. **Strongly Consistent Refresh Token Revocation**:
   - `USER#<user_id>/META` carries `token_version` (`N`), incremented atomically whenever `revoke_all_user_refresh_sessions`, role change, or account deactivation occurs.
   - Refresh verification & rotation execute `GetItem(ConsistentRead=True)` on both `USER#<user_id>` and `REFRESH#<jti>`, checking `refresh.token_version == user.token_version AND revoked = false` inside `TransactWriteItems` (`ConditionExpression="revoked = :false"`). `user-refresh-index` (`KEYS_ONLY`) is used only for asynchronous cleanup, never as an authorization boundary.
4. **Security-Critical GSI Pattern (`KEYS_ONLY` -> `ConsistentRead=True`)**:
   - `player-id-index`, `user-id-index`, `user-teams-index`, `plan-id-index`, `player-plans-index`, `action-id-index`, and `user-refresh-index` use `ProjectionType = KEYS_ONLY`. Every lookup resolves the base `(pk, sk)` key and immediately calls `GetItem(ConsistentRead=True)` before evaluating RBAC, `is_active`, `is_archived`, or `status`.
5. **Scheduling Concurrency & Bounded Retries**:
   - Non-overlapping simultaneous bookings for the same team/venue that collide on `HEADER.schedule_version` trigger up to `2` automatic re-reads (`ConsistentRead=True`) + overlap re-checks before returning `409 Conflict` if genuinely overlapping.
6. **AI Action Idempotency**:
   - `claim_pending_action_for_execution` atomically transitions `ACTION#<id>` (`pending -> executing` when `user_id = :uid AND expires_at > :now`) **and** puts `IDEMP#<idempotency_key>` (`attribute_not_exists(pk)`) in the same `TransactWriteItems`.
7. **Denormalized Data Sync**:
   - `MatchRepository.update_match`: syncs `match_status`, `match_format`, `match_start_time`, `result_type`, `venue` across all `PERF#` items in `PK=MATCH#<match_id>`.
   - `PlayerRepository.update_player` / `archive_player`: syncs `player_name`, `playing_role`, `is_archived` via `player-perf-index` (`KEYS_ONLY` -> base keys).
   - `TrainingRepository.update_session`: syncs `session_start_time`, `session_end_time`, `session_status`, `session_title`, `training_type`, `venue` across all `ATT#` items in `PK=SESSION#<session_id>`.

---

## 6. Data Type Mapping & Infrastructure Settings

- **Data Types**: UUIDs/Enums/UTC ISOs -> `S`; `legal_deliveries`/counts/versions -> `N` (`int`); float analytics snapshots -> `N` (`Decimal(str(x))`); flags -> `BOOL`; nullable optional keys -> omitted; nested `activities`/`squad`/`linked_sessions` -> native `L`/`M`; expiration cleanup (`REFRESH#`, `CONV#`) -> `ttl_epoch (N)`.
- **Infrastructure Settings (`ap-southeast-2` Sydney)**:
  - Capacity Mode: **`PAY_PER_REQUEST`** (On-Demand — `$0` idle compute, zero GSI throttling, scales for bursts & `TransactWriteItems`).
  - Table Class: **`STANDARD`**.
  - Encryption at Rest: **Default AWS-owned key** (`SSESpecification` omitted -> `$0.00` KMS fee, `$0.00` KMS API charges).
  - Deletion Protection: **Enabled** (`DeletionProtectionEnabled: true`) on all 9 tables.
  - PITR: **Disabled** in dev Phase 7.6 to avoid continuous backup charges; documented toggle before production launch.
  - Tags: `Project=TeamPulse`, `Environment=dev`, `ManagedBy=cli-script`, `Phase=7.6`.

---

## 7. Estimated Monthly Cost (`ap-southeast-2`, Post-Corrections)

Using verified Sydney (`ap-southeast-2`) DynamoDB Standard published rates:
- Storage: **$0.285 / GB-month** (DynamoDB Always-Free Tier includes **25 GB** Standard storage/month).
- On-Demand Write Request Units (WRU): **~$0.71 / 1M WRUs** (transactions billed at `2×` WRUs).
- On-Demand Read Request Units (RRU): **~$0.1425 / 1M RRUs** (`ConsistentRead=True` billed at `1` RRU per ≤4 KB vs `0.5` eventual).

**Workload Assumptions (Dev + Testing + Early Single-Club Traffic)**:
- Storage (`< 25 MB` across base + `KEYS_ONLY` GSIs): **$0.00 / mo** under 25 GB Free Tier (or `~$0.01 / mo` raw).
- Writes (`140,000` WRUs/mo incl. `2×` transaction multiplier for `TransactWriteItems`, `teampulse_schedules` locks, `IDEMP#` checks, and denormalized sync hooks): `0.14 × $0.71` = **$0.099 / mo**.
- Reads (`450,000` RRUs/mo incl. `KEYS_ONLY` base `ConsistentRead=True` follow-ups, `teampulse_schedules` overlap checks, and analytics queries): `0.45 × $0.1425` = **$0.064 / mo**.
- AWS-Owned Encryption + Deletion Protection + TTL + Tagging: **$0.00 / mo**.
- **Estimated Total**: **~$0.16 / month** during active development (**$0.00** when idle; covered comfortably by the account's **$100 AWS credits**).
