from injector import inject

from quickapp.dial_core_services.client_channel_result import ClientChannelResult
from quickapp.dial_core_services.client_channel_service import ClientChannelService

_TOOLSET_SIGNIN = "toolset/signin"
_EXTERNAL_SERVICE_SIGNIN = "external-service/signin"


@inject
class _SigninService:
    """The MCP sign-in questions, asked through the client channel.

    Never raises: every failure maps to a ``ClientChannelResult``.
    """

    def __init__(self, client_channel: ClientChannelService):
        self.__client_channel = client_channel

    def can_ask(self) -> bool:
        """Whether the user can be asked at all (see ``ClientChannelService.is_available``)."""
        return self.__client_channel.is_available()

    async def request_signin_batch(
        self, toolset_dial_ids: list[str]
    ) -> dict[str, ClientChannelResult]:
        """Ask the user to sign in to several toolsets in one batch, keyed by toolset ID."""
        return await self.__client_channel.ask(
            _TOOLSET_SIGNIN, {tid: {"toolsetId": tid} for tid in toolset_dial_ids}
        )

    async def request_signin(self, toolset_dial_id: str) -> ClientChannelResult:
        """Ask the user to sign in to one toolset."""
        results = await self.request_signin_batch([toolset_dial_id])
        return results[toolset_dial_id]

    async def request_external_service_signin(self, url: str) -> ClientChannelResult:
        """Ask the user to sign in to an external service through its sign-in URL."""
        results = await self.__client_channel.ask(_EXTERNAL_SERVICE_SIGNIN, {url: {"url": url}})
        return results[url]
