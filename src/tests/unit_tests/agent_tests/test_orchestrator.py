from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock, Mock

import openai
import pytest
from aidial_sdk.chat_completion import Status
from aidial_sdk.chat_completion.chunks import ArbitraryChunk
from aidial_sdk.chat_completion.request import (
    Attachment,
    CustomContent,
    FunctionCall,
    Message,
    Role,
    ToolCall,
)

from quickapp.common import DeploymentUsage
from quickapp.common.chat_completion_recovery import ChatCompletionRecoveryService
from quickapp.common.chat_completion_stream.tool_call import AccumulatedToolCall
from quickapp.common.exceptions import ModelOutputTruncatedException
from quickapp.common.file_reference_pattern import to_file_url_reference
from quickapp.common.messages_mixin import MessagesMixin
from quickapp.common.request_async_close_registry import RequestAsyncCloseRegistry
from quickapp.common.stage_close_registry import DeferredStageCloseRegistry
from quickapp.common.tool_call_result import IS_ERROR_STATE_KEY
from quickapp.common.tool_names import INTERNAL_ATTACHMENTS_GET_CONTENT_TOOL_NAME
from quickapp.core.agent import Orchestrator
from quickapp.core.agent._suppressed_attachment_registry import SuppressedAttachmentRegistry
from quickapp.core.agent.models import (
    STATE_KEY_CONTEXT_USAGE,
    STATE_KEY_ORCHESTRATOR,
    TOOL_EXECUTION_HISTORY,
)
from quickapp.orchestrator_attachment_strategies.lazy_on_demand._get_content_history_policy import (
    _GetContentHistoryPolicy,
)
from quickapp.orchestrator_attachment_strategies.lazy_on_demand._get_content_tool_response import (
    GetContentToolResponse,
)
from tests.unit_tests.stream_test_doubles import SpyChoice


def _recovery_service(
    messages_context: MessagesMixin,
    *,
    policies: list | None = None,
    deferred_stage_close_registry: DeferredStageCloseRegistry | None = None,
) -> ChatCompletionRecoveryService:
    return ChatCompletionRecoveryService(
        messages_context,
        policies or [],
        deferred_stage_close_registry or DeferredStageCloseRegistry(),
    )


def _make_accumulated_tool_call(id: str, name: str, arguments: str = "{}") -> AccumulatedToolCall:
    tc = AccumulatedToolCall()
    tc._id = id
    tc._name = name
    tc._arguments = arguments
    return tc


@pytest.mark.asyncio
async def test_invoke_no_tool_calls_processes_usage_and_sets_state():
    # Mocks and simple objects
    presentation_settings = SimpleNamespace(show_usage_statistics=True)

    messages_list: list[Message] = []
    messages_context = Mock()
    messages_context.append_message = Mock(side_effect=lambda msg: messages_list.append(msg))
    messages_context.messages = messages_list

    choice = SpyChoice()

    # assistant call result without tool calls, with usage
    assistant_result = SimpleNamespace(
        content="response",
        attachments=[],
        tool_calls=[],
        usage=SimpleNamespace(prompt_tokens=5, completion_tokens=7),
        state=None,
        adopted_tool_stages={},
        finish_reason=None,
        close_remaining_adopted_tool_stages=Mock(),
    )

    assistant_invoker = Mock()
    assistant_invoker.invoke = AsyncMock(return_value="stream")
    assistant_invoker_provider = Mock(get=Mock(return_value=assistant_invoker))

    stream_handler = Mock()
    stream_handler.process_stream = AsyncMock(return_value=assistant_result)

    state_holder = Mock()
    initial_state = {"some": "state"}
    state_holder.get_state = Mock(return_value=initial_state)
    state_holder.add_state = Mock()

    usage_statistics_service = Mock()
    usage_statistics_service.process_usage_statistics = AsyncMock()

    tool_executor = _mock_tool_executor()

    app_config = SimpleNamespace(
        orchestrator=SimpleNamespace(
            max_iterations=5,
            deployment=SimpleNamespace(deployment_id="test-model"),
            propagate_stages=True,
        )
    )

    orchestrator = Orchestrator(
        presentation_settings=presentation_settings,
        messages_context=messages_context,
        choice=choice,
        state_holder=state_holder,
        usage_statistics_service=usage_statistics_service,
        tool_executor=tool_executor,
        assistant_invoker_provider=assistant_invoker_provider,
        stream_handler=stream_handler,
        orchestrator_deployment=SimpleNamespace(deployment_id="test-model"),
        app_config=app_config,
        perf_timer=Mock(),
        deferred_stage_close_registry=DeferredStageCloseRegistry(),
        chat_completion_recovery=_recovery_service(messages_context),
        tool_execution_history_policies=[],
        tool_names=frozenset(),
        request_async_close_registry=RequestAsyncCloseRegistry(),
        suppressed_attachment_registry=SuppressedAttachmentRegistry(),
        completion_hook_runners=[],
    )

    await orchestrator.invoke()

    # No tool calls and no stream state: only the context usage of the (single) call is added
    state_holder.add_state.assert_called_once_with(
        STATE_KEY_CONTEXT_USAGE, {"prompt_tokens": 5, "completion_tokens": 7}
    )

    # choice.set_state should be called with the state from state_holder
    assert choice.set_state_calls == [initial_state]

    # usage_statistics_service.process_usage_statistics should be awaited with a list
    usage_statistics_service.process_usage_statistics.assert_awaited_once()
    called_arg = usage_statistics_service.process_usage_statistics.call_args[0][0]
    assert isinstance(called_arg, list)
    assert len(called_arg) == 1
    assert isinstance(called_arg[0], DeploymentUsage)
    assert called_arg[0].model_name == "test-model"


@pytest.mark.asyncio
async def test_stream_phase_api_error_retries_after_recovery():
    presentation_settings = SimpleNamespace(show_usage_statistics=False)

    messages_list: list[Message] = []
    messages_context = Mock()
    messages_context.append_message = Mock(side_effect=lambda msg: messages_list.append(msg))
    messages_context.messages = messages_list

    choice = SpyChoice()

    assistant_result = SimpleNamespace(
        content="response",
        attachments=[],
        tool_calls=[],
        usage=None,
        state=None,
        adopted_tool_stages={},
        finish_reason=None,
        close_remaining_adopted_tool_stages=Mock(),
    )

    api_err = openai.APIError(message="Unsupported media type", request=MagicMock(), body=None)

    assistant_invoker = Mock()
    assistant_invoker.invoke = AsyncMock(return_value="stream")
    assistant_invoker_provider = Mock(get=Mock(return_value=assistant_invoker))

    stream_handler = Mock()
    stream_handler.process_stream = AsyncMock(side_effect=[api_err, assistant_result])

    recovery_policy = Mock()
    recovery_policy.try_recover.return_value = True

    deferred_registry = Mock(spec=DeferredStageCloseRegistry)

    orchestrator = Orchestrator(
        presentation_settings=presentation_settings,
        messages_context=messages_context,
        choice=choice,
        state_holder=Mock(get_state=Mock(return_value={}), add_state=Mock()),
        usage_statistics_service=Mock(process_usage_statistics=AsyncMock()),
        tool_executor=_mock_tool_executor(),
        assistant_invoker_provider=assistant_invoker_provider,
        stream_handler=stream_handler,
        orchestrator_deployment=SimpleNamespace(deployment_id="test-model"),
        app_config=SimpleNamespace(
            orchestrator=SimpleNamespace(
                max_iterations=5,
                deployment=SimpleNamespace(deployment_id="test-model"),
                propagate_stages=True,
            )
        ),
        perf_timer=Mock(),
        deferred_stage_close_registry=deferred_registry,
        chat_completion_recovery=_recovery_service(
            messages_context,
            policies=[recovery_policy],
            deferred_stage_close_registry=deferred_registry,
        ),
        tool_execution_history_policies=[],
        tool_names=frozenset(),
        request_async_close_registry=RequestAsyncCloseRegistry(),
        suppressed_attachment_registry=SuppressedAttachmentRegistry(),
        completion_hook_runners=[],
    )

    await orchestrator.invoke()

    assert assistant_invoker.invoke.await_count == 2
    assert stream_handler.process_stream.await_count == 2
    recovery_policy.try_recover.assert_called_once()
    assert recovery_policy.try_recover.call_args[0][0] is messages_list
    assert recovery_policy.try_recover.call_args[0][1] is api_err
    deferred_registry.sync_deferred_stage_ui_with_tool_messages.assert_called_once_with(
        messages_list
    )


