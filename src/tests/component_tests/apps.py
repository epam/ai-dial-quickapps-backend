"""Preconfigured app configs for component cases: real ``ApplicationConfig`` objects.

An MCP toolset takes the test server itself (e.g. ``inventory_mcp``); ``component.chat`` starts it
once per session and swaps in its live URL. A case that needs a variant copies one: ``INVENTORY.model_copy(update=...)``.
"""

from fastmcp import FastMCP
from pydantic import TypeAdapter

from quickapp.config.application import (
    ApplicationConfig,
    OrchestratorConfig,
    OrchestratorDeploymentConfig,
)
from quickapp.config.prompt import PredefinedSystemPromptConfig
from quickapp.config.toolsets.toolset import ToolSet
from tests.component_tests.harness.mcp_servers import mcp_placeholder_url
from tests.test_servers.mcp.mcp_test_server import mcp as inventory_mcp

RECORDING_MODEL = "gpt-4.1-2025-04-14"


def mcp_toolset(name: str, server: FastMCP | str, description: str = "") -> ToolSet:
    """An MCP toolset over streamable HTTP on a test server (or a plain URL); ``name`` prefixes
    its tool names."""
    url = server if isinstance(server, str) else mcp_placeholder_url(name, server)
    return TypeAdapter(ToolSet).validate_python(
        {
            "type": "mcp",
            "name": name,
            "description": description,
            "mcp_server_info": {"url": url, "protocol": "streamable_http"},
        }
    )


INVENTORY = ApplicationConfig(
    orchestrator=OrchestratorConfig(
        deployments=[OrchestratorDeploymentConfig(deployment_id=RECORDING_MODEL, default=True)],
        system_prompt=PredefinedSystemPromptConfig(template="gpt_prompt"),
    ),
    contexts=[],
    tool_sets=[
        mcp_toolset("inventory", inventory_mcp, "Warehouse inventory tools."),
    ],
)
"""The orchestrator with the inventory MCP test server."""
