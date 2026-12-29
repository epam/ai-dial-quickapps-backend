"""MCP test servers in app configs: placeholders in the config, live servers at request time.

``ApplicationConfig`` holds a URL, not a server, so ``mcp_placeholder_url(name, server)`` puts
``http://<name>.mcp.test/mcp`` (reserved ``.test`` domain) into the config and remembers the server
behind it. ``McpServers`` starts each server once per test session and swaps in its live URL.
"""

from contextlib import ExitStack
from typing import Any
from urllib.parse import urlsplit

from fastmcp import FastMCP

from quickapp.config.application import ApplicationConfig
from tests.test_servers.live import live_server

MCP_PATH = "/mcp"
_PLACEHOLDER_SUFFIX = ".mcp.test"
_SERVERS: dict[str, FastMCP] = {}
"""Placeholder name → the server it stands for."""


def mcp_placeholder_url(name: str, server: FastMCP) -> str:
    """The placeholder URL standing for ``server``; one name always means one server."""
    known = _SERVERS.setdefault(name, server)
    assert known is server, f"MCP placeholder {name!r} already stands for another server"
    return f"http://{name}{_PLACEHOLDER_SUFFIX}{MCP_PATH}"


def _placeholder_name(url: str) -> str | None:
    host = urlsplit(url).hostname or ""
    return host.removesuffix(_PLACEHOLDER_SUFFIX) if host.endswith(_PLACEHOLDER_SUFFIX) else None


class McpServers:
    def __init__(self, stack: ExitStack) -> None:
        self._stack = stack
        self._urls: dict[str, str] = {}

    def url(self, name: str) -> str:
        """The live URL of the server behind placeholder ``name``; starts it on first use."""
        if name not in self._urls:
            app = _SERVERS[name].http_app(path=MCP_PATH, transport="streamable-http")
            self._urls[name] = self._stack.enter_context(live_server(app)) + MCP_PATH
        return self._urls[name]

    def resolve(self, config: ApplicationConfig) -> ApplicationConfig:
        """The config with every MCP placeholder replaced by its server's live URL."""
        data = config.model_dump(mode="json", exclude_none=True)
        for tool_set in data.get("tool_sets") or []:
            info: dict[str, Any] = tool_set.get("mcp_server_info") or {}
            name = _placeholder_name(info.get("url", ""))
            if name is not None:
                info["url"] = self.url(name)
        return ApplicationConfig.model_validate(data)
