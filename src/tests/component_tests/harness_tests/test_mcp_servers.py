"""Unit tests of resolving MCP test-server placeholders in an app config."""

from contextlib import ExitStack

import pytest

from tests.component_tests.apps import INVENTORY, mcp_toolset
from tests.component_tests.harness.mcp_servers import McpServers
from tests.test_servers.live import is_live
from tests.test_servers.mcp import mcp_test_url


def test_placeholders_become_live_urls_and_each_server_starts_once() -> None:
    other = mcp_toolset("external", "https://mcp.example.com/mcp")
    config = INVENTORY.model_copy(update={"tool_sets": [*INVENTORY.tool_sets, other]})

    with ExitStack() as stack:
        servers = McpServers(stack)
        resolved = servers.resolve(config)
        urls = [str(t.mcp_server_info.url) for t in resolved.tool_sets]

        assert is_live(urls[0]) and urls[0].endswith("/mcp")
        assert urls[1] == "https://mcp.example.com/mcp"
        assert servers.url("inventory") == urls[0]


def test_unknown_test_server_name_fails() -> None:
    with pytest.raises(AssertionError, match="Unknown MCP test server"):
        mcp_test_url("billing")
