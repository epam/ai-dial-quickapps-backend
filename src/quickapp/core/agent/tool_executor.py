import asyncio
import json
import logging
from collections.abc import Awaitable

from aidial_sdk.chat_completion import Status
from injector import inject
from pydantic import BaseModel, ConfigDict

from quickapp.common import StagedBaseTool, ToolCallResult
from quickapp.common.abstract.tool_call_result_enricher import ToolCallResultEnricher
from quickapp.common.abstract.tool_call_result_processor import (
    ProcessingContext,
    ToolCallResultProcessor,
)
from quickapp.common.chat_completion_stream.adopted_tool_stage import AdoptedToolStage
from quickapp.common.chat_completion_stream.tool_call import AccumulatedToolCall
from quickapp.common.deferred_tool_types import DeferredToolName
from quickapp.common.model_hidden_tool import ModelHiddenTool
from quickapp.common.payload_logging import log_payload
from quickapp.common.perf_timer.perf_timer import PerformanceTimer
from quickapp.common.proxy_tool_call import parse_proxy_arguments
from quickapp.common.tool_allowlist import ToolAllowlist
from quickapp.common.tool_fallback.processor import FallbackProcessor
from quickapp.common.tool_names import (
    INTERNAL_EXECUTE_DEFERRED_TOOL_NAME,
    INTERNAL_TOOL_SEARCH_TOOL_NAME,
)
from quickapp.config.tools.tool_fallback import ContinueStrategyModel

logger = logging.getLogger(__name__)


class _Rejection(BaseModel):
    """Why a tool call is refused; both texts take the tool name as `{name}`."""

    model_config = ConfigDict(frozen=True)

    instructions: str
    error: str
    log_level: int
    log_message: str


_UNKNOWN = _Rejection(
    instructions="This tool does not exist. Check the tool name and try again.",
    error="Unknown tool '{name}'.",
    log_level=logging.ERROR,
    log_message="Model requested unknown tool(s) %s; registered=%s",
)
_HIDDEN = _Rejection(
    instructions=(
        "The tool '{name}' is not available to you. The platform calls it automatically; "
        "do not call it. Continue without it."
    ),
    error="Tool '{name}' is not available to the model.",
    log_level=logging.WARNING,
    log_message="Model requested model-hidden tool(s) %s",
)
_USE_PROXY = _Rejection(
    instructions=(
        "The tool '{name}' is deferred and cannot be called directly. Call it through "
        f"'{INTERNAL_EXECUTE_DEFERRED_TOOL_NAME}' with its name and arguments. If you do not "
        f"have its schema, call '{INTERNAL_TOOL_SEARCH_TOOL_NAME}' first."
    ),
    error="Tool '{name}' is deferred and must be called through the proxy.",
    log_level=logging.WARNING,
    log_message="Model called deferred tool(s) %s directly instead of through the proxy",
)
_MALFORMED_PROXY_CALL = _Rejection(
    instructions=(
        "The call to '{name}' is malformed. Pass `name` (the string name of the tool) and "
        "`arguments` (a JSON object with the tool's arguments), then retry."
    ),
    error="Malformed call to '{name}'.",
    log_level=logging.WARNING,
    log_message="Model made a malformed call to the deferred tool proxy %s",
)
_MALFORMED_ARGUMENTS = _Rejection(
    instructions=(
        "The arguments you sent for '{name}' were malformed or cut off, so the tool was not run "
        "and the call is shown with empty arguments. Retry with a complete JSON object."
    ),
    error="Malformed arguments for '{name}'.",
    log_level=logging.WARNING,
    log_message="Model sent malformed arguments for tool(s) %s",
)
_NOT_PROXYABLE = _Rejection(
    instructions=(
        "'{name}' is in your own tool list, so it cannot be called through "
        f"'{INTERNAL_EXECUTE_DEFERRED_TOOL_NAME}'. Call it directly."
    ),
    error="Tool '{name}' cannot be called through the deferred tool proxy.",
    log_level=logging.WARNING,
    log_message="Model asked the proxy to call non-deferred tool(s) %s",
)
_UNKNOWN_PROXY_TARGET = _Rejection(
    instructions=(
        "The tool '{name}' is not available; it may have been removed. Do not guess tool names. "
        f"If you still need that capability, call '{INTERNAL_TOOL_SEARCH_TOOL_NAME}' with a "
        "description of it; otherwise continue without it."
    ),
    error="Tool '{name}' is not available through the deferred tool proxy.",
    log_level=logging.WARNING,
    log_message="Model asked the proxy to call unavailable tool(s) %s",
)


