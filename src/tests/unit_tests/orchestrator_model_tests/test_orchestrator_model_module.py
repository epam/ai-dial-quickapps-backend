from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import Request
from fastapi_injector import Injected, request_scope
from injector import Binder, Module
from starlette.testclient import TestClient

from quickapp.common.base_initializer import ConfigurationInitializer
from quickapp.config.application import ApplicationConfig, OrchestratorConfig
from quickapp.core.agent import OrchestratorDeploymentCacheService
from quickapp.core.application import Configuration
from quickapp.core.orchestrator_model import OrchestratorModelModule
from quickapp.core.orchestrator_model._options_initializer import (
    _OrchestratorModelOptionsInitializer,
)
from quickapp.dial_core_services.tool_config_service import ToolConfigCoreService
from quickapp.shared.user_access import DeploymentAccess
from tests.unit_tests.common.common import create_app_configuration, create_test_app


async def _options(deployments: list[dict]) -> _OrchestratorModelOptionsInitializer:
    access = MagicMock(is_accessible=AsyncMock(return_value=True))
    options = _OrchestratorModelOptionsInitializer(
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

    [configuration] = OrchestratorModelModule()._provide_model_configuration(options)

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
    assert OrchestratorModelModule()._provide_model_configuration(options) == []


@pytest.mark.asyncio
async def test_options_are_the_configuration_initializer():
    options = await _options([{"deployment_id": "gpt"}])
    assert OrchestratorModelModule()._provide_configuration_initializers(options) == [options]


class _StubDependenciesModule(Module):
    """Binds what the options initializer takes from the rest of the app."""

    def configure(self, binder: Binder) -> None:
        config = create_app_configuration([])
        config.orchestrator = OrchestratorConfig(
            deployments=[
                {"deployment_id": "gpt", "default": True, "display_name": "GPT-4o"},
                {"deployment_id": "claude", "display_name": "Claude Sonnet"},
            ]
        )
        access = MagicMock(is_accessible=AsyncMock(return_value=True))
        binder.bind(ApplicationConfig, to=lambda: config, scope=request_scope)
        binder.bind(DeploymentAccess, to=lambda: access, scope=request_scope)
        binder.bind(
            ToolConfigCoreService,
            to=lambda: MagicMock(spec=ToolConfigCoreService),
            scope=request_scope,
        )
        binder.bind(
            OrchestratorDeploymentCacheService,
            to=lambda: MagicMock(spec=OrchestratorDeploymentCacheService),
            scope=request_scope,
        )


def test_picker_reads_the_options_the_configuration_step_filled():
    """The `/configuration` initializer and the property provider share one request-scoped object."""
    app = create_test_app([OrchestratorModelModule(), _StubDependenciesModule()])

    @app.get("/configuration")
    async def configuration(
        request: Request,
        initializers: list[ConfigurationInitializer] = Injected(list[ConfigurationInitializer]),
    ) -> dict:
        for initializer in initializers:
            await initializer.initialize()
        # Resolved after the initializers ran, as the real `/configuration` handler does.
        [picker] = request.app.state.injector.get(list[Configuration])
        return dict(picker)

    body = TestClient(app).get("/configuration").json()

    assert body["properties"]["orchestrator_model"]["oneOf"] == [
        {"const": "gpt", "title": "GPT-4o"},
        {"const": "claude", "title": "Claude Sonnet"},
    ]
    assert body["properties"]["orchestrator_model"]["default"] == "gpt"
