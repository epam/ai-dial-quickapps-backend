import asyncio
import json
import logging
from collections.abc import Awaitable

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
from quickapp.common.tool_fallback.processor import FallbackProcessor
from quickapp.common.tool_names import (
    INTERNAL_EXECUTE_DEFERRED_TOOL_NAME,
    INTERNAL_TOOL_SEARCH_TOOL_NAME,
)
from quickapp.config.tools.tool_fallback import ContinueStrategyModel
from quickapp.core.agent.lazy_loaded_tools_holder import LazyLoadedToolsHolder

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
_UNDISCOVERED = _Rejection(
    instructions=(
        "The tool '{name}' is not loaded, so its arguments could not be validated. "
        f"Call '{INTERNAL_TOOL_SEARCH_TOOL_NAME}' to load it, then retry the call."
    ),
    error="Tool '{name}' is deferred and not loaded.",
    log_level=logging.WARNING,
    log_message="Model called deferred tool(s) %s without a loaded schema",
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
_NOT_PROXYABLE = _Rejection(
    instructions=(
        "'{name}' is not a tool that can be called through "
        f"'{INTERNAL_EXECUTE_DEFERRED_TOOL_NAME}'. Call tools from your own tool list "
        f"directly; for any other tool, find its exact name with '{INTERNAL_TOOL_SEARCH_TOOL_NAME}'."
    ),
    error="Tool '{name}' cannot be called through the deferred tool proxy.",
    log_level=logging.WARNING,
    log_message="Model asked the proxy to call non-deferred or unknown tool(s) %s",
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
        lazy_loaded_tools_holder: LazyLoadedToolsHolder,
    ):
        self.__deferred_names: frozenset[str] = frozenset(deferred_tool_names)
        self.__lazy_loaded_tools_holder = lazy_loaded_tools_holder
        self.__tools: dict[str, StagedBaseTool] = self.__build_tool_dict(tools)
        # ToolDiscoveryModule registers the proxy tool exactly when proxy_execution is on, so its
        # presence is the mode; this avoids a second reading of the config.
        self.__proxy_enabled: bool = INTERNAL_EXECUTE_DEFERRED_TOOL_NAME in self.__tools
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
            tasks.append(self.__rejected_result(tc, rejection))
        self.__log_rejections(rejected)

        results: list[ToolCallResult] = list(await asyncio.gather(*tasks))
        self.__enrich_all(results)
        return [await self.__process_result(r, tc) for r, tc in zip(results, effective_calls)]

    def __resolve(self, tc: AccumulatedToolCall) -> tuple[AccumulatedToolCall, _Rejection | None]:
        """The call to run for what the model requested, or why it must not run."""
        if self.__proxy_enabled and tc.name == INTERNAL_EXECUTE_DEFERRED_TOOL_NAME:
            return self.__unwrap_proxy_call(tc)
        if self.__proxy_enabled and tc.name in self.__deferred_names:
            return tc, _USE_PROXY
        return tc, self.__find_rejection(tc)

    def __unwrap_proxy_call(
        self, tc: AccumulatedToolCall
    ) -> tuple[AccumulatedToolCall, _Rejection | None]:
        unwrapped = _unwrap_proxy_arguments(tc.arguments)
        if unwrapped is None:
            return tc, _MALFORMED_PROXY_CALL
        name, arguments = unwrapped
        real = AccumulatedToolCall.of(tc.id, name, json.dumps(arguments))
        if name not in self.__deferred_names or name not in self.__tools:
            return real, _NOT_PROXYABLE
        return real, None

    def __find_rejection(self, tc: AccumulatedToolCall) -> _Rejection | None:
        """Why the call must not run, or None when it can."""
        if tc.name not in self.__tools:
            return _HIDDEN if tc.name in self.__model_hidden_names else _UNKNOWN
        if tc.name in self.__deferred_names and not self.__lazy_loaded_tools_holder.contains(
            tc.name
        ):
            # Its schema is not in `tools`, so the arguments were guessed.
            return _UNDISCOVERED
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


def _unwrap_proxy_arguments(raw: str) -> tuple[str, dict[str, object]] | None:
    """`(name, arguments)` of a `internal_execute_deferred_tool` call, None when malformed.

    The arguments may arrive as an object or, as some models send nested objects, as a string
    holding a JSON object.
    """
    try:
        payload = json.loads(raw)
    except ValueError:
        return None
    if not isinstance(payload, dict):
        return None
    name = payload.get("name")
    arguments = payload.get("arguments", {})
    if isinstance(arguments, str):
        try:
            arguments = json.loads(arguments)
        except ValueError:
            return None
    if not isinstance(name, str) or not name or not isinstance(arguments, dict):
        return None
    return name, arguments