@pytest.mark.asyncio
async def test_stream_phase_api_error_raises_when_recovery_no_op():
    presentation_settings = SimpleNamespace(show_usage_statistics=False)

    messages_list: list[Message] = []
    messages_context = Mock()
    messages_context.append_message = Mock(side_effect=lambda msg: messages_list.append(msg))
    messages_context.messages = messages_list

    choice = SpyChoice()

    api_err = openai.APIError(message="upstream", request=MagicMock(), body=None)

    assistant_invoker = Mock()
    assistant_invoker.invoke = AsyncMock(return_value="stream")
    assistant_invoker_provider = Mock(get=Mock(return_value=assistant_invoker))

    stream_handler = Mock()
    stream_handler.process_stream = AsyncMock(side_effect=api_err)

    recovery_policy = Mock()
    recovery_policy.try_recover.return_value = False

    orchestrator = Orchestrator(
        presentation_settings=presentation_settings,
        messages_context=messages_context,
        choice=choice,
        state_holder=Mock(get_state=Mock(return_value={}), add_state=Mock()),
        usage_statistics_service=Mock(process_usage_statistics=AsyncMock()),
        tool_executor=_mock_tool_executor(),
        assistant_invoker_provider=assistant_invoker_provider,
        stream_handler=stream_handler,
        orchestrator_deployment=SimpleNamespace(deployment_id="test-model"),
        app_config=SimpleNamespace(
            orchestrator=SimpleNamespace(
                max_iterations=5,
                deployment=SimpleNamespace(deployment_id="test-model"),
                propagate_stages=True,
            )
        ),
        perf_timer=Mock(),
        deferred_stage_close_registry=DeferredStageCloseRegistry(),
        chat_completion_recovery=_recovery_service(messages_context, policies=[recovery_policy]),
        tool_execution_history_policies=[],
        tool_names=frozenset(),
        request_async_close_registry=RequestAsyncCloseRegistry(),
        suppressed_attachment_registry=SuppressedAttachmentRegistry(),
        completion_hook_runners=[],
    )

    with pytest.raises(openai.APIError):
        await orchestrator.invoke()

    assert assistant_invoker.invoke.await_count == 1
    assert stream_handler.process_stream.await_count == 1


@pytest.mark.asyncio
async def test_invoke_with_tool_calls_executes_tools_and_updates_state_and_messages():
    # Mocks and simple objects
    presentation_settings = SimpleNamespace(show_usage_statistics=True)

    messages_list: list[Message] = [Message(role=Role.USER, content="hello")]
    messages_context = Mock()
    messages_context.append_message = Mock(side_effect=lambda msg: messages_list.append(msg))
    messages_context.messages = messages_list

    choice = SpyChoice()

    # First assistant result contains tool_calls, second has none (to end loop)
    assistant_result_with_tools = SimpleNamespace(
        content="call tool",
        attachments=[],
        tool_calls=[_make_accumulated_tool_call(id="tc-1", name="tool_a")],
        usage=SimpleNamespace(prompt_tokens=1, completion_tokens=1),
        state=None,
        adopted_tool_stages={},
        finish_reason=None,
        close_remaining_adopted_tool_stages=Mock(),
    )
    assistant_result_no_tools = SimpleNamespace(
        content="final",
        attachments=[],
        tool_calls=[],
        usage=SimpleNamespace(prompt_tokens=2, completion_tokens=2),
        state=None,
        adopted_tool_stages={},
        finish_reason=None,
        close_remaining_adopted_tool_stages=Mock(),
    )

    assistant_invoker = Mock()
    assistant_invoker.invoke = AsyncMock(return_value="stream")
    assistant_invoker_provider = Mock(get=Mock(return_value=assistant_invoker))

    stream_handler = Mock()
    # Return with tools first, then without tools to stop loop
    stream_handler.process_stream = AsyncMock(
        side_effect=[assistant_result_with_tools, assistant_result_no_tools]
    )

    state_holder = Mock()
    state_holder.get_state = Mock(return_value={})
    state_holder.add_state = Mock()

    usage_statistics_service = Mock()
    usage_statistics_service.process_usage_statistics = AsyncMock()

    # Prepare tool executor result — tool message must be a real Message for the helper
    tool_message = Message(role=Role.TOOL, content="tool output", tool_call_id="tc-1")
    tool_result = Mock()
    tool_result.attachments = None
    tool_result.to_tool_message = Mock(return_value=tool_message)

    # propagate_to_choice contains attachments with model_dump()
    attach = Mock()
    attach.model_dump = Mock(return_value={"id": "att1", "content": "data"})
    tool_result.annotations = []
    tool_result.form_schema = None
    tool_result.propagate_to_choice = [attach]

    # tool_result.usage is a list compatible with DeploymentUsage instances
    tool_result.usage = [
        DeploymentUsage(model_name="test-model", prompt_tokens=3, completion_tokens=4)
    ]

    tool_executor = _mock_tool_executor()
    tool_executor.execute = AsyncMock(return_value=[tool_result])

    app_config = SimpleNamespace(
        orchestrator=SimpleNamespace(
            max_iterations=10,
            deployment=SimpleNamespace(deployment_id="test-model"),
            propagate_stages=True,
        )
    )

    orchestrator = Orchestrator(
        presentation_settings=presentation_settings,
        messages_context=messages_context,
        choice=choice,
        state_holder=state_holder,
        usage_statistics_service=usage_statistics_service,
        tool_executor=tool_executor,
        assistant_invoker_provider=assistant_invoker_provider,
        stream_handler=stream_handler,
        orchestrator_deployment=SimpleNamespace(deployment_id="test-model"),
        app_config=app_config,
        perf_timer=Mock(),
        deferred_stage_close_registry=DeferredStageCloseRegistry(),
        chat_completion_recovery=_recovery_service(messages_context),
        tool_execution_history_policies=[],
        tool_names=frozenset(),
        request_async_close_registry=RequestAsyncCloseRegistry(),
        suppressed_attachment_registry=SuppressedAttachmentRegistry(),
        completion_hook_runners=[],
    )

    await orchestrator.invoke()

    # tool_executor.execute must have been called with the tool_calls from the first assistant result
    tool_executor.execute.assert_awaited_once()
    called_with_tool_calls = tool_executor.execute.call_args[0][0]
    assert called_with_tool_calls == assistant_result_with_tools.tool_calls

    # append_message should be called for the tool result message
    messages_context.append_message.assert_any_call(tool_message)

    # attachments should be propagated to choice via add_attachment
    attach.model_dump.assert_called()
    assert len(choice.add_attachment_kwargs) == 1
    assert choice.add_attachment_kwargs[0] == attach.model_dump()

    # tool_execution_history is persisted exactly once in finally (no stream state in mocks)
    value = _single_add_state_call(state_holder, TOOL_EXECUTION_HISTORY)
    assert isinstance(value, list)
    # New format stores messages directly: ASSISTANT + TOOL = 2 messages
    assert len(value) == 2
    assert value[0]["role"] == "assistant"
    assert value[1]["role"] == "tool"


@pytest.mark.asyncio
async def test_invoke_with_stream_state_puts_only_response_state_under_orchestrator():
    """state.orchestrator contains only response state (e.g. claude_message_content), not stages."""
    messages_list: list[Message] = []
    messages_context = Mock()
    messages_context.append_message = Mock(side_effect=lambda msg: messages_list.append(msg))
    messages_context.messages = messages_list

    choice = SpyChoice()

    stream_state = {"claude_message_content": "thinking output"}
    assistant_result = SimpleNamespace(
        content="response",
        attachments=[],
        tool_calls=[],
        usage=SimpleNamespace(prompt_tokens=1, completion_tokens=2),
        state=stream_state,
        stages=[{"name": "Thinking", "content": "..."}],  # stages must not appear in state
        adopted_tool_stages={},
        finish_reason=None,
        close_remaining_adopted_tool_stages=Mock(),
    )

    assistant_invoker = Mock()
    assistant_invoker.invoke = AsyncMock(return_value="stream")
    assistant_invoker_provider = Mock(get=Mock(return_value=assistant_invoker))

    stream_handler = Mock()
    stream_handler.process_stream = AsyncMock(return_value=assistant_result)

    state_holder = Mock()
    state_holder.get_state = Mock(return_value={})
    state_holder.add_state = Mock()

    orchestrator = Orchestrator(
        presentation_settings=SimpleNamespace(show_usage_statistics=False),
        messages_context=messages_context,
        choice=choice,
        state_holder=state_holder,
        usage_statistics_service=Mock(process_usage_statistics=AsyncMock()),
        tool_executor=_mock_tool_executor(),
        assistant_invoker_provider=assistant_invoker_provider,
        stream_handler=stream_handler,
        orchestrator_deployment=SimpleNamespace(deployment_id="test-model"),
        app_config=SimpleNamespace(
            orchestrator=SimpleNamespace(
                max_iterations=5,
                deployment=SimpleNamespace(deployment_id="m"),
                propagate_stages=True,
            )
        ),
        perf_timer=Mock(),
        deferred_stage_close_registry=DeferredStageCloseRegistry(),
        chat_completion_recovery=_recovery_service(messages_context),
        tool_execution_history_policies=[],
        tool_names=frozenset(),
        request_async_close_registry=RequestAsyncCloseRegistry(),
        suppressed_attachment_registry=SuppressedAttachmentRegistry(),
        completion_hook_runners=[],
    )

    await orchestrator.invoke()

    # Appended message has state.orchestrator = response state only (no "stages")
    assert len(messages_list) == 1
    msg = messages_list[0]
    assert msg.custom_content is not None
    state = msg.custom_content.state
    assert state is not None
    assert STATE_KEY_ORCHESTRATOR in state
    orch = state[STATE_KEY_ORCHESTRATOR]
    assert orch == {"claude_message_content": "thinking output"}
    assert "stages" not in orch

    # state_holder received orchestrator state (response state only)
    state_holder.add_state.assert_called()
    orch_calls = [
        c[0] for c in state_holder.add_state.call_args_list if c[0][0] == STATE_KEY_ORCHESTRATOR
    ]
    assert len(orch_calls) == 1
    assert orch_calls[0][1] == stream_state


