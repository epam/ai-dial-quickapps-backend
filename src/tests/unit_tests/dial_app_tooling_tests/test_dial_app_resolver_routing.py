import pytest

from quickapp.config.tool_access_filter import ToolAccessFilterConfig
from quickapp.config.toolsets.dial_app import DialAppToolSet
from quickapp.dial_app_tooling._di_types import DialAppMetadataCacheService
from tests.unit_tests.common.common import (
    create_app_configuration,
    make_access_filter,
    make_deployment_names_service,
)

from ._helpers import make_metadata, make_resolver, make_tool_config


@pytest.mark.asyncio
async def test_mcp_branch_when_features_mcp_true():
    toolset = DialAppToolSet(name="app", deployment_id="dep")
    resolver, context, _, _ = make_resolver(
        toolsets=[toolset],
        metadata=make_metadata(mcp=True),
    )

    await resolver.resolve()

    assert len(context.resolved_mcp_toolsets) == 1
    assert len(context.resolved_deployment_tools) == 0
    assert not context.exceptions


@pytest.mark.asyncio
async def test_fallback_branch_when_features_mcp_false():
    toolset = DialAppToolSet(name="app", deployment_id="dep")
    resolver, context, _, _ = make_resolver(
        toolsets=[toolset],
        metadata=make_metadata(mcp=False),
        tool_config=make_tool_config(),
    )

    await resolver.resolve()

    assert len(context.resolved_mcp_toolsets) == 0
    assert len(context.resolved_deployment_tools) == 1


@pytest.mark.asyncio
async def test_fallback_branch_when_features_mcp_none():
    toolset = DialAppToolSet(name="app", deployment_id="dep")
    resolver, context, _, _ = make_resolver(
        toolsets=[toolset],
        metadata=make_metadata(mcp=None),
        tool_config=make_tool_config(),
    )

    await resolver.resolve()

    assert len(context.resolved_mcp_toolsets) == 0
    assert len(context.resolved_deployment_tools) == 1


@pytest.mark.asyncio
async def test_fallback_branch_when_features_absent():
    toolset = DialAppToolSet(name="app", deployment_id="dep")
    resolver, context, _, _ = make_resolver(
        toolsets=[toolset],
        metadata=make_metadata(with_features=False),
        tool_config=make_tool_config(),
    )

    await resolver.resolve()

    assert len(context.resolved_mcp_toolsets) == 0
    assert len(context.resolved_deployment_tools) == 1


@pytest.mark.asyncio
async def test_disabled_toolset_is_skipped():
    toolset = DialAppToolSet(name="app", deployment_id="dep", enabled=False)
    resolver, context, tool_config_service, _ = make_resolver(
        toolsets=[toolset],
        metadata=make_metadata(mcp=True),
    )

    await resolver.resolve()

    assert len(context.resolved_mcp_toolsets) == 0
    assert len(context.resolved_deployment_tools) == 0
    tool_config_service.get_deployment_metadata.assert_not_awaited()


@pytest.mark.asyncio
async def test_non_dial_app_toolsets_are_ignored():
    """The resolver only acts on DialAppToolSet entries; other types pass through."""
    from quickapp.config.toolsets.internal import InternalToolSet

    dial_app = DialAppToolSet(name="dial-app", deployment_id="dep")
    other = InternalToolSet(name="internal", tools=[])

    resolver, context, tool_config_service, _ = make_resolver(
        toolsets=[dial_app, other],
        metadata=make_metadata(mcp=True),
    )

    await resolver.resolve()

    # Only one metadata fetch — for the DialAppToolSet entry.
    assert tool_config_service.get_deployment_metadata.await_count == 1
    assert len(context.resolved_mcp_toolsets) == 1


def test_transport_defaults_to_auto():
    toolset = DialAppToolSet(name="app", deployment_id="dep")
    assert toolset.transport == "auto"


@pytest.mark.asyncio
async def test_inaccessible_deployment_is_skipped_without_metadata_fetch():
    app_config = create_app_configuration([])
    app_config.features.tool_access_filter = ToolAccessFilterConfig(enabled=True)
    names_service = make_deployment_names_service(["other-app"])
    resolver, context, tool_config_service, _ = make_resolver(
        toolsets=[DialAppToolSet(name="app", deployment_id="denied-app")],
        access_filter=make_access_filter(app_config, names_service),
    )

    await resolver.resolve()

    tool_config_service.get_deployment_metadata.assert_not_called()
    assert context.resolved_mcp_toolsets == []
    assert context.resolved_deployment_tools == []
    assert context.exceptions == []


@pytest.mark.asyncio
async def test_metadata_cache_reused_across_requests():
    metadata_cache = DialAppMetadataCacheService()
    toolset = DialAppToolSet(name="app", deployment_id="applications/bucket/my-app")

    resolver1, context1, svc1, _ = make_resolver(
        toolsets=[toolset],
        metadata=make_metadata(mcp=True),
        metadata_cache=metadata_cache,
    )
    await resolver1.resolve()

    resolver2, context2, svc2, _ = make_resolver(
        toolsets=[toolset],
        metadata=make_metadata(mcp=False),
        metadata_cache=metadata_cache,
    )
    await resolver2.resolve()

    svc1.get_deployment_metadata.assert_awaited_once_with("applications/bucket/my-app")
    svc2.get_deployment_metadata.assert_not_awaited()
    assert len(context1.resolved_mcp_toolsets) == 1
    assert len(context2.resolved_mcp_toolsets) == 1


@pytest.mark.asyncio
async def test_metadata_cache_expiry_reloads_updated_mcp_advertisement(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr("quickapp.common.cache.time.time", lambda: now[0])

    metadata_cache = DialAppMetadataCacheService(ttl=60.0)
    toolset = DialAppToolSet(name="app", deployment_id="applications/bucket/my-app")

    resolver1, context1, svc1, _ = make_resolver(
        toolsets=[toolset],
        metadata=make_metadata(mcp=False),
        tool_config=make_tool_config(),
        metadata_cache=metadata_cache,
    )
    await resolver1.resolve()
    assert len(context1.resolved_deployment_tools) == 1
    assert len(context1.resolved_mcp_toolsets) == 0
    assert svc1.get_deployment_metadata.await_count == 1

    # Advance past TTL and advertise MCP on the application.
    now[0] += 61.0
    resolver2, context2, svc2, _ = make_resolver(
        toolsets=[toolset],
        metadata=make_metadata(mcp=True),
        metadata_cache=metadata_cache,
    )
    await resolver2.resolve()

    svc2.get_deployment_metadata.assert_awaited_once_with("applications/bucket/my-app")
    assert len(context2.resolved_mcp_toolsets) == 1
    assert len(context2.resolved_deployment_tools) == 0
