"""Unit tests of MCP test servers in app configs."""

from contextlib import ExitStack

import pytest
from fastmcp import FastMCP

from tests.component_tests.apps import INVENTORY, mcp_toolset
from tests.component_tests.harness.mcp_servers import McpServers, mcp_placeholder_url
from tests.test_servers.live import is_live
from tests.test_servers.mcp.mcp_test_server import mcp as inventory_mcp


def test_placeholders_become_live_urls_and_each_server_starts_once() -> None:
    external = mcp_toolset("external", "https://mcp.example.com/mcp")
    config = INVENTORY.model_copy(update={"tool_sets": [*INVENTORY.tool_sets, external]})

    with ExitStack() as stack:
        servers = McpServers(stack)
        urls = [str(t.mcp_server_info.url) for t in servers.resolve(config).tool_sets]

        assert is_live(urls[0]) and urls[0].endswith("/mcp")
        assert urls[1] == "https://mcp.example.com/mcp"
        assert servers.url("inventory") == urls[0]


def test_one_placeholder_name_stands_for_one_server() -> None:
    assert mcp_placeholder_url("inventory", inventory_mcp) == "http://inventory.mcp.test/mcp"
    with pytest.raises(AssertionError, match="already stands for another server"):
        mcp_placeholder_url("inventory", FastMCP("another"))
