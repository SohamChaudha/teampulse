"""Minimal ADK + Gemini smoke test helper (used in Milestone 5.1 verification)."""

import asyncio
from datetime import datetime, timezone
from typing import Any

from google.adk.agents import RunConfig
from google.adk.runners import Runner
from google.adk.sessions.sqlite_session_service import SqliteSessionService
from google.genai import types

from app.agents.agent_factory import create_teampulse_agent, ensure_gemini_configured
from app.core.config import Settings, get_settings


def get_cricket_system_check() -> dict[str, Any]:
    """Read-only smoke tool verifying ADK function-calling execution."""
    return {
        "application": "TeamPulse",
        "sport": "cricket",
        "tool_status": "operational",
        "checked_at_utc": datetime.now(timezone.utc).isoformat(),
    }


async def run_adk_smoke_async(
    settings: Settings,
    *,
    prompt: str = "Call the get_cricket_system_check tool and confirm TeamPulse cricket status concisely.",
    session_service: Any | None = None,
) -> dict[str, Any]:
    """Execute a minimal one-turn ADK Runner invocation with function calling."""
    model_name = ensure_gemini_configured(settings)
    owns_service = session_service is None
    svc = session_service or SqliteSessionService(":memory:")
    try:
        agent = create_teampulse_agent(
            settings,
            tools=[get_cricket_system_check],
            instruction=(
                "You are verifying TeamPulse ADK connectivity. "
                "Always call get_cricket_system_check and summarize the result concisely."
            ),
            before_tool_callback=lambda *_args, **_kwargs: None,
            require_credentials=True,
        )

        runner = Runner(app_name="teampulse_smoke", agent=agent, session_service=svc)
        session = await svc.create_session(app_name="teampulse_smoke", user_id="smoke-tester")

        tool_calls: list[str] = []
        tool_responses: list[str] = []
        final_parts: list[str] = []

        async def _collect() -> None:
            async for event in runner.run_async(
                user_id="smoke-tester",
                session_id=session.id,
                new_message=types.Content(role="user", parts=[types.Part(text=prompt)]),
                run_config=RunConfig(max_llm_calls=settings.ai_max_llm_calls),
            ):
                for fn_call in event.get_function_calls():
                    if getattr(fn_call, "name", None):
                        tool_calls.append(fn_call.name)
                for fn_resp in event.get_function_responses():
                    if getattr(fn_resp, "name", None):
                        tool_responses.append(fn_resp.name)
                if event.is_final_response() and event.content and event.content.parts:
                    for part in event.content.parts:
                        if getattr(part, "text", None):
                            final_parts.append(part.text)

        await asyncio.wait_for(_collect(), timeout=settings.ai_timeout_seconds)
        return {
            "model": model_name,
            "tool_calls": tool_calls,
            "tool_responses": tool_responses,
            "reply": "\n".join(final_parts).strip(),
        }
    finally:
        if owns_service and hasattr(svc, "close"):
            res = svc.close()
            if asyncio.iscoroutine(res):
                await res


def main() -> int:
    """CLI entrypoint for manual live Gemini + ADK function-calling smoke verification."""
    settings = get_settings()
    try:
        result = asyncio.run(run_adk_smoke_async(settings))
    except Exception as exc:
        print(f"Smoke check failed ({type(exc).__name__}): {exc}")
        return 1

    print(f"Model verified: {result['model']}")
    print(f"Tool calls observed: {result['tool_calls']}")
    print(f"Tool responses observed: {result['tool_responses']}")
    print(f"Reply: {result['reply']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
