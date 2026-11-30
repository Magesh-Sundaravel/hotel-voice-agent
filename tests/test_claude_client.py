"""Tests for the Claude client wire format (seam C)."""

import json

import anthropic
import httpx2
import pytest

from src import observability
from src.agent.llm import (
    AssistantMessage,
    ChatMessage,
    ClaudeClient,
    ToolCall,
    ToolSpec,
)
from tests.test_observability import FakeClient

TOOL = ToolSpec(
    name="check_availability",
    description="List free room types.",
    parameters={"type": "object", "properties": {}},
)


def claude_reply(
    content: list[dict], input_tokens: int = 0, output_tokens: int = 0
) -> dict:
    """A minimal Messages API response body."""
    return {
        "id": "msg_1",
        "type": "message",
        "role": "assistant",
        "model": "claude-haiku-5-5",
        "content": content,
        "stop_reason": "end_turn",
        "stop_sequence": None,
        "usage": {"input_tokens": input_tokens, "output_tokens": output_tokens},
    }


def make_client(seen: list[httpx2.Request], body: dict) -> ClaudeClient:
    """Build a client whose HTTP calls are recorded and answered with `body`."""

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen.append(request)
        return httpx2.Response(200, json=body)

    sdk = anthropic.AsyncAnthropic(
        api_key="test-key",
        max_retries=0,
        http_client=anthropic.DefaultAsyncHttpxClient(
            transport=httpx2.MockTransport(handler)
        ),
    )
    return ClaudeClient(sdk, "claude-haiku-5-5")


@pytest.mark.asyncio
async def test_sends_claude_request_and_parses_tool_calls() -> None:
    """System goes top-level, tool results share one user turn, tool_use is parsed."""
    seen: list[httpx2.Request] = []
    client = make_client(
        seen,
        claude_reply(
            [
                {"type": "text", "text": "Let me check."},
                {
                    "type": "tool_use",
                    "id": "toolu_2",
                    "name": "check_availability",
                    "input": {"guests": 2},
                },
            ]
        ),
    )

    reply = await client.complete(
        [
            ChatMessage(role="system", content="Be brief."),
            ChatMessage(role="user", content="Hi"),
            ChatMessage(
                role="assistant",
                content=None,
                tool_calls=[
                    ToolCall(id="toolu_0", name="get_rates", arguments='{"adults": 2}'),
                    ToolCall(id="toolu_1", name="get_rates", arguments='{"adults": 3}'),
                ],
            ),
            ChatMessage(role="tool", content='{"ok": true}', tool_call_id="toolu_0"),
            ChatMessage(role="tool", content='{"ok": false}', tool_call_id="toolu_1"),
        ],
        [TOOL],
    )

    (request,) = seen
    assert str(request.url) == "https://api.anthropic.com/v1/messages"
    assert request.headers["authorization"] == "Bearer test-key"
    body = json.loads(request.content)
    assert body["model"] == "claude-haiku-5-5"
    assert body["system"] == "Be brief."
    assert body["thinking"] == {"type": "disabled"}
    assert body["tools"] == [
        {
            "name": "check_availability",
            "description": "List free room types.",
            "input_schema": {"type": "object", "properties": {}},
        }
    ]
    assert body["messages"] == [
        {"role": "user", "content": "Hi"},
        {
            "role": "assistant",
            "content": [
                {
                    "type": "tool_use",
                    "id": "toolu_0",
                    "name": "get_rates",
                    "input": {"adults": 2},
                },
                {
                    "type": "tool_use",
                    "id": "toolu_1",
                    "name": "get_rates",
                    "input": {"adults": 3},
                },
            ],
        },
        {
            "role": "user",
            "content": [
                {
                    "type": "tool_result",
                    "tool_use_id": "toolu_0",
                    "content": '{"ok": true}',
                },
                {
                    "type": "tool_result",
                    "tool_use_id": "toolu_1",
                    "content": '{"ok": false}',
                },
            ],
        },
    ]
    assert reply == AssistantMessage(
        content="Let me check.",
        tool_calls=[
            ToolCall(id="toolu_2", name="check_availability", arguments='{"guests": 2}')
        ],
    )


@pytest.mark.asyncio
async def test_assistant_text_is_kept_and_no_tools_means_no_tools_field() -> None:
    """Earlier assistant text goes back as a text block; an empty tool list is omitted."""
    seen: list[httpx2.Request] = []
    client = make_client(seen, claude_reply([{"type": "text", "text": "Ciao"}]))

    reply = await client.complete(
        [
            ChatMessage(role="user", content="Salve"),
            ChatMessage(role="assistant", content="Buongiorno"),
            ChatMessage(role="user", content="Grazie"),
        ],
        [],
    )

    body = json.loads(seen[0].content)
    assert "tools" not in body
    assert "system" not in body
    assert body["messages"][1] == {
        "role": "assistant",
        "content": [{"type": "text", "text": "Buongiorno"}],
    }
    assert reply == AssistantMessage(content="Ciao")


@pytest.fixture
def fake_langfuse(monkeypatch: pytest.MonkeyPatch) -> FakeClient:
    """Route observability to a recording fake."""
    fake = FakeClient()
    monkeypatch.setattr(observability, "_get_client", lambda: fake)
    return fake


@pytest.mark.asyncio
async def test_model_call_is_traced_as_a_generation(fake_langfuse: FakeClient) -> None:
    """Inside a call, one request = one generation with model, output and usage."""
    client = make_client(
        [],
        claude_reply(
            [{"type": "text", "text": "Ciao"}], input_tokens=12, output_tokens=3
        ),
    )
    with observability.call_session("call-1", "it"):
        await client.complete(
            [
                ChatMessage(role="system", content="Sii breve."),
                ChatMessage(role="user", content="Salve"),
            ],
            [TOOL],
        )

    (obs,) = fake_langfuse.observations
    assert obs.started["as_type"] == "generation"
    assert obs.started["model"] == "claude-haiku-5-5"
    assert obs.started["input"] == [
        {"role": "system", "content": "Sii breve."},
        {"role": "user", "content": "Salve"},
    ]
    assert obs.updates == [
        {
            "output": [{"type": "text", "text": "Ciao"}],
            "usage_details": {"input": 12, "output": 3},
        }
    ]
