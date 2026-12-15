import json
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest
from aidial_client import AsyncDial, DialException

from quickapp.common.tool_timeout_utils import build_async_dial_timeout
from quickapp.dial_core_services.client_channel_result import ClientChannelResult
from quickapp.dial_core_services.consent_aware_http_client import (
    ConsentAwareHttpClient,
    consent_aware_dial_http_client,
)
from quickapp.dial_core_services.resource_consent_service import ResourceConsentService

_APP = "applications/bucket/app"
_URL = "http://core/v1/files/bucket/a.txt"


def _consent_refusal(application: str = _APP) -> httpx.Response:
    return httpx.Response(
        403,
        json={
            "error": {
                "message": "Consent required",
                "code": "resource_consent_required",
                "applications": [application],
            }
        },
    )


def _plain_refusal() -> httpx.Response:
    return httpx.Response(403, json={"error": {"message": "Forbidden"}})


class _Core(httpx.AsyncBaseTransport):
    """A transport answering the queued responses in order and recording the requests.

    Not ``httpx.MockTransport``: that one calls ``request.aread()``, which caches a one-shot
    body and hides whether the request could really be sent twice.
    """

    def __init__(self, *responses: httpx.Response):
        self.__responses = list(responses)
        self.requests: list[httpx.Request] = []
        self.bodies: list[bytes] = []

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        assert isinstance(request.stream, httpx.AsyncByteStream)
        self.bodies.append(b"".join([chunk async for chunk in request.stream]))
        return self.__responses.pop(0)


def _consent(result: ClientChannelResult) -> MagicMock:
    consent = MagicMock(spec=ResourceConsentService)
    consent.ensure = AsyncMock(return_value=result)
    return consent


def _client(core: _Core, consent: MagicMock) -> ConsentAwareHttpClient:
    return ConsentAwareHttpClient(consent, transport=core)


@pytest.mark.asyncio
async def test_non_403_is_returned_untouched():
    core = _Core(httpx.Response(200, content=b"data"))
    consent = _consent(ClientChannelResult.SUCCESS)

    response = await _client(core, consent).get(_URL)

    assert response.status_code == 200
    assert response.content == b"data"
    consent.ensure.assert_not_called()


@pytest.mark.asyncio
async def test_plain_403_is_not_asked():
    core = _Core(_plain_refusal())
    consent = _consent(ClientChannelResult.SUCCESS)

    response = await _client(core, consent).get(_URL)

    assert response.status_code == 403
    assert response.json() == {"error": {"message": "Forbidden"}}
    consent.ensure.assert_not_called()
    assert len(core.requests) == 1


@pytest.mark.asyncio
async def test_success_repeats_the_same_request_once():
    core = _Core(_consent_refusal(), httpx.Response(200, content=b"data"))
    consent = _consent(ClientChannelResult.SUCCESS)

    response = await _client(core, consent).get(_URL, headers={"Api-Key": "per-request-key"})

    assert response.status_code == 200
    assert response.content == b"data"
    consent.ensure.assert_awaited_once_with(_APP)
    assert len(core.requests) == 2
    assert [r.headers["Api-Key"] for r in core.requests] == ["per-request-key"] * 2
    assert core.requests[0].url == core.requests[1].url


@pytest.mark.asyncio
async def test_refused_repeat_goes_to_the_caller_without_a_second_question():
    other = "applications/bucket/other"
    core = _Core(_consent_refusal(), _consent_refusal(other))
    consent = _consent(ClientChannelResult.SUCCESS)

    response = await _client(core, consent).get(_URL)

    assert response.status_code == 403
    assert response.json()["error"]["applications"] == [other]
    consent.ensure.assert_awaited_once_with(_APP)
    assert len(core.requests) == 2


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "result",
    [
        ClientChannelResult.DENIED,
        ClientChannelResult.TIMEOUT,
        ClientChannelResult.ERROR,
        ClientChannelResult.NO_CHANNEL,
    ],
)
async def test_other_outcomes_return_the_first_refusal_with_its_body(result):
    core = _Core(_consent_refusal())
    consent = _consent(result)

    response = await _client(core, consent).get(_URL)

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "resource_consent_required"
    assert len(core.requests) == 1


@pytest.mark.asyncio
async def test_streamed_request_is_repeated():
    core = _Core(_consent_refusal(), httpx.Response(200, content=b"streamed"))
    consent = _consent(ClientChannelResult.SUCCESS)

    async with _client(core, consent).stream("GET", _URL) as response:
        assert response.status_code == 200
        assert await response.aread() == b"streamed"
    assert len(core.requests) == 2


@pytest.mark.asyncio
async def test_streamed_declined_refusal_stays_readable():
    core = _Core(_consent_refusal())
    consent = _consent(ClientChannelResult.DENIED)

    async with _client(core, consent).stream("GET", _URL) as response:
        assert response.status_code == 403
        assert json.loads(await response.aread())["error"]["code"] == "resource_consent_required"


@pytest.mark.asyncio
async def test_multipart_upload_is_repeated_with_the_same_bytes():
    core = _Core(_consent_refusal(), httpx.Response(200, json={"url": "files/bucket/a.txt"}))
    consent = _consent(ClientChannelResult.SUCCESS)

    response = await _client(core, consent).put(
        _URL, files={"attachment": ("a.txt", b"payload", "text/plain")}
    )

    assert response.status_code == 200
    assert len(core.bodies) == 2
    assert core.bodies[0] == core.bodies[1]
    assert b"payload" in core.bodies[1]


@pytest.mark.asyncio
async def test_body_that_cannot_be_repeated_keeps_the_refusal():
    core = _Core(_consent_refusal(), httpx.Response(200))
    consent = _consent(ClientChannelResult.SUCCESS)

    async def _once():
        yield b"chunk"

    response = await _client(core, consent).put(_URL, content=_once())

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "resource_consent_required"
    # The repeat was attempted but its body could not be sent again.
    assert core.bodies == [b"chunk"]


def test_dial_http_client_shares_the_tool_timeout():
    timeout = build_async_dial_timeout(42.0)
    http_client = consent_aware_dial_http_client(
        base_url="http://core",
        api_key="key",
        bearer_token=None,
        timeout=timeout,
        consent=_consent(ClientChannelResult.SUCCESS),
    )

    dial = AsyncDial(
        base_url="http://core", api_key="key", timeout=timeout, http_client=http_client
    )

    internal = dial._http_client.internal_http_client
    assert isinstance(internal, ConsentAwareHttpClient)
    assert internal.timeout == timeout
    assert dial._http_client._timeout == timeout


@pytest.mark.asyncio
async def test_declined_consent_reaches_aidial_client_as_a_dial_exception_with_the_code():
    """End to end through ``AsyncDial``: the caller's 403 handling sees Core's code."""
    core = _Core(_consent_refusal())
    timeout = build_async_dial_timeout(10.0)
    http_client = consent_aware_dial_http_client(
        base_url="http://core",
        api_key="key",
        bearer_token=None,
        timeout=timeout,
        consent=_consent(ClientChannelResult.DENIED),
    )
    # Swap in the same client class bound to a mock transport.
    http_client._internal_http_client = _client(core, _consent(ClientChannelResult.DENIED))
    dial = AsyncDial(
        base_url="http://core", api_key="key", timeout=timeout, http_client=http_client
    )

    with pytest.raises(DialException) as excinfo:
        await dial.files.download("files/bucket/a.txt")

    assert excinfo.value.status_code == 403
    assert excinfo.value.code == "resource_consent_required"
