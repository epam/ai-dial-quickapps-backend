"""DI smoke test: with the full AppFactory module set the envelope is wired in (or left out)
according to the app flag and the admin switch."""

from unittest.mock import MagicMock

import pytest
from fastapi import FastAPI
from fastapi_injector import InjectorMiddleware, RequestScopeOptions, attach_injector
from injector import Injector
from pydantic import SecretStr
from starlette.testclient import TestClient

from quickapp.app_factory import AppFactory
from quickapp.common.abstract.base_prompt_provider import PromptPartProvider
from quickapp.common.abstract.base_transformer import PreInvocationStage, PreInvocationTransformer
from quickapp.common.dial_settings import DialSettings
from quickapp.config.application import ApplicationConfig, Features
from quickapp.config.run_task import RunTaskConfig
from quickapp.config.untrusted_content import UntrustedContentEnvelopeConfig
from quickapp.core.agent.orchestrator_capabilities import OrchestratorCapabilities
from quickapp.core.application._request_context import _RequestContext
from quickapp.untrusted_content._prompt_provider import _UntrustedContentPromptProvider
from quickapp.untrusted_content._untrusted_content_envelope_transformer import (
    _UntrustedContentEnvelopeTransformer,
)
from tests.unit_tests.common.common import create_app_configuration


def _resolve(
    app_config: ApplicationConfig,
) -> tuple[list[str], list[str], list[PreInvocationStage]]:
    app = FastAPI()

    def configure(binder):
        binder.bind(ApplicationConfig, to=app_config)
        binder.bind(DialSettings, to=DialSettings(url="https://dial.local"))
        caps = MagicMock(spec=OrchestratorCapabilities)
        caps.input_attachment_types = []
        caps.deployment_id = "test-model"
        binder.bind(OrchestratorCapabilities, to=caps)

    injector = Injector(AppFactory.build_di_modules() + [configure])
    app.add_middleware(InjectorMiddleware, injector=injector)
    attach_injector(app, injector, RequestScopeOptions())

    @app.get("/ping")
    async def ping():
        ctx = injector.get(_RequestContext)
        ctx.api_key = SecretStr("test")
        ctx.bearer = SecretStr("test")
        ctx.messages = []
        ctx.orchestrator_deployment = MagicMock(deployment_id="test-model")
        transformers = injector.get(list[PreInvocationTransformer])
        prompt_parts = injector.get(list[PromptPartProvider])
        return {
            "transformers": [type(t).__name__ for t in transformers],
            "prompt_parts": [type(p).__name__ for p in prompt_parts],
            "stages": [t.stage.name for t in transformers],
        }

    with TestClient(app) as client:
        body = client.get("/ping").json()
    return body["transformers"], body["prompt_parts"], body["stages"]


def _config(enabled: bool | None) -> ApplicationConfig:
    config = create_app_configuration([])
    if enabled is not None:
        config.features = Features(
            untrusted_content_envelope=UntrustedContentEnvelopeConfig(enabled=enabled)
        )
    return config


@pytest.fixture(autouse=True)
def _preview_on(monkeypatch):
    monkeypatch.setenv("ENABLE_PREVIEW_FEATURES", "true")
    monkeypatch.delenv("ENFORCE_UNTRUSTED_CONTENT_ENVELOPE", raising=False)


def test_envelope_is_wired_when_the_app_enables_it():
    transformers, prompt_parts, stages = _resolve(_config(True))

    assert _UntrustedContentEnvelopeTransformer.__name__ in transformers
    assert _UntrustedContentPromptProvider.__name__ in prompt_parts
    assert PreInvocationStage.ENVELOPE.name in stages


@pytest.mark.parametrize("enabled", [None, False])
def test_envelope_is_not_wired_by_default(enabled):
    transformers, prompt_parts, _ = _resolve(_config(enabled))

    assert _UntrustedContentEnvelopeTransformer.__name__ not in transformers
    assert _UntrustedContentPromptProvider.__name__ not in prompt_parts


def test_admin_enforcement_wires_the_envelope_for_an_app_that_did_not_opt_in(monkeypatch):
    monkeypatch.setenv("ENFORCE_UNTRUSTED_CONTENT_ENVELOPE", "true")

    transformers, prompt_parts, _ = _resolve(_config(False))

    assert _UntrustedContentEnvelopeTransformer.__name__ in transformers
    assert _UntrustedContentPromptProvider.__name__ in prompt_parts


def test_envelope_module_is_skipped_without_preview_features(monkeypatch):
    monkeypatch.setenv("ENABLE_PREVIEW_FEATURES", "false")
    monkeypatch.setenv("ENFORCE_UNTRUSTED_CONTENT_ENVELOPE", "true")

    transformers, prompt_parts, _ = _resolve(_config(True))

    assert _UntrustedContentEnvelopeTransformer.__name__ not in transformers
    assert _UntrustedContentPromptProvider.__name__ not in prompt_parts


def test_envelope_resolves_with_the_run_task_tool_registered():
    """The transformer injects every registered tool, including ones that build child runs."""
    config = create_app_configuration([])
    config.features = Features(
        untrusted_content_envelope=UntrustedContentEnvelopeConfig(enabled=True),
        run_task=RunTaskConfig(enabled=True),
    )

    transformers, _, _ = _resolve(config)

    assert _UntrustedContentEnvelopeTransformer.__name__ in transformers
