"""``api_format`` on LLM-shaped profiles and per-model capability overrides."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from deeptutor.services.config.model_catalog import ModelCatalogService


def _service(tmp_path: Path) -> ModelCatalogService:
    return ModelCatalogService(path=tmp_path / "model_catalog.json")


def _saved_profiles(tmp_path: Path, profiles: list[dict[str, Any]], service: str = "llm"):
    catalog_service = _service(tmp_path)
    catalog = catalog_service.load()
    catalog["services"][service]["profiles"] = profiles
    saved = catalog_service.save(catalog)
    return {profile["id"]: profile for profile in saved["services"][service]["profiles"]}










def test_embedding_profiles_are_left_alone(tmp_path: Path) -> None:
    saved = _saved_profiles(
        tmp_path,
        [{"id": "e", "binding": "openai", "base_url": "https://api.openai.com/v1/embeddings"}],
        service="embedding",
    )
    assert "api_format" not in saved["e"]


def test_model_capabilities_keep_only_explicit_booleans(tmp_path: Path) -> None:
    saved = _saved_profiles(
        tmp_path,
        [
            {
                "id": "p",
                "binding": "custom",
                "models": [
                    {
                        "id": "m1",
                        "model": "x",
                        "capabilities": {"tools": True, "vision": "yes", "bogus": False},
                    },
                    {"id": "m2", "model": "y", "capabilities": {}},
                    {"id": "m3", "model": "z", "capabilities": "tools"},
                    {"id": "m4", "model": "w"},
                ],
            }
        ],
    )
    models = {model["id"]: model for model in saved["p"]["models"]}
    assert models["m1"]["capabilities"] == {"tools": True}
    assert "capabilities" not in models["m2"]
    assert "capabilities" not in models["m3"]
    assert "capabilities" not in models["m4"]


def test_normalization_is_idempotent(tmp_path: Path) -> None:
    catalog_service = _service(tmp_path)
    catalog = catalog_service.load()
    catalog["services"]["llm"]["profiles"] = [
        {
            "id": "a",
            "binding": "custom_anthropic",
            "models": [{"id": "m", "model": "x", "capabilities": {"tools": False}}],
        }
    ]
    first = catalog_service.save(catalog)
    second = catalog_service.save(first)
    assert first == second
