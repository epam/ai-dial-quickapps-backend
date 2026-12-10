import asyncio
import gc
from collections.abc import Coroutine
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest

from quickapp.common.request_async_close_registry import RequestAsyncCloseRegistry
from quickapp.shared.config_resolvers.file_loading_size_limit_resolver import (
    FileLoadingSizeLimitResolver,
)
from quickapp.shared.external_fetch._external_fetch_settings import ExternalFetchSettings
from quickapp.shared.external_fetch.external_url_fetch_policy_resolver import (
    ExternalUrlFetchPolicyResolver,
)
from quickapp.shared.external_fetch.external_url_fetcher import (
    ExternalFetchDisabledError,
    ExternalFetchError,
    ExternalUrlFetcher,
    FetchedBytes,
    _derive_filename,
    _placeholder_filename,
    _sanitize_external_filename,
    _SsrfGuardTransport,
)
from quickapp.shared.external_fetch.web_content_fetcher import WebContentFetcher
from tests.unit_tests.common.common import noop_timeout_resolver


def _settings(allow_redirects: int = 5, connect: float = 5.0) -> MagicMock:
    s = MagicMock(spec=ExternalFetchSettings)
    s.max_redirects = allow_redirects
    s.connect_timeout_seconds = connect
    s.user_agent = "test-agent/1.0"
    return s


def _policy(reason: str = "allowed", host_reason: str = "allowed") -> MagicMock:
    p = MagicMock(spec=ExternalUrlFetchPolicyResolver)
    p.resolve_reason.return_value = reason
    p.resolve_host.return_value = host_reason
    return p


def _size(limit: int = 1024) -> MagicMock:
    r = MagicMock(spec=FileLoadingSizeLimitResolver)
    r.resolve.return_value = limit
    return r


def _fetcher(
    settings: MagicMock | None = None,
    policy: MagicMock | None = None,
    size: MagicMock | None = None,
    close_registry: RequestAsyncCloseRegistry | None = None,
) -> ExternalUrlFetcher:
    return ExternalUrlFetcher(
        settings or _settings(),
        policy or _policy(),
        size or _size(),
        noop_timeout_resolver(),
        close_registry or RequestAsyncCloseRegistry(),
    )


_RESOLVE_PATH = "quickapp.shared.external_fetch.external_url_fetcher._resolve_addresses"


def _patch_resolve(addresses: list[str]) -> AsyncMock:
    return AsyncMock(return_value=addresses)


@pytest.mark.asyncio
async def test_admin_disabled_raises_disabled_error_before_dns():
    policy = _policy(reason="admin")
    fetcher = _fetcher(policy=policy)
    resolve_mock = _patch_resolve([])
    with patch(_RESOLVE_PATH, new=resolve_mock):
        with pytest.raises(ExternalFetchDisabledError) as excinfo:
            await fetcher.fetch("https://example.com/x")
    assert excinfo.value.reason == "admin"
    resolve_mock.assert_not_awaited()


@pytest.mark.asyncio
async def test_builder_disabled_raises_disabled_error_with_builder_reason():
    policy = _policy(reason="builder")
    fetcher = _fetcher(policy=policy)
    with pytest.raises(ExternalFetchDisabledError) as excinfo:
        await fetcher.fetch("https://example.com/x")
    assert excinfo.value.reason == "builder"


@pytest.mark.asyncio
async def test_admin_allowlist_denial_raises_before_dns():
    policy = _policy(host_reason="admin_allowlist")
    fetcher = _fetcher(policy=policy)
    resolve_mock = _patch_resolve([])
    with patch(_RESOLVE_PATH, new=resolve_mock):
        with pytest.raises(ExternalFetchDisabledError) as excinfo:
            await fetcher.fetch("https://evil.com/x")
    assert excinfo.value.reason == "admin_allowlist"
    resolve_mock.assert_not_awaited()


@pytest.mark.asyncio
async def test_builder_allowlist_denial_raises_with_builder_allowlist_reason():
    policy = _policy(host_reason="builder_allowlist")
    fetcher = _fetcher(policy=policy)
    with pytest.raises(ExternalFetchDisabledError) as excinfo:
        await fetcher.fetch("https://evil.com/x")
    assert excinfo.value.reason == "builder_allowlist"


