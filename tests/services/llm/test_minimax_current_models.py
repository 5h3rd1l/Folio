"""Exercise current MiniMax discovery and real SDK request serialization offline."""

from __future__ import annotations

import importlib
import json

import httpx
import pytest

from deeptutor.runtime.agentic.client import (
    LLMClientConfig,
    _build_openai_client,
    build_completion_kwargs,
)
from deeptutor.services.llm.config import LLMConfig
from deeptutor.services.llm.context_window import known_context_window
from deeptutor.services.llm.minimax_models import prioritize_model_names
from deeptutor.services.llm.provider_factory import _build_runtime_provider
from deeptutor.services.model_selection.reasoning import supported_reasoning_efforts


def mocked_sdk(sdk, handle):
    # Both supported SDK ranges include releases using httpx and httpx2.
    base = importlib.import_module(type(sdk).__module__.split(".")[0] + "._base_client")
    transport = getattr(base, "httpx2", None) or base.httpx

    def adapt(request):
        response = handle(request)
        return transport.Response(
            response.status_code, headers=response.headers, content=response.content
        )

    return sdk.with_options(
        http_client=transport.AsyncClient(transport=transport.MockTransport(adapt))
    )


FLASH = "MiniMax-M3.1-Flash"
TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "lookup",
            "description": "Look up a fact",
            "parameters": {"type": "object", "properties": {}},
        },
    }
]


@pytest.mark.parametrize(
    "binding,prefix,suffix",
    [("minimax", "", ""), ("minimax_anthropic", "", ""), ("openrouter", "minimax/", ":free")],
)
def test_active_discovery_preserves_unrelated_models(binding, prefix, suffix):
    flash = prefix + FLASH + suffix
    m3 = prefix + "MiniMax-M3"
    saved = [
        prefix + "MiniMax-M2.7",
        prefix + "MiniMax-M4",
        "custom-deployment",
        "speech-2.8-hd",
        m3,
        flash,
    ]
    assert prioritize_model_names(saved, binding) == [flash, m3, *saved[:4]]
    assert saved[0] == prefix + "MiniMax-M2.7"
    assert prioritize_model_names(saved, "custom") == saved
    assert prioritize_model_names([m3], binding) == [m3]
    assert prioritize_model_names([], binding) == []


def test_context_windows_keep_gateway_provenance():
    assert known_context_window(FLASH) == 1000000
    assert known_context_window("MiniMax-M3") == 1000000
    assert known_context_window("minimax/minimax-m3.1-flash:free") == 1000000
    assert known_context_window("minimax/minimax-m3") == 1048576
    assert known_context_window("MiniMax-M2.7") == 204800








def response_payload(anthropic):
    if anthropic:
        return {
            "id": "msg_test",
            "type": "message",
            "role": "assistant",
            "model": FLASH,
            "content": [{"type": "text", "text": "OK"}],
            "stop_reason": "end_turn",
            "usage": {"input_tokens": 1, "output_tokens": 1},
        }
    return {
        "id": "chat_test",
        "object": "chat.completion",
        "created": 1,
        "model": FLASH,
        "choices": [
            {"index": 0, "message": {"role": "assistant", "content": "OK"}, "finish_reason": "stop"}
        ],
        "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
    }


def stream_payload(anthropic):
    if anthropic:
        message = response_payload(True)
        message["content"] = []
        message["stop_reason"] = None
        events = [
            ("message_start", {"message": message}),
            ("content_block_start", {"index": 0, "content_block": {"type": "text", "text": ""}}),
            ("content_block_delta", {"index": 0, "delta": {"type": "text_delta", "text": "OK"}}),
            ("content_block_stop", {"index": 0}),
            (
                "message_delta",
                {
                    "delta": {"stop_reason": "end_turn", "stop_sequence": None},
                    "usage": {"output_tokens": 1},
                },
            ),
            ("message_stop", {}),
        ]
        return "".join(
            f"event: {kind}\ndata: {json.dumps({'type': kind, **data})}\n\n"
            for kind, data in events
        )
    return 'data: {"id":"chat_test","object":"chat.completion.chunk","created":1,"model":"MiniMax-M3.1-Flash","choices":[{"index":0,"delta":{"content":"OK"},"finish_reason":null}]}\n\ndata: {"id":"chat_test","object":"chat.completion.chunk","created":1,"model":"MiniMax-M3.1-Flash","choices":[{"index":0,"delta":{},"finish_reason":"stop"}]}\n\ndata: [DONE]\n\n'




