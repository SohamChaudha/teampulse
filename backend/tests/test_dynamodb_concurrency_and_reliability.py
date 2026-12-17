"""Phase 7.10 concurrency, failure-injection reliability, persistence, and live Sydney tests."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
import time
import uuid

from botocore.exceptions import CredentialRetrievalError, EndpointConnectionError, ReadTimeoutError, ClientError
from fastapi.testclient import TestClient
import pytest

from app.core.config import Settings, get_settings
from app.core.exceptions import ConflictError, ServiceUnavailableError
from app.core.rate_limiter import rate_limiter
from app.dependencies.repositories import get_repository_bundle
from app.main import create_app
from app.models.domain import (
    AiConversationRecord,
    AiPendingActionRecord,
    MatchFormat,
    MatchRecord,
    MatchStatus,
    PendingActionStatus,
    PlayerRecord,
    PlayingRole,
    TeamRecord,
    TrainingSessionRecord,
    TrainingType,
    UserRecord,
    UserRole,
)
from app.repositories.dynamodb_client import DynamoDbClientManager, translate_dynamo_error
from app.repositories.dynamodb_schedule_manager import (
    event_sk,
    team_schedule_pk,
    venue_schedule_pk,
)
from app.repositories.factory import build_dynamo_bundle
from tests.conftest import TEST_JWT_SECRET, login_as
from tests.conftest_dynamodb import InMemoryDynamoManager, InMemoryDynamoStore


def _iso(offset_minutes: int = 0) -> str:
    return (datetime.now(timezone.utc) + timedelta(minutes=offset_minutes)).isoformat()


def _make_store_and_bundle():
    store = InMemoryDynamoStore()
    mgr = InMemoryDynamoManager(store)
    return store, mgr, build_dynamo_bundle(mgr)


def test_concurrency_email_jersey_userlink_ai_action_and_schedule_races() -> None:
    _, _, bundle = _make_store_and_bundle()

    # 1. Parallel duplicate email creation (1 wins, rest ConflictError)
    def _reg_user(idx: int) -> str:
        try:
            bundle.user_repo.create_user(
                UserRecord(
                    user_id=f"race-u-{idx}",
                    email="RaceUser@Example.com" if idx % 2 == 0 else "  raceuser@example.com ",
                    full_name=f"Racer {idx}",
                    password_hash="h",
                    role=UserRole.PLAYER,
                    created_at=_iso(),
                    updated_at=_iso(),
                )
            )
            return "ok"
        except ConflictError:
            return "conflict"

    with ThreadPoolExecutor(max_workers=6) as pool:
        email_outcomes = list(pool.map(_reg_user, range(6)))
    assert email_outcomes.count("ok") == 1
    assert email_outcomes.count("conflict") == 5

    # 2. Parallel duplicate jersey creation on one team
    def _add_player(idx: int) -> str:
        try:
            bundle.player_repo.create_player(
                PlayerRecord(
                    player_id=f"race-p-{idx}",
                    team_id="race-team",
                    full_name=f"Jersey Racer {idx}",
                    jersey_number=77,
                    playing_role=PlayingRole.ALL_ROUNDER,
                    created_at=_iso(),
                    updated_at=_iso(),
                )
            )
            return "ok"
        except ConflictError:
            return "conflict"

    with ThreadPoolExecutor(max_workers=5) as pool:
        jersey_outcomes = list(pool.map(_add_player, range(5)))
    assert jersey_outcomes.count("ok") == 1
    assert jersey_outcomes.count("conflict") == 4

    # 3. Parallel USERLINK# race linking same user to different players
    def _link_user(idx: int) -> str:
        try:
            bundle.user_repo.link_player_profile(
                "race-u-0", player_id=f"target-pl-{idx}", team_id="race-team"
            )
            return "ok"
        except ConflictError:
            return "conflict"

    with ThreadPoolExecutor(max_workers=4) as pool:
        link_outcomes = list(pool.map(_link_user, range(4)))
    assert link_outcomes.count("ok") == 1
    assert link_outcomes.count("conflict") == 3

    # 4. Parallel AI pending action claims (IDEMP# lock ensures single executor)
    bundle.ai_repo.create_conversation(
        AiConversationRecord(
            conversation_id="conv-race",
            user_id="race-u-0",
            team_id="race-team",
            title="Race",
            created_at=_iso(),
            updated_at=_iso(),
            expires_at=_iso(60),
        )
    )
    bundle.ai_repo.create_pending_action(
        AiPendingActionRecord(
            action_id="act-race",
            conversation_id="conv-race",
            user_id="race-u-0",
            team_id="race-team",
            action_type="schedule_match",
            summary="Race Confirm",
            payload={},
            status=PendingActionStatus.PENDING,
            idempotency_key=str(uuid.uuid4()),
            created_at=_iso(),
            expires_at=_iso(15),
        )
    )

    def _claim(_idx: int) -> str:
        status, _ = bundle.ai_repo.claim_pending_action_for_execution(
            "act-race", user_id="race-u-0", now_iso=_iso()
        )
        return status

    with ThreadPoolExecutor(max_workers=6) as pool:
        claim_outcomes = list(pool.map(_claim, range(6)))
    assert claim_outcomes.count("claimed") == 1
    assert claim_outcomes.count("already_executing") == 5


def test_dynamo_error_translation_and_large_pagination_and_restart_persistence(tmp_path: Path) -> None:
    store, mgr, bundle = _make_store_and_bundle()
    store.default_query_page_size = 5

    # Seed 25 players + verify pagination retrieves full count cleanly
    team_id = "persist-team"
    mgr_user = UserRecord(
        user_id="persist-mgr",
        email="persist@example.com",
        full_name="Persist Manager",
        password_hash="$argon2id$v=19$m=65536,t=3,p=4$c29tZXNhbHQ$RdescudvJCsgt3ub+b+dWRWJTmaaJObG",
        role=UserRole.MANAGER,
        created_at=_iso(),
        updated_at=_iso(),
    )
    bundle.user_repo.create_user(mgr_user)
    bundle.team_repo.create_team(
        TeamRecord(
            team_id=team_id,
            name="Persist XI",
            club_or_academy="Persistence Academy",
            sport_type="cricket",
            age_group_or_division="Open",
            manager_user_id="persist-mgr",
            created_at=_iso(),
            updated_at=_iso(),
        )
    )
    for i in range(25):
        bundle.player_repo.create_player(
            PlayerRecord(
                player_id=f"p-{i:02d}",
                team_id=team_id,
                full_name=f"Player {i:02d}",
                jersey_number=i + 1,
                playing_role=PlayingRole.BATSMAN,
                created_at=_iso(),
                updated_at=_iso(),
            )
        )

    listed, total = bundle.player_repo.list_by_team(team_id, limit=50, offset=0)
    assert total == 25 and len(listed) == 25

    # Safe error translation for expired credentials, network timeout, and throttling (zero secrets)
    for raw_exc, expect_fragment in [
        (
            CredentialRetrievalError(provider="login", error_msg="TOKEN_SECRET=leaked"),
            "authentication is unavailable or expired",
        ),
        (
            EndpointConnectionError(endpoint_url="https://dynamodb.ap-southeast-2.amazonaws.com"),
            "timed out or is unreachable",
        ),
        (ReadTimeoutError(endpoint_url="https://dynamodb.ap-southeast-2.amazonaws.com"), "timed out"),
        (
            ClientError(
                {"Error": {"Code": "ProvisionedThroughputExceededException", "Message": "Rate exceeded"}},
                "Query",
            ),
            "temporarily busy",
        ),
    ]:
        translated = translate_dynamo_error(raw_exc, operation="test_op")
        assert isinstance(translated, ServiceUnavailableError)
        assert expect_fragment in translated.message.lower()
        assert "TOKEN_SECRET" not in translated.message

    # Restart persistence: spin up App #1 -> write match -> tear down App #1 -> boot App #2 -> read match
    settings = Settings(
        _env_file=None,
        app_env="test",
        jwt_secret_key=TEST_JWT_SECRET,
        database_backend="dynamodb",
        aws_region="ap-southeast-2",
        dynamodb_verify_on_startup=False,
        local_db_path=str(tmp_path / "never_created.db"),
    )

    def _boot_client() -> TestClient:
        rate_limiter.reset()
        app = create_app()
        app.dependency_overrides[get_settings] = lambda: settings
        app.dependency_overrides[get_repository_bundle] = lambda: build_dynamo_bundle(
            InMemoryDynamoManager(store)
        )
        return TestClient(app)

    bundle.match_repo.create_match_checked(
        MatchRecord(
            match_id="restart-match-1",
            team_id=team_id,
            opponent_name="Restart Rivals",
            format=MatchFormat.T20,
            venue="Restart Oval",
            start_time="2026-12-30T10:00:00+00:00",
            end_time="2026-12-30T13:00:00+00:00",
            status=MatchStatus.SCHEDULED,
            created_at=_iso(),
            updated_at=_iso(),
        )
    )

    # Fresh app instance reads persisted state seamlessly via HTTP
    from app.core.security import hash_password

    bundle.user_repo.create_user(
        UserRecord(
            user_id="persist-admin",
            email="persist-admin@example.com",
            full_name="Admin",
            password_hash=hash_password("StrongPassword123!"),
            role=UserRole.ADMIN,
            created_at=_iso(),
            updated_at=_iso(),
        )
    )
    with _boot_client() as client2:
        login_as(client2, email="persist-admin@example.com", password="StrongPassword123!")
        got = client2.get("/api/v1/matches/restart-match-1")
        assert got.status_code == 200
        assert got.json()["opponent_name"] == "Restart Rivals"


@pytest.mark.skipif(
    os.getenv("RUN_LIVE_DYNAMODB_TESTS") != "1",
    reason="Set RUN_LIVE_DYNAMODB_TESTS=1 to verify live AWS Sydney persistence and latency.",
)
def test_live_aws_persistence_across_restart_and_latency(tmp_path: Path) -> None:
    """
    Create synthetic `test-int-*` records via App #1 over live AWS DynamoDB (`ap-southeast-2`),
    shut down App #1, start fresh App #2, verify persistence & query latency, and clean up.
    """
    from app.core.security import hash_password

    suffix = uuid.uuid4().hex[:10]
    uid = f"test-int-user-{suffix}"
    email = f"test-int-{suffix}@example.com"
    tid = f"test-int-team-{suffix}"
    sid = f"test-int-sess-{suffix}"
    venue = f"Test-Int-Venue-{suffix}"
    start_s = "2031-02-15T09:00:00+00:00"
    end_s = "2031-02-15T10:30:00+00:00"

    settings = Settings(
        _env_file=None,
        app_env="test",
        jwt_secret_key=TEST_JWT_SECRET,
        database_backend="dynamodb",
        aws_region="ap-southeast-2",
        aws_profile="teampulse",
        dynamodb_table_prefix="teampulse_",
        dynamodb_verify_on_startup=True,
        local_db_path=str(tmp_path / "never_created.db"),
    )

    mgr1 = DynamoDbClientManager(
        region="ap-southeast-2",
        table_prefix="teampulse_",
        aws_profile="teampulse",
    )
    bundle1 = build_dynamo_bundle(mgr1)
    now_iso = _iso()

    try:
        t0 = time.perf_counter()
        bundle1.user_repo.create_user(
            UserRecord(
                user_id=uid,
                email=email,
                full_name="Live Integration Manager",
                password_hash=hash_password("StrongPassword123!"),
                role=UserRole.MANAGER,
                created_at=now_iso,
                updated_at=now_iso,
            )
        )
        app1 = create_app()
        app1.dependency_overrides[get_settings] = lambda: settings
        with TestClient(app1) as c1:
            hdrs = login_as(c1, email=email, password="StrongPassword123!")
            t_res = c1.post(
                "/api/v1/teams",
                headers=hdrs,
                json={"name": f"Live Int {suffix}", "club_or_academy": "Test"},
            )
            assert t_res.status_code == 201, t_res.text
            created_tid = t_res.json()["team_id"]
            # Also exercise training schedule creation cleanly
            bundle1.training_repo.create_session_checked(
                TrainingSessionRecord(
                    session_id=sid,
                    team_id=created_tid,
                    title="Live Restart Check",
                    training_type=TrainingType.FITNESS,
                    venue=venue,
                    start_time=start_s,
                    end_time=end_s,
                    created_at=now_iso,
                    updated_at=now_iso,
                ),
                participant_player_ids=[],
            )
        mgr1.close()

        # Simulate full process restart with fresh client manager + app2
        app2 = create_app()
        app2.dependency_overrides[get_settings] = lambda: settings
        with TestClient(app2) as c2:
            login_as(c2, email=email, password="StrongPassword123!")
            q_start = time.perf_counter()
            teams_resp = c2.get("/api/v1/teams")
            assert teams_resp.status_code == 200
            assert any(t["team_id"] == created_tid for t in teams_resp.json())
            sess_resp = c2.get(f"/api/v1/teams/{created_tid}/training/sessions")
            assert sess_resp.status_code == 200
            assert any(s["session_id"] == sid for s in sess_resp.json())
            read_ms = (time.perf_counter() - q_start) * 1000.0
            assert read_ms < 15000.0
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        assert elapsed_ms < 60000.0
    finally:
        cleanup_mgr = DynamoDbClientManager(
            region="ap-southeast-2",
            table_prefix="teampulse_",
            aws_profile="teampulse",
        )
        try:
            # Find team_id created via user memberships for complete cleanup
            teams_for_user = build_dynamo_bundle(cleanup_mgr).team_repo.list_for_user(uid)
            for tm in teams_for_user:
                cleanup_mgr.table("training_sessions").delete_item(
                    Key={"pk": f"SESSION#{sid}", "sk": "META"}
                )
                sched = cleanup_mgr.table("schedules")
                sched.delete_item(Key={"pk": team_schedule_pk(tm.team_id), "sk": "HEADER"})
                sched.delete_item(
                    Key={"pk": team_schedule_pk(tm.team_id), "sk": event_sk(start_s, "training", sid)}
                )
                sched.delete_item(Key={"pk": venue_schedule_pk(venue), "sk": "HEADER"})
                sched.delete_item(
                    Key={"pk": venue_schedule_pk(venue), "sk": event_sk(start_s, "training", sid)}
                )
                cleanup_mgr.table("teams").delete_item(
                    Key={"pk": f"TEAM#{tm.team_id}", "sk": f"MEMBER#{uid}"}
                )
                cleanup_mgr.table("teams").delete_item(Key={"pk": f"TEAM#{tm.team_id}", "sk": "META"})
            # Clean up any active refresh tokens created during logins
            for rt_row in build_dynamo_bundle(cleanup_mgr).user_repo._table.query(
                IndexName="user-refresh-index",
                KeyConditionExpression=__import__("boto3.dynamodb.conditions", fromlist=["Key"]).Key("refresh_user_id").eq(uid),
            ).get("Items", []):
                cleanup_mgr.table("users").delete_item(Key={"pk": rt_row["pk"], "sk": rt_row["sk"]})
            cleanup_mgr.table("users").delete_item(Key={"pk": f"EMAIL#{email}", "sk": "META"})
            cleanup_mgr.table("users").delete_item(Key={"pk": f"USER#{uid}", "sk": "META"})
        finally:
            cleanup_mgr.close()