class ToolExecutor:

    @inject
    def __init__(
        self,
        tools: list[StagedBaseTool],
        model_hidden_tools: list[ModelHiddenTool],
        enrichers: list[ToolCallResultEnricher],
        perf_timer: PerformanceTimer,
        processors: list[ToolCallResultProcessor],
        deferred_tool_names: list[DeferredToolName],
        allowlist: ToolAllowlist,
    ):
        self.__deferred_names: frozenset[str] = frozenset(deferred_tool_names)
        # A tool outside a delegated task's allowlist falls through to the unknown-tool result.
        self.__tools: dict[str, StagedBaseTool] = self.__build_tool_dict(
            allowlist.filter_tools(tools)
        )
        self.__model_hidden_names: frozenset[str] = frozenset(
            self.__build_tool_dict(model_hidden_tools)
        )
        self.__enrichers = enrichers
        self.__processors = sorted(processors, key=lambda p: p.order)
        self.__perf_timer: PerformanceTimer = perf_timer

    async def execute(
        self,
        tool_call_list: list[AccumulatedToolCall],
        adopted_tool_stages: dict[str, AdoptedToolStage] | None = None,
    ) -> list[ToolCallResult]:
        adopted = adopted_tool_stages if adopted_tool_stages is not None else {}
        rejected: dict[_Rejection, set[str]] = {}
        tasks = []
        # A proxy call is replaced by the call it wraps, so stages, processors and enrichers
        # see the real tool; the result keeps the id of the call the model made.
        effective_calls: list[AccumulatedToolCall] = []
        for original in tool_call_list:
            tc, rejection = self.__resolve(original)
            effective_calls.append(tc)
            if rejection is None:
                tasks.append(self.__start_call(tc, adopted))
                continue
            rejected.setdefault(rejection, set()).add(tc.name)
            if stage := adopted.pop(tc.id, None):
                self.__fail_stage(stage, tc, rejection)
            tasks.append(self.__rejected_result(tc, rejection))
        self.__log_rejections(rejected)

        results: list[ToolCallResult] = list(await asyncio.gather(*tasks))
        self.__enrich_all(results)
        return [await self.__process_result(r, tc) for r, tc in zip(results, effective_calls)]

    def __resolve(self, tc: AccumulatedToolCall) -> tuple[AccumulatedToolCall, _Rejection | None]:
        """The call to run for what the model requested, or why it must not run."""
        if tc.name == INTERNAL_EXECUTE_DEFERRED_TOOL_NAME and tc.name in self.__tools:
            return self.__unwrap_proxy_call(tc)
        if tc.name in self.__deferred_names:
            return tc, _USE_PROXY
        return tc, self.__find_rejection(tc)

    def __unwrap_proxy_call(
        self, tc: AccumulatedToolCall
    ) -> tuple[AccumulatedToolCall, _Rejection | None]:
        unwrapped = parse_proxy_arguments(tc.arguments)
        if unwrapped is None:
            return tc, _MALFORMED_PROXY_CALL
        name, arguments = unwrapped
        real = AccumulatedToolCall.of(tc.id, name, json.dumps(arguments))
        if name not in self.__tools:
            return real, _HIDDEN if name in self.__model_hidden_names else _UNKNOWN_PROXY_TARGET
        if name not in self.__deferred_names:
            return real, _NOT_PROXYABLE
        return real, None

    def __find_rejection(self, tc: AccumulatedToolCall) -> _Rejection | None:
        """Why the call must not run, or None when it can."""
        if tc.name not in self.__tools:
            return _HIDDEN if tc.name in self.__model_hidden_names else _UNKNOWN
        if tc.parse_arguments() is None:
            return _MALFORMED_ARGUMENTS
        return None

    def __start_call(
        self, tc: AccumulatedToolCall, adopted: dict[str, AdoptedToolStage]
    ) -> Awaitable[ToolCallResult]:
        args = json.loads(tc.arguments)
        logger.debug("Making tool call: %s", tc.name)
        log_payload(logger, "Making tool call: %s with args: %s", tc.name, args)
        return self.__tools[tc.name].arun(
            tool_call_id=tc.id, adopted_stage=adopted.pop(tc.id, None), **args
        )

    def __log_rejections(self, rejected: dict[_Rejection, set[str]]) -> None:
        for rejection, names in rejected.items():
            # Registered names help debug a model that invents a tool name.
            extra = (sorted(self.__tools),) if rejection is _UNKNOWN else ()
            logger.log(rejection.log_level, rejection.log_message, sorted(names), *extra)

    @staticmethod
    def __fail_stage(
        adopted: AdoptedToolStage, tc: AccumulatedToolCall, rejection: _Rejection
    ) -> None:
        adopted.stage.append_content(f"> ##### Error:\n{rejection.error.format(name=tc.name)}\n")
        adopted.stage.close(status=Status.FAILED)

    @staticmethod
    async def __rejected_result(tc: AccumulatedToolCall, rejection: _Rejection) -> ToolCallResult:
        return FallbackProcessor.process_fallback(
            [ContinueStrategyModel(instructions=rejection.instructions.format(name=tc.name))],
            tc.id,
            RuntimeError(rejection.error.format(name=tc.name)),
        )

    def __enrich_all(self, results: list[ToolCallResult]) -> None:
        for enricher in self.__enrichers:
            for result in results:
                enricher.enrich(result)

    async def __process_result(
        self, result: ToolCallResult, tc: AccumulatedToolCall
    ) -> ToolCallResult:
        ctx = ProcessingContext(tool_call_id=tc.id, tool_name=tc.name)
        for processor in self.__processors:
            result = await processor.process(result, ctx)
        return result

    @staticmethod
    def __build_tool_dict(tools: list[StagedBaseTool]) -> dict[str, StagedBaseTool]:
        tool_dict = {}
        for tool in tools:
            name = tool.openai_function_name()
            if name:
                tool_dict[name] = tool
        return tool_dict
