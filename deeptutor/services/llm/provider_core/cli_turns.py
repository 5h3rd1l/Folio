"""Shared plumbing for providers that run a subscription CLI agent per turn.

Each turn is stateless: the whole conversation is rendered into one prompt,
Folio's tools are advertised through the stdio stub in ``tool_stub_mcp``,
and the CLI is stopped as soon as it calls one so Folio runs the tool.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import json
import os
from pathlib import Path
import signal
import sys
from typing import Any

from .tool_stub_mcp import STUB_SERVER_NAME

# Only what a CLI needs to find itself, its login and a temp dir. Everything
# else — API keys Folio exported from its settings above all — stays out.
_ENV_ALLOWED = ("PATH", "HOME", "USER", "LOGNAME", "LANG", "LC_ALL", "TMPDIR", "TZ")
_ENV_PREFIXES = ("XDG_",)


def cli_env(*extra_names: str) -> dict[str, str]:
    env = {
        key: value
        for key, value in os.environ.items()
        if key in _ENV_ALLOWED or key in extra_names or key.startswith(_ENV_PREFIXES)
    }
    env.setdefault("LANG", "C.UTF-8")
    return env


def stub_server_command(schema_path: Path, *, pending: bool = False) -> tuple[str, list[str]]:
    args = ["-m", "deeptutor.services.llm.provider_core.tool_stub_mcp", str(schema_path)]
    return sys.executable, args + (["--pending"] if pending else [])


def split_system(messages: list[dict[str, Any]]) -> tuple[str, list[dict[str, Any]]]:
    system: list[str] = []
    rest: list[dict[str, Any]] = []
    for message in messages:
        if message.get("role") in ("system", "developer"):
            text = _text_of(message.get("content"))
            if text:
                system.append(text)
        else:
            rest.append(message)
    return "\n\n".join(system), rest


def _text_of(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(
            str(part.get("text") or "")
            for part in content
            if isinstance(part, dict) and part.get("type") in ("text", "input_text")
        ).strip()
    return "" if content is None else str(content)


def _data_url_image(part: dict[str, Any]) -> tuple[str, bytes] | None:
    url = part.get("image_url")
    url = url.get("url") if isinstance(url, dict) else url
    if not isinstance(url, str) or not url.startswith("data:image/") or ";base64," not in url:
        return None
    header, payload = url.split(";base64,", 1)
    try:
        return header.removeprefix("data:image/").split("+")[0], base64.b64decode(payload)
    except (binascii.Error, ValueError):
        return None


def render_transcript(
    conversation: list[dict[str, Any]], image_dir: Path | None = None
) -> tuple[str, list[Path]]:
    """Render chat messages as one prompt; images are written to ``image_dir``."""
    images: list[Path] = []
    blocks: list[str] = []
    for message in conversation:
        role = message.get("role")
        content = message.get("content")
        text = _text_of(content)
        if isinstance(content, list) and image_dir is not None:
            for part in content:
                if isinstance(part, dict) and part.get("type") == "image_url":
                    decoded = _data_url_image(part)
                    if decoded:
                        path = image_dir / f"image-{len(images) + 1}.{decoded[0] or 'png'}"
                        path.write_bytes(decoded[1])
                        images.append(path)
                        text += f"\n[Attached image {len(images)}]"
        if role == "user":
            blocks.append(f"### User\n{text}")
        elif role == "assistant":
            calls = [
                f"[Called tool {call['function']['name']} (call id {call.get('id', '')}) "
                f"with arguments {call['function'].get('arguments') or '{}'}]"
                for call in message.get("tool_calls") or []
                if isinstance(call, dict) and isinstance(call.get("function"), dict)
            ]
            blocks.append("### Assistant\n" + "\n".join(filter(None, [text, *calls])))
        elif role == "tool":
            name = message.get("name") or "tool"
            blocks.append(
                f"### Result of tool call {message.get('tool_call_id', '')} ({name})\n{text}"
            )
    if len(blocks) == 1 and conversation and conversation[0].get("role") == "user":
        return blocks[0].removeprefix("### User\n"), images
    return (
        "The conversation so far is below. Continue it as the assistant: answer the latest "
        f"message, calling the {STUB_SERVER_NAME} tools when they are needed.\n\n"
        + "\n\n".join(blocks)
    ), images


def tool_arguments(value: Any) -> dict[str, Any]:
    if isinstance(value, dict):
        return value
    if isinstance(value, str) and value.strip():
        try:
            parsed = json.loads(value)
        except json.JSONDecodeError:
            return {}
        return parsed if isinstance(parsed, dict) else {}
    return {}


async def terminate(process: asyncio.subprocess.Process) -> None:
    """Stop the CLI and everything it started (the stub MCP server included)."""
    if process.returncode is not None:
        return
    if not hasattr(os, "killpg"):
        process.kill()
        await process.wait()
        return
    for sig, wait in ((signal.SIGTERM, 3.0), (signal.SIGKILL, 3.0)):
        try:
            os.killpg(process.pid, sig)
        except ProcessLookupError:
            return
        try:
            await asyncio.wait_for(process.wait(), wait)
            return
        except asyncio.TimeoutError:
            continue