@pytest.mark.asyncio
async def test_transport_redirect_hop_runs_host_check():
    policy = _policy(host_reason="admin_allowlist")
    transport = _SsrfGuardTransport(policy=policy)
    request = httpx.Request("GET", "https://evil.com/redirect-target")
    with pytest.raises(ExternalFetchDisabledError) as excinfo:
        await transport.handle_async_request(request)
    assert excinfo.value.reason == "admin_allowlist"
    policy.resolve_host.assert_called_once_with("evil.com")


@pytest.mark.asyncio
async def test_no_dial_credentials_leak_to_external_host():
    captured: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        return httpx.Response(200, content=b"ok", headers={"content-type": "text/plain"})

    mock_transport = httpx.MockTransport(handler)
    with patch(
        "quickapp.shared.external_fetch.external_url_fetcher._SsrfGuardTransport",
        return_value=mock_transport,
    ):
        await _fetcher(size=_size(1024)).fetch("https://example.com/file")

    assert len(captured) == 1
    sent_headers = {h.lower() for h in captured[0].headers.keys()}
    forbidden = {"authorization", "api-key", "x-forwarded-for", "x-real-ip"}
    leaked = forbidden & sent_headers
    assert not leaked, f"forbidden headers reached external host: {leaked}"


@pytest.mark.asyncio
async def test_configured_user_agent_is_sent():
    captured: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        return httpx.Response(200, content=b"ok", headers={"content-type": "text/plain"})

    mock_transport = httpx.MockTransport(handler)
    with patch(
        "quickapp.shared.external_fetch.external_url_fetcher._SsrfGuardTransport",
        return_value=mock_transport,
    ):
        await _fetcher(size=_size(1024)).fetch("https://example.com/file")

    assert len(captured) == 1
    assert captured[0].headers["user-agent"] == "test-agent/1.0"


@pytest.mark.asyncio
async def test_happy_path_returns_fetched_bytes():
    fetcher = _fetcher(size=_size(1024))

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            content=b"hello",
            headers={
                "content-type": "text/plain",
                "content-disposition": 'attachment; filename="hi.txt"',
            },
        )

    mock_transport = httpx.MockTransport(handler)
    with patch(
        "quickapp.shared.external_fetch.external_url_fetcher._SsrfGuardTransport",
        return_value=mock_transport,
    ):
        with patch(_RESOLVE_PATH, new=_patch_resolve(["8.8.8.8"])):
            result = await fetcher.fetch("https://example.com/file")

    assert isinstance(result, FetchedBytes)
    assert result.data == b"hello"
    assert result.content_type == "text/plain"
    assert result.filename == "hi.txt"


@pytest.mark.asyncio
async def test_size_limit_via_content_length_header():
    fetcher = _fetcher(size=_size(10))

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            content=b"oversize body content",
            headers={"content-length": "100"},
        )

    mock_transport = httpx.MockTransport(handler)
    with patch(
        "quickapp.shared.external_fetch.external_url_fetcher._SsrfGuardTransport",
        return_value=mock_transport,
    ):
        with pytest.raises(ExternalFetchError) as excinfo:
            await fetcher.fetch("https://example.com/big")

    assert excinfo.value.reason == "size_limit"


@pytest.mark.asyncio
async def test_size_limit_via_streaming_when_no_content_length():
    fetcher = _fetcher(size=_size(5))

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"oversize-mid-stream")

    mock_transport = httpx.MockTransport(handler)
    with patch(
        "quickapp.shared.external_fetch.external_url_fetcher._SsrfGuardTransport",
        return_value=mock_transport,
    ):
        with pytest.raises(ExternalFetchError) as excinfo:
            await fetcher.fetch("https://example.com/x")

    assert excinfo.value.reason == "size_limit"


