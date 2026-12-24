import logging
import time
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from typing import Any

from aidial_sdk.chat_completion import Choice, Status
from aidial_sdk.chat_completion.chunks import ArbitraryChunk
from aidial_sdk.chat_completion.request import CustomContent, Message, Role
from injector import ProviderOf, inject
from openai import APIError, AsyncStream
from openai.types.chat import ChatCompletionChunk

from quickapp.common import EXTERNAL_TOOL_NAMES, DeploymentUsage
from quickapp.common.abstract.completion_hook_runner import CompletionHookRunner
from quickapp.common.abstract.tool_execution_history_policy import ToolExecutionHistoryPolicy
from quickapp.common.chat_completion_recovery import (
    STREAM_ACCUMULATION_RETRY_SCOPE,
    ChatCompletionRecoveryService,
)
from quickapp.common.chat_completion_stream.adopted_tool_stage import AdoptedToolStage
from quickapp.common.chat_completion_stream.exceptions import ChatStreamHandlerError
from quickapp.common.chat_completion_stream.handler import (
    ChatCompletionStreamHandler,
    ChatStreamConfig,
)
from quickapp.common.chat_completion_stream.json_object_argument_streamer import (
    argument_being_written,
)
from quickapp.common.chat_completion_stream.models import FINISH_REASON_LENGTH
from quickapp.common.chat_completion_stream.stream_result import ChatStreamAccumulator, Usage
from quickapp.common.chat_completion_stream.tool_call import AccumulatedToolCall
from quickapp.common.exceptions import (
    ModelOutputTruncatedException,
    OrchestratorExceedMaxIterationsException,
)
from quickapp.common.lifecycle_logging import format_duration, format_event
from quickapp.common.messages_mixin import MessagesMixin
from quickapp.common.payload_logging import log_payload, summarize_roles
from quickapp.common.perf_timer.perf_timer import PerformanceTimer
from quickapp.common.presentation_settings import PresentationSettings
from quickapp.common.proxy_tool_call import tool_call_log_label
from quickapp.common.request_async_close_registry import RequestAsyncCloseRegistry
from quickapp.common.stage_close_registry import DeferredStageCloseRegistry
from quickapp.common.state_holder import StateHolder
from quickapp.common.tool_call_result import ToolCallResult
from quickapp.common.url_sanitization import sanitize_url
from quickapp.config.application import ORCHESTRATOR_DEPLOYMENT, ApplicationConfig
from quickapp.core.agent._suppressed_attachment_registry import SuppressedAttachmentRegistry
from quickapp.core.agent.assistant_invoker import AssistantInvoker
from quickapp.core.agent.models import (
    STATE_KEY_CONTEXT_USAGE,
    STATE_KEY_ORCHESTRATOR,
    TOOL_EXECUTION_HISTORY,
    ContextUsage,
)
from quickapp.core.agent.tool_executor import ToolExecutor
from quickapp.usage_statistics.usage_statistics_service import UsageStatisticsService

logger = logging.getLogger(__name__)


def _log_messages(label: str, messages: list[Message]) -> None:
    """Log a message list as structure (count + role histogram) plus a gated payload."""
    if logger.isEnabledFor(logging.DEBUG):
        logger.debug("%s: count=%d, roles=%s", label, len(messages), summarize_roles(messages))
    log_payload(logger, f"{label}: %s", messages)


def _tool_call_labels(tool_calls: list[AccumulatedToolCall]) -> list[str]:
    return [tool_call_log_label(tc.name, tc.arguments) for tc in tool_calls]


def _log_tool_calls(label: str, tool_calls: list[AccumulatedToolCall]) -> None:
    """Log tool calls as structure (names) plus a gated payload (arguments)."""
    logger.debug("%s: %s", label, _tool_call_labels(tool_calls))
    log_payload(logger, f"{label}: %s", tool_calls)


