"""Milestone 5.3 tests for availability checks, match/training proposals, timezone resolution, and RBAC."""

from fastapi.testclient import TestClient
import pytest

from app.agents.context import AgentExecutionContext, bind_execution_context
from app.agents.tools.action_tools import (
    ACTION_TOOLS,
    check_scheduling_availability,
    execute_confirmed_schedule_action,
    propose_schedule_match,
    propose_schedule_training,
)
from app.core.exceptions import AuthorizationError
from app.models.domain import UserRole
from app.repositories.sqlite_db import SqliteDatabase
from app.repositories.user_repository import SqliteUserRepository
from tests.conftest import login_as


def test_availability_timezone_resolution_conflicts_and_proposals_no_mutation(
    client: TestClient, test_db: SqliteDatabase, create_user
) -> None:
    mgr = create_user(email="act-mgr@example.com", role=UserRole.MANAGER)
    coach = create_user(email="act-coach@example.com", role=UserRole.COACH)
    other_mgr = create_user(email="act-other-mgr@example.com", role=UserRole.MANAGER)

    hdr_mgr = login_as(client, email=mgr.email)
    team_id = client.post(
        "/api/v1/teams",
        json={"name": "Action XI", "coach_user_ids": [coach.user_id]},
        headers=hdr_mgr,
    ).json()["team_id"]
    player = client.post(
        f"/api/v1/teams/{team_id}/players",
        json={"full_name": "Hardik Test", "playing_role": "all_rounder"},
        headers=hdr_mgr,
    ).json()

    # Existing match occupying Central Ground on 2026-12-22 10:00Z-14:00Z
    client.post(
        f"/api/v1/teams/{team_id}/matches",
        json={
            "opponent_name": "Existing Rivals",
            "format": "T20",
            "venue": "Central Ground",
            "start_time": "2026-12-22T10:00:00Z",
            "end_time": "2026-12-22T14:00:00Z",
        },
        headers=hdr_mgr,
    )

    # Other team managed by other_mgr at Shared Stadium on 2026-12-23 10:00Z-13:00Z
    hdr_other = login_as(client, email=other_mgr.email)
    other_team_id = client.post(
        "/api/v1/teams", json={"name": "Private Rivals XI"}, headers=hdr_other
    ).json()["team_id"]
    client.post(
        f"/api/v1/teams/{other_team_id}/matches",
        json={
            "opponent_name": "Secret Opponent",
            "format": "T20",
            "venue": "Shared Stadium",
            "start_time": "2026-12-23T10:00:00Z",
            "end_time": "2026-12-23T13:00:00Z",
        },
        headers=hdr_other,
    )

    user_repo = SqliteUserRepository(test_db)
    ctx_mgr = AgentExecutionContext.from_db(
        test_db,
        current_user=user_repo.get_by_id(mgr.user_id),
        team_id=team_id,
        timezone="Asia/Kolkata",
    )

    with bind_execution_context(ctx_mgr):
        # Relative text rejected so assistant asks user for exact date/time
        rel = check_scheduling_availability(
            event_type="match",
            start_time="next Friday 4pm",
            end_time="next Friday 8pm",
            venue="Central Ground",
        )
        assert rel["status"] == "error"
        assert rel["error_type"] == "validation_error"
        assert "clarify" in rel["message"].lower()

        # Overlapping time window triggers conflict
        overlap = check_scheduling_availability(
            event_type="match",
            start_time="2026-12-22T11:00:00Z",
            end_time="2026-12-22T13:00:00Z",
            venue="Central Ground",
        )
        assert overlap["status"] == "error"
        assert overlap["error_type"] == "conflict"

        # Cross-team venue conflict stays privacy-safe (never reveals Private Rivals XI / Secret Opponent)
        venue_busy = check_scheduling_availability(
            event_type="training",
            start_time="2026-12-23T11:00:00Z",
            end_time="2026-12-23T12:30:00Z",
            venue="Shared Stadium",
        )
        assert venue_busy["status"] == "error"
        assert venue_busy["error_type"] == "conflict"
        assert "Private Rivals XI" not in venue_busy["message"]
        assert "Secret Opponent" not in venue_busy["message"]

        # Unauthorized internal opponent team rejected
        opp_denied = check_scheduling_availability(
            event_type="match",
            start_time="2026-12-24T10:00:00Z",
            end_time="2026-12-24T14:00:00Z",
            venue="Main Oval",
            opponent_team_id=other_team_id,
        )
        assert opp_denied["status"] == "error"
        assert opp_denied["error_type"] == "forbidden"

        # Naive local datetime resolved using explicit user timezone Asia/Kolkata (+05:30) -> UTC
        # 2026-12-24 14:30 IST == 2026-12-24T09:00:00+00:00
        avail = check_scheduling_availability(
            event_type="match",
            start_time="2026-12-24T14:30:00",
            end_time="2026-12-24T18:30:00",
            venue="Main Oval",
        )
        assert avail["status"] == "available"
        assert avail["start_time"] == "2026-12-24T09:00:00+00:00"
        assert avail["end_time"] == "2026-12-24T13:00:00+00:00"
        assert "external" in avail["external_caveat"].lower()

        # Custom format requires custom_overs
        bad_custom = propose_schedule_match(
            opponent_name="Metro XI",
            format="Custom",
            venue="Main Oval",
            start_time="2026-12-24T14:30:00",
            end_time="2026-12-24T18:30:00",
        )
        assert bad_custom["status"] == "error"
        assert bad_custom["error_type"] == "validation_error"

        # Valid match proposal is prepared without mutating DB
        match_prop = propose_schedule_match(
            opponent_name="Metro XI",
            format="T20",
            venue="Main Oval",
            start_time="2026-12-24T14:30:00",
            end_time="2026-12-24T18:30:00",
        )
        assert match_prop["status"] == "proposal_prepared"
        assert match_prop["confirmation_required"] is True
        assert match_prop["execution_enabled"] is False
        assert match_prop["payload"]["start_time"] == "2026-12-24T09:00:00+00:00"

        # Valid training proposal is prepared without mutating DB
        train_prop = propose_schedule_training(
            title="Powerplay Tactics",
            training_type="batting",
            venue="Academy Nets",
            start_time="2026-12-25T10:00:00",
            end_time="2026-12-25T12:00:00",
            coach_user_id=coach.user_id,
            participant_player_ids=[player["player_id"]],
        )
        assert train_prop["status"] == "proposal_prepared"
        assert train_prop["confirmation_required"] is True
        assert train_prop["execution_enabled"] is False

        # Confirmed execution remains blocked unless verification flag is explicitly provided by 5.4
        assert execute_confirmed_schedule_action not in ACTION_TOOLS
        with pytest.raises(AuthorizationError):
            execute_confirmed_schedule_action(
                ctx_mgr,
                action_type="schedule_match",
                payload=match_prop["payload"],
                confirmation_verified=False,
            )

    # Confirm zero database mutations occurred from proposals
    login_as(client, email=mgr.email)
    assert len(client.get(f"/api/v1/teams/{team_id}/matches").json()) == 1
    assert len(client.get(f"/api/v1/teams/{team_id}/training/sessions").json()) == 0


