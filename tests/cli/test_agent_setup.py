"""Exercise the headless setup flow against real, isolated settings files."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys

import pytest
from typer.testing import CliRunner

from deeptutor_cli.main import app
from deeptutor_cli.setup_config import select_runtime_home

runner = CliRunner()


@pytest.fixture
def runtime_home(tmp_path, monkeypatch):
    from deeptutor.multi_user import paths

    for name in (
        "PROJECT_ROOT",
        "ADMIN_WORKSPACE_ROOT",
        "USERS_ROOT",
        "SYSTEM_ROOT",
        "LEGACY_MULTI_USER_ROOT",
        "_path_services",
        "_legacy_migration_done",
    ):
        monkeypatch.setattr(paths, name, {} if name == "_path_services" else getattr(paths, name))
    home = tmp_path / "runtime"
    monkeypatch.setenv("DEEPTUTOR_HOME", str(home))
    monkeypatch.setenv("DT_SETUP_TEST_KEY", "setup-test-secret")
    # API imports during suite collection can export the developer's ports.
    # This fixture exercises saved settings, without operator env overrides.
    monkeypatch.delenv("BACKEND_PORT", raising=False)
    monkeypatch.delenv("FRONTEND_PORT", raising=False)
    select_runtime_home(home)
    yield home
    from deeptutor_cli.init_cmd import _reset_runtime_singletons

    _reset_runtime_singletons()


def apply_file(tmp_path, payload, *options):
    path = tmp_path / "setup.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    return runner.invoke(app, ["config", "apply", str(path), *options])






@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"system": {"backend_port": 0}},
        {"system": {"frontend_port": True}},
        {"system": {"backend_port": 8001, "frontend_port": 8001}},
        {"llm": {"provider": "unknown", "model": "model"}},
        {"llm": {"provider": "openai", "model": "model", "api_key": "do-not-echo"}},
        {"llm": {"provider": "openai", "model": "model", "api_key_env": "MISSING_SETUP_KEY"}},
        {
            "llm": {
                "provider": "ollama",
                "model": "model",
                "base_url": "https://host/v1?api_key=do-not-echo",
            }
        },
        {"llm": {"provider": "ollama", "model": "model"}, "search": {"provider": "searxng"}},
        {"llm": {"provider": "ollama", "model": "model", "api_format": "anthropic"}},
    ],
)
def test_invalid_setup_fails_before_writes(runtime_home, tmp_path, payload, monkeypatch):
    monkeypatch.delenv("MISSING_SETUP_KEY", raising=False)
    result = apply_file(tmp_path, payload)
    assert result.exit_code == 2, result.output
    assert json.loads(result.stdout)["ok"] is False
    assert "do-not-echo" not in result.output
    assert not runtime_home.exists()


def test_partial_port_conflict_does_not_apply_llm(runtime_home, tmp_path):
    from deeptutor.services.config import get_runtime_settings_service

    runtime = get_runtime_settings_service()
    system = runtime.load_system(include_process_overrides=False)
    before = runtime.path_for("system").read_bytes()
    result = apply_file(
        tmp_path,
        {
            "llm": {"provider": "ollama", "model": "local-model"},
            "system": {"backend_port": system["frontend_port"]},
        },
    )
    assert result.exit_code == 2, result.output
    assert runtime.path_for("system").read_bytes() == before
    assert not (runtime_home / "data/user/settings/model_catalog.json").exists()








def test_unreadable_existing_catalog_is_preserved(runtime_home, tmp_path):
    path = runtime_home / "data/user/settings/model_catalog.json"
    path.parent.mkdir(parents=True)
    path.write_text("{broken JSON", encoding="utf-8")
    result = apply_file(tmp_path, {"llm": {"provider": "ollama", "model": "local-model"}})
    assert result.exit_code == 2, result.output
    assert path.read_text(encoding="utf-8") == "{broken JSON"
