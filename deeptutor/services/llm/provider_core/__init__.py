"""Services-layer provider runtime: subscription CLI providers, loaded lazily."""

from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING

from .base import GenerationSettings, LLMProvider, LLMResponse, ToolCallRequest

if TYPE_CHECKING:
    from .claude_code_provider import ClaudeCodeProvider
    from .codex_cli_provider import CodexCliProvider
    from .opencode_provider import OpencodeProvider

__all__ = [
    "ClaudeCodeProvider",
    "CodexCliProvider",
    "GenerationSettings",
    "LLMProvider",
    "LLMResponse",
    "OpencodeProvider",
    "ToolCallRequest",
]


_LAZY_TYPES = {
    "ClaudeCodeProvider": ("claude_code_provider", "ClaudeCodeProvider"),
    "CodexCliProvider": ("codex_cli_provider", "CodexCliProvider"),
    "OpencodeProvider": ("opencode_provider", "OpencodeProvider"),
}


def __getattr__(name: str):
    target = _LAZY_TYPES.get(name)
    if target is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    module_name, class_name = target
    value = getattr(import_module(f"{__name__}.{module_name}"), class_name)
    globals()[name] = value
    return value
