"""Runs the initializer phases through the real module set, in the request state
``_QuickAppCompletion`` runs them in. Mocked unit tests can't catch an initializer that
reads request state (e.g. messages) before it is set."""

from unittest.mock import AsyncMock, MagicMock

import pytest
from aidial_sdk.chat_completion import Message, Role
from fastapi import FastAPI
from fastapi_injector import InjectorMiddleware, RequestScopeOptions, attach_injector
from injector import Binder, Injector
from pydantic import SecretStr
from starlette.testclient import TestClient

from quickapp.app_factory import AppFactory
from quickapp.common.base_initializer import InitializerType, invoke_initializers
from quickapp.common.dial_settings import DialSettings
from quickapp.common.initialization_issue import InitializationIssue
from quickapp.config.application import ApplicationConfig
from quickapp.config.hooks import HookEvent, ToolCallHookConfig
from quickapp.core.agent._orchestrator_deployment_initializer import (
    _OrchestratorDeploymentInitializer,
)
from quickapp.core.agent.orchestrator_capabilities import OrchestratorCapabilities
from quickapp.core.application._request_context import _RequestContext
from tests.unit_tests.common.common import create_app_configuration


def _run(app_config: ApplicationConfig, *, set_messages: bool, phase: InitializerType):
    def configure(binder: Binder) -> None:
        binder.bind(ApplicationConfig, to=app_config)
        binder.bind(DialSettings, to=DialSettings(url="https://dial.local"))
        caps = MagicMock(spec=OrchestratorCapabilities)
        caps.input_attachment_types = []
        caps.deployment_id = "test-model"
        binder.bind(OrchestratorCapabilities, to=caps)

    injector = Injector(AppFactory.build_di_modules() + [configure])
    app = FastAPI()
    app.add_middleware(InjectorMiddleware, injector=injector)
    attach_injector(app, injector, RequestScopeOptions())
    issues: list[InitializationIssue] = []

    @app.get("/run")
    async def run() -> dict:
        ctx = injector.get(_RequestContext)
        ctx.api_key = SecretStr("test")
        ctx.bearer = SecretStr("test")
        if set_messages:
            ctx.messages = [Message(role=Role.USER, content="hi")]
        await invoke_initializers(injector, phase, issues)
        return {}

    with TestClient(app) as client:
        assert client.get("/run").status_code == 200
    return issues


@pytest.fixture(autouse=True)
def _offline_orchestrator_deployment(monkeypatch):
    # The only initializer that calls DIAL Core over the network.
    monkeypatch.setattr(
        _OrchestratorDeploymentInitializer, "initialize", AsyncMock(return_value=[])
    )


def test_completion_phase_runs_before_messages_are_set():
    app_config = create_app_configuration([])
    app_config.hooks = [ToolCallHookConfig(event=HookEvent.ON_REQUEST_START, tool_name="missing")]

    issues = _run(app_config, set_messages=False, phase=InitializerType.completion)

    assert issues == []


def test_post_messages_phase_reports_a_hook_with_a_missing_tool():
    app_config = create_app_configuration([])
    app_config.hooks = [ToolCallHookConfig(event=HookEvent.ON_REQUEST_START, tool_name="missing")]

    issues = _run(app_config, set_messages=True, phase=InitializerType.post_messages)

    assert [i.subject for i in issues] == ["missing"]
