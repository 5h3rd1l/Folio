"""Provider choices carry API formats; the capability-defaults endpoint."""

from __future__ import annotations

import pytest

from deeptutor.api.routers import settings as settings_router


@pytest.mark.asyncio
async def test_model_capabilities_endpoint_reports_table_defaults(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings_router, "_require_settings_admin", lambda: None)

    local = await settings_router.resolve_model_capabilities(
        settings_router.ModelCapabilitiesQuery(binding="ollama", model="llama3")
    )
    assert local == {
        "binding": "ollama",
        "model": "llama3",
        "defaults": {"tools": False, "vision": False, "json_output": True},
    }

    vision = await settings_router.resolve_model_capabilities(
        settings_router.ModelCapabilitiesQuery(binding="openai", model="gpt-4o")
    )
    assert vision["defaults"] == {"tools": True, "vision": True, "json_output": True}
