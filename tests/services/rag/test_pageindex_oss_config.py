"""PageIndex OSS indexing follows the background-task model, not the chat model."""

from __future__ import annotations

from pathlib import Path

import pytest

from deeptutor.services.config import provider_runtime
from deeptutor.services.config.model_catalog import ModelCatalogService
from deeptutor.services.model_selection import tasks
from deeptutor.services.rag.pipelines.pageindex.client import resolve_oss_sdk_config


def _codex_llm() -> dict:
    return {
        "active_profile_id": "codex",
        "active_model_id": "codex-model",
        "profiles": [
            {
                "id": "codex",
                "name": "OpenAI Codex",
                "binding": "openai_codex",
                "models": [{"id": "codex-model", "model": "gpt-6-luna"}],
            }
        ],
    }


def _anthropic_profile(model: str) -> dict:
    return {
        "id": "claude",
        "name": "Anthropic",
        "binding": "anthropic",
        "api_key": "sk-test",
        "models": [{"id": "claude-model", "model": model}],
    }


@pytest.fixture
def catalog(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    service = ModelCatalogService(path=tmp_path / "model_catalog.json")
    monkeypatch.setattr(provider_runtime, "get_model_catalog_service", lambda: service)
    monkeypatch.setattr(tasks, "get_model_catalog_service", lambda: service)

    def save(**services: dict) -> None:
        data = service.load()
        data["services"].update(services)
        service.save(data)

    return save








