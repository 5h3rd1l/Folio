"""``api_format`` on the agentic OpenAI-compatible client handle."""

from __future__ import annotations

from deeptutor.runtime.agentic import client as agentic_client
from deeptutor.runtime.agentic.client import LLMClientConfig, can_use_native_tool_calling
from deeptutor.services.llm.capabilities import set_catalog_capability_overrides


def test_declared_tool_capability_decides_before_every_other_rule() -> None:
    try:
        set_catalog_capability_overrides(
            [
                ("ollama", "llama3", {"tools": True}),
                ("openai", "gpt-4o", {"tools": False}),
            ]
        )
        assert can_use_native_tool_calling(binding="ollama", model="llama3") is True
        assert can_use_native_tool_calling(binding="openai", model="gpt-4o") is False
        assert can_use_native_tool_calling(binding="openai", model="gpt-4o-mini") is True
    finally:
        set_catalog_capability_overrides([])
