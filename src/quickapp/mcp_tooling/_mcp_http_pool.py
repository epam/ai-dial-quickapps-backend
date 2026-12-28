import logging
import urllib.request
from typing import Any, ClassVar

import httpx
from injector import inject

from quickapp.common.base_finalizer import BaseFinalizer

logger = logging.getLogger(__name__)

_HTTPX_PROXY_SCHEMES = frozenset({"http", "https", "all"})
_MCP_DEFAULT_TIMEOUT_SECONDS = 30.0
_MCP_MAX_KEEPALIVE_CONNECTIONS = 20
_MCP_KEEPALIVE_EXPIRY_SECONDS = 30.0


def _proxies_configured() -> bool:
    """Whether httpx would route some requests through a proxy."""
    return not _HTTPX_PROXY_SCHEMES.isdisjoint(urllib.request.getproxies())


class _UnclosableTransport(httpx.AsyncBaseTransport):
    """Wraps a shared transport so per-request ``AsyncClient.aclose`` leaves the pool open."""

    def __init__(self, transport: httpx.AsyncBaseTransport) -> None:
        self.__transport = transport

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        return await self.__transport.handle_async_request(request)


class _MCPHttpPool:
    """Process-level HTTP connection and SSL-context pool shared by MCP clients."""

    def __init__(self) -> None:
        self.__pool: httpx.AsyncHTTPTransport | None = None
        self.__transport: httpx.AsyncBaseTransport | None = None
        if _proxies_configured():
            logger.info("Proxy environment variables are set; MCP clients keep own pools")
            return
        self.__pool = httpx.AsyncHTTPTransport(
            limits=httpx.Limits(
                max_connections=None,
                max_keepalive_connections=_MCP_MAX_KEEPALIVE_CONNECTIONS,
                keepalive_expiry=_MCP_KEEPALIVE_EXPIRY_SECONDS,
            )
        )
        self.__transport = _UnclosableTransport(self.__pool)

    @property
    def transport(self) -> httpx.AsyncBaseTransport | None:
        return self.__transport

    def create_http_client(
        self,
        headers: dict[str, str] | None = None,
        timeout: httpx.Timeout | None = None,
        auth: httpx.Auth | None = None,
    ) -> httpx.AsyncClient:
        kwargs: dict[str, Any] = {
            "follow_redirects": True,
            "timeout": (
                timeout if timeout is not None else httpx.Timeout(_MCP_DEFAULT_TIMEOUT_SECONDS)
            ),
        }
        if headers is not None:
            kwargs["headers"] = headers
        if auth is not None:
            kwargs["auth"] = auth
        if self.__transport is not None:
            kwargs["transport"] = self.__transport
        return httpx.AsyncClient(**kwargs)

    async def close(self) -> None:
        if self.__pool is not None:
            await self.__pool.aclose()


@inject
class _MCPHttpPoolShutdown(BaseFinalizer):
    order: ClassVar[int] = 1000

    def __init__(self, pool: _MCPHttpPool) -> None:
        self.__pool = pool

    async def finalize(self) -> None:
        await self.__pool.close()
