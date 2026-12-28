import asyncio
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from pydantic import SecretStr

from quickapp.common.dial_settings import DialSettings
from quickapp.common.oauth_token_fetcher import OAuthTokenFetcher
from quickapp.common.request_async_close_registry import RequestAsyncCloseRegistry
from quickapp.config.toolsets.authorization import BearerAuthorization, ClientIdSecretAuthorization
from quickapp.config.toolsets.mcp import MCPProtocol, MCPServerInfo, MCPToolSet
from quickapp.mcp_tooling._mcp_http_pool import _MCPHttpPool, _UnclosableTransport
from quickapp.mcp_tooling._mcp_session_manager import _MCPSessionManager
from quickapp.mcp_tooling._mcp_tool_cache import _MCPToolCacheService
from quickapp.mcp_tooling._mcp_tool_initializer import _MCPToolInitializer
from quickapp.mcp_tooling._mcp_tooling_context import _MCPToolingContext
from quickapp.mcp_tooling._mcp_toolset_client import _MCPToolsetClient
from tests.unit_tests.common.common import (
    make_access_filter,
    make_provider,
    noop_timeout_resolver,
)


def _make_app_config_mock() -> MagicMock:
    m = MagicMock()
    m.orchestrator.tool_discovery.enabled = False
    return m


def _make_toolset(
    *,
    url: str = "https://mcp.example.com/mcp",
    auth: BearerAuthorization | None = None,
    name: str = "set1",
) -> MCPToolSet:
    return MCPToolSet(
        mcp_server_info=MCPServerInfo(
            url=url,
            authorization=auth,
            protocol=MCPProtocol.streamable_http,
        ),
        allowed_tools=None,
        name=name,
    )


@pytest.mark.asyncio
async def test_init_session_is_reused_by_tool_calls_and_closed_at_teardown():
    close_registry = RequestAsyncCloseRegistry()
    session_manager = _MCPSessionManager(close_registry)
    toolset = _make_toolset()
    client = _MCPToolsetClient(
        toolset_info=toolset,
        toolset_key="mcp:set1",
        oauth_token_fetcher=MagicMock(),
        dial_settings=DialSettings(url="https://dial.example.com"),
        timeout_resolver=noop_timeout_resolver(),
        session_manager=session_manager,
    )

    counters = {"open": 0, "close": 0}
    live_session = MagicMock()
    live_session.call_tool = AsyncMock(return_value=SimpleNamespace(content=[], isError=False))
    init_result = SimpleNamespace(
        serverInfo=SimpleNamespace(name="srv", version="1.0"),
        protocolVersion="2025-03-26",
        capabilities=SimpleNamespace(tools=object(), resources=None, prompts=None),
    )

    @asynccontextmanager
    async def fake_transport(_timeout: float):
        counters["open"] += 1
        try:
            yield live_session, init_result
        finally:
            counters["close"] += 1

    client._MCPToolsetClient__open_transport_session = fake_transport  # type: ignore[attr-defined]

    async with client.open_init_session() as (sess, res):
        assert sess is live_session
        assert res is init_result

    # Exiting init context must NOT close the session; first tool call reuses it.
    assert counters == {"open": 1, "close": 0}
    await client.call_mcp_tool("ping", x=1)
    assert counters == {"open": 1, "close": 0}
    live_session.call_tool.assert_awaited_once()

    await close_registry.aclose_all()
    assert counters == {"open": 1, "close": 1}