@pytest.mark.asyncio
async def test_ssrf_block_when_host_resolves_to_loopback():
    transport = _SsrfGuardTransport()
    request = httpx.Request("GET", "https://internal.example/x")
    with patch(_RESOLVE_PATH, new=_patch_resolve(["127.0.0.1"])):
        with pytest.raises(ExternalFetchError) as excinfo:
            await transport.handle_async_request(request)
    assert excinfo.value.reason == "ssrf_block"


@pytest.mark.asyncio
async def test_ssrf_block_dns_rebinding_mixed_addresses():
    transport = _SsrfGuardTransport()
    request = httpx.Request("GET", "https://example.com/x")
    with patch(_RESOLVE_PATH, new=_patch_resolve(["8.8.8.8", "127.0.0.1"])):
        with pytest.raises(ExternalFetchError) as excinfo:
            await transport.handle_async_request(request)
    assert excinfo.value.reason == "ssrf_block"


@pytest.mark.asyncio
async def test_unresolvable_host_treated_as_ssrf_block():
    transport = _SsrfGuardTransport()
    request = httpx.Request("GET", "https://nope.invalid/x")
    with patch(_RESOLVE_PATH, new=_patch_resolve([])):
        with pytest.raises(ExternalFetchError) as excinfo:
            await transport.handle_async_request(request)
    assert excinfo.value.reason == "ssrf_block"


@pytest.mark.parametrize(
    "addr",
    [
        "0.0.0.0",
        "100.64.0.1",
        "192.0.2.1",
        "198.51.100.1",
        "203.0.113.1",
        "224.0.0.1",
        "fc00::1",
        "ff02::1",
        "::ffff:127.0.0.1",
        "::ffff:10.0.0.1",
    ],
)
@pytest.mark.asyncio
async def test_ssrf_block_for_extended_ranges(addr: str):
    transport = _SsrfGuardTransport()
    request = httpx.Request("GET", "https://anywhere.example/x")
    with patch(_RESOLVE_PATH, new=_patch_resolve([addr])):
        with pytest.raises(ExternalFetchError) as excinfo:
            await transport.handle_async_request(request)
    assert excinfo.value.reason == "ssrf_block"


@pytest.mark.asyncio
async def test_ssrf_block_when_address_unparseable():
    transport = _SsrfGuardTransport()
    request = httpx.Request("GET", "https://anywhere.example/x")
    with patch(_RESOLVE_PATH, new=_patch_resolve(["not-an-ip"])):
        with pytest.raises(ExternalFetchError) as excinfo:
            await transport.handle_async_request(request)
    assert excinfo.value.reason == "ssrf_block"


@pytest.mark.asyncio
async def test_redirect_cap_raises_redirect_cap_error():
    fetcher = _fetcher(settings=_settings(allow_redirects=1))

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"location": "https://example.com/next"})

    mock_transport = httpx.MockTransport(handler)
    with patch(
        "quickapp.shared.external_fetch.external_url_fetcher._SsrfGuardTransport",
        return_value=mock_transport,
    ):
        with pytest.raises(ExternalFetchError) as excinfo:
            await fetcher.fetch("https://example.com/start")

    assert excinfo.value.reason == "redirect_cap"


@pytest.mark.asyncio
async def test_timeout_raises_timeout_error():
    fetcher = _fetcher()

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.TimeoutException("slow")

    mock_transport = httpx.MockTransport(handler)
    with patch(
        "quickapp.shared.external_fetch.external_url_fetcher._SsrfGuardTransport",
        return_value=mock_transport,
    ):
        with pytest.raises(ExternalFetchError) as excinfo:
            await fetcher.fetch("https://example.com/slow")

    assert excinfo.value.reason == "timeout"


@pytest.mark.asyncio
async def test_transport_error_maps_to_transport_reason():
    fetcher = _fetcher()

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("conn refused")

    mock_transport = httpx.MockTransport(handler)
    with patch(
        "quickapp.shared.external_fetch.external_url_fetcher._SsrfGuardTransport",
        return_value=mock_transport,
    ):
        with pytest.raises(ExternalFetchError) as excinfo:
            await fetcher.fetch("https://example.com/x")

    assert excinfo.value.reason == "transport"


_TRANSPORT_PATH = "quickapp.shared.external_fetch.external_url_fetcher._SsrfGuardTransport"
_CACHE_URL = "https://example.com/file.txt"