@pytest.mark.asyncio
async def test_invoke_tool_calls_returns_no_results_raises_runtime_error():
    presentation_settings = SimpleNamespace(show_usage_statistics=True)

    messages_list: list[Message] = []
    messages_context = Mock()
    messages_context.append_message = Mock(side_effect=lambda msg: messages_list.append(msg))
    messages_context.messages = messages_list

    choice = SpyChoice()

    # Assistant result contains a properly shaped tool_call entry
    assistant_result_with_tools = SimpleNamespace(
        content="call tool",
        attachments=[],
        tool_calls=[_make_accumulated_tool_call(id="tc-1", name="tool_a")],
        usage=SimpleNamespace(prompt_tokens=1, completion_tokens=1),
        state=None,
        adopted_tool_stages={},
        finish_reason=None,
        close_remaining_adopted_tool_stages=Mock(),
    )

    assistant_invoker = Mock()
    assistant_invoker.invoke = AsyncMock(return_value="stream")
    assistant_invoker_provider = Mock(get=Mock(return_value=assistant_invoker))

    stream_handler = Mock()
    stream_handler.process_stream = AsyncMock(return_value=assistant_result_with_tools)

    state_holder = Mock()
    state_holder.get_state = Mock(return_value={})
    state_holder.add_state = Mock()

    usage_statistics_service = Mock()
    usage_statistics_service.process_usage_statistics = AsyncMock()

    # Tool executor returns no results (falsy) to trigger the error path
    tool_executor = _mock_tool_executor()
    tool_executor.execute = AsyncMock(return_value=[])

    app_config = SimpleNamespace(
        orchestrator=SimpleNamespace(
            max_iterations=5,
            deployment=SimpleNamespace(deployment_id="test-model"),
            propagate_stages=True,
        )
    )

    orchestrator = Orchestrator(
        presentation_settings=presentation_settings,
        messages_context=messages_context,
        choice=choice,
        state_holder=state_holder,
        usage_statistics_service=usage_statistics_service,
        tool_executor=tool_executor,
        assistant_invoker_provider=assistant_invoker_provider,
        stream_handler=stream_handler,
        orchestrator_deployment=SimpleNamespace(deployment_id="test-model"),
        app_config=app_config,
        perf_timer=Mock(),
        deferred_stage_close_registry=DeferredStageCloseRegistry(),
        chat_completion_recovery=_recovery_service(messages_context),
        tool_execution_history_policies=[],
        tool_names=frozenset(),
        request_async_close_registry=RequestAsyncCloseRegistry(),
        suppressed_attachment_registry=SuppressedAttachmentRegistry(),
        completion_hook_runners=[],
    )

    with pytest.raises(RuntimeError) as excinfo:
        await orchestrator.invoke()

    assert "doesn't return any result" in str(excinfo.value)
    tool_executor.execute.assert_awaited_once()


def _single_add_state_call(state_holder: Mock, key: str) -> Any:
    """Return the value passed to the only ``add_state(key, ...)`` call."""
    calls = [c.args for c in state_holder.add_state.call_args_list if c.args[0] == key]
    assert len(calls) == 1
    return calls[0][1]


def _cut_off_orchestrator(stream_result: SimpleNamespace) -> SimpleNamespace:
    """Orchestrator whose single model call returns ``stream_result`` (finish_reason=length)."""
    messages_list: list[Message] = []
    messages_context = Mock()
    messages_context.append_message = Mock(side_effect=lambda msg: messages_list.append(msg))
    messages_context.messages = messages_list
    choice = SpyChoice()
    stream_handler = Mock(process_stream=AsyncMock(return_value=stream_result))
    assistant_invoker = Mock(invoke=AsyncMock(return_value="stream"))
    usage_statistics_service = Mock(process_usage_statistics=AsyncMock())
    tool_executor = _mock_tool_executor(execute=AsyncMock())
    state_holder = Mock(get_state=Mock(return_value={}), add_state=Mock())
    orchestrator = Orchestrator(
        presentation_settings=SimpleNamespace(show_usage_statistics=True),
        messages_context=messages_context,
        choice=choice,
        state_holder=state_holder,
        usage_statistics_service=usage_statistics_service,
        tool_executor=tool_executor,
        assistant_invoker_provider=Mock(get=Mock(return_value=assistant_invoker)),
        stream_handler=stream_handler,
        orchestrator_deployment=SimpleNamespace(deployment_id="test-model"),
        app_config=SimpleNamespace(
            orchestrator=SimpleNamespace(
                max_iterations=5,
                deployment=SimpleNamespace(deployment_id="test-model"),
                propagate_stages=True,
            )
        ),
        perf_timer=Mock(),
        deferred_stage_close_registry=DeferredStageCloseRegistry(),
        chat_completion_recovery=_recovery_service(messages_context),
        tool_execution_history_policies=[],
        tool_names=frozenset(),
        request_async_close_registry=RequestAsyncCloseRegistry(),
        suppressed_attachment_registry=SuppressedAttachmentRegistry(),
        completion_hook_runners=[],
    )
    return SimpleNamespace(
        orchestrator=orchestrator,
        messages=messages_list,
        tool_executor=tool_executor,
        usage_service=usage_statistics_service,
        state_holder=state_holder,
    )


_CUT_OFF_USAGE = DeploymentUsage(model_name="test-model", prompt_tokens=1, completion_tokens=300)


def _cut_off_result(tool_calls: list[AccumulatedToolCall]) -> SimpleNamespace:
    return SimpleNamespace(
        content="partial answer",
        attachments=[],
        tool_calls=tool_calls,
        usage=SimpleNamespace(prompt_tokens=1, completion_tokens=300),
        state=None,
        adopted_tool_stages={},
        finish_reason="length",
        close_remaining_adopted_tool_stages=Mock(),
    )


@pytest.mark.asyncio
async def test_cut_off_text_reply_raises_truncated_error():
    cut_off = _cut_off_orchestrator(_cut_off_result(tool_calls=[]))

    with pytest.raises(ModelOutputTruncatedException):
        await cut_off.orchestrator.invoke()

    assert cut_off.messages == []
    cut_off.usage_service.process_usage_statistics.assert_awaited_once_with([_CUT_OFF_USAGE])


@pytest.mark.parametrize(
    "arguments, expected",
    [
        (
            '{"path": "work/content.json", "content": "abc',
            "while writing the `content` argument of the `write_file` tool call",
        ),
        ('{"path": "work/content.json", "con', "while writing the `write_file` tool call"),
        ('{"pa', "while writing the `write_file` tool call"),
    ],
)
@pytest.mark.asyncio
async def test_cut_off_tool_call_names_tool_and_argument_without_running_tool(arguments, expected):
    tool_call = _make_accumulated_tool_call(id="tc-1", name="write_file", arguments=arguments)
    result = _cut_off_result(tool_calls=[tool_call])
    stage = Mock()
    result.adopted_tool_stages = {"tc-1": SimpleNamespace(stage=stage)}
    cut_off = _cut_off_orchestrator(result)

    with pytest.raises(ModelOutputTruncatedException, match=expected) as error:
        await cut_off.orchestrator.invoke()

    cut_off.tool_executor.execute.assert_not_awaited()
    stage.append_content.assert_called_once_with(f"> ##### Error:\n{error.value}\n")
    result.close_remaining_adopted_tool_stages.assert_called_once_with(Status.FAILED)
    # Recorded as failed so the next turn's history shows the model what happened.
    assistant, tool = cut_off.messages
    assert assistant.tool_calls[0].function.arguments == "{}"
    assert tool.tool_call_id == "tc-1" and expected in tool.content
    assert "Split the content across several smaller calls" in tool.content
    assert "administrator" not in tool.content
    assert tool.custom_content.state == {IS_ERROR_STATE_KEY: True}
    cut_off.state_holder.add_state.assert_any_call(STATE_KEY_ORCHESTRATOR, {})
    cut_off.usage_service.process_usage_statistics.assert_awaited_once_with([_CUT_OFF_USAGE])


