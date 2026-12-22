"""Provider backed by the local ``codex`` CLI and its ChatGPT sign-in.

Runs ``codex exec --json`` per turn with the operator's Codex config, rules and
MCP servers ignored, Codex's own shell and file tools off, a read-only sandbox
and no network. Folio's tools reach Codex through the stdio stub; a call
stops the turn and is returned as ``tool_calls`` for Folio to execute.
"""

from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path
import shutil
import tempfile
from typing import Any, Awaitable, Callable
from uuid import uuid4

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

DEFAULT_CODEX_CLI_MODEL = "default"
_REASONING_EFFORTS = {"minimal", "low", "medium", "high", "xhigh"}
# Codex's own execution surfaces. Seeing one means isolation failed: stop.
_FORBIDDEN_ITEMS = {"command_execution", "file_change", "web_search"}
# Parallel calls arrive as separate events; collect them briefly before stopping.
_PARALLEL_CALL_GRACE_SECONDS = 0.4
_MAX_INLINE_INSTRUCTIONS = 100_000


def _codex_binary() -> str:
    binary = shutil.which("codex")
    if not binary:
        raise RuntimeError("Codex CLI is not installed. Install it, then run `codex login`.")
    return binary


def _toml(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)


def _base_overrides() -> list[str]:
    overrides = {
        "forced_login_method": "chatgpt",
        "model_provider": "openai",
        "check_for_update_on_startup": False,
        "approval_policy": "never",
        "web_search": "disabled",
        "features.shell_tool": False,
        "features.shell_snapshot": False,
        "features.view_image": False,
    }
    args: list[str] = []
    for key, value in overrides.items():
        args += ["-c", f"{key}={_toml(value)}"]
    return args


