"""The Settings task-model probe follows the background-task selection."""

from __future__ import annotations

from pathlib import Path

import pytest

from deeptutor.services.config import test_runner as test_runner_module
from deeptutor.services.config.model_catalog import ModelCatalogService
from deeptutor.services.config.test_runner import ConfigTestRunner, TestRun
from deeptutor.services.llm import factory as llm_factory


def test_unconfigured_task_probe_skips_the_llm_request(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    service = ModelCatalogService(path=tmp_path / "model_catalog.json")
    monkeypatch.setattr(test_runner_module, "get_model_catalog_service", lambda: service)

    async def unexpected_llm_probe(_run: TestRun, _catalog: dict) -> None:
        raise AssertionError("an inherited task model should not start an LLM probe")

    runner = ConfigTestRunner()
    monkeypatch.setattr(runner, "_test_llm", unexpected_llm_probe)
    run = TestRun(id="task-inherits", service="task")

    runner._run_sync(run, service.load())

    assert run.status == "completed"
    assert any(
        event["type"] == "completed" and "inherit the main LLM" in event["message"]
        for event in run.events
    )


