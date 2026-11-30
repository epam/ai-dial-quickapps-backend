import asyncio
import logging

from aidial_sdk.chat_completion import Choice, Status
from injector import inject

from quickapp.agent_hooks._async_hook_settings import AsyncHookSettings
from quickapp.agent_hooks._async_registry import AsyncHookRegistry, StartResult
from quickapp.agent_hooks._context_factory import HookContextFactory
from quickapp.agent_hooks._dispatcher import HookDispatcher
from quickapp.agent_hooks._handlers import hook_display_name
from quickapp.common.abstract.completion_hook_runner import CompletionHookRunner
from quickapp.common.base_stage_wrapper import BaseStageWrapper
from quickapp.common.hook_context.context import HookContext
from quickapp.common.request_async_close_registry import RequestAsyncCloseRegistry
from quickapp.config.hooks import HookConfig, HookEvent, HookExecution

logger = logging.getLogger(__name__)


class _CompletionHookRunner(CompletionHookRunner):
    """Dispatches ``on_completion`` hooks once the orchestrator has finished a turn.

    ``sync`` hooks run in manifest order and are awaited. ``async`` hooks are handed to
    the ``AsyncHookRegistry`` first, so they overlap with the sync ones.
    """

    @inject
    def __init__(
        self,
        context_factory: HookContextFactory,
        dispatcher: HookDispatcher,
        async_registry: AsyncHookRegistry,
        close_registry: RequestAsyncCloseRegistry,
        settings: AsyncHookSettings,
        choice: Choice,
    ) -> None:
        self._choice = choice
        self._settings = settings
        self._context_factory = context_factory
        self._dispatcher = dispatcher
        self._async_registry = async_registry
        self._close_registry = close_registry

    async def run(self, *, iteration_count: int, total_tool_calls: int) -> None:
        hooks = self._dispatcher.hooks_for(HookEvent.ON_COMPLETION)
        if not hooks:
            return
        context = self._context_factory.completion(
            iteration_count=iteration_count, total_tool_calls=total_tool_calls
        )
        async_hooks, sync_hooks = self._split_by_execution(hooks)
        deadline = self._hold_deadline()

        started = self._start_async(async_hooks, context)
        self._report_rejected(started.rejected)
        stages = self._open_async_stages(async_hooks, started.rejected, context)
        try:
            await self._dispatcher.run_all(sync_hooks, context)
            await self._hold_for(started.tasks, deadline)
        finally:
            self._close_stages(stages)

    @staticmethod
    def _split_by_execution(hooks: list[HookConfig]) -> tuple[list[HookConfig], list[HookConfig]]:
        async_hooks = [h for h in hooks if h.execution is HookExecution.ASYNC]
        sync_hooks = [h for h in hooks if h.execution is not HookExecution.ASYNC]
        return async_hooks, sync_hooks

    def _hold_deadline(self) -> float:
        return asyncio.get_running_loop().time() + self._settings.response_hold_seconds

    @staticmethod
    async def _hold_for(started: list[asyncio.Task[object]], deadline: float) -> None:
        """Keep the response open until the async hooks finish or the deadline passes.

        The tasks are not cancelled when the wait times out: they keep running after the response.
        """
        if not started:
            return
        remaining = max(deadline - asyncio.get_running_loop().time(), 0)
        await asyncio.wait(started, timeout=remaining)

    def _start_async(self, hooks: list[HookConfig], context: HookContext) -> StartResult:
        # prepare_hook resolves each handler here, inside the request, so the tasks need not.
        jobs = [
            (hook_display_name(hook), self._dispatcher.prepare_hook(hook, context))
            for hook in hooks
        ]
        return self._async_registry.start(jobs, self._close_registry)

    def _open_async_stages(
        self, hooks: list[HookConfig], rejected: list[str], context: HookContext
    ) -> list[BaseStageWrapper]:
        """Open one stage per started async hook; it is closed when the response is about to."""
        not_started = list(rejected)
        stages: list[BaseStageWrapper] = []
        for hook in hooks:
            name = hook_display_name(hook)
            if name in not_started:
                not_started.remove(name)
                continue
            stage = self._dispatcher.open_async_stage(hook, context)
            if stage is not None:
                stages.append(stage)
        return stages

    @staticmethod
    def _close_stages(stages: list[BaseStageWrapper]) -> None:
        for stage in stages:
            try:
                stage.__exit__(None, None, None)
            except Exception:
                logger.exception("Could not close a async hook stage")

    def _report_rejected(self, names: list[str]) -> None:
        """Show each hook the pool refused as a failed stage, so the user knows it did not run."""
        for name in names:
            try:
                with self._choice.create_stage(f"Hook {name}") as stage:
                    stage.append_content(
                        "The async hook was not started: too many async hooks are "
                        "already running. Its work was skipped."
                    )
                    stage.close(Status.FAILED)
            except Exception:
                logger.exception("Could not report the rejected async hook %r", name)
