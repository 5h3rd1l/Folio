from deeptutor.services.provider_registry import find_by_name, find_gateway


def test_openai_codex_is_not_detected_from_api_base() -> None:
    assert find_gateway(api_base="https://codex.example.com/v1") is None








def test_orcarouter_is_not_a_builtin_provider() -> None:
    assert find_by_name("orcarouter") is None
    assert find_by_name("orca_router") is None
    assert find_by_name("orca-router") is None
    assert find_gateway(api_key="sk-orca-test-key") is None
    assert find_gateway(api_base="https://api.orcarouter.ai/v1") is None
    assert find_gateway(api_key="sk-or-v1-abcdef") == find_by_name("openrouter")