@pytest.mark.asyncio
async def test_cut_off_reply_keeps_complete_sibling_tool_call():
    complete = _make_accumulated_tool_call(id="tc-1", name="read_file", arguments='{"path": "a"}')
    last = _make_accumulated_tool_call(id="tc-2", name="write_file", arguments='{"content": "ab')
    cut_off = _cut_off_orchestrator(_cut_off_result(tool_calls=[complete, last]))

    with pytest.raises(ModelOutputTruncatedException):
        await cut_off.orchestrator.invoke()

    cut_off.tool_executor.execute.assert_not_awaited()
    assistant, complete_result, last_result = cut_off.messages
    assert [tc.function.arguments for tc in assistant.tool_calls] == ['{"path": "a"}', "{}"]
    assert complete_result.tool_call_id == "tc-1"
    assert complete_result.content == (
        "Not run because another call in the same reply was cut off."
    )
    assert complete_result.custom_content.state == {IS_ERROR_STATE_KEY: True}
    assert last_result.tool_call_id == "tc-2" and "`write_file`" in last_result.content


def _mock_tool_executor(*, execute=None):
    m = Mock()
    if execute is not None:
        m.execute = execute
    return m


def _make_tool_call(call_id: str, name: str = "tool_a") -> ToolCall:
    return ToolCall(
        id=call_id,
        type="function",
        function=FunctionCall(name=name, arguments="{}"),
    )


def _make_orchestrator(
    messages_list: list[Message],
    *,
    choice: object | None = None,
    tool_executor: object | None = None,
    stream_handler: object | None = None,
    assistant_invoker_provider: object | None = None,
    tool_names: frozenset[str] = frozenset(),
    suppressed_attachment_registry: SuppressedAttachmentRegistry | None = None,
    state_holder: object | None = None,
    usage_statistics_service: object | None = None,
    show_usage_statistics: bool = False,
) -> Orchestrator:
    messages_context = Mock()
    messages_context.append_message = Mock(side_effect=lambda msg: messages_list.append(msg))
    messages_context.messages = messages_list

    return Orchestrator(
        presentation_settings=SimpleNamespace(show_usage_statistics=show_usage_statistics),
        messages_context=messages_context,
        choice=choice or Mock(add_attachment=Mock(), set_state=Mock()),
        state_holder=state_holder or Mock(get_state=Mock(return_value={}), add_state=Mock()),
        usage_statistics_service=usage_statistics_service
        or Mock(process_usage_statistics=AsyncMock()),
        tool_executor=tool_executor or _mock_tool_executor(),
        assistant_invoker_provider=assistant_invoker_provider or Mock(),
        stream_handler=stream_handler or Mock(),
        orchestrator_deployment=SimpleNamespace(deployment_id="test-model"),
        app_config=SimpleNamespace(
            orchestrator=SimpleNamespace(
                max_iterations=10,
                deployment=SimpleNamespace(deployment_id="m"),
                propagate_stages=True,
            )
        ),
        perf_timer=Mock(),
        deferred_stage_close_registry=DeferredStageCloseRegistry(),
        chat_completion_recovery=_recovery_service(messages_context),
        tool_execution_history_policies=[],
        tool_names=tool_names,
        request_async_close_registry=RequestAsyncCloseRegistry(),
        suppressed_attachment_registry=(
            suppressed_attachment_registry or SuppressedAttachmentRegistry()
        ),
        completion_hook_runners=[],
    )


def _stream_result(*, tool_calls: list, usage: object | None) -> SimpleNamespace:
    return SimpleNamespace(
        content="response",
        attachments=[],
        tool_calls=tool_calls,
        usage=usage,
        state=None,
        adopted_tool_stages={},
        finish_reason=None,
        close_remaining_adopted_tool_stages=Mock(),
    )


class TestContextUsageState:
    @pytest.mark.asyncio
    async def test_last_orchestrator_call_usage_wins(self):
        tool_result = Mock(
            usage=None,
            form_schema=None,
            propagate_to_choice=[],
            attachments=None,
            annotations=None,
            to_tool_message=Mock(
                return_value=Message(role=Role.TOOL, content="r", tool_call_id="1")
            ),
        )
        stream_handler = Mock()
        stream_handler.process_stream = AsyncMock(
            side_effect=[
                _stream_result(
                    tool_calls=[_make_accumulated_tool_call("1", "tool_a")],
                    usage=SimpleNamespace(prompt_tokens=100, completion_tokens=10),
                ),
                _stream_result(
                    tool_calls=[], usage=SimpleNamespace(prompt_tokens=250, completion_tokens=20)
                ),
            ]
        )
        state_holder = Mock(get_state=Mock(return_value={}), add_state=Mock())
        usage_statistics_service = Mock(process_usage_statistics=AsyncMock())
        orchestrator = _make_orchestrator(
            [],
            choice=SpyChoice(),
            state_holder=state_holder,
            usage_statistics_service=usage_statistics_service,
            stream_handler=stream_handler,
            tool_executor=_mock_tool_executor(execute=AsyncMock(return_value=[tool_result])),
            assistant_invoker_provider=Mock(
                get=Mock(return_value=Mock(invoke=AsyncMock(return_value="stream")))
            ),
        )

        await orchestrator.invoke()

        assert _single_add_state_call(state_holder, STATE_KEY_CONTEXT_USAGE) == {
            "prompt_tokens": 250,
            "completion_tokens": 20,
        }
        usage_statistics_service.process_usage_statistics.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_no_usage_means_no_context_usage_key(self):
        stream_handler = Mock()
        stream_handler.process_stream = AsyncMock(
            return_value=_stream_result(tool_calls=[], usage=None)
        )
        state_holder = Mock(get_state=Mock(return_value={}), add_state=Mock())
        orchestrator = _make_orchestrator(
            [],
            choice=SpyChoice(),
            state_holder=state_holder,
            stream_handler=stream_handler,
            assistant_invoker_provider=Mock(
                get=Mock(return_value=Mock(invoke=AsyncMock(return_value="stream")))
            ),
        )

        await orchestrator.invoke()

        state_holder.add_state.assert_not_called()

    @pytest.mark.asyncio
    async def test_context_usage_is_reported_alongside_usage_statistics(self):
        stream_handler = Mock()
        stream_handler.process_stream = AsyncMock(
            return_value=_stream_result(
                tool_calls=[], usage=SimpleNamespace(prompt_tokens=250, completion_tokens=20)
            )
        )
        state_holder = Mock(get_state=Mock(return_value={}), add_state=Mock())
        usage_statistics_service = Mock(process_usage_statistics=AsyncMock())
        orchestrator = _make_orchestrator(
            [],
            choice=SpyChoice(),
            state_holder=state_holder,
            usage_statistics_service=usage_statistics_service,
            stream_handler=stream_handler,
            assistant_invoker_provider=Mock(
                get=Mock(return_value=Mock(invoke=AsyncMock(return_value="stream")))
            ),
            show_usage_statistics=True,
        )

        await orchestrator.invoke()

        assert _single_add_state_call(state_holder, STATE_KEY_CONTEXT_USAGE) == {
            "prompt_tokens": 250,
            "completion_tokens": 20,
        }
        usage_statistics_service.process_usage_statistics.assert_awaited_once()
        (collected,), _ = usage_statistics_service.process_usage_statistics.await_args
        assert [(u.prompt_tokens, u.completion_tokens) for u in collected] == [(250, 20)]

    @pytest.mark.asyncio
    async def test_cut_off_call_is_counted_once_and_reported_as_context_usage(self):
        cut_off = _cut_off_orchestrator(_cut_off_result(tool_calls=[]))

        with pytest.raises(ModelOutputTruncatedException):
            await cut_off.orchestrator.invoke()

        assert _single_add_state_call(cut_off.state_holder, STATE_KEY_CONTEXT_USAGE) == {
            "prompt_tokens": 1,
            "completion_tokens": 300,
        }
        cut_off.usage_service.process_usage_statistics.assert_awaited_once_with([_CUT_OFF_USAGE])


