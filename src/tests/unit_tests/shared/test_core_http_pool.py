import httpx
import pytest
from pydantic import ValidationError

from quickapp.agent_hooks._background_registry import _BackgroundHookShutdown
from quickapp.shared.core_http_pool import (
    CoreHttpPool,
    CoreHttpPoolSettings,
    CoreHttpPoolShutdown,
    core_http_pool,
)
from quickapp.shared.core_http_pool.core_http_pool import _UnclosableTransport


class _Transport(httpx.AsyncBaseTransport):
    """Answers 200 and records whether it was closed."""

    def __init__(self, limits: httpx.Limits | None = None) -> None:
        self.limits = limits
        self.requests = 0
        self.closed = False

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        self.requests += 1
        return httpx.Response(200)

    async def aclose(self) -> None:
        self.closed = True


@pytest.fixture
def no_proxies(monkeypatch: pytest.MonkeyPatch) -> None:
    # NO_PROXY alone routes nothing through a proxy.
    monkeypatch.setattr(
        core_http_pool.urllib.request, "getproxies", lambda: {"no": "127.0.0.1,localhost"}
    )


@pytest.fixture
def pool_transport(monkeypatch: pytest.MonkeyPatch, no_proxies: None) -> list[_Transport]:
    """Replaces the real httpx transport the pool builds; collects the instances built."""
    built: list[_Transport] = []

    def _build(**kwargs: object) -> _Transport:
        built.append(_Transport(**kwargs))
        return built[-1]

    monkeypatch.setattr(core_http_pool.httpx, "AsyncHTTPTransport", _build)
    return built


@pytest.mark.asyncio
async def test_closing_a_client_leaves_the_shared_pool_open():
    shared = _Transport()
    first = httpx.AsyncClient(transport=_UnclosableTransport(shared))
    await first.get("http://core/a")
    await first.aclose()

    second = httpx.AsyncClient(transport=_UnclosableTransport(shared))
    await second.get("http://core/b")

    assert shared.closed is False
    assert shared.requests == 2


@pytest.mark.asyncio
async def test_clients_of_every_request_send_through_one_pool(pool_transport: list[_Transport]):
    pool = CoreHttpPool(CoreHttpPoolSettings())

    for _ in range(3):
        async with httpx.AsyncClient(transport=pool.transport) as client:
            await client.get("http://core/a")

    assert len(pool_transport) == 1
    assert pool_transport[0].requests == 3
    assert pool_transport[0].closed is False


@pytest.mark.asyncio
async def test_openai_client_sends_through_the_shared_pool(pool_transport: list[_Transport]):
    pool = CoreHttpPool(CoreHttpPoolSettings())
    client = pool.openai_http_client()

    assert client is not None
    await client.get("http://core/a")

    assert pool_transport[0].requests == 1
    # The openai defaults are kept.
    assert client.follow_redirects is True


@pytest.mark.asyncio
async def test_shutdown_closes_the_shared_pool(pool_transport: list[_Transport]):
    pool = CoreHttpPool(CoreHttpPoolSettings())

    await CoreHttpPoolShutdown(pool).finalize()

    assert pool_transport[0].closed is True


@pytest.mark.asyncio
async def test_proxy_environment_leaves_clients_their_own_pools(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(
        core_http_pool.urllib.request, "getproxies", lambda: {"https": "http://proxy:3128"}
    )
    pool = CoreHttpPool(CoreHttpPoolSettings())

    assert pool.transport is None
    assert pool.openai_http_client() is None
    await pool.close()


@pytest.mark.asyncio
async def test_ftp_proxy_alone_keeps_the_shared_pool(monkeypatch: pytest.MonkeyPatch):
    # httpx only reads the http, https and all proxies.
    monkeypatch.setattr(
        core_http_pool.urllib.request, "getproxies", lambda: {"ftp": "http://proxy:3128"}
    )

    assert CoreHttpPool(CoreHttpPoolSettings()).transport is not None


def test_pool_limits_come_from_the_settings(pool_transport: list[_Transport]):
    CoreHttpPool(CoreHttpPoolSettings(keepalive_expiry_seconds=2.5, max_keepalive_connections=7))

    limits = pool_transport[0].limits
    assert limits is not None
    assert limits.keepalive_expiry == 2.5
    assert limits.max_keepalive_connections == 7
    assert limits.max_connections is None


def test_settings_are_read_from_the_environment(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("CORE_HTTP_POOL_KEEPALIVE_EXPIRY_SECONDS", "2.5")
    monkeypatch.setenv("CORE_HTTP_POOL_MAX_KEEPALIVE_CONNECTIONS", "7")

    settings = CoreHttpPoolSettings()

    assert settings.keepalive_expiry_seconds == 2.5
    assert settings.max_keepalive_connections == 7


@pytest.mark.parametrize(
    "variable",
    ["CORE_HTTP_POOL_KEEPALIVE_EXPIRY_SECONDS", "CORE_HTTP_POOL_MAX_KEEPALIVE_CONNECTIONS"],
)
def test_settings_reject_non_positive_values(monkeypatch: pytest.MonkeyPatch, variable: str):
    monkeypatch.setenv(variable, "0")

    with pytest.raises(ValidationError):
        CoreHttpPoolSettings()


def test_pool_closes_after_background_hooks_drain():
    """Closing the pool drops connections in use, so it must run after hooks finish."""
    assert CoreHttpPoolShutdown.order > _BackgroundHookShutdown.order
