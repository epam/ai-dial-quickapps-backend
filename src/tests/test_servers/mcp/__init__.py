"""Local MCP test servers by name.

A component-test app config points an MCP toolset at ``mcp_test_url(name)``, a placeholder on the
reserved ``.test`` domain; the harness starts that server live and swaps in its real URL.
"""

from urllib.parse import urlsplit

from fastmcp import FastMCP

from tests.test_servers.mcp.mcp_test_server import mcp as inventory_mcp

MCP_PATH = "/mcp"
MCP_TEST_SERVERS: dict[str, FastMCP] = {"inventory": inventory_mcp}
_PLACEHOLDER_SUFFIX = ".mcp.test"


def mcp_test_url(name: str) -> str:
    """The placeholder URL of the test server ``name``, e.g. ``http://inventory.mcp.test/mcp``."""
    assert name in MCP_TEST_SERVERS, f"Unknown MCP test server {name!r}"
    return f"http://{name}{_PLACEHOLDER_SUFFIX}{MCP_PATH}"


def mcp_test_server_name(url: str) -> str | None:
    """The test server a placeholder URL names, or ``None`` for any other URL."""
    host = urlsplit(url).hostname or ""
    return host.removesuffix(_PLACEHOLDER_SUFFIX) if host.endswith(_PLACEHOLDER_SUFFIX) else None
