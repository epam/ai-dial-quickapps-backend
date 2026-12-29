import logging

from aidial_sdk.chat_completion import Message, Role
from aidial_sdk.chat_completion.request import MessageContentTextPart
from injector import inject

from quickapp.common import EXTERNAL_TOOL_NAMES, StagedBaseTool
from quickapp.common.abstract.base_transformer import PreInvocationStage, PreInvocationTransformer
from quickapp.common.abstract.tool_result_trust_policy import ToolResultTrustPolicy
from quickapp.common.proxy_tool_call import effective_tool_call
from quickapp.config.tools.deployment import DialDeploymentTool
from quickapp.config.tools.internal import InternalTool
from quickapp.config.tools.mcp import MCPTool
from quickapp.config.tools.rest_api import RestApiTool
from quickapp.untrusted_content._envelope import (
    UNKNOWN_SOURCE,
    sanitize_source_name,
    wrap_untrusted,
)

logger = logging.getLogger(__name__)

_CLIENT_KIND = "client"
_DEFAULT_KIND = "tool"


@inject
class _UntrustedContentEnvelopeTransformer(PreInvocationTransformer):
    """Wraps tool results in an untrusted-content envelope before each LLM call.

    Applies to every ``role=tool`` message unless a ``ToolResultTrustPolicy`` trusts the tool
    that produced it, so synthetic pairs (attachments, MCP resources, hooks) and client-side tool
    results are covered along with ordinary tool calls. The canonical history is never changed:
    the wrapper only exists in the per-invocation copy and is a pure function of the stored
    message, so the same bytes are sent for it on every request.

    The tool behind a message is found from the assistant ``tool_calls`` in the same history and
    must resolve to a registered tool to be trusted; an unknown name is always wrapped.
    """

    stage = PreInvocationStage.ENVELOPE

    def __init__(
        self,
        tools: list[StagedBaseTool],
        external_tool_names: EXTERNAL_TOOL_NAMES,
        trust_policies: list[ToolResultTrustPolicy],
    ) -> None:
        self.__tools_by_name: dict[str, StagedBaseTool] = {
            name: tool for tool in tools if (name := tool.openai_function_name())
        }
        self.__external_tool_names = external_tool_names
        self.__trust_policies = trust_policies

    def transform(self, messages: list[Message]) -> list[Message]:
        tool_names = self.__tool_names_by_call_id(messages)
        result: list[Message] = []
        wrapped = 0
        for msg in messages:
            if msg.role != Role.TOOL:
                result.append(msg)
                continue
            tool_call_id = msg.tool_call_id or ""
            tool_name = tool_names.get(tool_call_id)
            if tool_name is not None and self.__is_trusted(tool_name):
                result.append(msg)
                continue
            new_msg = self.__wrap(msg, self.__source(tool_name), tool_call_id)
            wrapped += new_msg is not msg
            result.append(new_msg)
        logger.debug("Wrapped %d tool message(s) in the untrusted-content envelope", wrapped)
        return result

    @staticmethod
    def __tool_names_by_call_id(messages: list[Message]) -> dict[str, str]:
        names: dict[str, str] = {}
        for msg in messages:
            if msg.role != Role.ASSISTANT:
                continue
            for call in msg.tool_calls or []:
                # A deferred tool is called through a proxy; its result belongs to the real tool.
                name, _ = effective_tool_call(call.function.name, call.function.arguments or "")
                names[call.id] = name
        return names

    def __is_trusted(self, tool_name: str) -> bool:
        if tool_name not in self.__tools_by_name:
            return False
        return any(policy.is_trusted(tool_name) for policy in self.__trust_policies)

    def __source(self, tool_name: str | None) -> str:
        if tool_name is None:
            return UNKNOWN_SOURCE
        tool = self.__tools_by_name.get(tool_name)
        if tool is not None:
            kind = _tool_kind(tool)
        elif tool_name in self.__external_tool_names:
            kind = _CLIENT_KIND
        else:
            return UNKNOWN_SOURCE
        return f"{kind}:{sanitize_source_name(tool_name)}"

    @staticmethod
    def __wrap(msg: Message, source: str, tool_call_id: str) -> Message:
        content = msg.content
        if isinstance(content, str):
            if not content:
                return msg
            return msg.model_copy(update={"content": wrap_untrusted(content, source, tool_call_id)})
        if isinstance(content, list):
            parts = [
                (
                    part.model_copy(
                        update={"text": wrap_untrusted(part.text, source, tool_call_id)}
                    )
                    if isinstance(part, MessageContentTextPart) and part.text
                    else part
                )
                for part in content
            ]
            return msg.model_copy(update={"content": parts})
        return msg


def _tool_kind(tool: StagedBaseTool) -> str:
    config = tool.tool_config
    if isinstance(config, RestApiTool):
        return "rest"
    if isinstance(config, MCPTool):
        return "mcp"
    if isinstance(config, DialDeploymentTool):
        return "deployment"
    if isinstance(config, InternalTool):
        return "internal"
    return _DEFAULT_KIND