def _cache_response() -> httpx.Response:
    return httpx.Response(
        200,
        content=b"shared bytes",
        headers={
            "content-type": "text/plain",
            "content-disposition": 'attachment; filename="shared.txt"',
        },
    )


@pytest.mark.asyncio
async def test_repeated_fetch_returns_same_result_after_one_http_request() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return _cache_response()

    fetcher = _fetcher()
    with patch(_TRANSPORT_PATH, side_effect=lambda **kwargs: httpx.MockTransport(handler)):
        first = await fetcher.fetch(_CACHE_URL)
        second = await fetcher.fetch(_CACHE_URL)

    assert second is first
    assert first.data == b"shared bytes"
    assert first.content_type == "text/plain"
    assert first.filename == "shared.txt"
    assert len(requests) == 1


@pytest.mark.asyncio
async def test_concurrent_consumers_share_one_http_fetch() -> None:
    requests: list[httpx.Request] = []
    started = asyncio.Event()
    release = asyncio.Event()

    async def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        started.set()
        await release.wait()
        return _cache_response()

    external = _fetcher()
    dial_settings = MagicMock()
    dial_settings.url = "https://dial.example.com"
    web = WebContentFetcher(external, dial_settings)
    with patch(_TRANSPORT_PATH, side_effect=lambda **kwargs: httpx.MockTransport(handler)):
        first = asyncio.create_task(web.fetch_external(_CACHE_URL))
        await started.wait()
        second = asyncio.create_task(external.fetch(_CACHE_URL))
        # Let the second consumer enter fetch while the HTTP response is blocked.
        await asyncio.sleep(0)
        release.set()
        results = await asyncio.gather(first, second)

    assert results[0] is results[1]
    assert results[0].data == b"shared bytes"
    assert len(requests) == 1


@pytest.mark.asyncio
async def test_fetch_cache_keys_are_exact_requested_urls() -> None:
    urls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        urls.append(str(request.url))
        return _cache_response()

    fetcher = _fetcher()
    with patch(_TRANSPORT_PATH, side_effect=lambda **kwargs: httpx.MockTransport(handler)):
        first = await fetcher.fetch(f"{_CACHE_URL}?version=1")
        second = await fetcher.fetch(f"{_CACHE_URL}?version=2")
        repeated = await fetcher.fetch(f"{_CACHE_URL}?version=1")

    assert repeated is first
    assert second is not first
    assert urls == [f"{_CACHE_URL}?version=1", f"{_CACHE_URL}?version=2"]


@pytest.mark.asyncio
async def test_fetch_cache_is_not_shared_between_instances() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return _cache_response()

    with patch(_TRANSPORT_PATH, side_effect=lambda **kwargs: httpx.MockTransport(handler)):
        first = await _fetcher().fetch(_CACHE_URL)
        second = await _fetcher().fetch(_CACHE_URL)

    assert first is not second
    assert len(requests) == 2


@pytest.mark.asyncio
async def test_failed_fetch_is_retried_and_success_is_cached() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if len(requests) == 1:
            raise httpx.ConnectError("temporary failure")
        return _cache_response()

    fetcher = _fetcher()
    with patch(_TRANSPORT_PATH, side_effect=lambda **kwargs: httpx.MockTransport(handler)):
        with pytest.raises(ExternalFetchError) as excinfo:
            await fetcher.fetch(_CACHE_URL)
        result = await fetcher.fetch(_CACHE_URL)
        repeated = await fetcher.fetch(_CACHE_URL)

    assert excinfo.value.reason == "transport"
    assert repeated is result
    assert result.data == b"shared bytes"
    assert len(requests) == 2


