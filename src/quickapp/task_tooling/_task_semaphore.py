import asyncio
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from injector import inject

from quickapp.task_tooling._run_task_settings import RunTaskSettings


class TaskQueueTimeout(Exception):
    """No task slot freed up within the wait limit."""


@inject
class TaskSemaphore:
    """Caps concurrent tasks per request; excess tasks wait for a slot, for a bounded time."""

    def __init__(self, settings: RunTaskSettings) -> None:
        self.__semaphore = asyncio.Semaphore(settings.max_per_request)

    @asynccontextmanager
    async def hold(self, wait_seconds: float) -> AsyncGenerator[None]:
        """Hold a slot; raises ``TaskQueueTimeout`` if none frees up in ``wait_seconds``."""
        try:
            async with asyncio.timeout(wait_seconds):
                await self.__semaphore.acquire()
        except TimeoutError:
            raise TaskQueueTimeout() from None
        try:
            yield
        finally:
            self.__semaphore.release()
