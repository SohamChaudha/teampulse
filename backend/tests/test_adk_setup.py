"""Milestone 5.1 tests for Google ADK setup, model configurability, and credential fallback."""

import asyncio
import os
from pathlib import Path
from types import SimpleNamespace

from fastapi.testclient import TestClient
from google.genai import types
import pytest

from app.agents.agent_factory import create_teampulse_agent, ensure_gemini_configured
from app.agents.smoke_check import get_cricket_system_check, run_adk_smoke_async
from app.core.config import Settings, get_settings
from app.core.exceptions import ServiceUnavailableError


def test_gemini_model_is_configurable_and_uses_supported_default(tmp_path: Path) -> None:
    empty_env = tmp_path / ".empty.env"
    empty_env.write_text("", encoding="utf-8")

    default_settings = Settings(_env_file=empty_env, jwt_secret_key="x" * 32)
    assert default_settings.gemini_model == "gemini-3.8-flash"

    lite_settings = Settings(
        _env_file=empty_env,
        jwt_secret_key="x" * 32,
        gemini_model="gemini-3.5-flash-lite",
    )
    agent = create_teampulse_agent(lite_settings, tools=[get_cricket_system_check])
    assert agent.model == "gemini-3.5-flash-lite"
    assert len(agent.tools) == 1


def test_missing_or_placeholder_credentials_fail_gracefully_while_core_app_runs(
    client: TestClient, test_settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)

    missing_key_settings = test_settings.model_copy(update={"google_api_key": ""})
    assert missing_key_settings.has_valid_gemini_credentials is False
    with pytest.raises(ServiceUnavailableError) as exc_info:
        ensure_gemini_configured(missing_key_settings)
    assert exc_info.value.status_code == 503

    placeholder_settings = test_settings.model_copy(
        update={"google_api_key": "REPLACE_WITH_YOUR_GEMINI_API_KEY"}
    )
    assert placeholder_settings.has_valid_gemini_credentials is False
    with pytest.raises(ServiceUnavailableError):
        ensure_gemini_configured(placeholder_settings)

    # Core TeamPulse health and conventional endpoints remain fully functional
    health = client.get("/health")
    assert health.status_code == 200
    assert health.json()["status"] == "ok"


def test_adk_smoke_helper_wires_runner_and_tool_execution(
    test_settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GOOGLE_API_KEY", "test-dummy-key-value-not-real")
    configured = test_settings.model_copy(
        update={
            "google_api_key": "test-dummy-key-value-not-real",
            "gemini_model": "gemini-3.8-flash",
        }
    )

    class _FakeEvent:
        def __init__(self, *, fn_calls=None, fn_resps=None, final_text: str | None = None):
            self._fn_calls = fn_calls or []
            self._fn_resps = fn_resps or []
            self._final_text = final_text
            self.content = (
                types.Content(role="model", parts=[types.Part(text=final_text)])
                if final_text
                else None
            )

        def get_function_calls(self):
            return self._fn_calls

        def get_function_responses(self):
            return self._fn_resps

        def is_final_response(self) -> bool:
            return self._final_text is not None

    async def _fake_run_async(self, **_kwargs):
        tool_result = get_cricket_system_check()
        assert tool_result["sport"] == "cricket"
        assert tool_result["tool_status"] == "operational"
        yield _FakeEvent(fn_calls=[SimpleNamespace(name="get_cricket_system_check")])
        yield _FakeEvent(fn_resps=[SimpleNamespace(name="get_cricket_system_check")])
        yield _FakeEvent(final_text="TeamPulse cricket tool operational.")

    monkeypatch.setattr("app.agents.smoke_check.Runner.run_async", _fake_run_async)

    result = asyncio.run(run_adk_smoke_async(configured))
    assert result["model"] == "gemini-3.8-flash"
    assert result["tool_calls"] == ["get_cricket_system_check"]
    assert result["tool_responses"] == ["get_cricket_system_check"]
    assert "operational" in result["reply"].lower()


@pytest.mark.skipif(
    os.getenv("RUN_LIVE_GEMINI_SMOKE") != "1",
    reason="Opt-in live Gemini smoke check (set RUN_LIVE_GEMINI_SMOKE=1 with valid GOOGLE_API_KEY in .env).",
)
def test_live_gemini_and_function_calling_smoke() -> None:
    get_settings.cache_clear()
    settings = get_settings()
    result = asyncio.run(run_adk_smoke_async(settings))
    assert result["model"] == settings.gemini_model
    assert "get_cricket_system_check" in result["tool_calls"]
    assert result["reply"]
