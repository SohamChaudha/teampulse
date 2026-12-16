"""Milestone 5.5 tests for FastAPI AI endpoints, ADK sessions, isolation, limits, and errors."""

import asyncio
from pathlib import Path
from types import SimpleNamespace

from fastapi.testclient import TestClient
from google.genai import types
import pytest

from app.agents.tools.action_tools import propose_schedule_match
from app.agents.tools.read_tools import get_team_overview
from app.core.config import Settings, get_settings
from app.main import create_app
from app.models.domain import UserRole
from app.repositories.sqlite_db import SqliteDatabase
from tests.conftest import login_as


def _fake_adk_event(*, fn_resp_name: str | None = None, fn_resp_data: dict | None = None, text: str | None = None):
    return SimpleNamespace(
        get_function_calls=lambda: [],
        get_function_responses=(
            lambda: [SimpleNamespace(name=fn_resp_name, response=fn_resp_data)]
            if fn_resp_name and fn_resp_data is not None
            else []
        ),
        is_final_response=lambda: text is not None,
        content=types.Content(role="model", parts=[types.Part(text=text)]) if text is not None else None,
    )


def test_ai_endpoints_require_auth_csrf_and_team_membership(
    client: TestClient, create_user
) -> None:
    mgr = create_user(email="api55-mgr@example.com", role=UserRole.MANAGER)
    outsider = create_user(email="api55-out@example.com", role=UserRole.MANAGER)

    assert client.get("/api/v1/ai/conversations").status_code == 401
    assert client.get("/api/v1/ai/conversations/conv-1").status_code == 401
    assert client.post("/api/v1/ai/conversations", json={"team_id": "t1"}).status_code == 403

    hdr_mgr = login_as(client, email=mgr.email)
    team_id = client.post("/api/v1/teams", json={"name": "API XI"}, headers=hdr_mgr).json()["team_id"]

    # Missing CSRF rejected
    assert client.post("/api/v1/ai/conversations", json={"team_id": team_id}).status_code == 403

    # Invalid timezone & extra field rejected
    assert (
        client.post(
            "/api/v1/ai/conversations",
            json={"team_id": team_id, "timezone": "Invalid/Zone"},
            headers=hdr_mgr,
        ).status_code
        == 422
    )

    # Outsider cannot create conversation for another team
    hdr_out = login_as(client, email=outsider.email)
    assert (
        client.post(
            "/api/v1/ai/conversations",
            json={"team_id": team_id},
            headers=hdr_out,
        ).status_code
        == 403
    )


def test_ai_conversation_cross_user_isolation_and_delete(
    client: TestClient, test_settings: Settings, create_user
) -> None:
    admin = create_user(email="iso-admin@example.com", role=UserRole.ADMIN)
    mgr = create_user(email="iso-mgr@example.com", role=UserRole.MANAGER)
    coach = create_user(email="iso-coach@example.com", role=UserRole.COACH)

    hdr_admin = login_as(client, email=admin.email)
    team_id = client.post(
        "/api/v1/teams",
        json={"name": "Session Iso XI", "manager_user_id": mgr.user_id, "coach_user_ids": [coach.user_id]},
        headers=hdr_admin,
    ).json()["team_id"]

    hdr_coach = login_as(client, email=coach.email)
    conv_resp = client.post(
        "/api/v1/ai/conversations",
        json={"team_id": team_id, "title": "Coach Notes", "timezone": "UTC"},
        headers=hdr_coach,
    )
    assert conv_resp.status_code == 201
    conv_id = conv_resp.json()["conversation_id"]

    # Even same-team Manager or Admin cannot read/message/delete Coach's conversation
    hdr_mgr = login_as(client, email=mgr.email)
    assert client.get("/api/v1/ai/conversations").json() == []
    assert client.get(f"/api/v1/ai/conversations/{conv_id}").status_code == 403
    assert (
        client.post(
            f"/api/v1/ai/conversations/{conv_id}/messages",
            json={"content": "hello"},
            headers=hdr_mgr,
        ).status_code
        == 403
    )
    assert client.delete(f"/api/v1/ai/conversations/{conv_id}", headers=hdr_mgr).status_code == 403

    # Removing coach from team revokes access to their conversation
    hdr_admin = login_as(client, email=admin.email)
    client.put(f"/api/v1/teams/{team_id}", json={"coach_user_ids": []}, headers=hdr_admin)

    hdr_coach = login_as(client, email=coach.email)
    assert client.get(f"/api/v1/ai/conversations/{conv_id}").status_code == 403

    # Owner delete works even after team removal
    assert client.delete(f"/api/v1/ai/conversations/{conv_id}", headers=hdr_coach).status_code == 200
    assert client.get(f"/api/v1/ai/conversations/{conv_id}").status_code == 404
    assert Path(test_settings.ai_sessions_db_path).exists()


