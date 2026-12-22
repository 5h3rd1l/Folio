"""Tests for TutorBot-style runtime config adapter."""

from __future__ import annotations

from deeptutor.services.config.provider_runtime import (
    SEARCH_PROVIDERS,
    resolve_llm_runtime_config,
    resolve_search_runtime_config,
    search_fallback_candidates,
    search_missing_credential,
    search_provider_credentials,
)


def _build_catalog(
    *,
    llm_profile: dict | None = None,
    llm_model: dict | None = None,
    search_profile: dict | None = None,
    search_profiles: list[dict] | None = None,
) -> dict:
    llm_profile = llm_profile or {
        "id": "llm-p",
        "name": "LLM",
        "binding": "claude_code",
        "base_url": "",
        "api_key": "",
        "api_version": "",
        "extra_headers": {},
        "models": [{"id": "llm-m", "name": "m", "model": "gpt-4o-mini"}],
    }
    llm_model = llm_model or llm_profile["models"][0]
    search_profile = search_profile or {
        "id": "search-p",
        "name": "Search",
        "provider": "brave",
        "base_url": "",
        "api_key": "",
        "proxy": "",
        "models": [],
    }
    return {
        "version": 1,
        "services": {
            "llm": {
                "active_profile_id": llm_profile["id"],
                "active_model_id": llm_model["id"],
                "profiles": [llm_profile],
            },
            "embedding": {
                "active_profile_id": None,
                "active_model_id": None,
                "profiles": [],
            },
            "search": {
                "active_profile_id": search_profile["id"],
                "profiles": search_profiles or [search_profile],
            },
        },
    }




def test_llm_runtime_preserves_api_key_array() -> None:
    catalog = _build_catalog(
        llm_profile={
            "id": "llm-p",
            "name": "LLM pool",
            "binding": "claude_code",
            "base_url": "https://api.example.com/v1",
            "api_key": ["key-a", "key-b"],
            "api_version": "",
            "extra_headers": {},
            "models": [{"id": "llm-m", "name": "m", "model": "gpt-4o-mini"}],
        }
    )

    assert resolve_llm_runtime_config(catalog=catalog).api_key == ["key-a", "key-b"]


























































def test_llm_empty_catalog_does_not_fallback_to_openai() -> None:
    catalog = _build_catalog()
    catalog["services"]["llm"] = {
        "active_profile_id": None,
        "active_model_id": None,
        "profiles": [],
    }

    resolved = resolve_llm_runtime_config(catalog=catalog)

    assert resolved.model == ""












def test_llm_context_window_passes_through_from_catalog() -> None:
    catalog = _build_catalog(
        llm_profile={
            "id": "llm-p",
            "name": "LLM",
            "binding": "claude_code",
            "base_url": "https://api.openai.com/v1",
            "api_key": "sk-test",
            "api_version": "",
            "extra_headers": {},
            "models": [
                {
                    "id": "llm-m",
                    "name": "GPT 4o mini",
                    "model": "gpt-4o-mini",
                    "context_window": 128000,
                }
            ],
        }
    )
    resolved = resolve_llm_runtime_config(catalog=catalog)
    assert resolved.context_window == 128000




def test_llm_reasoning_effort_resolves_from_catalog() -> None:
    catalog = _build_catalog(
        llm_profile={
            "id": "llm-p",
            "name": "LLM",
            "binding": "claude_code",
            "base_url": "https://api.openai.com/v1",
            "api_key": "sk-test",
            "api_version": "",
            "extra_headers": {},
            "models": [
                {
                    "id": "llm-m",
                    "name": "GPT 4o mini",
                    "model": "gpt-4o-mini",
                    "reasoning_effort": "high",
                }
            ],
        }
    )
    resolved = resolve_llm_runtime_config(catalog=catalog)
    assert resolved.reasoning_effort == "high"


def test_llm_selection_reasoning_effort_overrides_catalog_default() -> None:
    catalog = _build_catalog(
        llm_profile={
            "id": "llm-p",
            "name": "LLM",
            "binding": "claude_code",
            "base_url": "https://api.openai.com/v1",
            "api_key": "sk-test",
            "api_version": "",
            "extra_headers": {},
            "models": [
                {
                    "id": "llm-m",
                    "name": "GPT 4o mini",
                    "model": "gpt-4o-mini",
                    "reasoning_effort": "high",
                }
            ],
        }
    )
    resolved = resolve_llm_runtime_config(
        catalog=catalog,
        llm_selection={"profile_id": "llm-p", "model_id": "llm-m", "reasoning_effort": "low"},
    )
    assert resolved.reasoning_effort == "low"


def test_llm_selection_without_reasoning_effort_keeps_catalog_default() -> None:
    catalog = _build_catalog(
        llm_profile={
            "id": "llm-p",
            "name": "LLM",
            "binding": "claude_code",
            "base_url": "https://api.openai.com/v1",
            "api_key": "sk-test",
            "api_version": "",
            "extra_headers": {},
            "models": [
                {
                    "id": "llm-m",
                    "name": "GPT 4o mini",
                    "model": "gpt-4o-mini",
                    "reasoning_effort": "high",
                }
            ],
        }
    )
    resolved = resolve_llm_runtime_config(
        catalog=catalog,
        llm_selection={"profile_id": "llm-p", "model_id": "llm-m"},
    )
    assert resolved.reasoning_effort == "high"


