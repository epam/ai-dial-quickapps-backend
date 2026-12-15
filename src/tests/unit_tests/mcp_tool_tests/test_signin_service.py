from unittest.mock import AsyncMock, MagicMock

import pytest

from quickapp.dial_core_services.client_channel_result import ClientChannelResult
from quickapp.dial_core_services.client_channel_service import ClientChannelService
from quickapp.mcp_tooling._signin_service import _SigninService


def _client_channel() -> MagicMock:
    client_channel = MagicMock(spec=ClientChannelService)
    client_channel.ask = AsyncMock(
        side_effect=lambda _method, params_by_key: {
            key: ClientChannelResult.SUCCESS for key in params_by_key
        }
    )
    client_channel.ask_one = AsyncMock(return_value=ClientChannelResult.DENIED)
    return client_channel


@pytest.mark.asyncio
async def test_signin_batch_asks_toolset_signin_per_toolset():
    client_channel = _client_channel()

    results = await _SigninService(client_channel).request_signin_batch(
        ["toolsets/public/a", "toolsets/public/b"]
    )

    client_channel.ask.assert_awaited_once_with(
        "toolset/signin",
        {
            "toolsets/public/a": {"toolsetId": "toolsets/public/a"},
            "toolsets/public/b": {"toolsetId": "toolsets/public/b"},
        },
    )
    assert results == {
        "toolsets/public/a": ClientChannelResult.SUCCESS,
        "toolsets/public/b": ClientChannelResult.SUCCESS,
    }


@pytest.mark.asyncio
async def test_signin_returns_the_single_toolset_outcome():
    client_channel = _client_channel()

    result = await _SigninService(client_channel).request_signin("toolsets/public/a")

    client_channel.ask.assert_awaited_once_with(
        "toolset/signin", {"toolsets/public/a": {"toolsetId": "toolsets/public/a"}}
    )
    assert result == ClientChannelResult.SUCCESS


@pytest.mark.asyncio
async def test_external_service_signin_asks_with_the_url():
    url = "applications/my-app/external_services/salesforce"
    client_channel = _client_channel()

    result = await _SigninService(client_channel).request_external_service_signin(url)

    client_channel.ask_one.assert_awaited_once_with("external-service/signin", url, {"url": url})
    assert result == ClientChannelResult.DENIED