def test_ai_chat_missing_credentials_timeout_and_rate_limit(
    test_settings: Settings, test_db: SqliteDatabase, create_user, monkeypatch: pytest.MonkeyPatch
) -> None:
    mgr = create_user(email="err55-mgr@example.com", role=UserRole.MANAGER)

    # 1. Missing Gemini credentials -> 503 while /health stays 200
    no_key_settings = test_settings.model_copy(
        update={"google_api_key": "", "rate_limit_ai_max_attempts": 2}
    )
    app = create_app()
    app.dependency_overrides[get_settings] = lambda: no_key_settings
    with TestClient(app) as client:
        hdr = login_as(client, email=mgr.email)
        team_id = client.post("/api/v1/teams", json={"name": "NoKey XI"}, headers=hdr).json()["team_id"]
        conv_id = client.post(
            "/api/v1/ai/conversations", json={"team_id": team_id}, headers=hdr
        ).json()["conversation_id"]

        res_503 = client.post(
            f"/api/v1/ai/conversations/{conv_id}/messages",
            json={"content": "Show team summary"},
            headers=hdr,
        )
        assert res_503.status_code == 503
        assert client.get("/health").status_code == 200
        # 2nd attempt hits AI rate limit -> 429 on 3rd attempt
        res_429 = client.post(
            f"/api/v1/ai/conversations/{conv_id}/messages",
            json={"content": "Show team summary again"},
            headers=hdr,
        )
        assert res_429.status_code == 503
        res_limited = client.post(
            f"/api/v1/ai/conversations/{conv_id}/messages",
            json={"content": "Third request"},
            headers=hdr,
        )
        assert res_limited.status_code == 429
    app.dependency_overrides.clear()

    # 2. Timeout -> 504
    timeout_settings = test_settings.model_copy(update={"rate_limit_ai_max_attempts": 10})
    app2 = create_app()
    app2.dependency_overrides[get_settings] = lambda: timeout_settings

    async def _slow_run(self, **_kwargs):
        raise asyncio.TimeoutError()
        yield  # pragma: no cover

    monkeypatch.setattr("app.services.ai_chat_service.Runner.run_async", _slow_run)
    with TestClient(app2) as client2:
        hdr2 = login_as(client2, email=mgr.email)
        team_id2 = client2.get("/api/v1/teams").json()[0]["team_id"]
        conv_id2 = client2.post(
            "/api/v1/ai/conversations", json={"team_id": team_id2}, headers=hdr2
        ).json()["conversation_id"]
        res_504 = client2.post(
            f"/api/v1/ai/conversations/{conv_id2}/messages",
            json={"content": "Show overview"},
            headers=hdr2,
        )
        assert res_504.status_code == 504
    app2.dependency_overrides.clear()


