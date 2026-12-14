from unittest.mock import MagicMock

import pytest

from quickapp.config.tool_discovery import ToolDiscoveryConfig
from quickapp.tool_discovery._tool_search_hint_prompt_provider import _ToolSearchHintPromptProvider


def _make_provider(
    toolset_summaries: list[dict[str, str | int | None]], proxy_execution: bool = False
) -> _ToolSearchHintPromptProvider:
    config = MagicMock()
    config.orchestrator.tool_discovery = ToolDiscoveryConfig(
        enabled=True, service_model="m", proxy_execution=proxy_execution
    )
    return _ToolSearchHintPromptProvider(toolset_summaries, config)


@pytest.mark.asyncio
async def test_get_prompt_part_points_to_the_proxy_tool_when_proxy_execution_is_on():
    provider = _make_provider([], proxy_execution=True)

    part = await provider.get_prompt_part()

    assert "internal_execute_deferred_tool" in part


@pytest.mark.asyncio
async def test_get_prompt_part_does_not_mention_the_proxy_tool_by_default():
    provider = _make_provider([])

    part = await provider.get_prompt_part()

    assert "internal_execute_deferred_tool" not in part


@pytest.mark.asyncio
async def test_get_prompt_part_mentions_internal_tool_search():
    provider = _make_provider([])

    part = await provider.get_prompt_part()

    assert "internal_tool_search" in part


@pytest.mark.asyncio
async def test_get_prompt_part_omits_toolset_list_when_nothing_deferred():
    provider = _make_provider([])

    part = await provider.get_prompt_part()

    assert "Additional toolsets available for discovery" not in part


@pytest.mark.asyncio
async def test_get_prompt_part_appends_deferred_toolset_summaries():
    provider = _make_provider(
        [
            {"name": "salesforce", "description": "Query Salesforce records", "tool_count": 12},
            {"name": "internal-utils", "description": None, "tool_count": 1},
        ]
    )

    part = await provider.get_prompt_part()

    assert "Additional toolsets available for discovery:" in part
    assert "- salesforce. Available tools: 12. Query Salesforce records" in part
    assert "- internal-utils. Available tools: 1." in part
