import json

import httpx
import pytest
from aidial_client import AsyncDial, DialException

from quickapp.common.abstract.response_recovery import RecoveryDecision, ResponseRecovery
from quickapp.common.tool_timeout_utils import build_async_dial_timeout
from quickapp.dial_core_services.recovering_http_client import (
    RecoveringHttpClient,
    recovering_dial_http_client,
)

_URL = "http://core/v1/files/bucket/a.txt"
_REFUSAL = {"error": {"message": "Forbidden", "code": "some_code"}}


def _refusal(status: int = 403) -> httpx.Response:
    return httpx.Response(status, json=_REFUSAL)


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


class _Recovery(ResponseRecovery):
    """A handler that answers ``decision`` for its statuses and records what it saw."""

    statuses = frozenset({403})

    def __init__(self, decision: RecoveryDecision, statuses: frozenset[int] | None = None):
        self.__decision = decision
        if statuses is not None:
            self.statuses = statuses  # type: ignore[misc]
        self.seen: list[dict] = []

    async def recover(self, response: httpx.Response) -> RecoveryDecision:
        self.seen.append(response.json())
        return self.__decision


def _client(core: _Core, *recoveries: ResponseRecovery) -> RecoveringHttpClient:
    return RecoveringHttpClient(list(recoveries), transport=core)


@pytest.mark.asyncio
async def test_status_no_handler_declares_is_returned_untouched():
    core = _Core(_refusal(404))
    recovery = _Recovery(RecoveryDecision.REPEAT)

    response = await _client(core, recovery).get(_URL)

    assert response.status_code == 404
    assert recovery.seen == []
    assert len(core.requests) == 1


@pytest.mark.asyncio
async def test_success_is_returned_untouched():
    core = _Core(httpx.Response(200, content=b"data"))
    recovery = _Recovery(RecoveryDecision.REPEAT)

    response = await _client(core, recovery).get(_URL)

    assert response.content == b"data"
    assert recovery.seen == []
    assert len(core.requests) == 1


@pytest.mark.asyncio
async def test_all_not_mine_returns_the_original_with_its_body():
    core = _Core(_refusal())
    first, second = _Recovery(RecoveryDecision.NOT_MINE), _Recovery(RecoveryDecision.NOT_MINE)

    response = await _client(core, first, second).get(_URL)

    assert response.status_code == 403
    assert response.json() == _REFUSAL
    assert first.seen == second.seen == [_REFUSAL]
    assert len(core.requests) == 1


@pytest.mark.asyncio
async def test_first_decision_other_than_not_mine_wins():
    core = _Core(_refusal(), httpx.Response(200, content=b"data"))
    skipped = _Recovery(RecoveryDecision.NOT_MINE)
    winner = _Recovery(RecoveryDecision.REPEAT)
    never_asked = _Recovery(RecoveryDecision.GIVE_UP)

    response = await _client(core, skipped, winner, never_asked).get(_URL)

    assert response.status_code == 200
    assert skipped.seen == winner.seen == [_REFUSAL]
    assert never_asked.seen == []


@pytest.mark.asyncio
async def test_handler_is_asked_only_for_its_own_statuses():
    core = _Core(_refusal(401))
    for_403 = _Recovery(RecoveryDecision.REPEAT)
    for_401 = _Recovery(RecoveryDecision.GIVE_UP, statuses=frozenset({401}))

    response = await _client(core, for_403, for_401).get(_URL)

    assert response.status_code == 401
    assert for_403.seen == []
    assert for_401.seen == [_REFUSAL]


@pytest.mark.asyncio
async def test_repeat_sends_the_same_request_once():
    core = _Core(_refusal(), httpx.Response(200, content=b"data"))

    response = await _client(core, _Recovery(RecoveryDecision.REPEAT)).get(
        _URL, headers={"Api-Key": "per-request-key"}
    )

    assert response.status_code == 200
    assert response.content == b"data"
    assert len(core.requests) == 2
    assert [r.headers["Api-Key"] for r in core.requests] == ["per-request-key"] * 2
    assert core.requests[0].url == core.requests[1].url


@pytest.mark.asyncio
async def test_refused_repeat_goes_to_the_caller_without_a_second_repeat():
    core = _Core(_refusal(), _refusal())
    recovery = _Recovery(RecoveryDecision.REPEAT)

    response = await _client(core, recovery).get(_URL)

    assert response.status_code == 403
    assert len(core.requests) == 2
    assert len(recovery.seen) == 1