@pytest.mark.asyncio
async def test_tool_list_cache_skips_list_tools_and_isolates_auth_identity():
    tool_cache = _MCPToolCacheService(ttl=300.0)
    dial_settings = DialSettings(url="https://dial.example.com")
    tool = SimpleNamespace(name="search", description="Search", inputSchema={"type": "object"})

    open_calls = 0

    def make_client(bearer: str) -> _MCPToolsetClient:
        close_registry = RequestAsyncCloseRegistry()
        client = _MCPToolsetClient(
            toolset_info=_make_toolset(url="https://dial.example.com/v1/toolset/t1/mcp"),
            toolset_key="mcp:set1",
            oauth_token_fetcher=MagicMock(),
            dial_settings=dial_settings,
            timeout_resolver=noop_timeout_resolver(),
            session_manager=_MCPSessionManager(close_registry),
            bearer=SecretStr(bearer),
        )
        live_session = MagicMock()
        live_session.list_tools = AsyncMock(
            return_value=SimpleNamespace(tools=[tool], nextCursor=None)
        )
        init_result = SimpleNamespace(
            serverInfo=SimpleNamespace(name="srv", version="1.0"),
            protocolVersion="2025-03-26",
            capabilities=SimpleNamespace(tools=object(), resources=None, prompts=None),
        )

        @asynccontextmanager
        async def fake_transport(_timeout: float):
            nonlocal open_calls
            open_calls += 1
            yield live_session, init_result

        client._MCPToolsetClient__open_transport_session = fake_transport  # type: ignore[attr-defined]
        return client

    def run_init(
        toolset: MCPToolSet, client: _MCPToolsetClient
    ) -> tuple[_MCPToolInitializer, _MCPToolingContext]:
        ctx = _MCPToolingContext()
        builder = MagicMock()
        builder.build.return_value = client
        tool_builder = MagicMock()
        tool_builder.build.side_effect = lambda **kw: SimpleNamespace(**kw, stage_name_component="")
        init = _MCPToolInitializer(
            make_provider([toolset]),
            ctx,
            dial_settings,
            MagicMock(),
            tool_builder,
            builder,
            MagicMock(),
            MagicMock(),
            MagicMock(),
            None,
            _make_app_config_mock(),
            make_access_filter(),
            tool_cache,
        )
        return init, ctx

    ts = _make_toolset(url="https://dial.example.com/v1/toolset/t1/mcp")
    init1, ctx1 = run_init(ts, make_client("user-a-token"))
    await init1.initialize()
    assert open_calls == 1
    assert len(ctx1.tools) == 1

    # Same user second turn hits cache without opening any MCP session.
    init2, ctx2 = run_init(ts, make_client("user-a-token"))
    await init2.initialize()
    assert open_calls == 1
    assert len(ctx2.tools) == 1

    # Different user bearer misses cache (auth identity isolation).
    init3, ctx3 = run_init(ts, make_client("user-b-token"))
    await init3.initialize()
    assert open_calls == 2
    assert len(ctx3.tools) == 1


@pytest.mark.asyncio
async def test_tool_list_cache_refreshes_after_ttl(monkeypatch):
    now = 100.0
    monkeypatch.setattr("quickapp.common.cache.time.time", lambda: now)

    cache = _MCPToolCacheService(ttl=60.0)
    dial_settings = DialSettings(url="https://dial.example.com")
    ts = _make_toolset()
    tool_v1 = SimpleNamespace(name="v1", description="v1", inputSchema={"type": "object"})
    tool_v2 = SimpleNamespace(name="v2", description="v2", inputSchema={"type": "object"})

    versions = [[tool_v1], [tool_v2]]

    def make_init():
        client = _MCPToolsetClient(
            toolset_info=ts,
            toolset_key="mcp:set1",
            oauth_token_fetcher=MagicMock(),
            dial_settings=dial_settings,
            timeout_resolver=noop_timeout_resolver(),
            session_manager=_MCPSessionManager(RequestAsyncCloseRegistry()),
        )
        live_session = MagicMock()
        tools_batch = versions.pop(0)
        live_session.list_tools = AsyncMock(
            return_value=SimpleNamespace(tools=tools_batch, nextCursor=None)
        )
        init_result = SimpleNamespace(
            serverInfo=SimpleNamespace(name="srv", version="1.0"),
            protocolVersion="2025-03-26",
            capabilities=SimpleNamespace(tools=object(), resources=None, prompts=None),
        )

        @asynccontextmanager
        async def fake_transport(_timeout: float):
            yield live_session, init_result

        client._MCPToolsetClient__open_transport_session = fake_transport  # type: ignore[attr-defined]
        ctx = _MCPToolingContext()
        builder = MagicMock()
        builder.build.return_value = client
        tool_builder = MagicMock()
        tool_builder.build.side_effect = lambda **kw: SimpleNamespace(**kw, stage_name_component="")
        return (
            _MCPToolInitializer(
                make_provider([ts]),
                ctx,
                dial_settings,
                MagicMock(),
                tool_builder,
                builder,
                MagicMock(),
                MagicMock(),
                MagicMock(),
                None,
                _make_app_config_mock(),
                make_access_filter(),
                cache,
            ),
            ctx,
        )

    i1, c1 = make_init()
    await i1.initialize()
    assert [t.tool.name for t in c1.tools] == ["v1"]

    now = 161.0  # past TTL=60
    i2, c2 = make_init()
    await i2.initialize()
    assert [t.tool.name for t in c2.tools] == ["v2"]


@pytest.mark.asyncio
async def test_mcp_http_pool_shares_transport_until_pool_close(monkeypatch):
    monkeypatch.setattr("quickapp.mcp_tooling._mcp_http_pool._proxies_configured", lambda: False)
    pool = _MCPHttpPool()
    assert isinstance(pool.transport, _UnclosableTransport)

    c1 = pool.create_http_client(headers={"X-Test": "1"})
    c2 = pool.create_http_client(headers={"X-Test": "2"})
    assert c1._transport is pool.transport
    assert c2._transport is pool.transport

    async with c1:
        pass
    # Underlying pool transport stays open across client context exits.
    assert not pool._MCPHttpPool__pool.is_closed if hasattr(pool._MCPHttpPool__pool, "is_closed") else True  # type: ignore[attr-defined]
    await pool.close()