class TestBuildToolExecutionHistory:
    def test_empty_messages_returns_empty(self):
        orchestrator = _make_orchestrator([])
        result = orchestrator._build_tool_execution_history()
        assert result == []

    def test_only_user_and_final_assistant_returns_empty(self):
        messages = [
            Message(role=Role.USER, content="hello"),
            Message(role=Role.ASSISTANT, content="hi there"),
        ]
        orchestrator = _make_orchestrator(messages)
        result = orchestrator._build_tool_execution_history()
        assert result == []

    def test_single_tool_call_iteration(self):
        messages = [
            Message(role=Role.USER, content="hello"),
            Message(
                role=Role.ASSISTANT,
                content="",
                tool_calls=[_make_tool_call("tc-1")],
            ),
            Message(role=Role.TOOL, content="result-1", tool_call_id="tc-1"),
            Message(role=Role.ASSISTANT, content="done"),
        ]
        orchestrator = _make_orchestrator(messages)
        result = orchestrator._build_tool_execution_history()
        assert len(result) == 2
        assert result[0]["role"] == "assistant"
        assert result[1]["role"] == "tool"

    def test_multiple_iterations(self):
        messages = [
            Message(role=Role.USER, content="hello"),
            # Iteration 1
            Message(
                role=Role.ASSISTANT,
                content="",
                tool_calls=[_make_tool_call("tc-1")],
            ),
            Message(role=Role.TOOL, content="result-1", tool_call_id="tc-1"),
            # Iteration 2
            Message(
                role=Role.ASSISTANT,
                content="",
                tool_calls=[_make_tool_call("tc-2", name="tool_b")],
            ),
            Message(role=Role.TOOL, content="result-2", tool_call_id="tc-2"),
            # Final
            Message(role=Role.ASSISTANT, content="all done"),
        ]
        orchestrator = _make_orchestrator(messages)
        result = orchestrator._build_tool_execution_history()

        assert len(result) == 4
        assert result[0]["role"] == "assistant"
        assert result[1]["role"] == "tool"
        assert result[2]["role"] == "assistant"
        assert result[3]["role"] == "tool"

    def test_parallel_tool_calls_preserved(self):
        messages = [
            Message(role=Role.USER, content="hello"),
            Message(
                role=Role.ASSISTANT,
                content="",
                tool_calls=[_make_tool_call("tc-1"), _make_tool_call("tc-2", name="tool_b")],
            ),
            Message(role=Role.TOOL, content="result-1", tool_call_id="tc-1"),
            Message(role=Role.TOOL, content="result-2", tool_call_id="tc-2"),
            Message(role=Role.ASSISTANT, content="done"),
        ]
        orchestrator = _make_orchestrator(messages)
        result = orchestrator._build_tool_execution_history()

        assert len(result) == 3
        # Single ASSISTANT with both tool_calls
        assert result[0]["role"] == "assistant"
        assert len(result[0]["tool_calls"]) == 2
        assert result[1]["role"] == "tool"
        assert result[2]["role"] == "tool"

    def test_stops_at_last_user_message(self):
        messages = [
            # Earlier turn (should be excluded)
            Message(role=Role.USER, content="first"),
            Message(
                role=Role.ASSISTANT,
                content="",
                tool_calls=[_make_tool_call("tc-old")],
            ),
            Message(role=Role.TOOL, content="old-result", tool_call_id="tc-old"),
            Message(role=Role.ASSISTANT, content="first answer"),
            # Current turn
            Message(role=Role.USER, content="second"),
            Message(
                role=Role.ASSISTANT,
                content="",
                tool_calls=[_make_tool_call("tc-new")],
            ),
            Message(role=Role.TOOL, content="new-result", tool_call_id="tc-new"),
            Message(role=Role.ASSISTANT, content="second answer"),
        ]
        orchestrator = _make_orchestrator(messages)
        result = orchestrator._build_tool_execution_history()

        # Only current turn's tool call pair
        assert len(result) == 2
        assert result[0]["role"] == "assistant"
        assert result[0]["tool_calls"][0]["id"] == "tc-new"
        assert result[1]["role"] == "tool"
        assert result[1]["content"] == "new-result"

    def test_final_assistant_without_tool_calls_excluded(self):
        messages = [
            Message(role=Role.USER, content="hello"),
            Message(
                role=Role.ASSISTANT,
                content="",
                tool_calls=[_make_tool_call("tc-1")],
            ),
            Message(role=Role.TOOL, content="result", tool_call_id="tc-1"),
            Message(role=Role.ASSISTANT, content="final answer"),  # no tool_calls
        ]
        orchestrator = _make_orchestrator(messages)
        result = orchestrator._build_tool_execution_history()

        # Final ASSISTANT without tool_calls is excluded
        assert len(result) == 2
        assert all(r["role"] != "assistant" or "tool_calls" in r for r in result)

    def test_history_includes_synthetic_get_content_pair_in_current_turn(self):
        messages = [
            Message(role=Role.USER, content="first"),
            Message(
                role=Role.ASSISTANT,
                content="",
                tool_calls=[
                    _make_tool_call("tc-old", name=INTERNAL_ATTACHMENTS_GET_CONTENT_TOOL_NAME)
                ],
            ),
            Message(role=Role.TOOL, content='{"ok": true}', tool_call_id="tc-old"),
            Message(role=Role.ASSISTANT, content="answer one"),
            Message(role=Role.USER, content="second"),
            Message(
                role=Role.ASSISTANT,
                content="",
                tool_calls=[
                    _make_tool_call("tc-synth", name=INTERNAL_ATTACHMENTS_GET_CONTENT_TOOL_NAME)
                ],
            ),
            Message(
                role=Role.TOOL,
                content='{"ok": true, "url": "files/bucket/new.pdf"}',
                tool_call_id="tc-synth",
                custom_content=CustomContent(
                    attachments=[
                        Attachment(
                            title="new.pdf",
                            type="application/pdf",
                            url="files/bucket/new.pdf",
                        )
                    ]
                ),
            ),
            Message(role=Role.ASSISTANT, content="answer two"),
        ]
        orchestrator = _make_orchestrator(messages)
        result = orchestrator._build_tool_execution_history()

        assert len(result) == 2
        assert result[0]["role"] == "assistant"
        assert result[0]["tool_calls"][0]["id"] == "tc-synth"
        assert result[1]["role"] == "tool"
        assert result[1]["tool_call_id"] == "tc-synth"

    def test_external_only_assistant_message_excluded(self):
        """ASSISTANT messages with only external tool calls must not appear in history."""
        messages = [
            Message(role=Role.USER, content="hello"),
            Message(
                role=Role.ASSISTANT,
                content="",
                tool_calls=[_make_tool_call("tc-server", name="server_tool")],
            ),
            Message(role=Role.TOOL, content="server result", tool_call_id="tc-server"),
            Message(
                role=Role.ASSISTANT,
                content="",
                tool_calls=[_make_tool_call("tc-ext", name="ext_tool")],
            ),
        ]
        orchestrator = _make_orchestrator(messages, tool_names=frozenset({"ext_tool"}))
        result = orchestrator._build_tool_execution_history()

        # Only the server tool call pair is in history; the external-only ASSISTANT is excluded
        assert len(result) == 2
        assert result[0]["role"] == "assistant"
        assert result[0]["tool_calls"][0]["id"] == "tc-server"
        assert result[1]["role"] == "tool"

    def test_mixed_assistant_message_included(self):
        """ASSISTANT messages with both server and external tool calls are kept,
        but external tool calls are stripped from the persisted history."""
        messages = [
            Message(role=Role.USER, content="hello"),
            Message(
                role=Role.ASSISTANT,
                content="",
                tool_calls=[
                    _make_tool_call("tc-server", name="server_tool"),
                    _make_tool_call("tc-ext", name="ext_tool"),
                ],
            ),
            Message(role=Role.TOOL, content="server result", tool_call_id="tc-server"),
        ]
        orchestrator = _make_orchestrator(messages, tool_names=frozenset({"ext_tool"}))
        result = orchestrator._build_tool_execution_history()

        assert len(result) == 2
        assert result[0]["role"] == "assistant"
        assert len(result[0]["tool_calls"]) == 1
        assert result[0]["tool_calls"][0]["function"]["name"] == "server_tool"
        assert result[1]["role"] == "tool"


