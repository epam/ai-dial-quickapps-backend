import logging
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from quickapp.agent_hooks._handlers import (
    HookHandlerRegistry,
    ToolCallHookHandler,
    hook_display_name,
    resolve_hook_tool_name,
)
from quickapp.agent_hooks._hook_tool_registry import HookToolRegistry
from quickapp.common.background_execution import notify_background_first_chunk
from quickapp.common.hook_context.context import HookMessage, RequestStartHookContext
from quickapp.common.stage_close_registry import DeferredStageCloseRegistry
from quickapp.common.staged_base_tool import StagedBaseTool
from quickapp.common.utils import prefixed_toolname
from quickapp.config.application import StageDisplayLevel
from quickapp.config.hooks import ToolCallHookConfig
from tests.unit_tests.common.common import make_provider


def _tool(function_name: str, content: str = "tool-output") -> MagicMock:
    tool = MagicMock(spec=StagedBaseTool)
    tool.tool_config = SimpleNamespace(
        open_ai_tool=SimpleNamespace(function=SimpleNamespace(name=function_name))
    )
    tool.arun = AsyncMock(return_value=SimpleNamespace(content=content))
    tool.arun_in_background = AsyncMock(return_value=SimpleNamespace(content=content))
    return tool


def _registry(tools: list[MagicMock]) -> HookToolRegistry:
    return HookToolRegistry(make_provider(tools), make_provider([]))


def _config(**overrides: object) -> ToolCallHookConfig:
    data: dict[str, object] = {"event": "on_request_start", "tool_name": "search"}
    data.update(overrides)
    return ToolCallHookConfig(**data)  # type: ignore[arg-type]


def _context(*messages: HookMessage) -> RequestStartHookContext:
    return RequestStartHookContext(event="on_request_start", messages=list(messages))


_USER_CONTEXT = _context(HookMessage(role="user", content="find cats"))


class TestNames:
    def test_resolve_without_toolset_uses_tool_name_verbatim(self) -> None:
        assert resolve_hook_tool_name(_config(tool_name="My_Tool")) == "My_Tool"

    def test_resolve_with_toolset_is_sanitized_prefix(self) -> None:
        config = _config(toolset_name="memory_server", tool_name="get")
        assert resolve_hook_tool_name(config) == "memory_server_get"

    def test_resolve_with_long_toolset_matches_cut_tool_name(self) -> None:
        config = _config(toolset_name="t" * 64, tool_name="get")
        assert resolve_hook_tool_name(config) == prefixed_toolname("t" * 64, "get")

    def test_display_name_prefers_name(self) -> None:
        assert hook_display_name(_config(name="my hook")) == "my hook"
        assert hook_display_name(_config()) == "search"


