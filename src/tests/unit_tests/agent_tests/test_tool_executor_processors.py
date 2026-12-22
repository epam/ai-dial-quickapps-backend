from unittest.mock import MagicMock

import pytest
from aidial_sdk.chat_completion import Status

from quickapp.common.abstract.tool_call_result_processor import (
    ProcessingContext,
    ToolCallResultProcessor,
)
from quickapp.common.chat_completion_stream.adopted_tool_stage import AdoptedToolStage
from quickapp.common.chat_completion_stream.tool_call import AccumulatedToolCall
from quickapp.common.tool_allowlist import ToolAllowlist
from quickapp.common.tool_call_result import ToolCallResult
from quickapp.common.tool_names import INTERNAL_EXECUTE_DEFERRED_TOOL_NAME
from quickapp.core.agent.tool_executor import ToolExecutor
from tests.unit_tests.common.common import make_tool_double


def _make_tool_call(name: str, tc_id: str = "id1", arguments: str = "{}") -> AccumulatedToolCall:
    return AccumulatedToolCall.of(tc_id, name, arguments)


class _DoubleProcessor(ToolCallResultProcessor):
    order = 50

    async def process(self, result: ToolCallResult, ctx: ProcessingContext) -> ToolCallResult:
        return ToolCallResult(
            tool_call_id=result.tool_call_id,
            content=result.content + result.content,
            content_type=result.content_type,
        )


class _AppendProcessor(ToolCallResultProcessor):
    order = 100

    def __init__(self, suffix: str) -> None:
        self._suffix = suffix

    async def process(self, result: ToolCallResult, ctx: ProcessingContext) -> ToolCallResult:
        return ToolCallResult(
            tool_call_id=result.tool_call_id,
            content=result.content + self._suffix,
            content_type=result.content_type,
        )


class TestToolExecutorProcessors:
    @pytest.mark.asyncio
    async def test_processors_are_applied_after_enrichers(self):
        base_result = ToolCallResult(content="hello", content_type="text/plain")
        tool = make_tool_double("my_tool", base_result)
        executor = ToolExecutor(
            tools=[tool],
            model_hidden_tools=[],
            enrichers=[],
            perf_timer=MagicMock(),
            processors=[_AppendProcessor("!")],
            deferred_tool_names=[],
            allowlist=ToolAllowlist(),
        )

        results = await executor.execute([_make_tool_call("my_tool")])

        assert len(results) == 1
        assert results[0].content == "hello!"

    @pytest.mark.asyncio
    async def test_processors_run_in_order(self):
        # _DoubleProcessor (order=50) runs before _AppendProcessor (order=100)
        # "hi" → double → "hihi" → append "!" → "hihi!"
        base_result = ToolCallResult(content="hi", content_type="text/plain")
        tool = make_tool_double("my_tool", base_result)
        executor = ToolExecutor(
            tools=[tool],
            model_hidden_tools=[],
            enrichers=[],
            perf_timer=MagicMock(),
            processors=[_AppendProcessor("!"), _DoubleProcessor()],
            deferred_tool_names=[],
            allowlist=ToolAllowlist(),
        )

        results = await executor.execute([_make_tool_call("my_tool")])

        assert results[0].content == "hihi!"

    @pytest.mark.asyncio
    async def test_empty_processors_returns_original(self):
        base_result = ToolCallResult(content="original", content_type="text/plain")
        tool = make_tool_double("my_tool", base_result)
        executor = ToolExecutor(
            tools=[tool],
            model_hidden_tools=[],
            enrichers=[],
            perf_timer=MagicMock(),
            processors=[],
            deferred_tool_names=[],
            allowlist=ToolAllowlist(),
        )

        results = await executor.execute([_make_tool_call("my_tool")])

        assert results[0].content == "original"

    @pytest.mark.asyncio
    async def test_ctx_carries_tool_name_and_id(self):
        captured: list[ProcessingContext] = []

        class _CaptureProcessor(ToolCallResultProcessor):
            async def process(
                self, result: ToolCallResult, ctx: ProcessingContext
            ) -> ToolCallResult:
                captured.append(ctx)
                return result

        base_result = ToolCallResult(content="x", content_type="text/plain")
        tool = make_tool_double("specific_tool", base_result)
        executor = ToolExecutor(
            tools=[tool],
            model_hidden_tools=[],
            enrichers=[],
            perf_timer=MagicMock(),
            processors=[_CaptureProcessor()],
            deferred_tool_names=[],
            allowlist=ToolAllowlist(),
        )

        await executor.execute([_make_tool_call("specific_tool", tc_id="call_abc")])

        assert captured[0].tool_name == "specific_tool"
        assert captured[0].tool_call_id == "call_abc"

    @pytest.mark.asyncio
    async def test_unknown_tool_returns_synthetic_error_result(self):
        executor = ToolExecutor(
            tools=[],
            model_hidden_tools=[],
            enrichers=[],
            perf_timer=MagicMock(),
            processors=[],
            deferred_tool_names=[],
            allowlist=ToolAllowlist(),
        )

        results = await executor.execute(
            [_make_tool_call("missing_tool", tc_id="u1")],
        )

        assert len(results) == 1
        assert results[0].tool_call_id == "u1"
        assert "missing_tool" in results[0].content
        assert "Unknown tool" in results[0].content
        assert results[0].content_type == "text/markdown"

    @pytest.mark.asyncio
    async def test_unknown_tool_alongside_known_tool_still_executes_known_tool(self):
        known = make_tool_double(
            "known_tool", ToolCallResult(content="ok", content_type="text/plain")
        )
        executor = ToolExecutor(
            tools=[known],
            model_hidden_tools=[],
            enrichers=[],
            perf_timer=MagicMock(),
            processors=[],
            deferred_tool_names=[],
            allowlist=ToolAllowlist(),
        )

        results = await executor.execute(
            [
                _make_tool_call("missing_tool", tc_id="u1"),
                _make_tool_call("known_tool", tc_id="k1"),
            ]
        )

        known.arun.assert_awaited_once()
        assert len(results) == 2
        assert results[0].tool_call_id == "u1"
        assert "missing_tool" in results[0].content
        assert results[1].tool_call_id == "k1"
        assert results[1].content == "ok"

    @pytest.mark.parametrize("arguments", ['{"x": 1', "[]", "null"])
    @pytest.mark.asyncio
    async def test_malformed_arguments_are_answered_and_other_calls_still_run(self, arguments):
        good = make_tool_double(
            "good_tool", ToolCallResult(content="ok", content_type="text/plain")
        )
        bad = make_tool_double("bad_tool", ToolCallResult(content="no", content_type="text/plain"))
        executor = ToolExecutor(
            tools=[good, bad],
            model_hidden_tools=[],
            enrichers=[],
            perf_timer=MagicMock(),
            processors=[],
            deferred_tool_names=[],
            allowlist=ToolAllowlist(),
        )
        stage = MagicMock()
        adopted = {"b1": AdoptedToolStage(stage, 0.0)}

        results = await executor.execute(
            [
                _make_tool_call("good_tool", tc_id="g1", arguments='{"x": 1}'),
                _make_tool_call("bad_tool", tc_id="b1", arguments=arguments),
            ],
            adopted_tool_stages=adopted,
        )

        good.arun.assert_awaited_once_with(tool_call_id="g1", adopted_stage=None, x=1)
        bad.arun.assert_not_called()
        assert results[0].content == "ok"
        assert results[1].tool_call_id == "b1"
        assert "malformed or cut off" in results[1].content
        assert "Malformed arguments for 'bad_tool'" in stage.append_content.call_args.args[0]
        stage.close.assert_called_once_with(status=Status.FAILED)
        assert adopted == {}


