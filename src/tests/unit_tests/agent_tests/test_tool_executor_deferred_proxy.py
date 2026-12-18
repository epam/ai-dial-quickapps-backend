import json
from unittest.mock import MagicMock

import pytest

from quickapp.common.abstract.tool_call_result_processor import (
    ProcessingContext,
    ToolCallResultProcessor,
)
from quickapp.common.chat_completion_stream.tool_call import AccumulatedToolCall
from quickapp.common.tool_allowlist import ToolAllowlist
from quickapp.common.tool_call_result import ToolCallResult
from quickapp.common.tool_names import INTERNAL_EXECUTE_DEFERRED_TOOL_NAME
from quickapp.core.agent.tool_executor import ToolExecutor
from tests.unit_tests.common.common import make_tool_double

_DEFERRED = "ms_list_messages"


def _proxy_call(payload: object, tc_id: str = "call-1") -> AccumulatedToolCall:
    raw = payload if isinstance(payload, str) else json.dumps(payload)
    return AccumulatedToolCall.of(tc_id, INTERNAL_EXECUTE_DEFERRED_TOOL_NAME, raw)


class _RecordingProcessor(ToolCallResultProcessor):
    order = 1

    def __init__(self) -> None:
        self.contexts: list[ProcessingContext] = []

    async def process(self, result: ToolCallResult, ctx: ProcessingContext) -> ToolCallResult:
        self.contexts.append(ctx)
        return result


def _executor(
    *, proxy: bool = True, processors: list[ToolCallResultProcessor] | None = None
) -> tuple[ToolExecutor, MagicMock, MagicMock]:
    deferred = make_tool_double(
        _DEFERRED, ToolCallResult(content="mail", content_type="text/plain")
    )
    eager = make_tool_double(
        "eager_tool", ToolCallResult(content="eager", content_type="text/plain")
    )
    tools = [deferred, eager]
    if proxy:
        tools.append(
            make_tool_double(
                INTERNAL_EXECUTE_DEFERRED_TOOL_NAME,
                ToolCallResult(content="never", content_type="text/plain"),
            )
        )
    executor = ToolExecutor(
        tools=tools,
        model_hidden_tools=[],
        enrichers=[],
        perf_timer=MagicMock(),
        processors=processors or [],
        deferred_tool_names=[_DEFERRED],
        allowlist=ToolAllowlist(),
    )
    return executor, deferred, eager


class TestProxyCall:
    @pytest.mark.asyncio
    async def test_runs_the_wrapped_tool_with_its_arguments_under_the_model_call_id(self):
        executor, deferred, _ = _executor()

        results = await executor.execute(
            [_proxy_call({"name": _DEFERRED, "arguments": {"top": 3}}, "call-7")]
        )

        deferred.arun.assert_awaited_once()
        assert deferred.arun.await_args.kwargs["top"] == 3
        assert deferred.arun.await_args.kwargs["tool_call_id"] == "call-7"
        assert results[0].content == "mail"
        assert results[0].tool_call_id == "call-7"

    @pytest.mark.asyncio
    async def test_processors_see_the_wrapped_tool_name(self):
        recorder = _RecordingProcessor()
        executor, _, _ = _executor(processors=[recorder])

        await executor.execute([_proxy_call({"name": _DEFERRED, "arguments": {}})])

        assert [c.tool_name for c in recorder.contexts] == [_DEFERRED]

    @pytest.mark.asyncio
    async def test_accepts_arguments_sent_as_a_json_string(self):
        executor, deferred, _ = _executor()

        await executor.execute([_proxy_call({"name": _DEFERRED, "arguments": '{"top": 5}'})])

        assert deferred.arun.await_args.kwargs["top"] == 5

    @pytest.mark.asyncio
    async def test_missing_arguments_default_to_an_empty_object(self):
        executor, deferred, _ = _executor()

        await executor.execute([_proxy_call({"name": _DEFERRED})])

        deferred.arun.assert_awaited_once()

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "payload",
        [
            "not json",
            [],
            {"arguments": {}},
            {"name": "", "arguments": {}},
            {"name": _DEFERRED, "arguments": [1]},
            {"name": _DEFERRED, "arguments": "not json"},
        ],
    )
    async def test_malformed_call_is_answered_with_an_error_and_runs_nothing(self, payload):
        executor, deferred, _ = _executor()

        results = await executor.execute([_proxy_call(payload)])

        deferred.arun.assert_not_awaited()
        assert results[0].is_error is True
        assert results[0].tool_call_id == "call-1"
        assert "malformed" in results[0].content

    @pytest.mark.asyncio
    @pytest.mark.parametrize("name", ["eager_tool", INTERNAL_EXECUTE_DEFERRED_TOOL_NAME])
    async def test_a_tool_from_the_models_own_list_is_redirected_to_a_direct_call(self, name):
        executor, deferred, eager = _executor()

        results = await executor.execute([_proxy_call({"name": name, "arguments": {}})])

        deferred.arun.assert_not_awaited()
        eager.arun.assert_not_awaited()
        assert results[0].is_error is True
        assert "Call it directly" in results[0].content
        assert "internal_tool_search" not in results[0].content

    @pytest.mark.asyncio
    async def test_a_tool_that_no_longer_exists_is_not_found_by_name(self):
        executor, deferred, eager = _executor()

        results = await executor.execute([_proxy_call({"name": "no_such_tool", "arguments": {}})])

        deferred.arun.assert_not_awaited()
        eager.arun.assert_not_awaited()
        assert results[0].is_error is True
        assert "may have been removed" in results[0].content
        assert "Do not guess tool names" in results[0].content

    @pytest.mark.asyncio
    async def test_a_model_hidden_tool_is_not_available_through_the_proxy(self):
        hidden = make_tool_double(
            "hidden_tool", ToolCallResult(content="x", content_type="text/plain")
        )
        executor = ToolExecutor(
            tools=[
                make_tool_double(
                    INTERNAL_EXECUTE_DEFERRED_TOOL_NAME,
                    ToolCallResult(content="never", content_type="text/plain"),
                )
            ],
            model_hidden_tools=[hidden],
            enrichers=[],
            perf_timer=MagicMock(),
            processors=[],
            deferred_tool_names=[],
            allowlist=ToolAllowlist(),
        )

        results = await executor.execute([_proxy_call({"name": "hidden_tool", "arguments": {}})])

        hidden.arun.assert_not_awaited()
        assert "not available to you" in results[0].content


class TestDirectCalls:
    @pytest.mark.asyncio
    async def test_direct_call_of_a_deferred_tool_is_redirected_to_the_proxy(self):
        executor, deferred, _ = _executor()

        results = await executor.execute([AccumulatedToolCall.of("c1", _DEFERRED, "{}")])

        deferred.arun.assert_not_awaited()
        assert results[0].is_error is True
        assert INTERNAL_EXECUTE_DEFERRED_TOOL_NAME in results[0].content

    @pytest.mark.asyncio
    async def test_eager_tools_still_run_directly(self):
        executor, _, eager = _executor()

        results = await executor.execute([AccumulatedToolCall.of("c1", "eager_tool", "{}")])

        eager.arun.assert_awaited_once()
        assert results[0].content == "eager"

    @pytest.mark.asyncio
    async def test_without_the_proxy_tool_a_proxy_call_is_unknown(self):
        executor, deferred, _ = _executor(proxy=False)

        results = await executor.execute([_proxy_call({"name": _DEFERRED, "arguments": {}})])

        deferred.arun.assert_not_awaited()
        assert results[0].is_error is True
