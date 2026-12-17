from unittest.mock import MagicMock, patch

import openai
from pydantic import SecretStr

from quickapp.dial_core_services.core_http_pool import CoreHttpPool
from quickapp.shared.deployment_client.deployment_client_module import DeploymentClientModule
from tests.unit_tests.common.common import noop_timeout_resolver


def _core_http_pool() -> MagicMock:
    """A pool that lets the openai client build its own ``http_client``."""
    pool = MagicMock(spec=CoreHttpPool)
    pool.openai_http_client.return_value = None
    return pool


def test_provide_deployment_openai_client_applies_resolved_timeout():
    module = DeploymentClientModule()
    dial_settings = MagicMock(url="https://dial.example", api_version="2024-05-01-preview")
    api_key = SecretStr("test-key")
    resolver = noop_timeout_resolver(value=42.0)

    client = module.provide_deployment_openai_client(
        dial_settings=dial_settings,
        api_key=api_key,
        forwarded_headers=None,
        timeout_resolver=resolver,
        bearer=None,
        core_http_pool=_core_http_pool(),
    )

    expected = openai.Timeout(connect=5.0, read=42.0, write=42.0, pool=42.0)
    assert client.timeout == expected
    resolver.resolve.assert_called_once()


def test_provide_deployment_openai_client_forwards_bearer_to_default_headers():
    module = DeploymentClientModule()
    dial_settings = MagicMock(url="https://dial.example", api_version="2024-05-01-preview")
    api_key = SecretStr("test-key")
    resolver = noop_timeout_resolver(value=42.0)

    with patch(
        "quickapp.shared.deployment_client.deployment_client_module.AsyncAzureOpenAI"
    ) as openai_client:
        openai_client.return_value = MagicMock()

        module.provide_deployment_openai_client(
            dial_settings=dial_settings,
            api_key=api_key,
            forwarded_headers={"X-Request-Id": "req-1"},
            timeout_resolver=resolver,
            bearer=SecretStr("incoming-token"),
            core_http_pool=_core_http_pool(),
        )

    expected_timeout = openai.Timeout(connect=5.0, read=42.0, write=42.0, pool=42.0)
    assert openai_client.call_args.kwargs["default_headers"] == {
        "X-Request-Id": "req-1",
        "Authorization": "Bearer incoming-token",
    }
    assert openai_client.call_args.kwargs["timeout"] == expected_timeout
    resolver.resolve.assert_called_once()


def test_provide_deployment_openai_client_handles_missing_bearer_without_authorization_header():
    module = DeploymentClientModule()
    dial_settings = MagicMock(url="https://dial.example", api_version="2024-05-01-preview")
    api_key = SecretStr("test-key")

    with patch(
        "quickapp.shared.deployment_client.deployment_client_module.AsyncAzureOpenAI"
    ) as openai_client:
        openai_client.return_value = MagicMock()

        module.provide_deployment_openai_client(
            dial_settings=dial_settings,
            api_key=api_key,
            forwarded_headers={"X-Request-Id": "req-1"},
            timeout_resolver=noop_timeout_resolver(),
            bearer=None,
            core_http_pool=_core_http_pool(),
        )

    assert openai_client.call_args.kwargs["default_headers"] == {"X-Request-Id": "req-1"}


def test_provide_deployment_openai_client_sends_through_the_shared_pool():
    pool = _core_http_pool()
    pool.openai_http_client.return_value = shared_client = MagicMock()

    with patch(
        "quickapp.shared.deployment_client.deployment_client_module.AsyncAzureOpenAI"
    ) as openai_client:
        DeploymentClientModule().provide_deployment_openai_client(
            dial_settings=MagicMock(url="https://dial.example", api_version="v"),
            api_key=SecretStr("test-key"),
            forwarded_headers={},
            timeout_resolver=noop_timeout_resolver(value=42.0),
            bearer=None,
            core_http_pool=pool,
        )

    assert openai_client.call_args.kwargs["http_client"] is shared_client
