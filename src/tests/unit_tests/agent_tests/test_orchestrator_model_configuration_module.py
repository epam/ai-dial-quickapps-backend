from unittest.mock import AsyncMock, MagicMock

import pytest

from quickapp.config.application import OrchestratorConfig
from quickapp.core.agent.orchestrator_model_configuration_module import (
    OrchestratorModelConfigurationModule,
)
from quickapp.core.agent.orchestrator_model_resolver import OrchestratorModelResolver


async def _resolver(deployments: list[dict]) -> OrchestratorModelResolver:
    access = MagicMock(is_accessible=AsyncMock(return_value=True))
    resolver = OrchestratorModelResolver(
        app_config=MagicMock(orchestrator=OrchestratorConfig(deployments=deployments)),
        pick=None,
        access=access,
        tool_config_service=MagicMock(),
        deployment_cache=MagicMock(
            fetch_metadata=AsyncMock(return_value=MagicMock(display_name=None))
        ),
    )
    await resolver.initialize()
    return resolver


@pytest.mark.asyncio
async def test_multiple_models_advertise_a_oneof_property():
    resolver = await _resolver(
        [
            {"deployment_id": "gpt", "default": True, "display_name": "GPT-4o"},
            {"deployment_id": "claude", "display_name": "Claude Sonnet"},
        ]
    )

    [configuration] = OrchestratorModelConfigurationModule()._provide_model_configuration(resolver)

    assert configuration == {
        "properties": {
            "orchestrator_model": {
                "title": "Model",
                "type": "string",
                "oneOf": [
                    {"const": "gpt", "title": "GPT-4o"},
                    {"const": "claude", "title": "Claude Sonnet"},
                ],
                "default": "gpt",
            }
        }
    }


@pytest.mark.asyncio
async def test_single_model_advertises_nothing():
    resolver = await _resolver([{"deployment_id": "gpt"}])
    assert OrchestratorModelConfigurationModule()._provide_model_configuration(resolver) == []


@pytest.mark.asyncio
async def test_resolver_is_the_configuration_initializer():
    resolver = await _resolver([{"deployment_id": "gpt"}])
    assert OrchestratorModelConfigurationModule()._provide_configuration_initializers(resolver) == [
        resolver
    ]