@pytest.mark.asyncio
async def test_cancelled_first_caller_does_not_cancel_second_caller() -> None:
    requests: list[httpx.Request] = []
    started = asyncio.Event()
    release = asyncio.Event()

    async def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        started.set()
        await release.wait()
        return _cache_response()

    fetcher = _fetcher()
    with patch(_TRANSPORT_PATH, side_effect=lambda **kwargs: httpx.MockTransport(handler)):
        first = asyncio.create_task(fetcher.fetch(_CACHE_URL))
        await started.wait()
        second = asyncio.create_task(fetcher.fetch(_CACHE_URL))
        await asyncio.sleep(0)
        first.cancel()
        with pytest.raises(asyncio.CancelledError):
            await first
        release.set()
        result = await second
        repeated = await fetcher.fetch(_CACHE_URL)

    assert repeated is result
    assert result.data == b"shared bytes"
    assert len(requests) == 1


@pytest.mark.asyncio
async def test_fetch_finishes_and_caches_after_only_caller_is_cancelled() -> None:
    requests: list[httpx.Request] = []
    started = asyncio.Event()
    release = asyncio.Event()
    finished = asyncio.Event()

    async def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        started.set()
        try:
            await release.wait()
            return _cache_response()
        finally:
            finished.set()

    fetcher = _fetcher()
    with patch(_TRANSPORT_PATH, side_effect=lambda **kwargs: httpx.MockTransport(handler)):
        caller = asyncio.create_task(fetcher.fetch(_CACHE_URL))
        await started.wait()
        caller.cancel()
        with pytest.raises(asyncio.CancelledError):
            await caller
        release.set()
        await finished.wait()
        result = await fetcher.fetch(_CACHE_URL)

    assert result.data == b"shared bytes"
    assert len(requests) == 1


@pytest.mark.asyncio
async def test_abandoned_failed_fetch_is_retryable_without_unhandled_task_error() -> None:
    requests: list[httpx.Request] = []
    started = asyncio.Event()
    release = asyncio.Event()
    finished = asyncio.Event()
    unhandled: list[dict[str, object]] = []
    loop = asyncio.get_running_loop()
    previous_handler = loop.get_exception_handler()

    async def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if len(requests) == 1:
            started.set()
            try:
                await release.wait()
                raise httpx.ConnectError("temporary failure")
            finally:
                finished.set()
        return _cache_response()

    fetcher = _fetcher()
    loop.set_exception_handler(lambda loop, context: unhandled.append(context))
    try:
        with patch(_TRANSPORT_PATH, side_effect=lambda **kwargs: httpx.MockTransport(handler)):
            caller = asyncio.create_task(fetcher.fetch(_CACHE_URL))
            await started.wait()
            caller.cancel()
            with pytest.raises(asyncio.CancelledError):
                await caller
            release.set()
            await finished.wait()
            # Give task completion callbacks a turn, then collect any abandoned
            # failed task before retrying; the test itself never awaits that task.
            await asyncio.sleep(0)
            gc.collect()
            result = await fetcher.fetch(_CACHE_URL)
    finally:
        loop.set_exception_handler(previous_handler)

    assert result.data == b"shared bytes"
    assert len(requests) == 2
    assert unhandled == []


@pytest.mark.asyncio
async def test_cancelled_underlying_fetch_is_retried() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if len(requests) == 1:
            raise asyncio.CancelledError()
        return _cache_response()

    fetcher = _fetcher()
    with patch(_TRANSPORT_PATH, side_effect=lambda **kwargs: httpx.MockTransport(handler)):
        with pytest.raises(asyncio.CancelledError):
            await fetcher.fetch(_CACHE_URL)
        result = await fetcher.fetch(_CACHE_URL)

    assert result.data == b"shared bytes"
    assert len(requests) == 2


@pytest.mark.asyncio
async def test_fetch_cancelled_before_start_is_removed_for_retry() -> None:
    create_task = asyncio.create_task
    cancel_next = True
    requests: list[httpx.Request] = []

    def create_fetch_task(
        coro: Coroutine[object, object, FetchedBytes],
    ) -> asyncio.Task[FetchedBytes]:
        nonlocal cancel_next
        task = create_task(coro)
        if cancel_next:
            cancel_next = False
            task.cancel()
        return task

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return _cache_response()

    fetcher = _fetcher()
    with (
        patch("asyncio.create_task", side_effect=create_fetch_task),
        patch(_TRANSPORT_PATH, side_effect=lambda **kwargs: httpx.MockTransport(handler)),
    ):
        with pytest.raises(asyncio.CancelledError):
            await fetcher.fetch(_CACHE_URL)
        result = await fetcher.fetch(_CACHE_URL)

    assert result.data == b"shared bytes"
    assert len(requests) == 1


