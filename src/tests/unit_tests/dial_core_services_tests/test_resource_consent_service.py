import asyncio
from unittest.mock import AsyncMock, MagicMock

import pytest

from quickapp.common.background_execution import background_execution
from quickapp.dial_core_services.client_channel_result import ClientChannelResult
from quickapp.dial_core_services.client_channel_service import ClientChannelService
from quickapp.dial_core_services.resource_consent_service import ResourceConsentService

_APP = "applications/bucket/app"
_OTHER = "applications/bucket/other"


def _client_channel(answer: asyncio.Future | ClientChannelResult) -> MagicMock:
    client_channel = MagicMock(spec=ClientChannelService)
    if isinstance(answer, ClientChannelResult):
        client_channel.ask = AsyncMock(side_effect=lambda _m, params: {k: answer for k in params})
    else:

        async def _wait(_method: str, params: dict) -> dict[str, ClientChannelResult]:
            return {key: await answer for key in params}

        client_channel.ask = AsyncMock(side_effect=_wait)
    return client_channel


@pytest.mark.asyncio
async def test_concurrent_calls_share_one_question():
    answer: asyncio.Future[ClientChannelResult] = asyncio.get_running_loop().create_future()
    client_channel = _client_channel(answer)
    service = ResourceConsentService(client_channel)

    callers = [asyncio.create_task(service.ensure(_APP)) for _ in range(3)]
    await asyncio.sleep(0)
    answer.set_result(ClientChannelResult.SUCCESS)

    assert await asyncio.gather(*callers) == [ClientChannelResult.SUCCESS] * 3
    client_channel.ask.assert_awaited_once_with("resource/consent", {_APP: {"application": _APP}})


@pytest.mark.asyncio
async def test_refusal_is_remembered_for_the_request():
    client_channel = _client_channel(ClientChannelResult.DENIED)
    service = ResourceConsentService(client_channel)

    assert await service.ensure(_APP) == ClientChannelResult.DENIED
    assert await service.ensure(_APP) == ClientChannelResult.DENIED
    client_channel.ask.assert_awaited_once()


@pytest.mark.asyncio
async def test_each_application_gets_its_own_question():
    client_channel = _client_channel(ClientChannelResult.SUCCESS)
    service = ResourceConsentService(client_channel)

    await service.ensure(_APP)
    await service.ensure(_OTHER)

    assert [next(iter(c.args[1])) for c in client_channel.ask.await_args_list] == [
        _APP,
        _OTHER,
    ]


@pytest.mark.asyncio
async def test_cancelled_first_caller_does_not_cancel_the_question():
    answer: asyncio.Future[ClientChannelResult] = asyncio.get_running_loop().create_future()
    client_channel = _client_channel(answer)
    service = ResourceConsentService(client_channel)

    first = asyncio.create_task(service.ensure(_APP))
    second = asyncio.create_task(service.ensure(_APP))
    await asyncio.sleep(0)
    first.cancel()
    await asyncio.sleep(0)
    answer.set_result(ClientChannelResult.SUCCESS)

    with pytest.raises(asyncio.CancelledError):
        await first
    assert await second == ClientChannelResult.SUCCESS
    assert await service.ensure(_APP) == ClientChannelResult.SUCCESS
    client_channel.ask.assert_awaited_once()


@pytest.mark.asyncio
async def test_background_run_neither_asks_nor_leaves_an_outcome():
    client_channel = _client_channel(ClientChannelResult.SUCCESS)
    service = ResourceConsentService(client_channel)

    with background_execution():
        assert await service.ensure(_APP) == ClientChannelResult.NO_CHANNEL
    client_channel.ask.assert_not_called()

    assert await service.ensure(_APP) == ClientChannelResult.SUCCESS
    client_channel.ask.assert_awaited_once_with("resource/consent", {_APP: {"application": _APP}})
