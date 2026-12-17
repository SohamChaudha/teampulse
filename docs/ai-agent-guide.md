# TeamPulse – Phase 5 & Phase 6 AI Agent & Tool Reference

## 1. Agent & Model Configuration
- **Framework**: `google-adk==2.16.1` (`LlmAgent`, `Runner`, `SqliteSessionService`) and `google-genai==3.9.0`.
- **Configurable Model**: `GEMINI_MODEL` environment variable (default `gemini-3.8-flash`; cost-efficient free-tier option `gemini-3.5-flash-lite`). Never hardcoded inside agent or service logic.
- **Credential Handling**: `GOOGLE_API_KEY` loaded via Pydantic `Settings`; missing/placeholder keys return `503 Service Unavailable` cleanly on AI chat turns while leaving all core TeamPulse features and deterministic Phase 6 analytics operational.

## 2. Trusted Identity & Security Architecture
- **Context Isolation**: `AiChatService` constructs a request-scoped `AgentExecutionContext` bound via `contextvars.ContextVar` (`bind_execution_context`) carrying verified `current_user`, active `team_id`, user IANA `timezone`, and Phase 3–6 services.
- **Tool Guard Callback (`before_tool_security_guard`)**:
  - Verifies ADK session `user_id` and `state["team_id"]` match `AgentExecutionContext`.
  - Rejects unlisted tools and any tool arguments containing forbidden override keys (`user_id`, `role`, `team_id`, `actor_user_id`, `is_admin`, `confirmation_verified`).
  - Blocks `Player` scheduling/availability, comparison, and training-plan proposal calls, and `Coach` match-scheduling calls prior to tool execution.
- **Prompt Injection Defense**: User prompts and database text (player names, venues, match notes) are treated strictly as passive data; no SQL, shell, or filesystem tools exist.

## 3. Registered Function Tools (15 Total)

### Read-Only Tools (`backend/app/agents/tools/read_tools.py`)
| Tool Name | Purpose & Bounds | Allowed Roles |
| :--- | :--- | :--- |
| `get_team_overview` | Team summary, deterministic win/loss analytics, upcoming counts, top 5 batters & bowlers | Team Member, `admin` |
| `list_team_players` | Active squad list (`limit <= 25`) with search, role, status filters | Team Member, `admin` |
| `get_player_details_and_stats` | Player profile, batting/bowling/fielding stats, recent form, attendance (returns `ambiguous` candidates if name matches >1 player) | `admin`, `manager`, `coach`, Self (`player`) |
| `list_or_get_matches` | Bounded match list (`limit <= 20`) or single match details, squad, and scorecard | Team Member, `admin` |
| `list_training_and_attendance` | Bounded training sessions (`limit <= 20`) or session attendance (filtered strictly to self for `player`) | Team Member, `admin` (self-filtered for `player`) |

### Scheduling & Proposal Tools (`backend/app/agents/tools/action_tools.py`)
| Tool Name | Purpose | Allowed Roles |
| :--- | :--- | :--- |
| `check_scheduling_availability` | Read-only `SchedulingService` conflict check across team, venue, internal opponent, and players with explicit external-availability caveat | `match`: Team `manager`, `admin`; `training`: Team `manager`, `coach`, `admin` |
| `propose_schedule_match` | Validates `MatchCreate`, internal opponent auth, conflicts, and creates `pending` row in `ai_pending_actions` (15-min TTL) | Team `manager`, `admin` |
| `propose_schedule_training` | Validates `TrainingSessionCreate`, coach/participants, conflicts, and creates `pending` row in `ai_pending_actions` | Team `manager`, `coach`, `admin` |

### Coaching, Analytics & Plan Tools (`backend/app/agents/tools/coaching_tools.py`)
| Tool Name | Purpose | Allowed Roles |
| :--- | :--- | :--- |
| `analyze_player_performance` | Runs deterministic `AnalysisEngineService` + `StrengthWeaknessService` player assessment with sample-sufficiency checks | `admin`, `manager`, `coach`, Self (`player`) |
| `propose_training_plan` | Generates draft personalized cricket drill plan (with injury low-intensity guard) & creates `pending` `save_training_plan` action | Team `manager`, `coach`, `admin` |
| `propose_approve_training_plan` | Prepares confirmation-gated `approve_training_plan` action for an existing draft plan | Team `manager`, `coach`, `admin` |
| `propose_schedule_training_plan` | Checks conflicts and prepares confirmation-gated `schedule_training_plan` action to create a linked session | Team `manager`, `coach`, `admin` |
| `analyze_team_performance` | Runs deterministic `TeamAnalysisService` outcomes, format breakdown, concentration, and attendance trends | Team Member, `admin` |
| `compare_team_players` | Side-by-side comparison of 2–5 team players in a consistent format with role/sample mismatch warnings | Team `manager`, `coach`, `admin` |
| `track_training_progress` | Compares baseline vs post-plan metrics & linked training attendance without spurious causal claims | `admin`, `manager`, `coach`, Self (`player`) |

## 4. Human Confirmation & Idempotency Lifecycle
- Gemini cannot mutate `matches`, `training_sessions`, or `training_plans` directly (`execute_confirmed_schedule_action` is excluded from `ALL_AGENT_TOOLS` and gated by `confirmation_verified=True`).
- Executing a proposal (`schedule_match`, `schedule_training`, `save_training_plan`, `approve_training_plan`, `schedule_training_plan`) requires an authenticated, CSRF-protected `POST /api/v1/ai/actions/{action_id}/confirm` request from the owning user.
- Confirmation revalidates live role & team membership, atomically claims `pending -> executing` inside `BEGIN IMMEDIATE` SQLite transactions (preventing duplicate concurrent execution), re-checks scheduling conflicts, and updates `confirmed` or `failed`.
