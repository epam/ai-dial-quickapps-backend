"""Component test: the orchestrator calls tools of an MCP toolset (streamable HTTP)."""

from dirty_equals import IsList, IsPartialDict

from tests.component_tests.apps import INVENTORY
from tests.component_tests.harness.case import ComponentCase


def test_mcp_toolset_sums_parallel_stock_lookups(component: ComponentCase) -> None:
    response = component.chat(
        INVENTORY,
        "How many items of SKU-1 and SKU-2 are in stock together? "
        "Look up the stock of each SKU. Answer with the total number only.",
    )

    assert response.ok, response.error
    lookups = response.calls_of("inventory_lookup_stock")
    assert lookups == IsList(
        {"args": {"sku": "SKU-1"}, "result": IsPartialDict(quantity=137)},
        {"args": {"sku": "SKU-2"}, "result": IsPartialDict(quantity=482)},
        check_order=False,
    )
    assert "619" in response.content