@inject
class Orchestrator:

    def __init__(
        self,
        presentation_settings: PresentationSettings,
        messages_context: MessagesMixin,
        choice: Choice,
        state_holder: StateHolder,
        usage_statistics_service: UsageStatisticsService,
        tool_executor: ToolExecutor,
        assistant_invoker_provider: ProviderOf[AssistantInvoker],
        stream_handler: ChatCompletionStreamHandler,
        app_config: ApplicationConfig,
        orchestrator_deployment: ORCHESTRATOR_DEPLOYMENT,
        perf_timer: PerformanceTimer,
        deferred_stage_close_registry: DeferredStageCloseRegistry,
        chat_completion_recovery: ChatCompletionRecoveryService,
        tool_execution_history_policies: list[ToolExecutionHistoryPolicy],
        tool_names: EXTERNAL_TOOL_NAMES,
        request_async_close_registry: RequestAsyncCloseRegistry,
        suppressed_attachment_registry: SuppressedAttachmentRegistry,
        completion_hook_runners: list[CompletionHookRunner],
    ) -> None:
        self.__messages_context: MessagesMixin = messages_context
        self.__choice: Choice = choice
        self.__state_holder: StateHolder = state_holder
        self.__usage_statistics_service: UsageStatisticsService = usage_statistics_service
        self.__SHOW_USAGE_STATISTICS = presentation_settings.show_usage_statistics
        self.__tool_executor = tool_executor
        self.__assistant_invoker_provider = assistant_invoker_provider
        self.__stream_handler = stream_handler
        self.__iterations_counter = 0
        self.__total_tool_calls = 0
        self.__completion_kind = "completed"
        self.__MAX_ITERATIONS_COUNT = app_config.orchestrator.max_iterations
        self.__orchestrator_deployment_name = orchestrator_deployment.deployment_id
        self.__propagate_orchestrator_stages: bool = app_config.orchestrator.propagate_stages
        self.__usage_statistics_list: list[DeploymentUsage] = []
        self.__last_context_usage: ContextUsage | None = None
        self.__perf_timer: PerformanceTimer = perf_timer
        self.__period_name = "orchestrator_invocation"
        self.__deferred_stage_close_registry: DeferredStageCloseRegistry = (
            deferred_stage_close_registry
        )
        self.__chat_completion_recovery = chat_completion_recovery
        self.__tool_execution_history_policies: list[ToolExecutionHistoryPolicy] = (
            tool_execution_history_policies
        )
        self.__tool_names: frozenset[str] = tool_names
        self.__request_async_close_registry: RequestAsyncCloseRegistry = (
            request_async_close_registry
        )
        self.__suppressed_attachment_registry: SuppressedAttachmentRegistry = (
            suppressed_attachment_registry
        )
        self.__propagated_attachment_urls: set[str] = set()
        self.__completion_hook_runners: list[CompletionHookRunner] = completion_hook_runners
        self.__form_schema_sent = False

    @property
    def iteration_count(self) -> int:
        return self.__iterations_counter

    @property
    def total_tool_calls(self) -> int:
        return self.__total_tool_calls

    @property
    def usage_statistics(self) -> list[DeploymentUsage]:
        """Tokens this run spent; empty unless usage statistics are shown."""
        return list(self.__usage_statistics_list)

    @property
    def completion_kind(self) -> str:
        """``completed`` or ``external_tool_calls`` — how the loop terminated."""
        return self.__completion_kind

    @asynccontextmanager
    async def _persisting_state(self) -> AsyncIterator[None]:
        exc_to_reraise: BaseException | None = None
        try:
            yield
        except BaseException as exc:
            exc_to_reraise = exc
            logger.warning("Orchestrator interrupted by %s, saving state before re-raising", exc)
        finally:
            self.__deferred_stage_close_registry.flush(failed=exc_to_reraise is not None)
            # Close any per-request async resources (e.g. live MCP sessions) held open
            # for the duration of the request. Runs on both success and error paths.
            await self.__request_async_close_registry.aclose_all()
            self._collect_state(failed=exc_to_reraise is not None)
            self.__choice.set_state(self.__state_holder.get_state())
            if self.__usage_statistics_list and self.__SHOW_USAGE_STATISTICS:
                await self.__usage_statistics_service.process_usage_statistics(
                    self.__usage_statistics_list
                )
            state = self.__state_holder.get_state()
            logger.debug("State holder keys: %s", list(state))
            log_payload(logger, "State holder: %s", state)

        if exc_to_reraise is not None:
            raise exc_to_reraise

    def _collect_state(self, *, failed: bool) -> None:
        """Add everything persisted in the choice state; must run before ``set_state``."""
        # Store history in state.tool_execution_history for restoring on next request
        tool_execution_history = self._build_tool_execution_history()
        if tool_execution_history:
            if not failed and self._is_terminal_completion():
                for policy in self.__tool_execution_history_policies:
                    tool_execution_history = policy.apply(tool_execution_history)
            self.__state_holder.add_state(TOOL_EXECUTION_HISTORY, tool_execution_history)

        if self.__last_context_usage is not None:
            self.__state_holder.add_state(
                STATE_KEY_CONTEXT_USAGE, self.__last_context_usage.model_dump()
            )

    async def invoke(self):
        async with self._persisting_state():
            while await self._run_iteration():
                pass
            await self._run_completion_hooks()

    async def _run_completion_hooks(self) -> None:
        if self.__completion_kind != "completed":
            return
        for runner in self.__completion_hook_runners:
            try:
                await runner.run(
                    iteration_count=self.__iterations_counter,
                    total_tool_calls=self.__total_tool_calls,
                )
            except Exception:
                logger.warning(
                    "Completion hook runner %s failed", type(runner).__name__, exc_info=True
                )

    def _record_usage(self, usage: Usage | None) -> None:
        if usage is None:
            return
        # Last call wins: context size is what the model saw on its final call.
        self.__last_context_usage = ContextUsage(
            prompt_tokens=usage.prompt_tokens, completion_tokens=usage.completion_tokens
        )
        if self.__SHOW_USAGE_STATISTICS:
            self.__usage_statistics_list.append(
                DeploymentUsage(
                    model_name=self.__orchestrator_deployment_name,
                    prompt_tokens=usage.prompt_tokens,
                    completion_tokens=usage.completion_tokens,
                )
            )

    async def _run_iteration(self) -> bool:
        """Run a single orchestrator iteration. Returns True if the loop should continue."""
        self.__iterations_counter += 1
        if self.__iterations_counter > self.__MAX_ITERATIONS_COUNT:
            raise OrchestratorExceedMaxIterationsException()

        period = f"{self.__period_name}_{self.__iterations_counter}"
        self.__perf_timer.start_period(period, level=2)

        model_call_start = time.perf_counter()
        stream_result = await self.__invoke_and_accumulate_stream_with_recovery(period)
        model_call_duration = time.perf_counter() - model_call_start

        tool_calls = stream_result.tool_calls

        usage = stream_result.usage
        logger.info(
            format_event(
                "Model call completed",
                iteration=self.__iterations_counter,
                deployment=self.__orchestrator_deployment_name,
                duration=format_duration(model_call_duration),
                finish=stream_result.finish_reason,
                tools=_tool_call_labels(tool_calls) if tool_calls else None,
                content_length=len(stream_result.content),
                tokens=(f"{usage.prompt_tokens}/{usage.completion_tokens}" if usage else None),
            )
        )

        if stream_result.usage and self.__SHOW_USAGE_STATISTICS:
            self.__usage_statistics_list.append(
                DeploymentUsage(
                    model_name=self.__orchestrator_deployment_name,
                    prompt_tokens=stream_result.usage.prompt_tokens,
                    completion_tokens=stream_result.usage.completion_tokens,
                )
            )

        self._raise_if_output_truncated(stream_result)

        # Thinking stages stay in custom_content (streamed to choice), not in state.
        response_state = dict(stream_result.state or {})
        state: dict[str, object] | None = (
            {STATE_KEY_ORCHESTRATOR: response_state} if response_state else None
        )

        custom_content_kwargs: dict[str, object] = {
            "attachments": stream_result.attachments,
        }
        if state:
            custom_content_kwargs["state"] = state
            # Persist orchestrator response state so it's available for the next request.
            for key, value in state.items():
                self.__state_holder.add_state(key, value)

        self.__messages_context.append_message(
            Message(
                role=Role.ASSISTANT,
                content=stream_result.content or " ",
                custom_content=CustomContent(**custom_content_kwargs),
                tool_calls=AccumulatedToolCall.to_sdk_tool_calls(tool_calls),
            )
        )

        self._record_usage(usage)
        self.__perf_timer.add_milestone(period, "assistant_response_received")
        _log_messages("Message from agent", self.__messages_context.messages)

        if not tool_calls:
            self.__perf_timer.stop_period(period)
            self.__deferred_stage_close_registry.flush()
            return False

        if self.__tool_names:
            external = [tc for tc in tool_calls if tc.name in self.__tool_names]
            internal = [tc for tc in tool_calls if tc.name not in self.__tool_names]
        else:
            external = []
            internal = tool_calls

        adopted_stages = stream_result.adopted_tool_stages
        if internal:
            await self._execute_internal_tool_calls(internal, adopted_stages, period)

        # Close stages for external/unknown tools that were not adopted by arun.
        stream_result.close_remaining_adopted_tool_stages()

        if external:
            self._surface_external_tool_calls(external, period)
            return False

        self.__perf_timer.stop_period(period)
        _log_messages("Message from context", self.__messages_context.messages)
        return True

    async def _execute_internal_tool_calls(
        self,
        tool_calls: list[AccumulatedToolCall],
        adopted_tool_stages: dict[str, AdoptedToolStage],
        period: str,
    ) -> None:
        self.__total_tool_calls += len(tool_calls)
        _log_tool_calls("Agent requests internal tool calls", tool_calls)
        tool_call_results = await self.__tool_executor.execute(
            tool_calls, adopted_tool_stages=adopted_tool_stages
        )
        self.__perf_timer.add_milestone(period, "tools_executed")
        if not tool_call_results:
            names = _tool_call_labels(tool_calls)
            raise RuntimeError(f"Tool call(s) {names} doesn't return any result.")

        logger.debug("Tool call results: count=%d", len(tool_call_results))
        log_payload(logger, "Tool call results: %s", tool_call_results)
        for tool_call_result in tool_call_results:
            tool_call_result_message = tool_call_result.to_tool_message()
            self.__messages_context.append_message(tool_call_result_message)
            propagated_urls: set[str] = set()
            for attachment in tool_call_result.propagate_to_choice:
                url = attachment.url
                if url is not None:
                    propagated_urls.add(url)
                    if url in self.__propagated_attachment_urls:
                        logger.debug("Skipping duplicate attachment URL %s", sanitize_url(url))
                        continue
                    self.__propagated_attachment_urls.add(url)
                self.__choice.add_attachment(**attachment.model_dump(exclude={"index"}))
            if tool_call_result.attachments:
                for attachment in tool_call_result.attachments:
                    if attachment.url and attachment.url not in propagated_urls:
                        self.__suppressed_attachment_registry.suppress(attachment.url)
            if tool_call_result.annotations:
                self._send_annotations(tool_call_result.annotations)
            if tool_call_result.form_schema is not None:
                self._send_form_schema(tool_call_result.form_schema)
            if tool_call_result.usage and self.__SHOW_USAGE_STATISTICS:
                self.__usage_statistics_list.extend(tool_call_result.usage)
        self.__perf_timer.add_milestone(period, "tool_results_applied")

    def _send_annotations(self, annotations: list[dict[str, Any]]) -> None:
        """Pass a tool's citation annotations through to the choice unchanged."""
        logger.debug("Propagating annotations: count=%d", len(annotations))
        self.__choice.send_chunk(
            ArbitraryChunk(
                {
                    "choices": [
                        {
                            "index": self.__choice.index,
                            "delta": {"custom_fields": {"annotations": annotations}},
                        }
                    ]
                }
            )
        )

    def _send_form_schema(self, form_schema: dict[str, Any]) -> None:
        """Send a tool's form schema to the choice. SDK allows set_form_schema only once.

        The schema is also kept on the tool message's custom_content (via
        ToolCallResult.to_tool_message), so the next request can identify the source
        tool from history by tool_call_id — no state markers needed.
        """
        if self.__form_schema_sent:
            logger.debug("Skipping form_schema: already sent for this choice")
            return
        self.__form_schema_sent = True
        logger.debug("Propagating form_schema to choice")
        self.__choice.set_form_schema(form_schema)

    def _raise_if_output_truncated(self, stream_result: ChatStreamAccumulator) -> None:
        """Fail the turn if the model output hit the max_tokens limit."""
        if stream_result.finish_reason != FINISH_REASON_LENGTH:
            return
        # Cut-off output is unusable (tool-call JSON included), and a retry hits the same limit.
        tool_calls = stream_result.tool_calls
        if not tool_calls:
            stream_result.close_remaining_adopted_tool_stages(Status.FAILED)
            raise ModelOutputTruncatedException()
        # Output stops inside the last call, the only one cut off.
        cut_off_call = tool_calls[-1]
        error = ModelOutputTruncatedException(
            cut_off_call.name, argument_being_written(cut_off_call.arguments)
        )
        if adopted := stream_result.adopted_tool_stages.get(cut_off_call.id):
            adopted.stage.append_content(f"> ##### Error:\n{error}\n")
        stream_result.close_remaining_adopted_tool_stages(Status.FAILED)
        self._record_cut_off_tool_calls(stream_result.content, tool_calls, error)
        raise error

    def _record_cut_off_tool_calls(
        self,
        content: str,
        tool_calls: list[AccumulatedToolCall],
        error: ModelOutputTruncatedException,
    ) -> None:
        """Save a cut-off reply's calls as failed, so the model sees them in the next turn."""
        cut_off_id = tool_calls[-1].id
        # History drops external calls, so a result for one would have no matching call.
        tool_calls = [tc for tc in tool_calls if tc.name not in self.__tool_names]
        # The error text is for the user; the model needs to know to split the work.
        model_message = (
            f"Not run. Your reply hit the max_tokens limit while writing {error.target}, "
            "so the arguments were cut off and could not be parsed. "
            "The limit applies to every reply, so the same call will be cut off again. "
            "Split the content across several smaller calls."
        )
        sdk_tool_calls = AccumulatedToolCall.to_sdk_tool_calls(tool_calls) or []
        for sdk_tool_call in sdk_tool_calls:
            if sdk_tool_call.id == cut_off_id:
                # Providers reject cut-off JSON in history.
                sdk_tool_call.function.arguments = "{}"
        self.__messages_context.append_message(
            Message(role=Role.ASSISTANT, content=content or " ", tool_calls=sdk_tool_calls)
        )
        for tc in tool_calls:
            self.__messages_context.append_message(
                ToolCallResult(
                    tool_call_id=tc.id,
                    content=(
                        model_message
                        if tc.id == cut_off_id
                        else "Not run because another call in the same reply was cut off."
                    ),
                    content_type="text/plain",
                    is_error=True,
                ).to_tool_message()
            )
        # Saved model state replays the cut-off tool_use, which the provider rejects.
        self.__state_holder.add_state(STATE_KEY_ORCHESTRATOR, {})

    def _surface_external_tool_calls(
        self, tool_calls: list[AccumulatedToolCall], period: str
    ) -> None:
        self.__total_tool_calls += len(tool_calls)
        self.__completion_kind = "external_tool_calls"
        _log_tool_calls("Surfacing external tool calls to client", tool_calls)
        for tc in tool_calls:
            self.__choice.create_function_tool_call(tc.id, tc.name, tc.arguments)
        self.__perf_timer.stop_period(period)
        self.__deferred_stage_close_registry.flush()

    async def __invoke_and_accumulate_stream_with_recovery(
        self, period: str
    ) -> ChatStreamAccumulator:
        """Invoke assistant and consume stream; on APIError during stream, run recovery once."""
        while True:
            assistant_invoker = self.__assistant_invoker_provider.get()
            chat_completion_stream = await assistant_invoker.invoke()
            self.__perf_timer.add_milestone(period, "llm_request_created")
            try:
                stream_result = await self.accumulate_stream(chat_completion_stream, period)
                self.__perf_timer.add_milestone(period, "llm_stream_completed")
                return stream_result
            except APIError as e:
                self.__chat_completion_recovery.apply_message_recovery(
                    e, retry_scope=STREAM_ACCUMULATION_RETRY_SCOPE
                )

    async def accumulate_stream(
        self, chat_completion_stream: AsyncStream[ChatCompletionChunk], period: str | None = None
    ) -> ChatStreamAccumulator:
        registry = self.__suppressed_attachment_registry
        on_first_chunk: Callable[[], None] | None = None
        on_first_tool_call: Callable[[], None] | None = None
        if period is not None:
            milestone_period = period

            def mark_first_chunk() -> None:
                self.__perf_timer.add_milestone(milestone_period, "llm_first_chunk")

            def mark_first_tool_call() -> None:
                self.__perf_timer.add_milestone(milestone_period, "llm_first_tool_call_delta")

            on_first_chunk = mark_first_chunk
            on_first_tool_call = mark_first_tool_call
        try:
            return await self.__stream_handler.process_stream(
                chunks=chat_completion_stream,
                config=ChatStreamConfig(
                    destination=self.__choice,
                    stream_content=True,
                    propagate_stages=self.__propagate_orchestrator_stages,
                    attachment_filter=lambda a: not registry.is_suppressed(a.url),
                    on_first_chunk=on_first_chunk,
                    on_first_tool_call=on_first_tool_call,
                ),
            )
        except ChatStreamHandlerError:
            logger.exception("Orchestrator stream handling failed.")
            raise

    def _build_tool_execution_history(self) -> list[dict[str, object]]:
        """Build tool execution history by extracting ASSISTANT and TOOL messages.

        Stores messages directly to preserve parallel tool call grouping.
        Only includes ASSISTANT messages with tool_calls and TOOL messages.
        ASSISTANT messages whose tool calls are all external (client-side) are excluded
        because they are surfaced via create_function_tool_call, not executed server-side.
        For mixed ASSISTANT messages (both internal and external tool calls), external
        tool calls are stripped so that reconstruction produces valid LLM history.
        """
        history: list[dict[str, object]] = []

        for msg in reversed(self.__messages_context.messages):
            if msg.role == Role.USER:
                break
            if msg.role == Role.TOOL:
                history.append(msg.model_dump(mode="json", exclude_none=True))
            elif (
                msg.role == Role.ASSISTANT
                and msg.tool_calls
                and not self._is_all_external(msg.tool_calls)
            ):
                msg_dict = msg.model_dump(mode="json", exclude_none=True)
                if self.__tool_names and msg_dict.get("tool_calls"):
                    msg_dict["tool_calls"] = [
                        tc
                        for tc in msg_dict["tool_calls"]
                        if tc.get("function", {}).get("name") not in self.__tool_names
                    ]
                history.append(msg_dict)

        return history[::-1]

    def _is_all_external(self, tool_calls: list) -> bool:
        """True if every tool call in the list is an external (client-side) tool."""
        return bool(self.__tool_names) and all(
            tc.function.name in self.__tool_names for tc in tool_calls
        )

    def _is_terminal_completion(self) -> bool:
        """True when the latest message is a final assistant response (no tool calls)."""
        messages = self.__messages_context.messages
        if not messages:
            return False
        last = messages[-1]
        return bool(last.role == Role.ASSISTANT and not last.tool_calls)
