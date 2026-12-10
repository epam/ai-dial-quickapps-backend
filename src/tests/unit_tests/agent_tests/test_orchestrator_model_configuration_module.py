from unittest.mock import AsyncMock, MagicMock

import pytest

from quickapp.config.application import OrchestratorConfig
from quickapp.core.agent.orchestrator_model_configuration_module import (
    OrchestratorModelConfigurationModule,
)
from quickapp.core.agent.orchestrator_model_options import OrchestratorModelOptions


async def _options(deployments: list[dict]) -> OrchestratorModelOptions:
    access = MagicMock(is_accessible=AsyncMock(return_value=True))
    options = OrchestratorModelOptions(
        app_config=MagicMock(orchestrator=OrchestratorConfig(deployments=deployments)),
        access=access,
        tool_config_service=MagicMock(),
        deployment_cache=MagicMock(
            fetch_metadata=AsyncMock(return_value=MagicMock(display_name=None))
        ),
    )
    await options.initialize()
    return options


@pytest.mark.asyncio
async def test_multiple_models_advertise_a_oneof_property():
    options = await _options(
        [
            {"deployment_id": "gpt", "default": True, "display_name": "GPT-4o"},
            {"deployment_id": "claude", "display_name": "Claude Sonnet"},
        ]
    )

    [configuration] = OrchestratorModelConfigurationModule()._provide_model_configuration(options)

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
    options = await _options([{"deployment_id": "gpt"}])
    assert OrchestratorModelConfigurationModule()._provide_model_configuration(options) == []


@pytest.mark.asyncio
async def test_options_are_the_configuration_initializer():
    options = await _options([{"deployment_id": "gpt"}])
    assert OrchestratorModelConfigurationModule()._provide_configuration_initializers(options) == [
        options
    ]