def test_llm_selection_reasoning_effort_applies_even_without_catalog_default() -> None:
    catalog = _build_catalog()
    resolved = resolve_llm_runtime_config(
        catalog=catalog,
        llm_selection={"profile_id": "llm-p", "model_id": "llm-m", "reasoning_effort": "xhigh"},
    )
    assert resolved.reasoning_effort == "xhigh"




def test_search_none_disables_runtime_provider() -> None:
    catalog = _build_catalog(
        search_profile={
            "id": "search-p",
            "name": "Search",
            "provider": "none",
            "base_url": "",
            "api_key": "",
            "proxy": "",
            "models": [],
        }
    )
    resolved = resolve_search_runtime_config(catalog=catalog)
    assert resolved.provider == "none"
    assert resolved.requested_provider == "none"
    assert resolved.status == "ok"


def test_search_marks_deprecated_provider() -> None:
    catalog = _build_catalog(
        search_profile={
            "id": "search-p",
            "name": "Search",
            "provider": "exa",
            "base_url": "",
            "api_key": "k",
            "proxy": "",
            "models": [],
        }
    )
    resolved = resolve_search_runtime_config(catalog=catalog)
    assert resolved.unsupported_provider is True
    assert resolved.deprecated_provider is True
    assert resolved.provider == "exa"






def test_search_searxng_without_url_fallback() -> None:
    catalog = _build_catalog(
        search_profile={
            "id": "search-p",
            "name": "Search",
            "provider": "searxng",
            "base_url": "",
            "api_key": "",
            "proxy": "",
            "models": [],
        }
    )
    resolved = resolve_search_runtime_config(catalog=catalog)
    assert resolved.provider == "duckduckgo"
    assert resolved.fallback_reason is not None


def _zhipu_search_profile(**overrides) -> dict:
    profile = {
        "id": "search-p",
        "name": "Search",
        "provider": "zhipu",
        "base_url": "",
        "api_key": "zhipu-key",
        "proxy": "",
        "models": [],
    }
    profile.update(overrides)
    return profile








def test_search_engine_is_none_when_unconfigured(monkeypatch) -> None:
    """Nothing set anywhere: providers keep their own default engine."""
    monkeypatch.setattr(
        "deeptutor.services.config.provider_runtime.load_config_with_main",
        lambda *_args, **_kwargs: {},
    )
    catalog = _build_catalog(search_profile=_zhipu_search_profile(search_engine="  "))
    resolved = resolve_search_runtime_config(catalog=catalog)
    assert resolved.search_engine is None


def _search_profile(pid: str, provider: str, **overrides) -> dict:
    profile = {
        "id": pid,
        "name": provider,
        "provider": provider,
        "base_url": "",
        "api_key": "",
        "proxy": "",
        "models": [],
    }
    profile.update(overrides)
    return profile




def test_search_credentials_come_from_the_matching_profile() -> None:
    catalog = _build_catalog(
        search_profile=_search_profile("p-brave", "brave", api_key="brave-key"),
        search_profiles=[
            _search_profile("p-brave", "brave", api_key="brave-key"),
            _search_profile("p-tavily", "tavily", api_key="tavily-key"),
            _search_profile("p-searx", "searxng", base_url="https://searx.example.com"),
        ],
    )
    assert search_provider_credentials("brave", catalog=catalog) == ("brave-key", "")
    assert search_provider_credentials("tavily", catalog=catalog) == ("tavily-key", "")
    assert search_provider_credentials("searxng", catalog=catalog) == (
        "",
        "https://searx.example.com",
    )
    # A provider with no profile of its own gets nothing rather than borrowing
    # the active profile's key.
    assert search_provider_credentials("serper", catalog=catalog) == ("", "")




def test_every_search_provider_has_a_registered_implementation() -> None:
    from deeptutor.services.search.providers import list_providers

    registered = set(list_providers())
    expected = {name for name in SEARCH_PROVIDERS if name != "none"}
    assert registered == expected


def test_old_adopted_fallback_is_not_a_model_capacity():
    catalog = _build_catalog()
    model = catalog["services"]["llm"]["profiles"][0]["models"][0]
    model.update(model="glm-5.3-flash", context_window=16384, context_window_source="default")
    assert resolve_llm_runtime_config(catalog=catalog).context_window is None
    model["context_window_source"] = "manual"
    assert resolve_llm_runtime_config(catalog=catalog).context_window == 16384














def test_claude_subscription_aliases_respect_explicit_capacity():
    catalog = _build_catalog()
    profile = catalog["services"]["llm"]["profiles"][0]
    model = profile["models"][0]
    for alias in ("default", "sonnet", "opus", "haiku", "claude-code/default"):
        model.update(model=alias, context_window=16384, context_window_source="default")
        assert resolve_llm_runtime_config(catalog=catalog).context_window == 200_000
    model.update(model="default", context_window_source="manual")
    assert resolve_llm_runtime_config(catalog=catalog).context_window == 16384
    profile["binding"] = "codex_cli"
    model.pop("context_window")
    assert resolve_llm_runtime_config(catalog=catalog).context_window is None
