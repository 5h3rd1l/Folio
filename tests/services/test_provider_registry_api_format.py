"""The API-format vocabulary layered over the provider registry."""

from deeptutor.services.provider_registry import (
    api_format_for_provider,
    api_format_from_legacy,
    effective_backend,
    find_by_name,
    wire_api_from_api_format,
)


def test_wire_api_from_api_format() -> None:
    assert wire_api_from_api_format("openai_responses") == "responses"
    assert wire_api_from_api_format("openai_chat") == "chat_completions"
    assert wire_api_from_api_format("anthropic") == "auto"
    assert wire_api_from_api_format("auto") == "auto"
    assert wire_api_from_api_format("garbage") == "auto"


