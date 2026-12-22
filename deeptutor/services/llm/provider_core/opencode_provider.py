"""Provider backed by the local ``opencode`` CLI, limited to its free models.

Each turn runs ``opencode run --format json`` in a throwaway directory whose
``opencode.json`` denies every OpenCode tool except Folio's (served by the
stdio stub) and carries Folio's system prompt as the agent prompt. A tool
call stops the turn and is returned as ``tool_calls`` for Folio to run.
"""

from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path
import shutil
import tempfile
import time
from typing import Any, Awaitable, Callable
from uuid import uuid4

import httpx

from .base import LLMProvider, LLMResponse, ToolCallRequest
from .cli_turns import (
    cli_env,
    render_transcript,
    split_system,
    stub_server_command,
    terminate,
    tool_arguments,
)
from .tool_stub_mcp import STUB_SERVER_NAME, write_schemas

logger = logging.getLogger(__name__)

DEFAULT_OPENCODE_MODEL = "opencode/big-pickle"
_FREE_PROVIDER = "opencode"
_PRICES_URL = "https://models.dev/api.json"
_AGENT = "deeptutor"
_TOOL_PREFIX = f"{STUB_SERVER_NAME}_"
_PARALLEL_CALL_GRACE_SECONDS = 0.4
_FREE_CACHE_SECONDS = 3600
_free_cache: tuple[float, list[str]] | None = None


def _opencode_binary() -> str:
    binary = shutil.which("opencode")
    if not binary:
        raise RuntimeError("OpenCode is not installed. Install it from opencode.ai.")
    return binary


async def _installed_models() -> list[str]:
    process = await asyncio.create_subprocess_exec(
        _opencode_binary(),
        "models",
        env=cli_env(),
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
        start_new_session=True,
    )
    try:
        stdout, _ = await asyncio.wait_for(process.communicate(), 60)
    finally:
        await terminate(process)
    return [line.strip() for line in stdout.decode().splitlines() if "/" in line]


async def _zero_priced(model_ids: list[str]) -> set[str]:
    async with httpx.AsyncClient(timeout=15) as http:
        catalog = (await http.get(_PRICES_URL)).raise_for_status().json()
    models = (catalog.get(_FREE_PROVIDER) or {}).get("models") or {}
    free = set()
    for model_id in model_ids:
        cost = (models.get(model_id.split("/", 1)[1]) or {}).get("cost") or {}
        if cost.get("input") == 0 and cost.get("output") == 0:
            free.add(model_id)
    return free


async def fetch_opencode_free_models() -> list[str]:
    """Free models of OpenCode's own provider that this install offers."""
    global _free_cache
    if _free_cache and time.monotonic() - _free_cache[0] < _FREE_CACHE_SECONDS:
        return list(_free_cache[1])
    own = [m for m in await _installed_models() if m.startswith(f"{_FREE_PROVIDER}/")]
    try:
        free = await _zero_priced(own)
    except (httpx.HTTPError, ValueError):
        logger.warning("models.dev prices unavailable; using OpenCode's free-model names")
        free = {m for m in own if m.endswith("-free") or m == DEFAULT_OPENCODE_MODEL}
    models = sorted(free, key=lambda m: (m != DEFAULT_OPENCODE_MODEL, m))
    _free_cache = (time.monotonic(), models)
    return list(models)


