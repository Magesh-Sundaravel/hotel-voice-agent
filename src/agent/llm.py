"""LLM client for Claude (Anthropic Messages API)."""

import json
from typing import Any, Literal, Protocol

from anthropic import AsyncAnthropic, omit
from pydantic import BaseModel, Field

from src import observability

# Spoken replies are one or two sentences; tool calls are small.
MAX_TOKENS = 1024


class ToolSpec(BaseModel):
    """A tool the model may call. `parameters` is a JSON Schema object."""

    name: str
    description: str
    parameters: dict[str, Any]


class ToolCall(BaseModel):
    """A tool call requested by the model. `arguments` is a JSON string."""

    id: str
    name: str
    arguments: str


class ChatMessage(BaseModel):
    """One message in the conversation sent to the model."""

    role: Literal["system", "user", "assistant", "tool"]
    content: str | None = None
    tool_calls: list[ToolCall] | None = None
    tool_call_id: str | None = None


class AssistantMessage(BaseModel):
    """The model's reply: text, tool calls, or both."""

    content: str | None
    tool_calls: list[ToolCall] = Field(default_factory=list)


class LLMClient(Protocol):
    """Anything that can turn a conversation into the next assistant message."""

    async def complete(
        self, messages: list[ChatMessage], tools: list[ToolSpec]
    ) -> AssistantMessage:
        """Return the model's next message."""
        ...


def _to_claude(messages: list[ChatMessage]) -> tuple[str, list[dict[str, Any]]]:
    """Split our history into Claude's top-level system text and message list.

    Consecutive tool results go into one user message, as the API expects.
    """
    system = "\n\n".join(m.content or "" for m in messages if m.role == "system")
    wire: list[dict[str, Any]] = []
    for m in messages:
        if m.role == "user":
            wire.append({"role": "user", "content": m.content or ""})
        elif m.role == "assistant":
            blocks: list[dict[str, Any]] = []
            if m.content:
                blocks.append({"type": "text", "text": m.content})
            for c in m.tool_calls or []:
                blocks.append(
                    {
                        "type": "tool_use",
                        "id": c.id,
                        "name": c.name,
                        "input": json.loads(c.arguments),
                    }
                )
            wire.append({"role": "assistant", "content": blocks})
        elif m.role == "tool":
            result = {
                "type": "tool_result",
                "tool_use_id": m.tool_call_id,
                "content": m.content or "",
            }
            last = wire[-1] if wire else None
            if last and last["role"] == "user" and isinstance(last["content"], list):
                last["content"].append(result)
            else:
                wire.append({"role": "user", "content": [result]})
    return system, wire


class ClaudeClient:
    """LLMClient backed by Claude. The SDK retries 429s and 5xx itself."""

    def __init__(self, client: AsyncAnthropic, model: str) -> None:
        """Store the SDK client and the model id."""
        self._client = client
        self._model = model

    async def complete(
        self, messages: list[ChatMessage], tools: list[ToolSpec]
    ) -> AssistantMessage:
        """Call the Messages API and parse text and tool_use blocks."""
        system, wire = _to_claude(messages)
        traced = [{"role": "system", "content": system}, *wire] if system else wire
        with observability.generation(self._model, traced) as generation:
            response = await self._client.messages.create(
                model=self._model,
                max_tokens=MAX_TOKENS,
                system=system or omit,
                messages=wire,
                tools=[
                    {
                        "name": t.name,
                        "description": t.description,
                        "input_schema": t.parameters,
                    }
                    for t in tools
                ]
                or omit,
                # Short spoken turns: thinking would only add latency.
                thinking={"type": "disabled"},
            )
            generation.update(
                output=[b.model_dump(exclude_none=True) for b in response.content],
                usage_details={
                    "input": response.usage.input_tokens,
                    "output": response.usage.output_tokens,
                },
            )
        text = "".join(b.text for b in response.content if b.type == "text")
        return AssistantMessage(
            content=text or None,
            tool_calls=[
                ToolCall(id=b.id, name=b.name, arguments=json.dumps(b.input))
                for b in response.content
                if b.type == "tool_use"
            ],
        )