class _BlockingFetchTransport(httpx.MockTransport):
    def __init__(self) -> None:
        self.started = asyncio.Event()
        self.cancelled = asyncio.Event()
        self.closed = asyncio.Event()
        super().__init__(self._handle)

    async def _handle(self, request: httpx.Request) -> httpx.Response:
        self.started.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            self.cancelled.set()
            raise
        raise AssertionError("Blocked HTTP request unexpectedly resumed")

    async def aclose(self) -> None:
        await super().aclose()
        self.closed.set()


@pytest.mark.asyncio
async def test_request_close_cancels_abandoned_fetch_and_closes_http_transport() -> None:
    registry = RequestAsyncCloseRegistry()
    fetcher = _fetcher(close_registry=registry)
    transport = _BlockingFetchTransport()

    with patch(_TRANSPORT_PATH, return_value=transport):
        caller = asyncio.create_task(fetcher.fetch(_CACHE_URL))
        await asyncio.wait_for(transport.started.wait(), timeout=2)
        caller.cancel()
        with pytest.raises(asyncio.CancelledError):
            await caller
        assert not transport.cancelled.is_set()
        await asyncio.wait_for(registry.aclose_all(), timeout=2)
        await registry.aclose_all()

    assert transport.cancelled.is_set()
    assert transport.closed.is_set()


@pytest.mark.asyncio
async def test_request_close_cancels_active_fetch_waiters() -> None:
    registry = RequestAsyncCloseRegistry()
    fetcher = _fetcher(close_registry=registry)
    transport = _BlockingFetchTransport()

    with patch(_TRANSPORT_PATH, return_value=transport):
        caller = asyncio.create_task(fetcher.fetch(_CACHE_URL))
        await asyncio.wait_for(transport.started.wait(), timeout=2)
        await asyncio.wait_for(registry.aclose_all(), timeout=2)
        with pytest.raises(asyncio.CancelledError):
            await caller

    assert transport.cancelled.is_set()
    assert transport.closed.is_set()


@pytest.mark.asyncio
@pytest.mark.parametrize("cached", [False, True])
async def test_request_close_rejects_further_fetches(cached: bool) -> None:
    registry = RequestAsyncCloseRegistry()
    fetcher = _fetcher(close_registry=registry)
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return _cache_response()

    with patch(_TRANSPORT_PATH, side_effect=lambda **kwargs: httpx.MockTransport(handler)):
        if cached:
            await fetcher.fetch(_CACHE_URL)
        await registry.aclose_all()
        with pytest.raises(RuntimeError, match="closed"):
            await fetcher.fetch(_CACHE_URL)
        with pytest.raises(RuntimeError, match="closed"):
            await fetcher.fetch("https://example.com/new.txt")

    assert len(requests) == (1 if cached else 0)


@pytest.mark.asyncio
async def test_request_close_does_not_close_another_requests_fetcher() -> None:
    first_registry = RequestAsyncCloseRegistry()
    first = _fetcher(close_registry=first_registry)
    second_registry = RequestAsyncCloseRegistry()
    second = _fetcher(close_registry=second_registry)

    await first_registry.aclose_all()
    with pytest.raises(RuntimeError, match="closed"):
        await first.fetch(_CACHE_URL)
    with patch(
        _TRANSPORT_PATH, return_value=httpx.MockTransport(lambda request: _cache_response())
    ):
        result = await second.fetch(_CACHE_URL)
    await second_registry.aclose_all()

    assert result.data == b"shared bytes"