class OpencodeProvider(LLMProvider):
    def __init__(self, default_model: str | None = DEFAULT_OPENCODE_MODEL):
        super().__init__(api_key=None, api_base=None)
        self.default_model = default_model or DEFAULT_OPENCODE_MODEL

    async def chat(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        model: str | None = None,
        max_tokens: int = 4096,
        temperature: float = 0.7,
        reasoning_effort: str | None = None,
        tool_choice: str | dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> LLMResponse:
        return await self._run(messages, tools, model, None)

    async def chat_stream(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        model: str | None = None,
        max_tokens: int = 4096,
        temperature: float = 0.7,
        reasoning_effort: str | None = None,
        tool_choice: str | dict[str, Any] | None = None,
        on_content_delta: Callable[[str], Awaitable[None]] | None = None,
        on_reasoning_delta: Callable[[str], Awaitable[None]] | None = None,
        **kwargs: Any,
    ) -> LLMResponse:
        return await self._run(messages, tools, model, on_content_delta)

    def get_default_model(self) -> str:
        return self.default_model

    async def _run(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None,
        model: str | None,
        on_content_delta: Callable[[str], Awaitable[None]] | None,
    ) -> LLMResponse:
        try:
            chosen = (model or self.default_model).strip()
            if chosen not in await fetch_opencode_free_models():
                raise RuntimeError(f"{chosen} is not one of OpenCode's free models")
            with tempfile.TemporaryDirectory(prefix="dt-opencode-") as workdir:
                return await self._turn(Path(workdir), messages, tools, chosen, on_content_delta)
        except Exception as exc:
            logger.warning("OpenCode turn failed: %s", exc)
            return LLMResponse(content=f"[opencode] {exc}", finish_reason="error")

    async def _turn(
        self,
        workdir: Path,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None,
        model: str,
        on_content_delta: Callable[[str], Awaitable[None]] | None,
    ) -> LLMResponse:
        system, conversation = split_system(messages)
        prompt, images = render_transcript(conversation, workdir)
        offered = write_schemas(workdir / "tools.json", tools)
        config: dict[str, Any] = {
            "$schema": "https://opencode.ai/config.json",
            "autoupdate": False,
            "permissions": [
                {"action": "*", "resource": "*", "effect": "deny"},
                {"action": f"{_TOOL_PREFIX}*", "resource": "*", "effect": "allow"},
            ],
            "agents": {
                _AGENT: {
                    "description": "Folio turn",
                    "mode": "primary",
                    "prompt": system or "You are Folio, a helpful tutor.",
                }
            },
            "mcp": {"servers": {}},
        }
        if offered:
            command, command_args = stub_server_command(workdir / "tools.json", pending=True)
            config["mcp"]["servers"][STUB_SERVER_NAME] = {
                "type": "local",
                "command": [command, *command_args],
            }
        (workdir / "opencode.json").write_text(json.dumps(config), encoding="utf-8")

        args = [
            _opencode_binary(),
            "run",
            "--format",
            "json",
            "--archived",
            "--agent",
            _AGENT,
            "--model",
            model,
        ]
        for image in images:
            args += ["--file", str(image)]
        process = await asyncio.create_subprocess_exec(
            *args,
            cwd=workdir,
            env=cli_env(),
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            start_new_session=True,
        )
        try:
            assert process.stdin is not None
            process.stdin.write(prompt.encode())
            await process.stdin.drain()
            process.stdin.close()
            return await self._read_events(process, set(offered), on_content_delta)
        finally:
            await terminate(process)

    async def _read_events(
        self,
        process: asyncio.subprocess.Process,
        offered: set[str],
        on_content_delta: Callable[[str], Awaitable[None]] | None,
    ) -> LLMResponse:
        assert process.stdout is not None
        texts: dict[str, str] = {}
        calls: dict[str, ToolCallRequest] = {}
        usage = {"prompt_tokens": 0, "completion_tokens": 0}
        error = ""
        deadline: float | None = None
        loop = asyncio.get_running_loop()
        while True:
            timeout = None if deadline is None else max(0.0, deadline - loop.time())
            try:
                line = await asyncio.wait_for(process.stdout.readline(), timeout)
            except asyncio.TimeoutError:
                break
            if not line:
                break
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            part = event.get("part") if isinstance(event.get("part"), dict) else {}
            if event.get("type") == "error" or event.get("error"):
                detail = event.get("error") if isinstance(event.get("error"), dict) else {}
                error = str(detail.get("message") or "OpenCode turn failed")
            elif part.get("type") == "text" and not part.get("synthetic"):
                part_id = str(part.get("id") or len(texts))
                text = str(part.get("text") or "")
                previous = texts.get(part_id, "")
                if on_content_delta and text.startswith(previous) and len(text) > len(previous):
                    await on_content_delta(text[len(previous) :])
                texts[part_id] = text
            elif part.get("type") == "tool":
                name = str(part.get("tool") or "")
                state = part.get("state") if isinstance(part.get("state"), dict) else {}
                if not name.startswith(_TOOL_PREFIX) or name[len(_TOOL_PREFIX) :] not in offered:
                    raise RuntimeError(
                        f"OpenCode tried to use a tool Folio did not offer: {name}"
                    )
                call_id = str(part.get("callID") or part.get("id") or name)
                if "input" in state and call_id not in calls:
                    calls[call_id] = ToolCallRequest(
                        id=f"call_{uuid4().hex[:24]}",
                        name=name[len(_TOOL_PREFIX) :],
                        arguments=tool_arguments(state.get("input")),
                    )
                    deadline = deadline or loop.time() + _PARALLEL_CALL_GRACE_SECONDS
            elif part.get("type") == "step-finish":
                tokens = part.get("tokens") if isinstance(part.get("tokens"), dict) else {}
                usage["prompt_tokens"] += int(tokens.get("input") or 0)
                usage["completion_tokens"] += int(tokens.get("output") or 0)
        usage["total_tokens"] = usage["prompt_tokens"] + usage["completion_tokens"]
        content = "\n\n".join(t for t in texts.values() if t.strip()) or None
        if calls:
            return LLMResponse(
                content=content, tool_calls=list(calls.values()), finish_reason="tool_calls"
            )
        if error and not content:
            return LLMResponse(content=f"[opencode] {error}", finish_reason="error")
        return LLMResponse(content=content, finish_reason="stop", usage=usage)
