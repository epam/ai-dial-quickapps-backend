import itertools
import json
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from pydantic import SecretStr

from quickapp.common.background_execution import background_execution
from quickapp.common.dial_settings import DialSettings
from quickapp.dial_core_services._client_channel_settings import ClientChannelSettings
from quickapp.dial_core_services.client_channel_result import ClientChannelResult
from quickapp.dial_core_services.client_channel_service import ClientChannelService


@pytest.fixture(autouse=True)
def _sequential_rpc_ids():
    """Make generated RPC ids predictable ("1", "2", ...) so canned responses can echo them."""
    with patch(
        "quickapp.dial_core_services.client_channel_service.uuid4",
        side_effect=itertools.count(1),
    ):
        yield


def _make_service(
    client_channel_id: str | None = "test-channel",
    timeout: float = 120.0,
) -> ClientChannelService:
    return ClientChannelService(
        api_key=SecretStr("test-key"),
        dial_settings=DialSettings(url="http://dial-core", api_version="2025-01-01-preview"),
        client_channel_id=client_channel_id,
        settings=ClientChannelSettings(client_channel_timeout_seconds=timeout),
    )


class _FakeSSEEvent:
    def __init__(self, data: str | None = None):
        self.data = data


class _FakeEventSource:
    """Simulates an httpx-sse event source context manager."""

    def __init__(self, events: list[_FakeSSEEvent], status_code: int = 200):
        self.events = events
        self.response = MagicMock()
        self.response.status_code = status_code
        if status_code >= 400:
            self.response.raise_for_status.side_effect = httpx.HTTPStatusError(
                "error", request=MagicMock(), response=self.response
            )
        else:
            self.response.raise_for_status = MagicMock()

    async def aiter_sse(self):
        for event in self.events:
            yield event

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        pass


def _patch_sse(event_source: _FakeEventSource):
    """Patch aconnect_sse to return a fake event source."""
    mock_client = AsyncMock()
    mock_client.__aenter__ = AsyncMock(return_value=mock_client)
    mock_client.__aexit__ = AsyncMock(return_value=None)

    return patch(
        "quickapp.dial_core_services.client_channel_service.aconnect_sse",
        return_value=event_source,
    ), patch(
        "quickapp.dial_core_services.client_channel_service.httpx.AsyncClient",
        return_value=mock_client,
    )


@pytest.mark.asyncio
async def test_no_channel_returns_no_channel():
    service = _make_service(client_channel_id=None)
    result = await service.request_signin_batch(["toolset/a", "toolset/b"])
    assert result == {
        "toolset/a": ClientChannelResult.NO_CHANNEL,
        "toolset/b": ClientChannelResult.NO_CHANNEL,
    }


@pytest.mark.asyncio
async def test_single_success():
    data = json.dumps([{"jsonrpc": "2.0", "result": "success", "id": "1"}])
    event_source = _FakeEventSource([_FakeSSEEvent(data)])
    service = _make_service()

    sse_patch, client_patch = _patch_sse(event_source)
    with sse_patch, client_patch:
        result = await service.request_signin_batch(["toolset/a"])

    assert result == {"toolset/a": ClientChannelResult.SUCCESS}


@pytest.mark.asyncio
async def test_batch_mixed_results():
    data = json.dumps(
        [
            {"jsonrpc": "2.0", "result": "success", "id": "1"},
            {"jsonrpc": "2.0", "result": "denied", "id": "2"},
        ]
    )
    event_source = _FakeEventSource([_FakeSSEEvent(data)])
    service = _make_service()

    sse_patch, client_patch = _patch_sse(event_source)
    with sse_patch, client_patch:
        result = await service.request_signin_batch(["toolset/a", "toolset/b"])

    assert result == {
        "toolset/a": ClientChannelResult.SUCCESS,
        "toolset/b": ClientChannelResult.DENIED,
    }


@pytest.mark.asyncio
async def test_batch_maps_responses_by_id_regardless_of_order():
    data = json.dumps(
        [
            {"jsonrpc": "2.0", "result": "denied", "id": "2"},
            {"jsonrpc": "2.0", "result": "success", "id": "1"},
        ]
    )
    event_source = _FakeEventSource([_FakeSSEEvent(data)])
    service = _make_service()

    sse_patch, client_patch = _patch_sse(event_source)
    with sse_patch, client_patch:
        result = await service.request_signin_batch(["toolset/a", "toolset/b"])

    assert result == {
        "toolset/a": ClientChannelResult.SUCCESS,
        "toolset/b": ClientChannelResult.DENIED,
    }


@pytest.mark.asyncio
async def test_jsonrpc_error_object():
    data = json.dumps(
        [
            {"jsonrpc": "2.0", "error": {"code": -32600, "message": "Invalid"}, "id": "1"},
        ]
    )
    event_source = _FakeEventSource([_FakeSSEEvent(data)])
    service = _make_service()

    sse_patch, client_patch = _patch_sse(event_source)
    with sse_patch, client_patch:
        result = await service.request_signin_batch(["toolset/a"])

    assert result == {"toolset/a": ClientChannelResult.ERROR}