def test_ai_chat_api_end_to_end_read_proposal_confirm_and_reject(
    client: TestClient, test_settings: Settings, create_user, monkeypatch: pytest.MonkeyPatch
) -> None:
    mgr = create_user(email="e2e55-mgr@example.com", role=UserRole.MANAGER)
    hdr = login_as(client, email=mgr.email)
    team_id = client.post("/api/v1/teams", json={"name": "E2E Cricket XI"}, headers=hdr).json()[
        "team_id"
    ]
    conv_id = client.post(
        "/api/v1/ai/conversations",
        json={"team_id": team_id, "timezone": "Asia/Kolkata"},
        headers=hdr,
    ).json()["conversation_id"]

    async def _mock_run_async(self, *, new_message, **_kwargs):
        prompt_text = new_message.parts[0].text
        if "overview" in prompt_text.lower():
            ov = get_team_overview()
            yield _fake_adk_event(
                fn_resp_name="get_team_overview",
                fn_resp_data=ov,
                text=f"Team {ov['data']['team']['name']} has {ov['data']['matches_played']} completed matches.",
            )
            return

        if "schedule" in prompt_text.lower():
            day = "31" if "another" in prompt_text.lower() else "30"
            prop = propose_schedule_match(
                opponent_name="Harbor XI" if day == "30" else "Metro XI",
                format="T20",
                venue="Sunset Oval",
                start_time=f"2026-12-{day}T15:30:00",
                end_time=f"2026-12-{day}T19:30:00",
            )
            yield _fake_adk_event(
                fn_resp_name="propose_schedule_match",
                fn_resp_data=prop,
                text="Prepared match proposal against Harbor XI. Confirm when ready.",
            )

    monkeypatch.setattr("app.services.ai_chat_service.Runner.run_async", _mock_run_async)

    # Turn 1: Read tool via chat
    turn1 = client.post(
        f"/api/v1/ai/conversations/{conv_id}/messages",
        json={"content": "Give me our team overview"},
        headers=hdr,
    )
    assert turn1.status_code == 200
    body1 = turn1.json()
    assert "E2E Cricket XI" in body1["assistant_message"]["content"]
    assert body1["pending_action"] is None
    assert body1["tool_results"][0]["tool"] == "get_team_overview"

    # Turn 2: Proposal via chat (must NOT create match yet)
    turn2 = client.post(
        f"/api/v1/ai/conversations/{conv_id}/messages",
        json={"content": "Schedule a T20 match vs Harbor XI"},
        headers=hdr,
    )
    assert turn2.status_code == 200
    body2 = turn2.json()
    action = body2["pending_action"]
    assert action is not None
    assert action["status"] == "pending"
    assert len(client.get(f"/api/v1/teams/{team_id}/matches").json()) == 0

    # Confirm via authenticated REST endpoint with CSRF -> creates match once
    confirm_resp = client.post(
        f"/api/v1/ai/actions/{action['action_id']}/confirm", headers=hdr
    )
    assert confirm_resp.status_code == 200
    assert confirm_resp.json()["action"]["status"] == "confirmed"
    matches = client.get(f"/api/v1/teams/{team_id}/matches").json()
    assert len(matches) == 1
    assert matches[0]["opponent_name"] == "Harbor XI"

    # Duplicate confirm returns 409
    assert (
        client.post(f"/api/v1/ai/actions/{action['action_id']}/confirm", headers=hdr).status_code
        == 409
    )

    # Reject flow on another proposal
    turn3 = client.post(
        f"/api/v1/ai/conversations/{conv_id}/messages",
        json={"content": "Schedule another match"},
        headers=hdr,
    )
    action2 = turn3.json()["pending_action"]
    reject_resp = client.post(
        f"/api/v1/ai/actions/{action2['action_id']}/reject", headers=hdr
    )
    assert reject_resp.status_code == 200
    assert reject_resp.json()["action"]["status"] == "rejected"

    # Conversation detail persists messages, actions, and ADK session file
    detail = client.get(f"/api/v1/ai/conversations/{conv_id}")
    assert detail.status_code == 200
    assert len(detail.json()["messages"]) >= 6
    assert len(detail.json()["actions"]) == 2
    assert Path(test_settings.ai_sessions_db_path).exists()