def test_action_tools_rbac_for_coach_and_player(
    client: TestClient, test_db: SqliteDatabase, create_user
) -> None:
    mgr = create_user(email="act-rbac-mgr@example.com", role=UserRole.MANAGER)
    coach = create_user(email="act-rbac-coach@example.com", role=UserRole.COACH)
    player_user = create_user(email="act-rbac-player@example.com", role=UserRole.PLAYER)

    hdr_mgr = login_as(client, email=mgr.email)
    team_id = client.post(
        "/api/v1/teams",
        json={"name": "RBAC Action XI", "coach_user_ids": [coach.user_id]},
        headers=hdr_mgr,
    ).json()["team_id"]
    client.post(
        f"/api/v1/teams/{team_id}/players",
        json={"full_name": "Linked Player", "playing_role": "batsman", "linked_user_id": player_user.user_id},
        headers=hdr_mgr,
    )

    user_repo = SqliteUserRepository(test_db)

    # Coach: permitted for training availability/proposal, blocked from match scheduling
    ctx_coach = AgentExecutionContext.from_db(
        test_db, current_user=user_repo.get_by_id(coach.user_id), team_id=team_id
    )
    with bind_execution_context(ctx_coach):
        assert (
            check_scheduling_availability(
                event_type="match",
                start_time="2026-12-26T10:00:00Z",
                end_time="2026-12-26T13:00:00Z",
                venue="Oval",
            )["error_type"]
            == "forbidden"
        )
        assert (
            propose_schedule_match(
                opponent_name="Rivals",
                format="T20",
                venue="Oval",
                start_time="2026-12-26T10:00:00Z",
                end_time="2026-12-26T13:00:00Z",
            )["error_type"]
            == "forbidden"
        )
        train_ok = propose_schedule_training(
            title="Bowling Drills",
            training_type="bowling",
            venue="Nets B",
            start_time="2026-12-26T10:00:00Z",
            end_time="2026-12-26T12:00:00Z",
        )
        assert train_ok["status"] == "proposal_prepared"

    # Player: blocked from all availability and scheduling proposal tools
    ctx_player = AgentExecutionContext.from_db(
        test_db, current_user=user_repo.get_by_id(player_user.user_id), team_id=team_id
    )
    with bind_execution_context(ctx_player):
        for res in (
            check_scheduling_availability(
                event_type="training",
                start_time="2026-12-26T10:00:00Z",
                end_time="2026-12-26T12:00:00Z",
                venue="Nets B",
            ),
            propose_schedule_match(
                opponent_name="Rivals",
                format="T20",
                venue="Oval",
                start_time="2026-12-26T10:00:00Z",
                end_time="2026-12-26T13:00:00Z",
            ),
            propose_schedule_training(
                title="Private Nets",
                training_type="batting",
                venue="Nets B",
                start_time="2026-12-26T10:00:00Z",
                end_time="2026-12-26T12:00:00Z",
            ),
        ):
            assert res["status"] == "error"
            assert res["error_type"] == "forbidden"