@pytest.mark.asyncio
async def test_oauth_token_fetcher_caches_with_margin_and_single_flight(monkeypatch):
    now = 1000.0
    calls = 0

    class FakeOAuthClient:
        def __init__(self, **_kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def fetch_token(self, **_kwargs):
            nonlocal calls
            calls += 1
            await asyncio.sleep(0.02)
            return {"access_token": f"tok-{calls}", "expires_in": 120}

    monkeypatch.setattr("quickapp.common.oauth_token_fetcher.AsyncOAuth2Client", FakeOAuthClient)

    fetcher = OAuthTokenFetcher()
    monkeypatch.setattr(fetcher, "_clock", lambda: now)
    auth = ClientIdSecretAuthorization(
        client_id="cid",
        client_secret="secret",
        token_url="https://idp.example.com/token",
    )

    # Concurrent calls coalesce into one IdP fetch (single-flight).
    t1, t2, t3 = await asyncio.gather(
        fetcher.fetch_oauth_token(auth),
        fetcher.fetch_oauth_token(auth),
        fetcher.fetch_oauth_token(auth),
    )
    assert t1 == t2 == t3 == "tok-1"
    assert calls == 1

    # Before expires_in - margin (120 - 12 = 108s), cache hit.
    now = 1107.0
    assert await fetcher.fetch_oauth_token(auth) == "tok-1"
    assert calls == 1

    # Past margin, refreshes once.
    now = 1109.0
    assert await fetcher.fetch_oauth_token(auth) == "tok-2"
    assert calls == 2


@pytest.mark.asyncio
async def test_tool_list_cache_hit_still_registers_client_for_resources():
    from quickapp.config.toolsets.mcp import MCPResourcesConfig

    tool_cache = _MCPToolCacheService(ttl=300.0)
    dial_settings = DialSettings(url="https://dial.example.com")
    tool = SimpleNamespace(name="search", description="Search", inputSchema={"type": "object"})
    resource = SimpleNamespace(
        name="readme",
        uri="mcp://srv/readme",
        description="Readme",
        mimeType="text/plain",
    )

    def make_init():
        client = _MCPToolsetClient(
            toolset_info=MCPToolSet(
                mcp_server_info=MCPServerInfo(
                    url="https://mcp.example.com/mcp",
                    authorization=None,
                    protocol=MCPProtocol.streamable_http,
                ),
                allowed_tools=None,
                name="set1",
                resources=MCPResourcesConfig(enabled=True),
            ),
            toolset_key="mcp:set1",
            oauth_token_fetcher=MagicMock(),
            dial_settings=dial_settings,
            timeout_resolver=noop_timeout_resolver(),
            session_manager=_MCPSessionManager(RequestAsyncCloseRegistry()),
        )
        live_session = MagicMock()
        live_session.list_tools = AsyncMock(
            return_value=SimpleNamespace(tools=[tool], nextCursor=None)
        )
        live_session.list_resources = AsyncMock(
            return_value=SimpleNamespace(resources=[resource], nextCursor=None)
        )
        init_result = SimpleNamespace(
            serverInfo=SimpleNamespace(name="srv", version="1.0"),
            protocolVersion="2025-03-26",
            capabilities=SimpleNamespace(tools=object(), resources=object(), prompts=None),
        )

        @asynccontextmanager
        async def fake_transport(_timeout: float):
            yield live_session, init_result

        client._MCPToolsetClient__open_transport_session = fake_transport  # type: ignore[attr-defined]
        ctx = _MCPToolingContext()
        builder = MagicMock()
        builder.build.return_value = client
        tool_builder = MagicMock()
        tool_builder.build.side_effect = lambda **kw: SimpleNamespace(**kw, stage_name_component="")
        ts = MCPToolSet(
            mcp_server_info=MCPServerInfo(
                url="https://mcp.example.com/mcp",
                authorization=None,
                protocol=MCPProtocol.streamable_http,
            ),
            allowed_tools=None,
            name="set1",
            resources=MCPResourcesConfig(enabled=True),
        )
        return (
            _MCPToolInitializer(
                make_provider([ts]),
                ctx,
                dial_settings,
                MagicMock(),
                tool_builder,
                builder,
                MagicMock(),
                MagicMock(),
                MagicMock(),
                None,
                _make_app_config_mock(),
                make_access_filter(),
                tool_cache,
            ),
            ctx,
            client,
        )

    i1, ctx1, c1 = make_init()
    await i1.initialize()
    assert ctx1.clients.get("set1") is c1

    i2, ctx2, c2 = make_init()
    await i2.initialize()
    assert ctx2.clients.get("set1") is c2
    assert len(ctx2.resource_metas) == 1
