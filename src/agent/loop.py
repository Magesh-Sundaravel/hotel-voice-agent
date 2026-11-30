"""The agent loop: one user turn, with tool calls until the model answers."""

import asyncio
import logging

from pydantic import BaseModel, ValidationError

from src import observability
from src.agent.llm import ChatMessage, LLMClient, ToolCall
from src.agent.registry import Tool

logger = logging.getLogger(__name__)

MAX_TOOL_ROUNDS = 5
# 4 s, not the ~1.5 s in .claude/rules/voice.md: a booking is ~10 queries at ~200 ms
# from a laptop to Supabase. ElevenLabs waits 5 s (export_tools.TIMEOUT_S).
TOOL_TIMEOUT_S = 4.0
# Last resort when the model gives no words. English only: the loop does not know
# the caller's language, and silence on a phone call is worse.
FALLBACK_REPLY = "Sorry, I can't check that right now."


class ToolFailure(BaseModel):
    """Error result for a call the loop could not run."""

    ok: bool = False
    reason: str


class InvalidArguments(ToolFailure):
    """The arguments did not fit the tool's schema; `fields` names the bad ones.

    Names only, never values: values may carry guest data.
    """

    reason: str = "invalid_arguments"
    fields: list[str]


class TurnResult(BaseModel):
    """Outcome of one turn: the spoken reply and the updated history."""

    reply: str
    history: list[ChatMessage]


async def run_turn(
    llm: LLMClient,
    registry: dict[str, Tool],
    history: list[ChatMessage],
    user_text: str,
) -> TurnResult:
    """Run one caller turn and return the reply.

    Args:
        llm: The model client.
        registry: Tools the model may call.
        history: Conversation so far, starting with the system message.
        user_text: What the caller just said.

    Returns:
        The reply and a new history (the input list is not modified).
    """
    messages = [*history, ChatMessage(role="user", content=user_text)]
    specs = [t.spec() for t in registry.values()]
    with observability.turn_span(user_text) as turn:
        for round_number in range(MAX_TOOL_ROUNDS + 1):
            is_last = round_number == MAX_TOOL_ROUNDS
            # The last pass offers no tools, so the model has to answer in words.
            reply = await llm.complete(messages, [] if is_last else specs)
            if not reply.tool_calls or is_last:
                # Never keep tool calls we will not answer: the next request would fail.
                text = reply.content or FALLBACK_REPLY
                messages.append(ChatMessage(role="assistant", content=text))
                turn.update(output=text)
                return TurnResult(reply=text, history=messages)
            messages.append(
                ChatMessage(
                    role="assistant",
                    content=reply.content,
                    tool_calls=reply.tool_calls,
                )
            )
            for call in reply.tool_calls:
                messages.append(
                    ChatMessage(
                        role="tool",
                        content=(await run_tool(registry, call)).model_dump_json(),
                        tool_call_id=call.id,
                    )
                )
    raise AssertionError("unreachable: the last round always returns")


async def run_tool(registry: dict[str, Tool], call: ToolCall) -> BaseModel:
    """Run one tool call inside a trace span and return its result. Never raises.

    Shared by the agent loop and the ElevenLabs tool webhooks.
    """
    with observability.tool_span(call.name, call.arguments) as span:
        result = await _execute_tool(registry, call)
        if isinstance(result, ToolFailure):
            span.update(
                output=result.model_dump_json(),
                level="ERROR",
                status_message=result.reason,
            )
        else:
            span.update(output=result.model_dump_json())
    return result


async def _execute_tool(registry: dict[str, Tool], call: ToolCall) -> BaseModel:
    """Run one tool call and return its result model. Never raises."""
    tool = registry.get(call.name)
    if tool is None:
        return ToolFailure(reason="unknown_tool")
    try:
        args = tool.input_model.model_validate_json(call.arguments)
    except ValidationError as error:
        # Invalid JSON has no field location, so it gives an empty list.
        fields = [str(e["loc"][0]) for e in error.errors() if e["loc"]]
        return InvalidArguments(fields=list(dict.fromkeys(fields)))
    try:
        return await asyncio.wait_for(tool.handler(args), TOOL_TIMEOUT_S)
    except TimeoutError:
        logger.warning("tool %s timed out", call.name)
        return ToolFailure(reason="tool_timeout")
    except Exception as error:  # noqa: BLE001 - a tool must never crash the call
        # Log the tool and error type only: messages may carry guest data.
        logger.warning("tool %s failed: %s", call.name, type(error).__name__)
        return ToolFailure(reason="tool_error")
