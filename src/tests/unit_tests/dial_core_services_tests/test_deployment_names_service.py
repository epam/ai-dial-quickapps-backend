from unittest.mock import AsyncMock, MagicMock

import pytest
from aidial_client import AsyncDial, DialException
from aidial_client.types.deployment import DeploymentName

from quickapp.dial_core_services.deployment_names_service import DeploymentNamesCoreService
from tests.unit_tests.common.common import make_provider


def _service(list_names: AsyncMock) -> DeploymentNamesCoreService:
    client = MagicMock(spec=AsyncDial)
    client.deployments = MagicMock()
    client.deployments.list_names = list_names
    return DeploymentNamesCoreService(make_provider(client))


@pytest.mark.asyncio
async def test_lists_ids_of_all_requested_kinds() -> None:
    list_names = AsyncMock(
        return_value=[
            DeploymentName(id="gpt-4", object="model"),
            DeploymentName(id="applications/bucket/my%20app", object="application"),
            DeploymentName(id="dial-mcp-toolset", object="toolset"),
        ]
    )

    names = await _service(list_names).list_names()

    assert names == ["gpt-4", "applications/bucket/my%20app", "dial-mcp-toolset"]
    list_names.assert_awaited_once_with(types=["model", "application", "toolset"])


@pytest.mark.asyncio
async def test_empty_list_means_nothing_is_accessible() -> None:
    assert await _service(AsyncMock(return_value=[])).list_names() == []


@pytest.mark.asyncio
async def test_client_error_propagates() -> None:
    error = DialException(message="boom", status_code=500)

    with pytest.raises(DialException) as excinfo:
        await _service(AsyncMock(side_effect=error)).list_names()

    assert excinfo.value is error
