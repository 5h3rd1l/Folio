"""Provider/model separation keeps existing catalog identities and runtime behavior."""

from contextlib import nullcontext
from copy import deepcopy

import pytest

from deeptutor.services.config.model_catalog import ModelCatalogService, redact_catalog_secrets
from deeptutor.services.config.provider_links import resolve_profile_provider
from deeptutor.services.config.provider_runtime import (
    resolve_embedding_runtime_config,
    resolve_llm_runtime_config,
    resolve_search_runtime_config,
)
from deeptutor.services.model_selection.llm import list_llm_options
from deeptutor.services.settings.registry_edit import merge_registry_edit


def fixture(tmp_path):
    store = ModelCatalogService(tmp_path / "catalog.json")
    catalog = store.load()
    for service in ("llm", "task", "embedding", "search", "tts", "stt", "imagegen", "videogen"):
        catalog["services"][service] = {
            "active_profile_id": service,
            "active_model_id": service + "-one",
            "profiles": [
                {
                    "id": service,
                    "name": "Old account",
                    "binding": "custom",
                    "provider": "tavily",
                    "base_url": "https://legacy.test/v1/embeddings"
                    if service == "embedding"
                    else "https://legacy.test/v1",
                    "api_key": "old-secret",
                    "extra_headers": {"X-Saved": "header-secret"},
                    "unknown_profile_setting": {"stay": True},
                    "models": []
                    if service == "search"
                    else [
                        {
                            "id": service + "-" + suffix,
                            "name": suffix,
                            "model": "existing-" + suffix,
                            "context_window": "64000",
                            "dimension": "768",
                            "voice": "saved-voice",
                            "duration": "7",
                            "unknown_model_setting": [1, 2],
                        }
                        for suffix in ("one", "two")
                    ],
                }
            ],
        }
    catalog["unknown_catalog_setting"] = {"keep": True}
    return store, store.save(catalog)


def provider_edit(**fields):
    return {
        "kind": "provider",
        "ref": {"connection_id": "account"},
        "fields": {
            "provider": "custom",
            "name": "New account",
            "base_url": "https://new.test/v1",
            "api_key": "new-secret",
            **fields,
        },
    }


def add_model(catalog, service="llm", ref=None):
    model = {
        "id": "new-model",
        "model": "new-model-id",
        "name": "My model",
        "provider_ref": ref or {"connection_id": "account", "binding": "custom"},
    }
    return merge_registry_edit(
        catalog, {"kind": "model", "service": service, "profile_id": "new-profile", "model": model}
    )


def test_legacy_roundtrip_and_provider_only_edit_keeps_all_models_defaults_and_secrets(tmp_path):
    store, catalog = fixture(tmp_path)
    before = deepcopy(catalog)
    patch = {
        "kind": "provider",
        "ref": {"service": "llm", "profile_id": "llm"},
        "fields": {"name": "Renamed account", "api_key": "***", "models": []},
    }
    after = store.save(merge_registry_edit(catalog, patch))
    before["services"]["llm"]["profiles"][0]["name"] = "Renamed account"
    assert after == before
    assert store.load() == before








def test_missing_source_rejected_and_referenced_source_cannot_be_removed(tmp_path):
    _, catalog = fixture(tmp_path)
    with pytest.raises(ValueError, match="no longer configured"):
        add_model(catalog)
    catalog = add_model(merge_registry_edit(catalog, provider_edit()))
    with pytest.raises(ValueError, match="used by models"):
        merge_registry_edit(
            catalog, {"kind": "provider", "ref": {"connection_id": "account"}, "delete": True}
        )
    with pytest.raises(ValueError, match="used by models"):
        merge_registry_edit(
            catalog,
            {"kind": "provider", "ref": {"service": "llm", "profile_id": "llm"}, "delete": True},
        )


def test_model_save_does_not_promote_parked_credentials_or_sibling_drafts(tmp_path):
    _, current = fixture(tmp_path)
    parked = deepcopy(current)
    parked["services"]["llm"]["profiles"][0]["api_key"] = "unsaved-provider-key"
    parked["services"]["llm"]["profiles"][0]["models"][1]["model"] = "unsaved-sibling"
    model = deepcopy(current["services"]["llm"]["profiles"][0]["models"][0])
    model["name"] = "Renamed model"
    live = merge_registry_edit(
        current,
        {"kind": "model", "service": "llm", "profile_id": "llm", "model": model},
        stored_draft=parked,
    )
    assert live["services"]["llm"]["profiles"][0]["api_key"] == "old-secret"
    assert (
        live["services"]["llm"]["profiles"][0]["models"][1]
        == current["services"]["llm"]["profiles"][0]["models"][1]
    )


