import logging
import urllib.request
from typing import ClassVar

import httpx
from injector import inject
from openai import DefaultAsyncHttpxClient

from quickapp.common.base_finalizer import BaseFinalizer

logger = logging.getLogger(__name__)

# No cap on open connections: every streaming completion holds one for its whole duration, and
# a cap would queue requests behind each other. Before the pool was shared, each client had its
# own pool, so there was no effective cap either.
_MAX_CONNECTIONS: int | None = None
_MAX_KEEPALIVE_CONNECTIONS = 100
# httpx's default. Must stay below the idle timeout of Core and of anything in between, so
# this side always closes an idle connection first.
_KEEPALIVE_EXPIRY_SECONDS = 5.0


# The proxy variables httpx reads (``get_environment_proxies``); others, like ``FTP_PROXY``, or
# ``NO_PROXY`` alone route nothing through a proxy.
_HTTPX_PROXY_SCHEMES = frozenset({"http", "https", "all"})


def _proxies_configured() -> bool:
    """Whether httpx would route some requests through a proxy."""
    return not _HTTPX_PROXY_SCHEMES.isdisjoint(urllib.request.getproxies())


class _UnclosableTransport(httpx.AsyncBaseTransport):
    """Sends through a transport that per-request clients must not close.

    ``httpx.AsyncClient.aclose`` closes its transport, so each client gets this wrapper:
    it does not forward ``aclose`` (the base class's is a no-op), so closing a client leaves the
    shared pool open. Only ``CoreHttpPool.close`` closes it.
    """

    def __init__(self, transport: httpx.AsyncBaseTransport) -> None:
        self.__transport = transport

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        return await self.__transport.handle_async_request(request)


class CoreHttpPool:
    """The connection pool the per-request DIAL Core clients send through.

    Shared by the clients built on every request: the app's ``AsyncDial`` and the orchestrator and
    deployment openai clients. Rare paths that build their own client keep their own pool.

    An ``httpx.AsyncClient`` built without a transport creates its own SSL context (a few ms of
    CPU on the event loop) and an empty pool, so building clients per request was costly and
    never reused a connection. The per-request clients keep their own auth headers, timeouts and
    response recoveries, and only share this transport.

    ``transport`` is ``None`` when proxy environment variables are set: httpx applies them only to
    clients built without a transport, so those clients keep building their own.
    """

    def __init__(self) -> None:
        self.__pool: httpx.AsyncHTTPTransport | None = None
        self.__transport: httpx.AsyncBaseTransport | None = None
        if _proxies_configured():
            logger.info("Proxy environment variables are set; DIAL Core clients keep own pools")
            return
        self.__pool = httpx.AsyncHTTPTransport(
            limits=httpx.Limits(
                max_connections=_MAX_CONNECTIONS,
                max_keepalive_connections=_MAX_KEEPALIVE_CONNECTIONS,
                keepalive_expiry=_KEEPALIVE_EXPIRY_SECONDS,
            )
        )
        self.__transport = _UnclosableTransport(self.__pool)

    @property
    def transport(self) -> httpx.AsyncBaseTransport | None:
        """The transport to build a DIAL Core client with, or ``None`` to let it build its own."""
        return self.__transport

    def openai_http_client(self) -> httpx.AsyncClient | None:
        """The ``http_client`` for an ``openai`` client that calls DIAL Core.

        Keeps the openai defaults (timeout, redirects) and sends through the shared pool;
        ``None`` lets the openai client build its own.
        """
        if self.__transport is None:
            return None
        return DefaultAsyncHttpxClient(transport=self.__transport)

    async def close(self) -> None:
        """Close the shared pool and its connections; called once, at shutdown."""
        if self.__pool is not None:
            await self.__pool.aclose()


@inject
class CoreHttpPoolShutdown(BaseFinalizer):
    """Closes the shared DIAL Core connection pool when the application stops.

    Runs last: closing the pool drops connections still in use, so every finalizer that waits
    for work calling Core (background hooks) must finish first.
    """

    order: ClassVar[int] = 1000

    def __init__(self, pool: CoreHttpPool) -> None:
        self.__pool = pool

    async def finalize(self) -> None:
        await self.__pool.close()
