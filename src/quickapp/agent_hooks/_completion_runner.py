import asyncio
import logging
from functools import partial

from aidial_sdk.chat_completion import Choice, Status
from injector import inject

from quickapp.agent_hooks._background_hook_settings import BackgroundHookSettings
from quickapp.agent_hooks._background_registry import BackgroundHookRegistry, StartResult
from quickapp.agent_hooks._context_factory import HookContextFactory
from quickapp.agent_hooks._dispatcher import HookDispatcher
from quickapp.agent_hooks._handlers import hook_display_name
from quickapp.common.abstract.completion_hook_runner import CompletionHookRunner
from quickapp.common.hook_context.context import HookContext
from quickapp.common.request_async_close_registry import RequestAsyncCloseRegistry
from quickapp.common.stage_close_registry import DeferredStageCloseRegistry
from quickapp.config.hooks import HookConfig, HookEvent, HookExecution

logger = logging.getLogger(__name__)


def _release(event: asyncio.Event, _task: asyncio.Task[object]) -> None:
    event.set()


class _CompletionHookRunner(CompletionHookRunner):
    """Dispatches ``on_completion`` hooks once the orchestrator has finished a turn.

    ``blocking`` hooks run in manifest order and are awaited. ``background`` hooks are handed to
    the ``BackgroundHookRegistry`` first, so they overlap with the blocking ones.
    """

    @inject
    def __init__(
        self,
        context_factory: HookContextFactory,
        dispatcher: HookDispatcher,
        background_registry: BackgroundHookRegistry,
        close_registry: RequestAsyncCloseRegistry,
        settings: BackgroundHookSettings,
        choice: Choice,
        stage_close_registry: DeferredStageCloseRegistry,
    ) -> None:
        self._choice = choice
        self._stage_close_registry = stage_close_registry
        self._settings = settings
        self._context_factory = context_factory
        self._dispatcher = dispatcher
        self._background_registry = background_registry
        self._close_registry = close_registry

    async def run(self, *, iteration_count: int, total_tool_calls: int) -> None:
        hooks = self._dispatcher.hooks_for(HookEvent.ON_COMPLETION)
        if not hooks:
            return
        context = self._context_factory.completion(
            iteration_count=iteration_count, total_tool_calls=total_tool_calls
        )
        background, blocking = self._split_by_execution(hooks)
        deadline = self._hold_deadline()

        started = self._start_background(background, context)
        refused = set(started.rejected)
        accepted = [h for i, h in enumerate(background) if i not in refused]
        self._report_rejected([h for i, h in enumerate(background) if i in refused])
        self._open_background_stages(accepted, context)
        await self._dispatcher.run_all(blocking, context)
        await self._hold_for(self._pair_with_events(started.tasks, accepted), deadline)

    @staticmethod
    def _split_by_execution(hooks: list[HookConfig]) -> tuple[list[HookConfig], list[HookConfig]]:
        background = [h for h in hooks if h.execution is HookExecution.BACKGROUND]
        blocking = [h for h in hooks if h.execution is not HookExecution.BACKGROUND]
        return background, blocking

    def _hold_deadline(self) -> float:
        return asyncio.get_running_loop().time() + self._settings.response_hold_seconds

    def _pair_with_events(
        self, tasks: list[asyncio.Task[object]], accepted: list[HookConfig]
    ) -> list[tuple[asyncio.Task[object], asyncio.Event]]:
        """Pair each running task with its hook's first-chunk event.

        ``BackgroundHookRegistry.start`` returns one task per accepted job, in order, so the n-th task
        belongs to the n-th accepted hook. Should that ever not hold, no hook may be matched to the
        wrong event: every task gets its own never-set event and is waited for until it finishes.
        """
        if len(tasks) != len(accepted):
            logger.error(
                "Background hook tasks (%d) do not match the accepted hooks (%d)",
                len(tasks),
                len(accepted),
            )
            return [(task, asyncio.Event()) for task in tasks]
        return [(task, self._dispatcher.first_chunk_event(h)) for task, h in zip(tasks, accepted)]

    @staticmethod
    async def _hold_for(
        started: list[tuple[asyncio.Task[object], asyncio.Event]], deadline: float
    ) -> None:
        """Keep the response open until each background hook released it or the deadline passes.

        A hook releases the response by finishing or, when it streams through a DIAL deployment, by
        its first chunk: the rest of its work is the point of ``background`` and is not waited for.
        The tasks are not cancelled when the wait times out: they keep running after the response.
        """
        if not started:
            return
        for task, event in started:
            task.add_done_callback(partial(_release, event))
        remaining = max(deadline - asyncio.get_running_loop().time(), 0)
        try:
            await asyncio.wait_for(
                asyncio.gather(*(event.wait() for _, event in started)), remaining
            )
        except TimeoutError:
            pass
        except asyncio.CancelledError:
            # The request was cancelled while held (the client or an upstream hop dropped the
            # stream). The hooks are separate tasks and keep running; the cancellation goes on.
            logger.info(
                "Response hold interrupted by request cancellation: %d of %d background hooks "
                "had not released it",
                sum(not event.is_set() for _, event in started),
                len(started),
            )
            raise

    def _start_background(self, hooks: list[HookConfig], context: HookContext) -> StartResult:
        # prepare_hook resolves each handler here, inside the request, so the tasks need not.
        jobs = [
            (hook_display_name(hook), self._dispatcher.prepare_hook(hook, context))
            for hook in hooks
        ]
        return self._background_registry.start(jobs, self._close_registry)

    def _open_background_stages(self, started: list[HookConfig], context: HookContext) -> None:
        """Open one stage per started background hook and leave its closing to the orchestrator.

        The deferred registry closes it in the orchestrator's teardown, after the hold and before the
        choice closes: completed normally, failed if the request failed.
        """
        for hook in started:
            stage = self._dispatcher.open_background_stage(hook, context)
            if stage is not None:
                self._stage_close_registry.defer_close(stage)

    def _report_rejected(self, hooks: list[HookConfig]) -> None:
        """Show each hook the pool refused as a failed stage, so the user knows it did not run."""
        for hook in hooks:
            name = hook_display_name(hook)
            try:
                with self._choice.create_stage(f"Hook {name}") as stage:
                    stage.append_content(
                        "The background hook was not started: too many background hooks are "
                        "already running. Its work was skipped."
                    )
                    stage.close(Status.FAILED)
            except Exception:
                logger.exception("Could not report the rejected background hook %r", name)
