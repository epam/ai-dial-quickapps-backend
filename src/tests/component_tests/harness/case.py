from typing import Any

from quickapp.config.application import ApplicationConfig
from tests.component_tests.harness.app_client import AppClient
from tests.component_tests.harness.mcp_servers import McpServers
from tests.component_tests.harness.recording import Recording
from tests.component_tests.harness.response import AppResponse


class ComponentCase:
    """One component test: the app and its recorded Core traffic."""

    def __init__(self, client: AppClient, recorded: Recording, mcp_servers: McpServers) -> None:
        self.client = client
        self.recorded = recorded
        self._mcp_servers = mcp_servers

    def chat(self, config: ApplicationConfig, messages: str | list[dict[str, Any]]) -> AppResponse:
        """Send a chat request; a string is one user message. MCP test servers start as needed."""
        if isinstance(messages, str):
            messages = [{"role": "user", "content": messages}]
        return self.client.chat(self._mcp_servers.resolve(config), messages)