@pytest.mark.asyncio
async def test_invoke_terminal_flow_strips_get_content_attachments_in_saved_history():
    messages_list: list[Message] = [Message(role=Role.USER, content="hello")]
    messages_context = Mock()
    messages_context.append_message = Mock(side_effect=lambda msg: messages_list.append(msg))
    messages_context.messages = messages_list

    assistant_result_with_tools = SimpleNamespace(
        content="call tool",
        attachments=[],
        tool_calls=[
            _make_accumulated_tool_call(
                id="tc-1",
                name=INTERNAL_ATTACHMENTS_GET_CONTENT_TOOL_NAME,
                arguments='{"attachment_url":"files/bucket/report.pdf"}',
            )
        ],
        usage=SimpleNamespace(prompt_tokens=1, completion_tokens=1),
        state=None,
        adopted_tool_stages={},
        finish_reason=None,
        close_remaining_adopted_tool_stages=Mock(),
    )
    assistant_result_no_tools = SimpleNamespace(
        content="final",
        attachments=[],
        tool_calls=[],
        usage=SimpleNamespace(prompt_tokens=2, completion_tokens=2),
        state=None,
        adopted_tool_stages={},
        finish_reason=None,
        close_remaining_adopted_tool_stages=Mock(),
    )

    assistant_invoker = Mock()
    assistant_invoker.invoke = AsyncMock(return_value="stream")
    assistant_invoker_provider = Mock(get=Mock(return_value=assistant_invoker))

    stream_handler = Mock()
    stream_handler.process_stream = AsyncMock(
        side_effect=[assistant_result_with_tools, assistant_result_no_tools]
    )

    state_holder = Mock()
    state_holder.get_state = Mock(return_value={})
    state_holder.add_state = Mock()

    live_response = GetContentToolResponse.success(
        display_url="files/bucket/report.pdf",
        title="report.pdf",
        mime_type="application/pdf",
    )
    tool_content, _ = live_response.tool_parts()
    tool_state = live_response.merge_into_state({"marker": "keep"})

    tool_message = Message(
        role=Role.TOOL,
        content=tool_content,
        tool_call_id="tc-1",
        custom_content=CustomContent(
            attachments=[
                Attachment(
                    title="report.pdf",
                    type="application/pdf",
                    url="files/bucket/report.pdf",
                )
            ],
            state=tool_state,
        ),
    )
    tool_result = Mock()
    tool_result.attachments = None
    tool_result.to_tool_message = Mock(return_value=tool_message)
    tool_result.annotations = []
    tool_result.form_schema = None
    tool_result.propagate_to_choice = []
    tool_result.usage = []

    tool_executor = _mock_tool_executor()
    tool_executor.execute = AsyncMock(return_value=[tool_result])

    orchestrator = Orchestrator(
        presentation_settings=SimpleNamespace(show_usage_statistics=False),
        messages_context=messages_context,
        choice=SpyChoice(),
        state_holder=state_holder,
        usage_statistics_service=Mock(process_usage_statistics=AsyncMock()),
        tool_executor=tool_executor,
        assistant_invoker_provider=assistant_invoker_provider,
        stream_handler=stream_handler,
        orchestrator_deployment=SimpleNamespace(deployment_id="test-model"),
        app_config=SimpleNamespace(
            orchestrator=SimpleNamespace(
                max_iterations=10,
                deployment=SimpleNamespace(deployment_id="test-model"),
                propagate_stages=True,
            )
        ),
        perf_timer=Mock(),
        deferred_stage_close_registry=DeferredStageCloseRegistry(),
        chat_completion_recovery=_recovery_service(messages_context),
        tool_execution_history_policies=[_GetContentHistoryPolicy()],
        tool_names=frozenset(),
        request_async_close_registry=RequestAsyncCloseRegistry(),
        suppressed_attachment_registry=SuppressedAttachmentRegistry(),
        completion_hook_runners=[],
    )

    await orchestrator.invoke()

    value = _single_add_state_call(state_holder, TOOL_EXECUTION_HISTORY)
    assert isinstance(value, list)
    tool_entry = value[1]
    assert tool_entry["role"] == "tool"
    custom_content = tool_entry.get("custom_content")
    assert isinstance(custom_content, dict)
    assert "attachments" not in custom_content
    state = custom_content.get("state")
    assert isinstance(state, dict)
    assert state.get("marker") == "keep"
    payload = GetContentToolResponse.from_state(state)
    assert payload is not None
    assert (
        payload.status_message
        == GetContentToolResponse.for_history(
            display_url="files/bucket/report.pdf",
            title="report.pdf",
            mime_type="application/pdf",
        ).status_message
    )
    assert payload.attachment_url == to_file_url_reference("files/bucket/report.pdf")
    assert tool_entry.get("content") == payload.content_summary()


@pytest.mark.asyncio
async def test_invoke_interrupted_flow_keeps_get_content_attachments_in_saved_history():
    messages_list: list[Message] = [Message(role=Role.USER, content="hello")]
    messages_context = Mock()
    messages_context.append_message = Mock(side_effect=lambda msg: messages_list.append(msg))
    messages_context.messages = messages_list

    assistant_result_with_tools = SimpleNamespace(
        content="call tool",
        attachments=[],
        tool_calls=[
            _make_accumulated_tool_call(
                id="tc-1",
                name=INTERNAL_ATTACHMENTS_GET_CONTENT_TOOL_NAME,
                arguments='{"attachment_url":"files/bucket/report.pdf"}',
            )
        ],
        usage=SimpleNamespace(prompt_tokens=1, completion_tokens=1),
        state=None,
        adopted_tool_stages={},
        finish_reason=None,
        close_remaining_adopted_tool_stages=Mock(),
    )

    assistant_invoker = Mock()
    assistant_invoker.invoke = AsyncMock(return_value="stream")
    assistant_invoker_provider = Mock(get=Mock(return_value=assistant_invoker))

    stream_handler = Mock()
    stream_handler.process_stream = AsyncMock(
        side_effect=[assistant_result_with_tools, RuntimeError("interrupted")]
    )

    state_holder = Mock()
    state_holder.get_state = Mock(return_value={})
    state_holder.add_state = Mock()

    tool_message = Message(
        role=Role.TOOL,
        content='{"ok": true}',
        tool_call_id="tc-1",
        custom_content=CustomContent(
            attachments=[
                Attachment(
                    title="report.pdf",
                    type="application/pdf",
                    url="files/bucket/report.pdf",
                )
            ]
        ),
    )
    tool_result = Mock()
    tool_result.attachments = None
    tool_result.to_tool_message = Mock(return_value=tool_message)
    tool_result.annotations = []
    tool_result.form_schema = None
    tool_result.propagate_to_choice = []
    tool_result.usage = []

    tool_executor = _mock_tool_executor()
    tool_executor.execute = AsyncMock(return_value=[tool_result])

    orchestrator = Orchestrator(
        presentation_settings=SimpleNamespace(show_usage_statistics=False),
        messages_context=messages_context,
        choice=SpyChoice(),
        state_holder=state_holder,
        usage_statistics_service=Mock(process_usage_statistics=AsyncMock()),
        tool_executor=tool_executor,
        assistant_invoker_provider=assistant_invoker_provider,
        stream_handler=stream_handler,
        orchestrator_deployment=SimpleNamespace(deployment_id="test-model"),
        app_config=SimpleNamespace(
            orchestrator=SimpleNamespace(
                max_iterations=10,
                deployment=SimpleNamespace(deployment_id="test-model"),
                propagate_stages=True,
            )
        ),
        perf_timer=Mock(),
        deferred_stage_close_registry=DeferredStageCloseRegistry(),
        chat_completion_recovery=_recovery_service(messages_context),
        tool_execution_history_policies=[_GetContentHistoryPolicy()],
        tool_names=frozenset(),
        request_async_close_registry=RequestAsyncCloseRegistry(),
        suppressed_attachment_registry=SuppressedAttachmentRegistry(),
        completion_hook_runners=[],
    )

    with pytest.raises(RuntimeError, match="interrupted"):
        await orchestrator.invoke()

    value = _single_add_state_call(state_holder, TOOL_EXECUTION_HISTORY)
    assert isinstance(value, list)
    tool_entry = value[1]
    custom_content = tool_entry.get("custom_content")
    assert isinstance(custom_content, dict)
    assert "attachments" in custom_content


def _build_orchestrator_for_propagation(
    choice,
    tool_result,
    suppressed_attachment_registry: SuppressedAttachmentRegistry | None = None,
):
    """Build a minimal Orchestrator that runs one tool-calling iteration then stops."""
    assistant_result_with_tools = SimpleNamespace(
        content="call tool",
        attachments=[],
        tool_calls=[_make_accumulated_tool_call(id="tc-1", name="tool_a")],
        usage=None,
        state=None,
        adopted_tool_stages={},
        finish_reason=None,
        close_remaining_adopted_tool_stages=Mock(),
    )
    assistant_result_no_tools = SimpleNamespace(
        content="final",
        attachments=[],
        tool_calls=[],
        usage=None,
        state=None,
        adopted_tool_stages={},
        finish_reason=None,
        close_remaining_adopted_tool_stages=Mock(),
    )

    assistant_invoker = Mock()
    assistant_invoker.invoke = AsyncMock(return_value="stream")
    assistant_invoker_provider = Mock(get=Mock(return_value=assistant_invoker))

    stream_handler = Mock()
    stream_handler.process_stream = AsyncMock(
        side_effect=[assistant_result_with_tools, assistant_result_no_tools]
    )

    tool_executor = _mock_tool_executor()
    tool_executor.execute = AsyncMock(return_value=[tool_result])

    return _make_orchestrator(
        [Message(role=Role.USER, content="hello")],
        choice=choice,
        tool_executor=tool_executor,
        stream_handler=stream_handler,
        assistant_invoker_provider=assistant_invoker_provider,
        suppressed_attachment_registry=suppressed_attachment_registry,
    )