class TestToolCallHookHandler:
    @pytest.mark.asyncio
    async def test_renders_arguments_and_calls_tool(self) -> None:
        tool = _tool("search")
        handler = ToolCallHookHandler(
            _config(name="h", arguments={"query": "${last_user_message.content}", "limit": 3}),
            [tool],
        )

        result = await handler.run(_USER_CONTEXT)

        tool.arun.assert_awaited_once_with(
            "synthetic_injection_probe",
            stage_level=StageDisplayLevel.DEBUG,
            query="find cats",
            limit=3,
        )
        assert result is not None
        assert result.hook_name == "h"
        assert result.content == "tool-output"
        assert result.tool_name == "search"
        assert result.arguments == {"query": "find cats", "limit": 3}

    @pytest.mark.asyncio
    async def test_literal_arguments_pass_through_unchanged(self) -> None:
        tool = _tool("search")
        handler = ToolCallHookHandler(_config(arguments={"user_id": "current"}), [tool])

        result = await handler.run(_USER_CONTEXT)

        assert tool.arun.await_args.kwargs["user_id"] == "current"
        assert result is not None
        assert result.arguments == {"user_id": "current"}

    @pytest.mark.asyncio
    async def test_unresolvable_template_skips_hook_without_calling_tool(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        tool = _tool("search")
        handler = ToolCallHookHandler(
            _config(name="h", arguments={"q": {"$eval": "last_assistant_message.content"}}),
            [tool],
        )

        with caplog.at_level(logging.WARNING):
            result = await handler.run(_USER_CONTEXT)

        assert result is None
        tool.arun.assert_not_awaited()
        assert "template.q" in caplog.text
        assert "find cats" not in caplog.text

    @pytest.mark.asyncio
    async def test_missing_tool_returns_none(self) -> None:
        handler = ToolCallHookHandler(_config(tool_name="absent"), [_tool("other")])
        assert await handler.run(_USER_CONTEXT) is None

    @pytest.mark.asyncio
    async def test_tool_exception_propagates(self) -> None:
        tool = _tool("search")
        tool.arun.side_effect = RuntimeError("boom")
        handler = ToolCallHookHandler(_config(), [tool])

        with pytest.raises(RuntimeError, match="boom"):
            await handler.run(_USER_CONTEXT)

    @pytest.mark.asyncio
    async def test_toolset_name_is_applied_to_lookup(self) -> None:
        tool = _tool("memory_server_get")
        handler = ToolCallHookHandler(
            _config(toolset_name="memory_server", tool_name="get"), [tool]
        )

        result = await handler.run(_USER_CONTEXT)

        assert result is not None
        assert result.tool_name == "memory_server_get"
        tool.arun.assert_awaited_once()


class TestHookHandlerRegistry:
    def test_builds_tool_call_handler(self) -> None:
        registry = HookHandlerRegistry(_registry([_tool("search")]))
        assert isinstance(registry.handler_for(_config()), ToolCallHookHandler)

    def test_caches_handler_per_hook_instance(self) -> None:
        provider = make_provider([_tool("search")])
        registry = HookHandlerRegistry(HookToolRegistry(provider, make_provider([])))
        hook = _config()

        assert registry.handler_for(hook) is registry.handler_for(hook)
        provider.get.assert_called_once()

    def test_distinct_hooks_get_distinct_handlers(self) -> None:
        registry = HookHandlerRegistry(_registry([_tool("search")]))
        assert registry.handler_for(_config()) is not registry.handler_for(_config())


class TestBackgroundExecution:
    @pytest.mark.asyncio
    async def test_background_hook_calls_the_tool_without_a_stage(self) -> None:
        tool = _tool("search")
        config = _config(event="on_completion", execution="background", arguments={"query": "q"})

        result = await ToolCallHookHandler(config, [tool]).run(_USER_CONTEXT)

        tool.arun_in_background.assert_awaited_once_with("synthetic_injection_probe", query="q")
        assert result is not None
        assert result.content == "tool-output"

    @pytest.mark.asyncio
    async def test_blocking_hook_keeps_the_hidden_debug_stage(self) -> None:
        tool = _tool("search")
        config = _config(event="on_completion", execution="blocking")

        await ToolCallHookHandler(config, [tool]).run(_USER_CONTEXT)

        tool.arun.assert_awaited_once_with(
            "synthetic_injection_probe", stage_level=StageDisplayLevel.DEBUG
        )


class TestCloseStageOnFirstChunk:
    @staticmethod
    def _streaming(tool: MagicMock, chunks: int = 2) -> None:
        async def _stream(*_a: object, **_k: object) -> SimpleNamespace:
            for _ in range(chunks):
                notify_background_first_chunk()
            return SimpleNamespace(content="out")

        tool.arun_in_background = _stream

    @pytest.mark.asyncio
    async def test_first_chunk_closes_the_marker_stage_before_the_flush(self) -> None:
        tool = _tool("search")
        self._streaming(tool)
        registry = DeferredStageCloseRegistry()
        handler = ToolCallHookHandler(
            _config(event="on_completion", execution="background"), [tool], registry
        )
        stage = handler.open_background_stage(_USER_CONTEXT)
        registry.defer_close(stage)

        await handler.run(_USER_CONTEXT)

        stage.__exit__.assert_called_once()  # closed by the chunk, no flush yet
        registry.flush()
        stage.__exit__.assert_called_once()

    @pytest.mark.asyncio
    async def test_first_chunk_sets_the_event_without_a_registry(self) -> None:
        tool = _tool("search")
        self._streaming(tool)
        handler = ToolCallHookHandler(
            _config(event="on_completion", execution="background"), [tool]
        )
        assert not handler.first_chunk_received.is_set()

        await handler.run(_USER_CONTEXT)

        assert handler.first_chunk_received.is_set()

    @pytest.mark.asyncio
    async def test_hook_without_a_chunk_leaves_the_event_unset(self) -> None:
        handler = ToolCallHookHandler(
            _config(event="on_completion", execution="background"), [_tool("search")]
        )

        await handler.run(_USER_CONTEXT)

        assert not handler.first_chunk_received.is_set()


class TestOpenBackgroundStage:
    def test_opens_the_tool_stage_with_the_rendered_arguments(self) -> None:
        tool = _tool("search")
        config = _config(
            event="on_completion",
            execution="background",
            arguments={"query": "${last_user_message.content}"},
        )

        stage = ToolCallHookHandler(config, [tool]).open_background_stage(_USER_CONTEXT)

        tool.open_background_stage.assert_called_once_with(query="find cats")
        assert stage is tool.open_background_stage.return_value

    def test_unresolvable_template_gives_no_stage(self, caplog: pytest.LogCaptureFixture) -> None:
        tool = _tool("search")
        config = _config(
            event="on_completion",
            execution="background",
            arguments={"q": {"$eval": "last_assistant_message.content"}},
        )

        with caplog.at_level(logging.WARNING):
            stage = ToolCallHookHandler(config, [tool]).open_background_stage(_USER_CONTEXT)

        assert stage is None
        tool.open_background_stage.assert_not_called()

    def test_missing_tool_gives_no_stage(self) -> None:
        config = _config(event="on_completion", execution="background", tool_name="absent")

        assert (
            ToolCallHookHandler(config, [_tool("other")]).open_background_stage(_USER_CONTEXT)
            is None
        )

    @pytest.mark.asyncio
    async def test_arguments_are_rendered_once_for_the_stage_and_the_run(self) -> None:
        tool = _tool("search")
        config = _config(
            event="on_completion", execution="background", arguments={"q": "${messages}"}
        )
        handler = ToolCallHookHandler(config, [tool])

        with patch(
            "quickapp.agent_hooks._handlers.render_arguments", return_value={"q": "x"}
        ) as render:
            handler.open_background_stage(_USER_CONTEXT)
            await handler.run(_USER_CONTEXT)

        render.assert_called_once()

    @pytest.mark.asyncio
    async def test_a_skipped_hook_is_logged_once(self, caplog: pytest.LogCaptureFixture) -> None:
        config = _config(
            event="on_completion",
            execution="background",
            arguments={"q": {"$eval": "last_assistant_message.content"}},
        )
        handler = ToolCallHookHandler(config, [_tool("search")])

        with caplog.at_level(logging.WARNING):
            handler.open_background_stage(_USER_CONTEXT)
            await handler.run(_USER_CONTEXT)

        assert caplog.text.count("skipped") == 1
