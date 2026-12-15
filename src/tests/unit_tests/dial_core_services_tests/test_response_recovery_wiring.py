"""DI wiring for the Core refusal recovery: the app's ``AsyncDial`` sends through
``RecoveringHttpClient`` with the bound ``ResponseRecovery`` handlers."""

from unittest.mock import MagicMock

from aidial_client import AsyncDial
from fastapi_injector import Injected
from injector import Binder, InstanceProvider, Module
from pydantic import SecretStr
from starlette.testclient import TestClient

from quickapp.common.dial_settings import DialSettings
from quickapp.core.application import AppModule, _RequestContext
from quickapp.dial_core_services._resource_consent_recovery import ResourceConsentRecovery
from quickapp.dial_core_services.dial_core_services_module import DialCoreServicesModule
from quickapp.dial_core_services.recovering_http_client import RecoveringHttpClient
from quickapp.dial_core_services.response_recovery import ResponseRecovery
from quickapp.shared.config_resolvers.tool_timeout_resolver import ToolTimeoutResolver
from tests.unit_tests.common.common import create_test_app


class _StubRequestModule(Module):
    def configure(self, binder: Binder) -> None:
        context = _RequestContext()
        context.api_key = SecretStr("key")
        context.bearer = None
        context.client_channel_id = "channel"
        binder.bind(_RequestContext, to=InstanceProvider(context))
        binder.bind(
            DialSettings,
            to=InstanceProvider(DialSettings(url="http://core", api_version="2025-01-01-preview")),
        )
        timeout_resolver = MagicMock(spec=ToolTimeoutResolver)
        timeout_resolver.resolve.return_value = 42.0
        binder.bind(ToolTimeoutResolver, to=InstanceProvider(timeout_resolver))


def _app():
    return create_test_app([AppModule(), DialCoreServicesModule(), _StubRequestModule()])


def test_recoveries_are_bound_with_resource_consent():
    app = _app()

    @app.get("/recoveries")
    async def recoveries(
        bound: list[ResponseRecovery] = Injected(list[ResponseRecovery]),
    ) -> list[str]:
        return [type(r).__name__ for r in bound]

    response = TestClient(app).get("/recoveries")

    assert response.status_code == 200
    assert response.json() == [ResourceConsentRecovery.__name__]


def test_async_dial_sends_through_the_recovering_client_with_the_tool_timeout():
    app = _app()

    @app.get("/dial")
    async def dial(async_dial: AsyncDial = Injected(AsyncDial)) -> dict:
        internal = async_dial._http_client.internal_http_client
        assert isinstance(internal, RecoveringHttpClient)
        return {"read_timeout": internal.timeout.read, "dial_timeout": async_dial._timeout.read}

    response = TestClient(app).get("/dial")

    assert response.status_code == 200
    assert response.json() == {"read_timeout": 42.0, "dial_timeout": 42.0}
