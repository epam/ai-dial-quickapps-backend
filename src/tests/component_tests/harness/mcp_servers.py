"""The MCP test servers of one test session, each started live on first use."""

from contextlib import ExitStack
from typing import Any

from quickapp.config.application import ApplicationConfig
from tests.test_servers.live import live_server
from tests.test_servers.mcp import MCP_PATH, MCP_TEST_SERVERS, mcp_test_server_name


class McpServers:
    def __init__(self, stack: ExitStack) -> None:
        self._stack = stack
        self._urls: dict[str, str] = {}

    def url(self, name: str) -> str:
        """The live URL of the test server ``name``; starts it on first use."""
        if name not in self._urls:
            server = MCP_TEST_SERVERS[name]
            app = server.http_app(path=MCP_PATH, transport="streamable-http")
            self._urls[name] = self._stack.enter_context(live_server(app)) + MCP_PATH
        return self._urls[name]

    def resolve(self, config: ApplicationConfig) -> ApplicationConfig:
        """The config with every ``mcp_test_url(...)`` placeholder replaced by the live URL."""
        data = config.model_dump(mode="json", exclude_none=True)
        for tool_set in data.get("tool_sets") or []:
            info: dict[str, Any] = tool_set.get("mcp_server_info") or {}
            name = mcp_test_server_name(info.get("url", ""))
            if name is not None:
                info["url"] = self.url(name)
        return ApplicationConfig.model_validate(data)