@pytest.mark.asyncio
async def test_propagation_deduplicates_repeated_urls():
    choice = SpyChoice()
    same_url = "files/bucket/report.csv"
    tool_result = Mock()
    tool_result.attachments = None
    tool_result.to_tool_message = Mock(
        return_value=Message(role=Role.TOOL, content="out", tool_call_id="tc-1")
    )
    tool_result.usage = None
    tool_result.annotations = []
    tool_result.form_schema = None
    tool_result.propagate_to_choice = [
        Attachment(url=same_url, type="text/csv"),
        Attachment(url=same_url, type="text/csv"),
        Attachment(url="files/bucket/other.pdf", type="application/pdf"),
    ]

    orchestrator = _build_orchestrator_for_propagation(choice, tool_result)
    await orchestrator.invoke()

    urls = [kw.get("url") for kw in choice.add_attachment_kwargs]
    assert urls == [same_url, "files/bucket/other.pdf"]


@pytest.mark.asyncio
async def test_propagation_duplicate_data_uri_not_logged_verbatim(caplog):
    """A duplicate data: URI attachment must not have its base64 payload logged verbatim at
    DEBUG — sanitize_url collapses it to its header."""
    choice = SpyChoice()
    payload = "A" * 500
    same_url = f"data:image/png;base64,{payload}"
    tool_result = Mock()
    tool_result.attachments = None
    tool_result.to_tool_message = Mock(
        return_value=Message(role=Role.TOOL, content="out", tool_call_id="tc-1")
    )
    tool_result.usage = None
    tool_result.annotations = []
    tool_result.form_schema = None
    tool_result.propagate_to_choice = [
        Attachment(url=same_url, type="image/png"),
        Attachment(url=same_url, type="image/png"),
    ]

    orchestrator = _build_orchestrator_for_propagation(choice, tool_result)
    with caplog.at_level("DEBUG", logger="quickapp.core.agent.orchestrator"):
        await orchestrator.invoke()

    logged_text = "\n".join(record.getMessage() for record in caplog.records)
    assert payload not in logged_text
    assert "data:image/png;base64,…" in logged_text


@pytest.mark.asyncio
async def test_propagation_keeps_urlless_attachments():
    choice = SpyChoice()
    tool_result = Mock()
    tool_result.attachments = None
    tool_result.to_tool_message = Mock(
        return_value=Message(role=Role.TOOL, content="out", tool_call_id="tc-1")
    )
    tool_result.usage = None
    tool_result.annotations = []
    tool_result.form_schema = None
    tool_result.propagate_to_choice = [
        Attachment(data="abc", type="image/png"),
        Attachment(data="def", type="image/png"),
    ]

    orchestrator = _build_orchestrator_for_propagation(choice, tool_result)
    await orchestrator.invoke()

    # Attachments without a URL have no stable dedup key, so both are streamed.
    assert len(choice.add_attachment_kwargs) == 2


# The annotation payload is opaque to Quick Apps: it is relayed byte for byte, so the
# shape below is only illustrative of what dial-document emits.
def _annotation(anchor_id: str) -> dict:
    return {
        "target": {"selector": {"type": "CssSelector", "value": f"cit#{anchor_id}"}},
        "body": {"title": "Doc", "quote": "q", "source": {"url": "https://example/doc"}},
    }


def _tool_result_with_annotations(annotations, content="out"):
    tool_result = Mock()
    tool_result.attachments = None
    tool_result.content = content
    tool_result.to_tool_message = Mock(
        return_value=Message(role=Role.TOOL, content=content, tool_call_id="tc-1")
    )
    tool_result.usage = None
    tool_result.propagate_to_choice = []
    tool_result.annotations = annotations
    tool_result.form_schema = None
    return tool_result


def _emitted_annotation_chunks(choice: SpyChoice) -> list[dict]:
    return [chunk.to_dict() for chunk in choice.sent_chunks if isinstance(chunk, ArbitraryChunk)]


@pytest.mark.asyncio
async def test_tool_annotations_are_relayed_to_the_choice():
    choice = SpyChoice()
    annotations = [_annotation("e37335"), _annotation("a91c02")]
    orchestrator = _build_orchestrator_for_propagation(
        choice,
        _tool_result_with_annotations(
            annotations, content='The tool says so <cit data-id="e37335"></cit>.'
        ),
    )

    await orchestrator.invoke()

    # Relayed verbatim, in one chunk, even though the final answer ("final") kept no
    # anchor: anchor survival is the model's job, not the orchestrator's.
    assert _emitted_annotation_chunks(choice) == [
        {
            "choices": [
                {
                    "index": 0,
                    "delta": {"custom_fields": {"annotations": annotations}},
                }
            ]
        }
    ]


@pytest.mark.asyncio
async def test_no_chunk_sent_when_tool_returns_no_annotations():
    choice = SpyChoice()
    orchestrator = _build_orchestrator_for_propagation(choice, _tool_result_with_annotations([]))

    await orchestrator.invoke()

    assert _emitted_annotation_chunks(choice) == []


@pytest.mark.asyncio
async def test_non_propagated_tool_attachment_is_registered_as_suppressed():
    choice = SpyChoice()
    hidden_url = "files/bucket/internal-only.json"
    tool_result = Mock()
    tool_result.to_tool_message = Mock(
        return_value=Message(role=Role.TOOL, content="out", tool_call_id="tc-1")
    )
    tool_result.usage = None
    tool_result.attachments = [Attachment(url=hidden_url, type="application/json")]
    tool_result.propagate_to_choice = []
    tool_result.annotations = []
    tool_result.form_schema = None

    registry = SuppressedAttachmentRegistry()
    orchestrator = _build_orchestrator_for_propagation(
        choice, tool_result, suppressed_attachment_registry=registry
    )
    await orchestrator.invoke()

    assert registry.is_suppressed(hidden_url) is True


@pytest.mark.asyncio
async def test_propagated_tool_attachment_is_not_registered_as_suppressed():
    choice = SpyChoice()
    shown_url = "files/bucket/chart.png"
    attachment = Attachment(url=shown_url, type="image/png")
    tool_result = Mock()
    tool_result.to_tool_message = Mock(
        return_value=Message(role=Role.TOOL, content="out", tool_call_id="tc-1")
    )
    tool_result.usage = None
    tool_result.attachments = [attachment]
    tool_result.propagate_to_choice = [attachment]
    tool_result.annotations = []
    tool_result.form_schema = None

    registry = SuppressedAttachmentRegistry()
    orchestrator = _build_orchestrator_for_propagation(
        choice, tool_result, suppressed_attachment_registry=registry
    )
    await orchestrator.invoke()

    assert registry.is_suppressed(shown_url) is False


@pytest.mark.asyncio
async def test_accumulate_stream_filters_suppressed_attachment_urls():
    choice = SpyChoice()
    suppressed_url = "files/bucket/hidden.json"
    registry = SuppressedAttachmentRegistry()
    registry.suppress(suppressed_url)

    captured_config = {}

    async def fake_process_stream(chunks, config):
        captured_config["config"] = config
        return Mock()

    stream_handler = Mock()
    stream_handler.process_stream = AsyncMock(side_effect=fake_process_stream)

    orchestrator = _make_orchestrator(
        [Message(role=Role.USER, content="hello")],
        choice=choice,
        stream_handler=stream_handler,
        suppressed_attachment_registry=registry,
    )

    await orchestrator.accumulate_stream(Mock())

    attachment_filter = captured_config["config"].attachment_filter
    assert attachment_filter is not None
    assert attachment_filter(Attachment(url=suppressed_url, type="application/json")) is False
    assert attachment_filter(Attachment(url="files/bucket/other.json", type="application/json"))


