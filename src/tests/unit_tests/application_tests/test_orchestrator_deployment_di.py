"""The orchestrator deployment the request context holds reaches DI consumers unchanged."""

from injector import Binder, Injector, Module

from quickapp.common import REASONING_EFFORT
from quickapp.config.application import ORCHESTRATOR_DEPLOYMENT, OrchestratorConfig
from quickapp.core.application import AppModule, _RequestContext


def test_selected_orchestrator_deployment_is_provided_from_the_request_context():
    config = OrchestratorConfig.model_validate(
        {
            "deployments": [
                {"deployment_id": "gpt", "default": True},
                {"deployment_id": "claude"},
            ]
        }
    )
    context = _RequestContext()
    context.orchestrator_deployment = config.deployments[1]

    class _ContextModule(Module):
        def configure(self, binder: Binder) -> None:
            binder.bind(_RequestContext, to=context)

    injector = Injector([AppModule(), _ContextModule()])

    assert injector.get(ORCHESTRATOR_DEPLOYMENT).deployment_id == "claude"


def test_request_reasoning_effort_is_provided_from_the_request_context():
    context = _RequestContext()
    context.reasoning_effort = "low"

    class _ContextModule(Module):
        def configure(self, binder: Binder) -> None:
            binder.bind(_RequestContext, to=context)

    injector = Injector([AppModule(), _ContextModule()])

    assert injector.get(REASONING_EFFORT) == "low"
