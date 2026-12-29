"""Preconfigured app configs for component cases: real ``ApplicationConfig`` objects.

An MCP toolset points at ``mcp_test_url(name)``; ``component.chat`` starts that test server and
swaps in its live URL. A case that needs a variant copies one: ``INVENTORY.model_copy(update=...)``.
"""

from pydantic import TypeAdapter

from quickapp.config.application import (
    ApplicationConfig,
    OrchestratorConfig,
    OrchestratorDeploymentConfig,
)
from quickapp.config.prompt import PredefinedSystemPromptConfig
from quickapp.config.toolsets.toolset import ToolSet
from tests.test_servers.mcp import mcp_test_url

RECORDING_MODEL = "gpt-4.1-2025-04-14"


def mcp_toolset(name: str, url: str, description: str = "") -> ToolSet:
    """An MCP toolset over streamable HTTP; ``name`` prefixes its tool names."""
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
        mcp_toolset("inventory", mcp_test_url("inventory"), "Warehouse inventory tools."),
    ],
)
"""The orchestrator with the inventory MCP test server."""