@pytest.mark.asyncio
async def test_give_up_returns_the_original_with_its_body():
    core = _Core(_refusal())

    response = await _client(core, _Recovery(RecoveryDecision.GIVE_UP)).get(_URL)

    assert response.status_code == 403
    assert response.json() == _REFUSAL
    assert len(core.requests) == 1


@pytest.mark.asyncio
async def test_streamed_request_is_repeated():
    core = _Core(_refusal(), httpx.Response(200, content=b"streamed"))

    async with _client(core, _Recovery(RecoveryDecision.REPEAT)).stream("GET", _URL) as response:
        assert response.status_code == 200
        assert await response.aread() == b"streamed"
    assert len(core.requests) == 2


@pytest.mark.asyncio
async def test_streamed_refusal_given_up_stays_readable():
    core = _Core(_refusal())

    async with _client(core, _Recovery(RecoveryDecision.GIVE_UP)).stream("GET", _URL) as response:
        assert response.status_code == 403
        assert json.loads(await response.aread()) == _REFUSAL


@pytest.mark.asyncio
async def test_multipart_upload_is_repeated_with_the_same_bytes():
    core = _Core(_refusal(), httpx.Response(200, json={"url": "files/bucket/a.txt"}))

    response = await _client(core, _Recovery(RecoveryDecision.REPEAT)).put(
        _URL, files={"attachment": ("a.txt", b"payload", "text/plain")}
    )

    assert response.status_code == 200
    assert len(core.bodies) == 2
    assert core.bodies[0] == core.bodies[1]
    assert b"payload" in core.bodies[1]


@pytest.mark.asyncio
async def test_body_that_cannot_be_repeated_keeps_the_refusal():
    core = _Core(_refusal(), httpx.Response(200))

    async def _once():
        yield b"chunk"

    response = await _client(core, _Recovery(RecoveryDecision.REPEAT)).put(_URL, content=_once())

    assert response.status_code == 403
    assert response.json() == _REFUSAL
    # The repeat was attempted but its body could not be sent again.
    assert core.bodies == [b"chunk"]


def test_dial_http_client_shares_the_tool_timeout():
    timeout = build_async_dial_timeout(42.0)
    http_client = recovering_dial_http_client(
        base_url="http://core",
        api_key="key",
        bearer_token=None,
        timeout=timeout,
        recoveries=[_Recovery(RecoveryDecision.REPEAT)],
        transport=None,
    )

    dial = AsyncDial(
        base_url="http://core", api_key="key", timeout=timeout, http_client=http_client
    )

    internal = dial._http_client.internal_http_client
    assert isinstance(internal, RecoveringHttpClient)
    assert internal.timeout == timeout
    assert dial._http_client._timeout == timeout


@pytest.mark.asyncio
async def test_dial_http_client_sends_through_the_given_transport():
    core = _Core(httpx.Response(200, json={}))
    timeout = build_async_dial_timeout(10.0)
    http_client = recovering_dial_http_client(
        base_url="http://core",
        api_key="key",
        bearer_token=None,
        timeout=timeout,
        recoveries=[],
        transport=core,
    )

    response = await http_client.internal_http_client.get(_URL)

    assert response.status_code == 200
    assert [str(r.url) for r in core.requests] == [_URL]


@pytest.mark.asyncio
async def test_given_up_refusal_reaches_aidial_client_as_a_dial_exception_with_the_code():
    """End to end through ``AsyncDial``: the caller's 403 handling sees Core's code."""
    core = _Core(_refusal())
    timeout = build_async_dial_timeout(10.0)
    http_client = recovering_dial_http_client(
        base_url="http://core",
        api_key="key",
        bearer_token=None,
        timeout=timeout,
        recoveries=[],
        transport=None,
    )
    # Swap in the same client class bound to a test transport.
    http_client._internal_http_client = _client(core, _Recovery(RecoveryDecision.GIVE_UP))
    dial = AsyncDial(
        base_url="http://core", api_key="key", timeout=timeout, http_client=http_client
    )

    with pytest.raises(DialException) as excinfo:
        await dial.files.download("files/bucket/a.txt")

    assert excinfo.value.status_code == 403
    assert excinfo.value.code == "some_code"