class CodexCliProvider(LLMProvider):
    def __init__(self, default_model: str | None = DEFAULT_CODEX_CLI_MODEL):
        super().__init__(api_key=None, api_base=None)
        self.default_model = default_model or DEFAULT_CODEX_CLI_MODEL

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
        return await self._run(messages, tools, model, reasoning_effort, None)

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
        return await self._run(messages, tools, model, reasoning_effort, on_content_delta)

    def get_default_model(self) -> str:
        return self.default_model

    async def _run(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None,
        model: str | None,
        reasoning_effort: str | None,
        on_content_delta: Callable[[str], Awaitable[None]] | None,
    ) -> LLMResponse:
        try:
            with tempfile.TemporaryDirectory(prefix="dt-codex-") as workdir:
                return await self._turn(
                    Path(workdir), messages, tools, model, reasoning_effort, on_content_delta
                )
        except Exception as exc:
            logger.warning("Codex CLI turn failed: %s", exc)
            return LLMResponse(content=f"[codex_cli] {exc}", finish_reason="error")

    async def _turn(
        self,
        workdir: Path,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None,
        model: str | None,
        reasoning_effort: str | None,
        on_content_delta: Callable[[str], Awaitable[None]] | None,
    ) -> LLMResponse:
        system, conversation = split_system(messages)
        prompt, images = render_transcript(conversation, workdir)
        if len(system.encode()) > _MAX_INLINE_INSTRUCTIONS:
            prompt, system = f"{system}\n\n{prompt}", ""

        args = [
            _codex_binary(),
            "exec",
            "--json",
            "--ephemeral",
            "--ignore-user-config",
            "--ignore-rules",
            "--skip-git-repo-check",
            "--sandbox",
            "read-only",
            "--cd",
            str(workdir),
            *_base_overrides(),
        ]
        if system:
            args += ["-c", f"developer_instructions={_toml(system)}"]
        chosen = (model or self.default_model or "").strip()
        if chosen and chosen != DEFAULT_CODEX_CLI_MODEL:
            args += ["--model", chosen]
        if reasoning_effort in _REASONING_EFFORTS:
            args += ["-c", f"model_reasoning_effort={_toml(reasoning_effort)}"]
        offered = write_schemas(workdir / "tools.json", tools)
        if offered:
            command, command_args = stub_server_command(workdir / "tools.json")
            server = f"mcp_servers.{STUB_SERVER_NAME}"
            args += [
                "-c",
                f"{server}.command={_toml(command)}",
                "-c",
                f"{server}.args={_toml(command_args)}",
                "-c",
                f"{server}.required=true",
                "-c",
                f'{server}.default_tools_approval_mode="approve"',
            ]
        for image in images:
            args += ["--image", str(image)]
        args.append("-")

        process = await asyncio.create_subprocess_exec(
            *args,
            cwd=workdir,
            env=cli_env("CODEX_HOME"),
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
        texts: list[str] = []
        reasoning: list[str] = []
        calls: list[ToolCallRequest] = []
        usage: dict[str, int] = {}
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
            kind = event.get("type")
            item = event.get("item") if isinstance(event.get("item"), dict) else {}
            item_type = item.get("type")
            if item_type in _FORBIDDEN_ITEMS:
                raise RuntimeError(f"Codex tried to use its own {item_type} tool; turn stopped")
            if kind == "item.started" and item_type == "mcp_tool_call":
                name = str(item.get("tool") or "")
                if item.get("server") != STUB_SERVER_NAME or name not in offered:
                    raise RuntimeError(f"Codex called an unexpected tool: {name}")
                calls.append(
                    ToolCallRequest(
                        id=f"call_{uuid4().hex[:24]}",
                        name=name,
                        arguments=tool_arguments(item.get("arguments")),
                    )
                )
                deadline = deadline or loop.time() + _PARALLEL_CALL_GRACE_SECONDS
            elif kind == "item.completed" and item_type == "agent_message":
                text = str(item.get("text") or "")
                if text:
                    if on_content_delta:
                        await on_content_delta(("\n\n" if texts else "") + text)
                    texts.append(text)
            elif kind == "item.completed" and item_type == "reasoning":
                reasoning.append(str(item.get("text") or ""))
            elif kind == "turn.completed":
                raw = event.get("usage") or {}
                usage = {
                    "prompt_tokens": int(raw.get("input_tokens") or 0),
                    "completion_tokens": int(raw.get("output_tokens") or 0),
                }
                usage["total_tokens"] = usage["prompt_tokens"] + usage["completion_tokens"]
            elif kind in ("turn.failed", "error"):
                detail = event.get("error") if isinstance(event.get("error"), dict) else event
                error = str(detail.get("message") or "Codex turn failed")
        content = "\n\n".join(texts) or None
        if calls:
            return LLMResponse(content=content, tool_calls=calls, finish_reason="tool_calls")
        if error and not content:
            if process.stderr is not None:
                tail = (await process.stderr.read())[-400:].decode(errors="replace").strip()
                if "login" in (error + tail).lower():
                    error = "Codex is not signed in. Run `codex login` and sign in with ChatGPT."
            return LLMResponse(content=f"[codex_cli] {error}", finish_reason="error")
        return LLMResponse(
            content=content,
            finish_reason="stop",
            usage=usage,
            reasoning_content="\n\n".join(filter(None, reasoning)) or None,
        )


async def fetch_codex_cli_models() -> list[str]:
    """Models the signed-in ChatGPT plan offers, via ``codex app-server``."""
    process = await asyncio.create_subprocess_exec(
        _codex_binary(),
        "app-server",
        "-c",
        'forced_login_method="chatgpt"',
        "-c",
        "mcp_servers={}",
        env=cli_env("CODEX_HOME"),
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
        start_new_session=True,
    )
    assert process.stdin is not None and process.stdout is not None

    def send(payload: dict[str, Any]) -> None:
        process.stdin.write((json.dumps(payload) + "\n").encode())

    try:
        send(
            {
                "id": 1,
                "method": "initialize",
                "params": {"clientInfo": {"name": "deeptutor", "version": "1"}},
            }
        )
        async with asyncio.timeout(15):
            while line := await process.stdout.readline():
                try:
                    message = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if message.get("id") == 1:
                    send({"method": "initialized"})
                    send(
                        {
                            "id": 2,
                            "method": "model/list",
                            "params": {"limit": 100, "includeHidden": False},
                        }
                    )
                elif message.get("id") == 2:
                    rows = (message.get("result") or {}).get("data") or []
                    rows.sort(key=lambda row: not row.get("isDefault"))
                    return [DEFAULT_CODEX_CLI_MODEL] + [
                        str(row["model"]) for row in rows if row.get("model")
                    ]
        return [DEFAULT_CODEX_CLI_MODEL]
    finally:
        await terminate(process)
