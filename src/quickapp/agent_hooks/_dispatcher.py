import asyncio
import logging
import time
from collections.abc import Coroutine

from injector import ProviderOf, inject

from quickapp.agent_hooks._handlers import HookHandler, HookHandlerRegistry, hook_display_name
from quickapp.common.base_stage_wrapper import BaseStageWrapper
from quickapp.common.hook_context.context import HookContext, HookResult
from quickapp.config.application import ApplicationConfig
from quickapp.config.hooks import HookConfig, HookEvent

logger = logging.getLogger(__name__)

_EVENT_DEFAULT_TIMEOUT: dict[HookEvent, float] = {
    HookEvent.ON_REQUEST_START: 15.0,
    HookEvent.ON_COMPLETION: 30.0,
}


def _resolve_timeout(hook: HookConfig) -> float:
    if hook.timeout_seconds is not None:
        return hook.timeout_seconds
    return _EVENT_DEFAULT_TIMEOUT[hook.event]


@inject
class HookDispatcher:
    """Runs configured hooks with a per-event timeout and never lets one fail the request."""

    def __init__(
        self,
        app_config_provider: ProviderOf[ApplicationConfig],
        registry: HookHandlerRegistry,
    ) -> None:
        self._app_config_provider = app_config_provider
        self._registry = registry

    def prepare_hook(
        self, hook: HookConfig, context: HookContext
    ) -> Coroutine[object, object, HookResult | None]:
        """Resolve the hook's handler now and return the coroutine that runs it.

        Resolution touches request-scoped objects, so it happens here, in the caller's request,
        instead of on the first step of a task that may be scheduled later. A resolution failure
        is logged and the returned coroutine yields ``None``.
        """
        handler: HookHandler | None = None
        try:
            handler = self._registry.handler_for(hook)
        except Exception:
            logger.exception(
                "Hook %r failed (event=%s) - skipping", hook_display_name(hook), hook.event.value
            )
        return self._execute(hook, handler, context)

    def open_background_stage(
        self, hook: HookConfig, context: HookContext
    ) -> BaseStageWrapper | None:
        """Open the stage for a background hook, in the caller's request. Never raises."""
        try:
            return self._registry.handler_for(hook).open_background_stage(context)
        except Exception:
            logger.exception(
                "Could not open the stage of hook %r (event=%s)",
                hook_display_name(hook),
                hook.event.value,
            )
            return None

    def first_chunk_event(self, hook: HookConfig) -> asyncio.Event:
        """The event that marks the hook's first chunk; a fresh, never-set one if unresolvable."""
        try:
            return self._registry.handler_for(hook).first_chunk_received
        except Exception:
            logger.exception("Could not resolve the handler of hook %r", hook_display_name(hook))
            return asyncio.Event()

    async def run_hook(self, hook: HookConfig, context: HookContext) -> HookResult | None:
        return await self.prepare_hook(hook, context)

    async def _execute(
        self, hook: HookConfig, handler: HookHandler | None, context: HookContext
    ) -> HookResult | None:
        if handler is None:
            return None
        name = hook_display_name(hook)
        timeout = _resolve_timeout(hook)
        started = time.monotonic()
        try:
            result = await asyncio.wait_for(handler.run(context), timeout)
            if result is not None:
                logger.debug(
                    "Hook %r completed (event=%s, elapsed=%.2fs)",
                    name,
                    hook.event.value,
                    time.monotonic() - started,
                )
            return result
        except TimeoutError:
            logger.warning(
                "Hook %r timed out (event=%s, timeout=%ss) - skipping",
                name,
                hook.event.value,
                timeout,
            )
            return None
        except Exception:
            logger.exception("Hook %r failed (event=%s) - skipping", name, hook.event.value)
            return None

    def hooks_for(self, event: HookEvent) -> list[HookConfig]:
        return [h for h in self._app_config_provider.get().hooks or [] if h.event == event]

    async def run_all(self, hooks: list[HookConfig], context: HookContext) -> list[HookResult]:
        results: list[HookResult] = []
        for hook in hooks:
            result = await self.run_hook(hook, context)
            if result is not None:
                results.append(result)
        return results
