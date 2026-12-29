"""Component test: the orchestrator calls tools of an MCP toolset (streamable HTTP)."""

from collections.abc import Generator

import pytest
from dirty_equals import IsList, IsPartialDict
from pydantic import TypeAdapter

from quickapp.config.application import (
    ApplicationConfig,
    OrchestratorConfig,
    OrchestratorDeploymentConfig,
)
from quickapp.config.prompt import PredefinedSystemPromptConfig
from quickapp.config.toolsets.toolset import ToolSet
from tests.component_tests.harness.case import ComponentCase
from tests.component_tests.harness.live_server import live_server
from tests.test_servers.mcp.mcp_test_server import mcp

RECORDING_MODEL = "gpt-4.1-2025-04-14"
MCP_PATH = "/mcp"


@pytest.fixture
def inventory_mcp_url() -> Generator[str]:
    with live_server(mcp.http_app(path=MCP_PATH, transport="streamable-http")) as base_url:
        yield base_url + MCP_PATH


def _config(mcp_url: str) -> ApplicationConfig:
    toolset = TypeAdapter(ToolSet).validate_python(
        {
            "type": "mcp",
            "name": "inventory",
            "description": "Warehouse inventory tools.",
            "mcp_server_info": {"url": mcp_url, "protocol": "streamable_http"},
        }
    )
    return ApplicationConfig(
        orchestrator=OrchestratorConfig(
            deployments=[OrchestratorDeploymentConfig(deployment_id=RECORDING_MODEL, default=True)],
            system_prompt=PredefinedSystemPromptConfig(template="gpt_prompt"),
        ),
        contexts=[],
        tool_sets=[toolset],
    )


def test_mcp_toolset_sums_parallel_stock_lookups(
    component: ComponentCase, inventory_mcp_url: str
) -> None:
    response = component.client.chat(
        _config(inventory_mcp_url),
        [
            {
                "role": "user",
                "content": (
                    "How many items of SKU-1 and SKU-2 are in stock together? "
                    "Look up the stock of each SKU. Answer with the total number only."
                ),
            }
        ],
    )

    assert response.ok, response.error
    lookups = response.calls_of("inventory_lookup_stock")
    assert lookups == IsList(
        {"args": {"sku": "SKU-1"}, "result": IsPartialDict(quantity=137)},
        {"args": {"sku": "SKU-2"}, "result": IsPartialDict(quantity=482)},
        check_order=False,
    )
    assert "619" in response.content
