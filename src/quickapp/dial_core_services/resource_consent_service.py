import asyncio

from injector import inject

from quickapp.common.background_execution import is_background_execution
from quickapp.dial_core_services.client_channel_result import ClientChannelResult
from quickapp.dial_core_services.client_channel_service import ClientChannelService


@inject
class ResourceConsentService:
    """Asks the user for a consent at most once per application per request.

    The question runs in its own task, so it belongs to the request rather than to the call that
    happened to ask first: a cancelled caller (a tool timeout) leaves alone, and the other callers
    still get the answer. The outcome, a refusal included, stays for the rest of the request.
    """

    def __init__(self, client_channel: ClientChannelService):
        self.__client_channel = client_channel
        self.__questions: dict[str, asyncio.Task[ClientChannelResult]] = {}

    async def ensure(self, application: str) -> ClientChannelResult:
        """Never raises, apart from the cancellation of its own caller."""
        # A background run has no user to ask, and must not leave a NO_CHANNEL outcome behind
        # for the foreground calls of the same request.
        if is_background_execution():
            return ClientChannelResult.NO_CHANNEL
        question = self.__questions.get(application)
        if question is None:
            question = asyncio.create_task(self.__ask(application))
            self.__questions[application] = question
        return await asyncio.shield(question)

    async def __ask(self, application: str) -> ClientChannelResult:
        results = await self.__client_channel.ask(
            "resource/consent", {application: {"application": application}}
        )
        return results[application]
