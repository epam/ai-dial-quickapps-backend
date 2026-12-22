import json
from typing import Any

from aidial_sdk.chat_completion import Message, Role
from aidial_sdk.chat_completion.request import ToolCall
from injector import ProviderOf, inject

from quickapp.common.hook_context.context import (
    CompletionHookContext,
    HookMessage,
    HookToolCall,
    RequestStartHookContext,
)
from quickapp.common.message_text import message_text
from quickapp.common.messages_mixin import MessagesMixin
from quickapp.common.proxy_tool_call import effective_tool_call
from quickapp.config.hooks import HookEvent


@inject
class HookContextFactory:
    """Builds frozen hook contexts from the request's DIAL messages."""

    def __init__(self, messages_provider: ProviderOf[MessagesMixin]) -> None:
        self._messages_provider = messages_provider

    @staticmethod
    def request_start(messages: list[Message]) -> RequestStartHookContext:
        return RequestStartHookContext(
            event=HookEvent.ON_REQUEST_START.value,
            messages=[_to_hook_message(m) for m in messages],
        )

    def completion(self, *, iteration_count: int, total_tool_calls: int) -> CompletionHookContext:
        messages = self._messages_provider.get().messages
        return CompletionHookContext(
            event=HookEvent.ON_COMPLETION.value,
            messages=[_to_hook_message(m) for m in messages],
            iteration_count=iteration_count,
            total_tool_calls=total_tool_calls,
        )


def _to_hook_message(message: Message) -> HookMessage:
    return HookMessage(
        role=Role(message.role).value,
        content=None if message.content is None else message_text(message),
        tool_calls=[_to_hook_tool_call(call) for call in message.tool_calls or []],
        tool_call_id=message.tool_call_id,
    )


def _to_hook_tool_call(call: ToolCall) -> HookToolCall:
    name, arguments = effective_tool_call(call.function.name, call.function.arguments)
    return HookToolCall(id=call.id, name=name, arguments=_parse_arguments(arguments))


def _parse_arguments(raw: str | None) -> dict[str, Any]:
    try:
        parsed = json.loads(raw or "{}")
    except ValueError:
        return {}
    return parsed if isinstance(parsed, dict) else {}