@pytest.mark.asyncio
async def test_request_close_waits_for_background_handoff_before_cancelling_fetch() -> None:
    registry = RequestAsyncCloseRegistry()
    fetcher = _fetcher(close_registry=registry)
    release_background = registry.hand_off()
    transport = _BlockingFetchTransport()

    await registry.aclose_all()
    with patch(_TRANSPORT_PATH, return_value=transport):
        # A background owner can still fetch after the request releases its share.
        caller = asyncio.create_task(fetcher.fetch(_CACHE_URL))
        await asyncio.wait_for(transport.started.wait(), timeout=2)
        assert not transport.closed.is_set()
        await asyncio.wait_for(release_background(), timeout=2)
        with pytest.raises(asyncio.CancelledError):
            await caller
        await release_background()

    assert transport.cancelled.is_set()
    assert transport.closed.is_set()


@pytest.mark.asyncio
async def test_request_limits_and_gate_are_resolved_once_for_different_urls() -> None:
    size = _size(20)
    policy = _policy()
    timeout = noop_timeout_resolver()
    fetcher = ExternalUrlFetcher(_settings(), policy, size, timeout, RequestAsyncCloseRegistry())

    def handler(request: httpx.Request) -> httpx.Response:
        return _cache_response()

    with patch(_TRANSPORT_PATH, side_effect=lambda **kwargs: httpx.MockTransport(handler)):
        first = await fetcher.fetch(_CACHE_URL)
        # A request uses one set of limits, including across different URLs.
        size.resolve.return_value = 1
        policy.resolve_reason.return_value = "admin"
        second = await fetcher.fetch("https://example.com/other.txt")

    assert first.data == second.data == b"shared bytes"
    size.resolve.assert_called_once()
    policy.resolve_reason.assert_called_once()
    timeout.resolve.assert_called_once()


def test_filename_content_disposition_wins():
    response = httpx.Response(
        200,
        request=httpx.Request("GET", "https://example.com/from-path.bin"),
        headers={"content-disposition": 'attachment; filename="cd-name.txt"'},
    )
    assert _derive_filename(response, "https://example.com/x.bin", "text/plain") == "cd-name.txt"


def test_filename_falls_back_to_url_path():
    response = httpx.Response(
        200,
        request=httpx.Request("GET", "https://example.com/path/Foo%20bar.pdf"),
    )
    assert (
        _derive_filename(response, "https://example.com/x.bin", "application/pdf") == "Foo-bar.pdf"
    )


def test_filename_falls_back_to_hash_placeholder_when_path_empty():
    response = httpx.Response(200, request=httpx.Request("GET", "https://example.com/"))
    out = _derive_filename(response, "https://example.com/", "application/pdf")
    assert out.startswith("external-")
    assert out.endswith(".pdf")


def test_placeholder_filename_extension_falls_back_to_empty():
    out = _placeholder_filename("https://example.com/x", None)
    assert out.startswith("external-")
    assert not out.endswith(".")  # no trailing dot from a missing extension


def test_placeholder_filename_strips_content_type_parameters():
    # Parameterised types are stripped before extension lookup so the
    # placeholder still gets a useful extension.
    out = _placeholder_filename("https://example.com/x", "application/pdf; charset=binary")
    assert out.endswith(".pdf")


def test_placeholder_filename_office_fallback_when_guess_extension_missing():
    mime = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    with patch("quickapp.common.utils.mimetypes.guess_extension", return_value=None):
        out = _placeholder_filename("https://example.com/x", mime)
    assert out.endswith(".docx")


def test_placeholder_filename_handles_whitespace_around_parameters():
    out = _placeholder_filename("https://example.com/x", "text/plain ; charset=utf-8")
    assert out.endswith(".txt")