@pytest.mark.asyncio
async def test_missing_entry_returns_error():
    """If DIAL Core response is missing an entry for a requested toolset, it maps to ERROR."""
    data = json.dumps([{"jsonrpc": "2.0", "result": "success", "id": "1"}])
    event_source = _FakeEventSource([_FakeSSEEvent(data)])
    service = _make_service()

    sse_patch, client_patch = _patch_sse(event_source)
    with sse_patch, client_patch:
        result = await service.request_signin_batch(["toolset/a", "toolset/b"])

    assert result["toolset/a"] == ClientChannelResult.SUCCESS
    assert result["toolset/b"] == ClientChannelResult.ERROR


@pytest.mark.asyncio
async def test_malformed_json_returns_error():
    event_source = _FakeEventSource([_FakeSSEEvent("not json")])
    service = _make_service()

    sse_patch, client_patch = _patch_sse(event_source)
    with sse_patch, client_patch:
        result = await service.request_signin_batch(["toolset/a"])

    assert result == {"toolset/a": ClientChannelResult.ERROR}


@pytest.mark.asyncio
async def test_http_error_returns_error():
    event_source = _FakeEventSource([], status_code=404)
    service = _make_service()

    sse_patch, client_patch = _patch_sse(event_source)
    with sse_patch, client_patch:
        result = await service.request_signin_batch(["toolset/a"])

    assert result == {"toolset/a": ClientChannelResult.ERROR}


@pytest.mark.asyncio
async def test_timeout_returns_timeout():
    service = _make_service(timeout=0.01)

    async def slow_interact(*args, **kwargs):
        import asyncio

        await asyncio.sleep(10)

    with patch.object(service, "_do_interact", side_effect=slow_interact):
        result = await service.request_signin_batch(["toolset/a"])

    assert result == {"toolset/a": ClientChannelResult.TIMEOUT}


@pytest.mark.asyncio
async def test_empty_stream_returns_error():
    """Stream ends without any data events."""
    event_source = _FakeEventSource([])
    service = _make_service()

    sse_patch, client_patch = _patch_sse(event_source)
    with sse_patch, client_patch:
        result = await service.request_signin_batch(["toolset/a"])

    assert result == {"toolset/a": ClientChannelResult.ERROR}


@pytest.mark.asyncio
async def test_request_signin_convenience():
    """request_signin() delegates to request_signin_batch() and returns scalar."""
    service = _make_service()
    mock_result = {"toolset/a": ClientChannelResult.SUCCESS}
    with patch.object(service, "request_signin_batch", return_value=mock_result) as mock_batch:
        result = await service.request_signin("toolset/a")

    assert result == ClientChannelResult.SUCCESS
    mock_batch.assert_awaited_once_with(["toolset/a"])


@pytest.mark.asyncio
async def test_single_result_not_list():
    """DIAL Core returns a single RPC response object (not a list)."""
    data = json.dumps({"jsonrpc": "2.0", "result": "success", "id": "1"})
    event_source = _FakeEventSource([_FakeSSEEvent(data)])
    service = _make_service()

    sse_patch, client_patch = _patch_sse(event_source)
    with sse_patch, client_patch:
        result = await service.request_signin_batch(["toolset/a"])

    assert result == {"toolset/a": ClientChannelResult.SUCCESS}


@pytest.mark.asyncio
async def test_external_service_signin_no_channel_returns_no_channel():
    service = _make_service(client_channel_id=None)
    result = await service.request_external_service_signin(
        "applications/my-app/external_services/x"
    )
    assert result == ClientChannelResult.NO_CHANNEL


@pytest.mark.asyncio
async def test_external_service_signin_success():
    url = "applications/my-app/external_services/salesforce"
    data = json.dumps([{"jsonrpc": "2.0", "result": "success", "id": "1"}])
    event_source = _FakeEventSource([_FakeSSEEvent(data)])
    service = _make_service()

    sse_patch, client_patch = _patch_sse(event_source)
    with sse_patch, client_patch:
        result = await service.request_external_service_signin(url)

    assert result == ClientChannelResult.SUCCESS


@pytest.mark.asyncio
async def test_external_service_signin_sends_expected_rpc_body():
    url = "applications/my-app/external_services/salesforce"
    data = json.dumps([{"jsonrpc": "2.0", "result": "success", "id": "1"}])
    event_source = _FakeEventSource([_FakeSSEEvent(data)])
    service = _make_service()

    sse_patch, client_patch = _patch_sse(event_source)
    with sse_patch as mock_sse, client_patch:
        await service.request_external_service_signin(url)

    _, kwargs = mock_sse.call_args
    assert kwargs["json"] == [
        {
            "jsonrpc": "2.0",
            "method": "external-service/signin",
            "params": {"url": url},
            "id": "1",
        }
    ]