class TestToolExecutorModelHiddenTools:
    @staticmethod
    def _executor(tools: list, hidden: list) -> ToolExecutor:
        return ToolExecutor(
            tools=tools,
            model_hidden_tools=hidden,
            enrichers=[],
            perf_timer=MagicMock(),
            processors=[],
            deferred_tool_names=[],
            allowlist=ToolAllowlist(),
        )

    @pytest.mark.asyncio
    async def test_model_hidden_call_gets_reserved_reply_and_tool_does_not_run(self):
        hidden = make_tool_double(
            "prime_memories", ToolCallResult(content="x", content_type="text/plain")
        )
        executor = self._executor([], [hidden])

        results = await executor.execute([_make_tool_call("prime_memories", tc_id="call-1")])

        hidden.arun.assert_not_called()
        assert results[0].tool_call_id == "call-1"
        assert "not available to you" in results[0].content
        assert "do not call it" in results[0].content
        assert "check the tool name" not in results[0].content.lower()

    @pytest.mark.asyncio
    async def test_unknown_name_keeps_unknown_tool_reply(self):
        hidden = make_tool_double("hidden", ToolCallResult(content="x", content_type="text/plain"))
        executor = self._executor([], [hidden])

        results = await executor.execute([_make_tool_call("nope")])

        assert "does not exist" in results[0].content

    @pytest.mark.asyncio
    async def test_visible_tool_still_runs_next_to_hidden_one(self):
        visible = make_tool_double(
            "search", ToolCallResult(content="found", content_type="text/plain")
        )
        hidden = make_tool_double("save", ToolCallResult(content="x", content_type="text/plain"))
        executor = self._executor([visible], [hidden])

        results = await executor.execute(
            [_make_tool_call("search", tc_id="a"), _make_tool_call("save", tc_id="b")]
        )

        visible.arun.assert_awaited_once()
        hidden.arun.assert_not_called()
        assert results[0].content == "found"
        assert "not available to you" in results[1].content


class TestToolExecutorDeferredToolGuard:
    @staticmethod
    def _executor(tool: MagicMock) -> ToolExecutor:
        return ToolExecutor(
            tools=[tool],
            model_hidden_tools=[],
            enrichers=[],
            perf_timer=MagicMock(),
            processors=[],
            deferred_tool_names=["deferred_tool"],
            allowlist=ToolAllowlist(),
        )

    @pytest.mark.asyncio
    async def test_deferred_tool_called_directly_is_not_run(self):
        tool = make_tool_double(
            "deferred_tool", ToolCallResult(content="ran", content_type="text/plain")
        )
        executor = self._executor(tool)

        results = await executor.execute([_make_tool_call("deferred_tool")])

        tool.arun.assert_not_called()
        assert INTERNAL_EXECUTE_DEFERRED_TOOL_NAME in results[0].content


class TestToolExecutorAllowlist:
    @pytest.mark.asyncio
    async def test_tool_outside_the_allowlist_is_unknown_and_does_not_run(self):
        allowed = make_tool_double(
            "search", ToolCallResult(content="found", content_type="text/plain")
        )
        blocked = make_tool_double("delete", ToolCallResult(content="x", content_type="text/plain"))
        executor = ToolExecutor(
            tools=[allowed, blocked],
            model_hidden_tools=[],
            enrichers=[],
            perf_timer=MagicMock(),
            processors=[],
            deferred_tool_names=[],
            allowlist=ToolAllowlist(names=frozenset({"search"})),
        )

        results = await executor.execute(
            [_make_tool_call("search", tc_id="a"), _make_tool_call("delete", tc_id="b")]
        )

        blocked.arun.assert_not_called()
        assert results[0].content == "found"
        assert "does not exist" in results[1].content