class TestSanitizeExternalFilename:
    """Untrusted Content-Disposition / URL-path filenames feed straight into
    ``files/{bucket}/{filename}`` on upload; sanitisation must keep path
    components, control chars, and leading-dot escapes out of the upload URL."""

    def test_strips_posix_path_traversal(self):
        assert _sanitize_external_filename("../../poison.pdf") == "poison.pdf"

    def test_strips_windows_path_traversal(self):
        assert _sanitize_external_filename("..\\..\\poison.pdf") == "poison.pdf"

    def test_mixed_separator_takes_last_segment(self):
        assert _sanitize_external_filename("a/b\\c/d.pdf") == "d.pdf"

    def test_strips_c0_control_characters(self):
        # NUL, newline, carriage return, DEL.
        assert _sanitize_external_filename("foo\x00bar\nbaz\r\x7f.pdf") == "foobarbaz.pdf"

    def test_strips_c1_control_characters(self):
        # C1 controls (U+0080-U+009F) are not valid in a DIAL upload URL —
        # they would either be rejected at parse time or misrender downstream.
        assert _sanitize_external_filename("foo\x80bar\x9f.pdf") == "foobar.pdf"

    def test_preserves_legitimate_dotfiles(self):
        # Single-dot prefixes on real filenames are not traversal segments.
        assert _sanitize_external_filename(".bashrc") == ".bashrc"
        assert _sanitize_external_filename(".env") == ".env"
        assert _sanitize_external_filename(".gitignore") == ".gitignore"

    def test_preserves_multi_dot_prefixed_filenames(self):
        # ``...hidden.pdf`` is a weird name but not a traversal segment —
        # only standalone ``.`` and ``..`` are dangerous.
        assert _sanitize_external_filename("...hidden.pdf") == "...hidden.pdf"

    def test_dot_only_collapses_to_empty(self):
        assert _sanitize_external_filename("..") == ""
        assert _sanitize_external_filename(".") == ""
        assert _sanitize_external_filename("./") == ""
        assert _sanitize_external_filename("...") == ""

    def test_url_decoded_separators_in_content_disposition(self):
        # Plain ``filename="..."`` form does not percent-decode via
        # email.message — the sanitiser must decode itself or %2F survives
        # the segment split and lands in the bucket URL untouched.
        assert _sanitize_external_filename("..%2F..%2Fposion.pdf") == "posion.pdf"
        assert _sanitize_external_filename("..%5C..%5Cposion.pdf") == "posion.pdf"

    def test_trailing_slash_keeps_safe_filename(self):
        # Some servers quote a trailing slash by mistake; ``rsplit('/',1)[-1]``
        # on ``"document.pdf/"`` returns ``""`` without the rstrip.
        assert _sanitize_external_filename("document.pdf/") == "document.pdf"

    def test_whitespace_replaced_with_dash(self):
        assert _sanitize_external_filename("hello world.pdf") == "hello-world.pdf"

    def test_disallowed_shell_chars_replaced(self):
        # sanitize_filename swaps \\ / : * ? " < > | for '-' before the
        # leading-dot strip; the leading segment is already taken first.
        assert _sanitize_external_filename('a:b*c?d"e<f>g|h.pdf') == "a-b-c-d-e-f-g-h.pdf"

    def test_empty_input_returns_empty(self):
        assert _sanitize_external_filename("") == ""

    def test_only_separators_returns_empty(self):
        assert _sanitize_external_filename("///") == ""


def test_derive_filename_falls_back_to_placeholder_when_cd_sanitises_to_empty():
    """A malicious upstream Content-Disposition that's pure separators / dots
    must not produce an empty filename — we fall through to the URL path, and
    if that also sanitises empty, to the hash placeholder."""
    response = httpx.Response(
        200,
        request=httpx.Request("GET", "https://example.com/"),
        headers={"content-disposition": 'attachment; filename="../../.."'},
    )
    out = _derive_filename(response, "https://example.com/", "application/pdf")
    assert out.startswith("external-")
    assert out.endswith(".pdf")


def test_derive_filename_blocks_path_traversal_in_content_disposition():
    response = httpx.Response(
        200,
        request=httpx.Request("GET", "https://example.com/x"),
        headers={"content-disposition": 'attachment; filename="../../etc/passwd"'},
    )
    assert _derive_filename(response, "https://example.com/x", None) == "passwd"


def test_derive_filename_blocks_path_traversal_in_url_path():
    # Server redirects (or the original URL) carries a traversal payload in
    # the path; the response final URL is what feeds the path fallback.
    response = httpx.Response(
        200,
        request=httpx.Request("GET", "https://example.com/safe/..%2F..%2Fposion.pdf"),
    )
    # filename_from_url_path URL-decodes; the result starts with `..` which we
    # split off and discard.
    assert _derive_filename(response, "https://example.com/x", None) == "posion.pdf"