@pytest.mark.asyncio
async def test_external_service_signin_denied():
    url = "applications/my-app/external_services/salesforce"
    data = json.dumps([{"jsonrpc": "2.0", "result": "denied", "id": "1"}])
    event_source = _FakeEventSource([_FakeSSEEvent(data)])
    service = _make_service()

    sse_patch, client_patch = _patch_sse(event_source)
    with sse_patch, client_patch:
        result = await service.request_external_service_signin(url)

    assert result == ClientChannelResult.DENIED


@pytest.mark.asyncio
async def test_external_service_signin_timeout():
    service = _make_service(timeout=0.01)

    async def slow_interact(*args, **kwargs):
        import asyncio

        await asyncio.sleep(10)

    with patch.object(service, "_do_interact", side_effect=slow_interact):
        result = await service.request_external_service_signin("applications/my-app/x")

    assert result == ClientChannelResult.TIMEOUT


@pytest.mark.asyncio
async def test_external_service_signin_http_error_returns_error():
    event_source = _FakeEventSource([], status_code=404)
    service = _make_service()

    sse_patch, client_patch = _patch_sse(event_source)
    with sse_patch, client_patch:
        result = await service.request_external_service_signin("applications/my-app/x")

    assert result == ClientChannelResult.ERROR


@pytest.mark.asyncio
async def test_background_execution_never_asks_the_user_even_with_a_channel():
    service = _make_service(client_channel_id="test-channel")
    sse_patch, client_patch = _patch_sse(_FakeEventSource([]))

    with sse_patch as sse, client_patch, background_execution():
        batch = await service.request_signin_batch(["toolset/a"])
        external = await service.request_external_service_signin("applications/a/external/x")
        consent = await service.request_resource_consent("applications/bucket/app")

    assert batch == {"toolset/a": ClientChannelResult.NO_CHANNEL}
    assert external == ClientChannelResult.NO_CHANNEL
    assert consent == ClientChannelResult.NO_CHANNEL
    sse.assert_not_called()


_APP = "applications/bucket/app"


@pytest.mark.asyncio
async def test_resource_consent_no_channel_returns_no_channel():
    service = _make_service(client_channel_id=None)
    sse_patch, client_patch = _patch_sse(_FakeEventSource([]))

    with sse_patch as sse, client_patch:
        result = await service.request_resource_consent(_APP)

    assert result == ClientChannelResult.NO_CHANNEL
    sse.assert_not_called()


@pytest.mark.asyncio
async def test_resource_consent_sends_expected_rpc_body():
    data = json.dumps([{"jsonrpc": "2.0", "result": "success", "id": "1"}])
    service = _make_service()

    sse_patch, client_patch = _patch_sse(_FakeEventSource([_FakeSSEEvent(data)]))
    with sse_patch as mock_sse, client_patch:
        await service.request_resource_consent(_APP)

    _, kwargs = mock_sse.call_args
    assert kwargs["json"] == [
        {
            "jsonrpc": "2.0",
            "method": "resource/consent",
            "params": {"application": _APP},
            "id": "1",
        }
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "entry, expected",
    [
        ({"result": "success"}, ClientChannelResult.SUCCESS),
        ({"result": "denied"}, ClientChannelResult.DENIED),
        ({"error": {"code": -32601, "message": "Unknown method"}}, ClientChannelResult.ERROR),
    ],
)
async def test_resource_consent_maps_the_answer(entry, expected):
    data = json.dumps([{"jsonrpc": "2.0", "id": "1", **entry}])
    service = _make_service()

    sse_patch, client_patch = _patch_sse(_FakeEventSource([_FakeSSEEvent(data)]))
    with sse_patch, client_patch:
        result = await service.request_resource_consent(_APP)

    assert result == expected


@pytest.mark.asyncio
async def test_resource_consent_timeout():
    service = _make_service(timeout=0.01)

    async def slow_interact(*args, **kwargs):
        import asyncio

        await asyncio.sleep(10)

    with patch.object(service, "_do_interact", side_effect=slow_interact):
        result = await service.request_resource_consent(_APP)

    assert result == ClientChannelResult.TIMEOUT


@pytest.mark.asyncio
async def test_sequential_calls_use_new_ids():
    service = _make_service()
    sent_ids: list[str] = []

    def _connect(_client, _method, _path, **kwargs):
        sent_ids.extend(entry["id"] for entry in kwargs["json"])
        return _FakeEventSource([])

    with (
        patch(
            "quickapp.dial_core_services.client_channel_service.aconnect_sse",
            side_effect=_connect,
        ),
        patch("quickapp.dial_core_services.client_channel_service.httpx.AsyncClient"),
    ):
        await service.request_external_service_signin("external_services/a")
        await service.request_external_service_signin("external_services/b")
        await service.request_signin_batch(["toolset/a"])

    assert len(set(sent_ids)) == 3, f"RPC ids repeat across calls: {sent_ids}"
