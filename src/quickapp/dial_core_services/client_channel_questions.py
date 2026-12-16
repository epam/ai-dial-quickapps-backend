import asyncio
from collections.abc import Awaitable, Callable

from quickapp.common.background_execution import is_background_execution
from quickapp.dial_core_services.client_channel_result import ClientChannelResult


class ClientChannelQuestions:
    """Asks each client-channel question at most once per request.

    Why it exists: one user decision is often needed by many callers at once. When the agent runs
    five file tools in parallel and Core refuses all of them for the same application, the user must
    see one consent question, not five; and once they said "no" (or did not answer in time), the rest
    of the request must not nag them again. ``ClientChannelService.ask`` only sends a question; this
    class decides whether a question is still worth sending. It is the shared coordination layer for
    every kind of question (consent now, MCP sign-in later), so a new question gets these guarantees
    by passing its own key and ``ask`` instead of re-implementing them.

    A question is keyed by ``(method, id)``. It runs in its own task, so it belongs to the request
    rather than to the call that happened to ask first: a cancelled caller (a tool timeout) leaves
    alone, and the other callers still get the answer. Every outcome, a refusal included, stays for
    the rest of the request.
    """

    def __init__(self) -> None:
        self.__questions: dict[tuple[str, str], asyncio.Task[ClientChannelResult]] = {}

    async def ask_once(
        self,
        key: tuple[str, str],
        ask: Callable[[], Awaitable[ClientChannelResult]],
    ) -> ClientChannelResult:
        """Return the outcome of the question ``key``, starting it with ``ask`` if it is new.

        Never raises, apart from the cancellation of its own caller (``ask`` must not raise:
        ``ClientChannelService.ask`` does not).
        """
        # A background run has no user to ask, and must not leave a NO_CHANNEL outcome behind
        # for the foreground calls of the same request.
        if is_background_execution():
            return ClientChannelResult.NO_CHANNEL
        question = self.__questions.get(key)
        if question is None:
            question = asyncio.create_task(_run(ask))
            self.__questions[key] = question
        return await asyncio.shield(question)


async def _run(ask: Callable[[], Awaitable[ClientChannelResult]]) -> ClientChannelResult:
    return await ask()