@pytest.mark.asyncio
async def test_registry_api_preserves_sibling_drafts_extensions_and_secret_masks(
    tmp_path, monkeypatch
):
    from deeptutor.api.routers import settings as router
    from deeptutor.services.config.settings_draft import SettingsDraftService

    store, current = fixture(tmp_path)
    drafts = SettingsDraftService(tmp_path / "draft.json")
    parked = deepcopy(current)
    parked["services"]["llm"]["profiles"][0]["models"][1]["model"] = "unsaved-sibling"
    parked["services"]["llm"]["profiles"][0]["api_key"] = "unsaved-key"
    drafts.save({"catalog": parked, "extensions": {"appearance": {"keep": True}}})
    monkeypatch.setattr(router, "_require_settings_admin", lambda: None)
    monkeypatch.setattr(router, "get_model_catalog_service", lambda: store)
    monkeypatch.setattr(router, "get_settings_draft_service", lambda: drafts)
    monkeypatch.setattr(router, "_runtime_catalog_write", nullcontext)
    model = deepcopy(current["services"]["llm"]["profiles"][0]["models"][0])
    model["name"] = "Saved name"
    response = await router.apply_registry_edit(
        router.RegistryEditPayload(kind="model", service="llm", profile_id="llm", model=model)
    )
    assert response["catalog"]["services"]["llm"]["profiles"][0]["api_key"] == "***"
    assert store.load()["services"]["llm"]["profiles"][0]["api_key"] == "old-secret"
    assert (
        drafts.load()["catalog"]["services"]["llm"]["profiles"][0]["models"][1]["model"]
        == "unsaved-sibling"
    )
    assert drafts.load()["catalog"]["services"]["llm"]["profiles"][0]["api_key"] == "unsaved-key"
    assert drafts.load()["extensions"] == {"appearance": {"keep": True}}


def test_search_reference_preserves_source_and_uses_saved_credentials(tmp_path):
    store, catalog = fixture(tmp_path)
    result = merge_registry_edit(
        catalog,
        {
            "kind": "model",
            "service": "search",
            "profile_id": "new-search",
            "config": {
                "provider_ref": {"service": "search", "profile_id": "search", "binding": "tavily"},
                "display_name": "My search",
                "max_results": 3,
            },
        },
    )
    result = merge_registry_edit(
        result, {"kind": "default", "service": "search", "profile_id": "new-search"}
    )
    result = store.save(result)
    config = resolve_search_runtime_config(result, service=store)
    assert config.provider == "tavily"
    assert config.api_key == "old-secret"
    assert config.max_results == 3
    result = merge_registry_edit(
        result, {"kind": "model", "service": "search", "profile_id": "search", "delete": True}
    )
    assert result["services"]["search"]["profiles"][0]["provider_only"] is True
    assert resolve_search_runtime_config(result, service=store).api_key == "old-secret"






def test_owner_bound_accounts_cannot_be_copied_into_unmanaged_models(tmp_path):
    _, catalog = fixture(tmp_path)
    catalog["services"]["llm"]["profiles"][0]["owner_bound"] = True
    with pytest.raises(ValueError, match="sign-in"):
        add_model(catalog, ref={"service": "llm", "profile_id": "llm", "binding": "openai_codex"})


def test_task_choice_saves_only_assignment_and_preserves_models(tmp_path):
    _, catalog = fixture(tmp_path)
    before = deepcopy(catalog["services"]["task"]["profiles"])
    result = merge_registry_edit(
        catalog,
        {
            "kind": "task_choice",
            "task": {
                "mode": "reference",
                "selection": {"profile_id": "llm", "model_id": "llm-two"},
            },
        },
    )
    assert result["services"]["task"]["profiles"] == before
    assert result["services"]["task"]["selection"] == {"profile_id": "llm", "model_id": "llm-two"}
    with pytest.raises(ValueError):
        merge_registry_edit(
            catalog,
            {
                "kind": "task_choice",
                "task": {
                    "mode": "reference",
                    "selection": {"profile_id": "missing", "model_id": "missing"},
                },
            },
        )


def test_one_task_can_be_pinned_without_moving_the_global_choice(tmp_path):
    _, catalog = fixture(tmp_path)
    result = merge_registry_edit(
        catalog,
        {
            "kind": "task_choice",
            "task": {
                "task_kind": "session_title",
                "mode": "profiles",
                "active_profile_id": "task",
                "active_model_id": "task-two",
            },
        },
    )
    bucket = result["services"]["task"]
    assert bucket["overrides"] == {
        "session_title": {
            "mode": "profiles",
            "active_profile_id": "task",
            "active_model_id": "task-two",
        }
    }
    # The global choice is untouched — pinning one task is not choosing for all.
    assert bucket["active_model_id"] == "task-one"

    # Back to following the global model: the row disappears rather than becoming
    # a fourth stored mode.
    cleared = merge_registry_edit(
        result, {"kind": "task_choice", "task": {"task_kind": "session_title", "mode": "global"}}
    )
    assert "overrides" not in cleared["services"]["task"]

    with pytest.raises(ValueError, match="Unknown background task"):
        merge_registry_edit(
            catalog,
            {"kind": "task_choice", "task": {"task_kind": "not_a_task", "mode": "inherit"}},
        )
    with pytest.raises(ValueError):
        merge_registry_edit(
            catalog,
            {
                "kind": "task_choice",
                "task": {
                    "task_kind": "session_title",
                    "mode": "profiles",
                    "active_profile_id": "task",
                    "active_model_id": "missing",
                },
            },
        )