@pytest.mark.asyncio
async def test_invoke_propagates_tool_form_schema_to_choice_once():
    """A tool result carrying form_schema is sent via choice.set_form_schema, only once."""
    presentation_settings = SimpleNamespace(show_usage_statistics=False)

    messages_list: list[Message] = [Message(role=Role.USER, content="hello")]
    messages_context = Mock()
    messages_context.append_message = Mock(side_effect=lambda msg: messages_list.append(msg))
    messages_context.messages = messages_list

    choice = SpyChoice()

    assistant_result_with_tools = SimpleNamespace(
        content="call tool",
        attachments=[],
        tool_calls=[
            _make_accumulated_tool_call(id="tc-1", name="tool_a"),
            _make_accumulated_tool_call(id="tc-2", name="tool_b"),
        ],
        usage=None,
        state=None,
        adopted_tool_stages={},
        finish_reason=None,
        close_remaining_adopted_tool_stages=Mock(),
    )
    assistant_result_no_tools = SimpleNamespace(
        content="final",
        attachments=[],
        tool_calls=[],
        usage=None,
        state=None,
        adopted_tool_stages={},
        finish_reason=None,
        close_remaining_adopted_tool_stages=Mock(),
    )

    assistant_invoker = Mock()
    assistant_invoker.invoke = AsyncMock(return_value="stream")
    assistant_invoker_provider = Mock(get=Mock(return_value=assistant_invoker))

    stream_handler = Mock()
    stream_handler.process_stream = AsyncMock(
        side_effect=[assistant_result_with_tools, assistant_result_no_tools]
    )

    state_holder = Mock()
    state_holder.get_state = Mock(return_value={})
    state_holder.add_state = Mock()

    schema_a = {"type": "object", "properties": {"a": {"type": "string"}}}
    schema_b = {"type": "object", "properties": {"b": {"type": "number"}}}

    def make_result(call_id: str, schema):
        tool_message = Message(role=Role.TOOL, content="out", tool_call_id=call_id)
        result = Mock()
        result.attachments = None
        result.propagate_to_choice = []
        result.annotations = []
        result.usage = None
        result.form_schema = schema
        result.to_tool_message = Mock(return_value=tool_message)
        return result

    tool_executor = _mock_tool_executor()
    tool_executor.execute = AsyncMock(
        return_value=[make_result("tc-1", schema_a), make_result("tc-2", schema_b)]
    )

    app_config = SimpleNamespace(
        orchestrator=SimpleNamespace(
            max_iterations=10,
            deployment=SimpleNamespace(deployment_id="test-model"),
            propagate_stages=True,
        )
    )

    orchestrator = Orchestrator(
        presentation_settings=presentation_settings,
        messages_context=messages_context,
        choice=choice,
        state_holder=state_holder,
        usage_statistics_service=Mock(),
        tool_executor=tool_executor,
        assistant_invoker_provider=assistant_invoker_provider,
        stream_handler=stream_handler,
        orchestrator_deployment=SimpleNamespace(deployment_id="test-model"),
        app_config=app_config,
        perf_timer=Mock(),
        deferred_stage_close_registry=DeferredStageCloseRegistry(),
        chat_completion_recovery=_recovery_service(messages_context),
        tool_execution_history_policies=[],
        tool_names=frozenset(),
        request_async_close_registry=RequestAsyncCloseRegistry(),
        suppressed_attachment_registry=SuppressedAttachmentRegistry(),
        completion_hook_runners=[],
    )

    await orchestrator.invoke()

    # SDK allows set_form_schema only once per choice: first tool's schema wins
    assert choice.set_form_schema_calls == [schema_a]


@pytest.mark.asyncio
async def test_invoke_skips_form_schema_when_tool_has_none():
    presentation_settings = SimpleNamespace(show_usage_statistics=False)

    messages_list: list[Message] = [Message(role=Role.USER, content="hello")]
    messages_context = Mock()
    messages_context.append_message = Mock(side_effect=lambda msg: messages_list.append(msg))
    messages_context.messages = messages_list

    choice = SpyChoice()

    assistant_result_with_tools = SimpleNamespace(
        content="call tool",
        attachments=[],
        tool_calls=[_make_accumulated_tool_call(id="tc-1", name="tool_a")],
        usage=None,
        state=None,
        adopted_tool_stages={},
        finish_reason=None,
        close_remaining_adopted_tool_stages=Mock(),
    )
    assistant_result_no_tools = SimpleNamespace(
        content="final",
        attachments=[],
        tool_calls=[],
        usage=None,
        state=None,
        adopted_tool_stages={},
        finish_reason=None,
        close_remaining_adopted_tool_stages=Mock(),
    )

    assistant_invoker = Mock()
    assistant_invoker.invoke = AsyncMock(return_value="stream")
    assistant_invoker_provider = Mock(get=Mock(return_value=assistant_invoker))

    stream_handler = Mock()
    stream_handler.process_stream = AsyncMock(
        side_effect=[assistant_result_with_tools, assistant_result_no_tools]
    )

    state_holder = Mock()
    state_holder.get_state = Mock(return_value={})
    state_holder.add_state = Mock()

    tool_message = Message(role=Role.TOOL, content="out", tool_call_id="tc-1")
    tool_result = Mock()
    tool_result.attachments = None
    tool_result.propagate_to_choice = []
    tool_result.annotations = []
    tool_result.form_schema = None
    tool_result.usage = None
    tool_result.form_schema = None
    tool_result.to_tool_message = Mock(return_value=tool_message)

    tool_executor = _mock_tool_executor()
    tool_executor.execute = AsyncMock(return_value=[tool_result])

    app_config = SimpleNamespace(
        orchestrator=SimpleNamespace(
            max_iterations=10,
            deployment=SimpleNamespace(deployment_id="test-model"),
            propagate_stages=True,
        )
    )

    orchestrator = Orchestrator(
        presentation_settings=presentation_settings,
        messages_context=messages_context,
        choice=choice,
        state_holder=state_holder,
        usage_statistics_service=Mock(),
        tool_executor=tool_executor,
        assistant_invoker_provider=assistant_invoker_provider,
        stream_handler=stream_handler,
        orchestrator_deployment=SimpleNamespace(deployment_id="test-model"),
        app_config=app_config,
        perf_timer=Mock(),
        deferred_stage_close_registry=DeferredStageCloseRegistry(),
        chat_completion_recovery=_recovery_service(messages_context),
        tool_execution_history_policies=[],
        tool_names=frozenset(),
        request_async_close_registry=RequestAsyncCloseRegistry(),
        suppressed_attachment_registry=SuppressedAttachmentRegistry(),
        completion_hook_runners=[],
    )

    await orchestrator.invoke()

    assert choice.set_form_schema_calls == []


@pytest.mark.asyncio
async def test_send_form_schema_propagates_to_choice_and_tool_message():
    """form_schema is sent via choice.set_form_schema and kept on the tool message's
    custom_content, so the next request can recover the source tool from history."""
    presentation_settings = SimpleNamespace(show_usage_statistics=False)
    messages_list: list[Message] = [Message(role=Role.USER, content="hello")]
    messages_context = Mock()
    messages_context.append_message = Mock(side_effect=lambda msg: messages_list.append(msg))
    messages_context.messages = messages_list
    choice = SpyChoice()

    schema = {"type": "object"}
    assistant_result_with_tools = SimpleNamespace(
        content="call tool",
        attachments=[],
        tool_calls=[_make_accumulated_tool_call(id="tc-1", name="form_tool")],
        usage=None,
        state=None,
        adopted_tool_stages={},
        finish_reason=None,
        close_remaining_adopted_tool_stages=Mock(),
    )
    assistant_result_no_tools = SimpleNamespace(
        content="final",
        attachments=[],
        tool_calls=[],
        usage=None,
        state=None,
        adopted_tool_stages={},
        finish_reason=None,
        close_remaining_adopted_tool_stages=Mock(),
    )
    assistant_invoker = Mock()
    assistant_invoker.invoke = AsyncMock(return_value="stream")
    assistant_invoker_provider = Mock(get=Mock(return_value=assistant_invoker))
    stream_handler = Mock()
    stream_handler.process_stream = AsyncMock(
        side_effect=[assistant_result_with_tools, assistant_result_no_tools]
    )

    state_holder = Mock()
    state_holder.get_state = Mock(return_value={})
    state_holder.add_state = Mock()

    tool_message = Message(role=Role.TOOL, content="out", tool_call_id="tc-1")
    tool_result = Mock()
    tool_result.tool_call_id = "tc-1"
    tool_result.attachments = None
    tool_result.propagate_to_choice = []
    tool_result.annotations = []
    tool_result.usage = None
    tool_result.form_schema = schema
    tool_result.state = None
    tool_result.to_tool_message = Mock(return_value=tool_message)

    tool_executor = _mock_tool_executor()
    tool_executor.execute = AsyncMock(return_value=[tool_result])
    app_config = SimpleNamespace(
        orchestrator=SimpleNamespace(
            max_iterations=10,
            deployment=SimpleNamespace(deployment_id="test-model"),
            propagate_stages=True,
        )
    )

    orchestrator = Orchestrator(
        presentation_settings=presentation_settings,
        messages_context=messages_context,
        choice=choice,
        state_holder=state_holder,
        usage_statistics_service=Mock(),
        tool_executor=tool_executor,
        assistant_invoker_provider=assistant_invoker_provider,
        stream_handler=stream_handler,
        orchestrator_deployment=SimpleNamespace(deployment_id="test-model"),
        app_config=app_config,
        perf_timer=Mock(),
        deferred_stage_close_registry=DeferredStageCloseRegistry(),
        chat_completion_recovery=_recovery_service(messages_context),
        tool_execution_history_policies=[],
        tool_names=frozenset(),
        request_async_close_registry=RequestAsyncCloseRegistry(),
        suppressed_attachment_registry=SuppressedAttachmentRegistry(),
        completion_hook_runners=[],
    )

    await orchestrator.invoke()

    assert choice.set_form_schema_calls == [schema]
