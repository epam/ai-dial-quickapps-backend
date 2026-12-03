import asyncio
import logging
from abc import ABC, abstractmethod
from typing import Any

from injector import inject

from quickapp.agent_hooks._hook_tool_registry import HookToolRegistry
from quickapp.common.background_execution import on_background_first_chunk
from quickapp.common.base_stage_wrapper import BaseStageWrapper
from quickapp.common.hook_context.context import HookContext, HookResult
from quickapp.common.hook_context.templating import TemplateResolutionError, render_arguments
from quickapp.common.payload_logging import log_payload
from quickapp.common.stage_close_registry import DeferredStageCloseRegistry
from quickapp.common.staged_base_tool import StagedBaseTool
from quickapp.common.synthetic_injection.staged_tool_lookup import (
    build_staged_tool_index,
    find_staged_tool,
)
from quickapp.common.utils import sanitize_toolname
from quickapp.config.application import StageDisplayLevel
from quickapp.config.hooks import HookConfig, HookExecution, ToolCallHookConfig

logger = logging.getLogger(__name__)

_PROBE_CALL_ID = "synthetic_injection_probe"


def resolve_hook_tool_name(config: ToolCallHookConfig) -> str:
    if config.toolset_name is not None:
        return sanitize_toolname(f"{config.toolset_name}_{config.tool_name}")
    return config.tool_name


def hook_display_name(config: ToolCallHookConfig) -> str:
    return config.name or config.tool_name


class HookHandler(ABC):
    """Does the work of one configured hook. Failure policy belongs to the dispatcher."""

    @abstractmethod
    async def run(self, context: HookContext) -> HookResult | None: ...

    @property
    @abstractmethod
    def first_chunk_received(self) -> asyncio.Event:
        """Set once a ``background`` run produced its first chunk: nobody needs to wait for it."""

    @abstractmethod
    def open_background_stage(self, context: HookContext) -> BaseStageWrapper | None:
        """Open the stage shown for a ``background`` run of this hook; ``None`` for no stage."""


class ToolCallHookHandler(HookHandler):
    def __init__(
        self,
        config: ToolCallHookConfig,
        tools: list[StagedBaseTool],
        stage_close_registry: DeferredStageCloseRegistry | None = None,
    ) -> None:
        self._config = config
        self._stage_close_registry = stage_close_registry
        self._background_stage: BaseStageWrapper | None = None
        self._first_chunk_received = asyncio.Event()
        self._tools = build_staged_tool_index(tools)
        self._resolved: tuple[HookContext, tuple[StagedBaseTool, dict[str, Any]] | None] | None = (
            None
        )

    def _resolve(self, context: HookContext) -> tuple[StagedBaseTool, dict[str, Any]] | None:
        """Render the arguments and find the tool, once per context.

        ``open_background_stage`` and ``run`` both need the result; the cache keeps a hook from
        rendering its templates (they may embed the whole conversation) and logging a missing tool
        twice.
        """
        cached = self._resolved
        if cached is not None and cached[0] is context:
            return cached[1]
        resolved = self._resolve_uncached(context)
        self._resolved = (context, resolved)
        return resolved

    def _resolve_uncached(
        self, context: HookContext
    ) -> tuple[StagedBaseTool, dict[str, Any]] | None:
        try:
            rendered = render_arguments(self._config.arguments, context)
        except TemplateResolutionError as error:
            logger.warning("Hook %r skipped: %s", hook_display_name(self._config), error)
            return None
        tool = find_staged_tool(
            self._tools, resolve_hook_tool_name(self._config), logger, "ToolCallHookHandler"
        )
        return (tool, rendered) if tool is not None else None

    def open_background_stage(self, context: HookContext) -> BaseStageWrapper | None:
        resolved = self._resolve(context)
        if resolved is None:
            return None  # the skipped hook was logged by _resolve
        tool, rendered = resolved
        self._background_stage = tool.open_background_stage(**rendered)
        return self._background_stage

    @property
    def first_chunk_received(self) -> asyncio.Event:
        return self._first_chunk_received

    def _close_background_stage(self) -> None:
        """On the first chunk: release the response hold and close the marker stage."""
        self._first_chunk_received.set()
        if self._stage_close_registry is not None and self._background_stage is not None:
            self._stage_close_registry.close_now(self._background_stage)

    async def run(self, context: HookContext) -> HookResult | None:
        resolved = self._resolve(context)
        if resolved is None:
            return None
        tool, rendered = resolved
        tool_name = resolve_hook_tool_name(self._config)
        logger.debug(
            "Hook %r calls tool %r: execution=%s, argument keys=%s",
            hook_display_name(self._config),
            tool_name,
            self._config.execution.value,
            list(rendered),
        )
        log_payload(logger, "Hook %r call arguments: %s", hook_display_name(self._config), rendered)

        if self._config.execution is HookExecution.BACKGROUND:
            # The single stage-less call: it may run after the response closed.
            with on_background_first_chunk(self._close_background_stage):
                result = await tool.arun_in_background(_PROBE_CALL_ID, **rendered)
        else:
            result = await tool.arun(
                _PROBE_CALL_ID, stage_level=StageDisplayLevel.DEBUG, **rendered
            )
        return HookResult(
            hook_name=hook_display_name(self._config),
            content=result.content,
            tool_name=tool_name,
            arguments=rendered,
        )


@inject
class HookHandlerRegistry:
    """Builds one handler per configured hook, lazily, and reuses it for the request."""

    def __init__(
        self,
        tool_registry: HookToolRegistry,
        stage_close_registry: DeferredStageCloseRegistry | None = None,
    ) -> None:
        self._tool_registry = tool_registry
        self._stage_close_registry = stage_close_registry
        self._handlers: dict[int, HookHandler] = {}

    def handler_for(self, hook: HookConfig) -> HookHandler:
        key = id(hook)
        handler = self._handlers.get(key)
        if handler is None:
            handler = self._build(hook)
            self._handlers[key] = handler
        return handler

    def _build(self, hook: HookConfig) -> HookHandler:
        match hook:
            case ToolCallHookConfig():
                return ToolCallHookHandler(
                    hook, self._tool_registry.tools, self._stage_close_registry
                )