def test_capability_detection_uses_metadata_not_names():
    from deeptutor.services.settings.provider_probe import detect_capabilities

    assert detect_capabilities([{"id": "gpt-embedding-search-video"}]) == []
    assert detect_capabilities(
        [
            {
                "id": "image",
                "architecture": {"input_modalities": ["text"], "output_modalities": ["image"]},
            }
        ]
    ) == [
        {"category": "generation", "evidence": "metadata"},
        {"category": "imagegen", "evidence": "metadata"},
    ]
    assert detect_capabilities(
        [
            {"supportedGenerationMethods": ["embedContent"]},
            {"architecture": {"input_modalities": ["image"], "output_modalities": ["text"]}},
        ]
    ) == [
        {"category": "embedding", "evidence": "metadata"},
        {"category": "llm", "evidence": "metadata"},
    ]
    assert detect_capabilities([{"architecture": "invalid", "output_modalities": None}]) == []








@pytest.mark.parametrize("link", ["reference", "legacy_connection"])
def test_manual_service_adapter_and_url_survive_save_and_reach_runtime(tmp_path, link):
    store, catalog = fixture(tmp_path)
    overrides = {
        "tts": {"enabled": True, "binding": "minimax", "base_url": "https://speech.test/v1"}
    }
    catalog = merge_registry_edit(catalog, provider_edit(service_overrides=overrides))
    profile = catalog["services"]["tts"]["profiles"][0]
    if link == "reference":
        profile["provider_ref"] = {"connection_id": "account", "binding": "custom"}
    else:
        profile["connection_id"] = "account"
    saved = store.save(catalog)
    source = next(c for c in saved["connections"] if c["id"] == "account")
    assert source["service_overrides"] == overrides
    resolved = resolve_profile_provider(saved, "tts", saved["services"]["tts"]["profiles"][0])
    assert resolved["binding"] == "minimax"
    assert resolved["base_url"] == "https://speech.test/v1"
    assert resolved["api_key"] == "new-secret"


def test_manual_service_changes_do_not_rekey_or_remove_existing_models(tmp_path):
    store, catalog = fixture(tmp_path)
    before = deepcopy(catalog["services"])
    catalog = merge_registry_edit(
        catalog,
        {
            "kind": "provider",
            "ref": {"service": "llm", "profile_id": "llm"},
            "fields": {
                "service_overrides": {
                    "llm": {"enabled": False},
                    "tts": {"enabled": True, "binding": "custom"},
                }
            },
        },
    )
    saved = store.save(catalog)
    saved["services"]["llm"]["profiles"][0].pop("service_overrides")
    assert saved["services"] == before


# ── #2451 (profile side): an explicitly-set profile api_format must not be
# silently clobbered by the linked connection's value.


def _linked_profile_with_api_format(
    tmp_path, *, profile_format=None, connection_format=None, explicit_model_ref=False
):
    store, catalog = fixture(tmp_path)
    # merge_registry_edit is what materializes the "account" connection the
    # profile links to; without it saved["connections"] stays empty.
    catalog = merge_registry_edit(catalog, provider_edit())
    profile = catalog["services"]["llm"]["profiles"][0]
    profile["provider_ref"] = {"connection_id": "account", "binding": "custom"}
    if explicit_model_ref:
        profile["models"][0]["provider_ref"] = {
            **profile["provider_ref"],
            "default_base_url": "https://new.test/v1",
        }
    if profile_format is not None:
        profile["api_format"] = profile_format
    saved = store.save(catalog)
    source = next(c for c in saved["connections"] if c["id"] == "account")
    if connection_format is not None:
        source["api_format"] = connection_format
    saved = store.save(saved)
    profile = saved["services"]["llm"]["profiles"][0]
    return resolve_profile_provider(saved, "llm", profile, profile["models"][0])


@pytest.mark.parametrize("explicit_model_ref", [False, True], ids=["inherited", "same-provider"])
def test_profile_explicit_api_format_wins_over_connection(tmp_path, explicit_model_ref):
    resolved = _linked_profile_with_api_format(
        tmp_path,
        profile_format="openai_responses",
        connection_format="auto",
        explicit_model_ref=explicit_model_ref,
    )

    assert resolved["api_format"] == "openai_responses"


def test_profile_without_api_format_inherits_connection(tmp_path):
    resolved = _linked_profile_with_api_format(
        tmp_path, profile_format=None, connection_format="openai_responses"
    )

    assert resolved["api_format"] == "openai_responses"


def test_api_format_defaults_to_auto_when_unset(tmp_path):
    resolved = _linked_profile_with_api_format(
        tmp_path, profile_format=None, connection_format=None
    )

    assert resolved["api_format"] == "auto"
