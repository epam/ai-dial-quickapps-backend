"""Tests for _RequestContextSetup — verifying context fields are set on all request paths.

The SDK request is read by ``CompletionInputs.from_request``; ``setup_context`` only
sees the resulting inputs. Each test drives both so a request field is checked all
the way through to the context.
"""

import logging
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from aidial_sdk.chat_completion import Request
from aidial_sdk.chat_completion.request import (
    Function,
    ReasoningEffort,
    StaticFunction,
    StaticTool,
    Tool,
)
from aidial_sdk.deployment.configuration import ConfigurationRequest
from aidial_sdk.exceptions import InvalidRequestError

from quickapp.common.completion_inputs import CompletionInputs
from quickapp.common.feature_settings import FeatureSettings
from quickapp.config.application import OrchestratorConfig
from quickapp.core.application import _RequestContext
from quickapp.core.application._proxy_settings import ProxySettings
from quickapp.core.application._request_context_setup import _RequestContextSetup
from tests.unit_tests.common.common import create_app_configuration

_PATCH_MODEL_VALIDATE = patch(
    "quickapp.common.completion_inputs.ApplicationConfig.model_validate",
    return_value=create_app_configuration([]),
)


class _Setup:
    """Bundles the setup under test with the context it writes to."""

    def __init__(
        self,
        proxy_settings: ProxySettings | None = None,
        feature_settings: FeatureSettings | None = None,
        application_config: MagicMock | None = None,
    ) -> None:
        self.context = _RequestContext()
        context_provider = MagicMock()
        context_provider.get.return_value = self.context
        config_resolver = MagicMock()
        config_resolver.resolve_config.return_value = application_config or MagicMock()
        messages_setup = MagicMock()
        messages_setup.extract_tool_calls = MagicMock(return_value=[])
        messages_setup.run_transformers = AsyncMock(return_value=[])
        self.__language_header = (proxy_settings or ProxySettings()).language_header
        self.__setup = _RequestContextSetup(
            context_provider=context_provider,
            config_resolver=config_resolver,
            messages_setup=messages_setup,
            feature_settings=feature_settings or FeatureSettings(),
        )

    async def setup_context(self, request: MagicMock) -> None:
        with _PATCH_MODEL_VALIDATE:
            inputs = await CompletionInputs.from_request(
                request, language_header=self.__language_header
            )
        await self.__setup.setup_context(inputs)


def _make_setup(
    proxy_settings: ProxySettings | None = None,
    feature_settings: FeatureSettings | None = None,
    application_config: MagicMock | None = None,
) -> tuple[_Setup, _RequestContext]:
    setup = _Setup(proxy_settings, feature_settings, application_config)
    return setup, setup.context


def _make_chat_request(headers: dict | None = None) -> MagicMock:
    request = MagicMock(spec=Request)
    request.api_key = "test-key"
    request.bearer_token = "test-bearer"
    request.messages = []
    request.response_format = None
    request.tool_choice = None
    request.reasoning_effort = None
    request.tools = None
    request.custom_fields = None
    request.headers = headers or {}
    request.request_dial_application_properties = AsyncMock(return_value={})
    return request


def _make_config_request() -> MagicMock:
    request = MagicMock(spec=ConfigurationRequest)
    request.api_key = "test-key"
    request.bearer_token = None
    request.request_dial_application_properties = AsyncMock(return_value={})
    return request


@pytest.mark.asyncio
async def test_chat_request_sets_client_channel_id_from_header():
    setup, context = _make_setup()
    request = _make_chat_request(headers={"X-DIAL-CLIENT-CHANNEL-ID": "ch-123"})
    await setup.setup_context(request)
    assert context.client_channel_id == "ch-123"


@pytest.mark.asyncio
async def test_chat_request_sets_client_channel_id_none_when_no_header():
    setup, context = _make_setup()
    request = _make_chat_request(headers={})
    await setup.setup_context(request)
    assert context.client_channel_id is None


@pytest.mark.asyncio
async def test_configuration_request_sets_client_channel_id_none():
    setup, context = _make_setup()
    request = _make_config_request()
    await setup.setup_context(request)
    assert context.client_channel_id is None


@pytest.mark.asyncio
async def test_chat_request_sets_bearer_from_request_token():
    setup, context = _make_setup()
    request = _make_chat_request(headers={})
    await setup.setup_context(request)

    assert context.bearer is not None
    assert context.bearer.get_secret_value() == "test-bearer"


@pytest.mark.asyncio
async def test_configuration_request_sets_bearer_none():
    setup, context = _make_setup()
    request = _make_config_request()
    await setup.setup_context(request)

    assert context.bearer is None


@pytest.mark.asyncio
async def test_chat_request_handles_missing_bearer_token():
    setup, context = _make_setup()
    request = _make_chat_request(headers={})
    request.bearer_token = None
    await setup.setup_context(request)

    assert context.bearer is None


def test_extra_tools_defaults_to_empty_list():
    ctx = _RequestContext()
    assert ctx.extra_tools == []


@pytest.mark.asyncio
async def test_chat_request_reasoning_effort_is_stored_as_a_plain_string():
    setup, context = _make_setup()
    request = _make_chat_request()
    request.reasoning_effort = ReasoningEffort.LOW
    await setup.setup_context(request)
    assert context.reasoning_effort == "low"
    assert type(context.reasoning_effort) is str


@pytest.mark.asyncio
async def test_chat_request_without_reasoning_effort_leaves_it_unset():
    setup, context = _make_setup()
    await setup.setup_context(_make_chat_request())
    assert context.reasoning_effort is None


@pytest.mark.asyncio
async def test_configuration_request_does_not_set_reasoning_effort():
    setup, context = _make_setup()
    await setup.setup_context(_make_config_request())
    assert context.reasoning_effort is None


def test_reasoning_effort_setter_raises_on_double_set():
    ctx = _RequestContext()
    ctx.reasoning_effort = "low"
    with pytest.raises(RuntimeError, match="already set"):
        ctx.reasoning_effort = "high"


def test_extra_tools_setter_stores_tools():
    ctx = _RequestContext()
    tool = Tool(type="function", function=Function(name="my_tool"))
    ctx.extra_tools = [tool]
    assert len(ctx.extra_tools) == 1
    assert ctx.extra_tools[0].function.name == "my_tool"


def test_extra_tools_setter_raises_on_double_set():
    ctx = _RequestContext()
    ctx.extra_tools = []
    with pytest.raises(RuntimeError, match="already set"):
        ctx.extra_tools = []


@pytest.mark.asyncio
async def test_setup_context_extracts_tool_type_tools_from_request():
    setup, context = _make_setup()
    request = _make_chat_request()
    request.tools = [Tool(type="function", function=Function(name="ext_tool"))]
    await setup.setup_context(request)
    assert len(context.extra_tools) == 1
    assert context.extra_tools[0].function.name == "ext_tool"


@pytest.mark.asyncio
async def test_setup_context_excludes_static_tool_from_extra_tools():
    setup, context = _make_setup()
    request = _make_chat_request()
    tool = Tool(type="function", function=Function(name="ext_tool"))
    static = StaticTool(type="static_function", static_function=StaticFunction(name="srv_tool"))
    request.tools = [tool, static]
    await setup.setup_context(request)
    assert len(context.extra_tools) == 1
    assert context.extra_tools[0].function.name == "ext_tool"


@pytest.mark.asyncio
async def test_setup_context_leaves_extra_tools_empty_when_request_tools_none():
    setup, context = _make_setup()
    request = _make_chat_request()
    request.tools = None
    await setup.setup_context(request)
    assert context.extra_tools == []


@pytest.mark.asyncio
async def test_setup_context_does_not_set_extra_tools_for_configuration_request():
    setup, context = _make_setup()
    request = _make_config_request()
    await setup.setup_context(request)
    assert context.extra_tools == []


@pytest.mark.asyncio
async def test_chat_request_sets_accept_language_from_default_header():
    setup, context = _make_setup()
    request = _make_chat_request(headers={"accept-language": "fr"})
    await setup.setup_context(request)
    assert context.accept_language == "fr"


@pytest.mark.asyncio
async def test_chat_request_sets_accept_language_none_when_header_absent():
    setup, context = _make_setup()
    request = _make_chat_request(headers={})
    await setup.setup_context(request)
    assert context.accept_language is None


@pytest.mark.asyncio
async def test_chat_request_reads_accept_language_from_custom_header(monkeypatch):
    monkeypatch.setenv("PROXY_LANGUAGE_HEADER", "x-custom-locale")
    setup, context = _make_setup(proxy_settings=ProxySettings())
    request = _make_chat_request(headers={"x-custom-locale": "de"})
    await setup.setup_context(request)
    assert context.accept_language == "de"


@pytest.mark.asyncio
async def test_chat_request_stores_raw_timezone_header():
    setup, context = _make_setup()
    request = _make_chat_request(headers={"X-Timezone": " Europe/Kyiv "})
    await setup.setup_context(request)
    assert context.timezone_header_value == " Europe/Kyiv "


@pytest.mark.asyncio
async def test_chat_request_sets_timezone_header_none_when_absent():
    setup, context = _make_setup()
    request = _make_chat_request(headers={})
    await setup.setup_context(request)
    assert context.timezone_header_value is None


@pytest.mark.asyncio
async def test_timezone_header_is_stored_before_transformers_run():
    # The request-scoped TimeProvider is first resolved inside run_transformers,
    # so the header must already be on the context by then.
    context = _RequestContext()
    context_provider = MagicMock()
    context_provider.get.return_value = context
    seen: list[str | None] = []

    async def _capture(messages):
        seen.append(context.timezone_header_value)
        return messages

    messages_setup = MagicMock()
    messages_setup.extract_tool_calls = MagicMock(return_value=[])
    messages_setup.run_transformers = AsyncMock(side_effect=_capture)
    setup = _RequestContextSetup(
        context_provider=context_provider,
        config_resolver=MagicMock(),
        messages_setup=messages_setup,
        feature_settings=FeatureSettings(),
    )
    request = _make_chat_request(headers={"X-Timezone": "Europe/Kyiv"})
    with _PATCH_MODEL_VALIDATE:
        inputs = await CompletionInputs.from_request(request)
    await setup.setup_context(inputs)
    await setup.setup_messages([])
    assert seen == ["Europe/Kyiv"]


@pytest.mark.asyncio
async def test_configuration_request_does_not_set_accept_language():
    setup, context = _make_setup()
    request = _make_config_request()
    await setup.setup_context(request)
    assert context.accept_language is None


class TestProjectContext:
    @staticmethod
    async def _setup(headers: dict, preview: bool) -> _RequestContext:
        setup, context = _make_setup(
            feature_settings=FeatureSettings(ENABLE_PREVIEW_FEATURES=preview)
        )
        await setup.setup_context(_make_chat_request(headers=headers))
        return context

    @pytest.mark.asyncio
    async def test_header_sets_the_project_with_preview_on(self):
        context = await self._setup({"x-project-id": "projects/b/My Project"}, preview=True)

        assert context.project_context is not None
        assert context.project_context.url == "projects/b/My%20Project"

    @pytest.mark.asyncio
    async def test_header_is_ignored_with_preview_off(self):
        context = await self._setup({"x-project-id": "projects/b/p"}, preview=False)

        assert context.project_context is None

    @pytest.mark.asyncio
    async def test_no_header_means_no_project(self):
        context = await self._setup({}, preview=True)

        assert context.project_context is None

    @pytest.mark.asyncio
    async def test_malformed_header_means_no_project_and_a_warning(self, caplog):
        with caplog.at_level(logging.WARNING, logger="quickapp.common.project_context"):
            context = await self._setup({"x-project-id": "projects/b/../secret"}, preview=True)

        assert context.project_context is None
        assert "malformed x-project-id" in caplog.text
        assert "secret" not in caplog.text


class TestOrchestratorModelPick:
    @staticmethod
    def _request_with_configuration(configuration: dict | None) -> MagicMock:
        request = _make_chat_request()
        request.custom_fields = MagicMock(configuration=configuration)
        return request

    @staticmethod
    def _setup_with_models() -> tuple[_Setup, _RequestContext]:
        config = OrchestratorConfig.model_validate(
            {
                "deployments": [
                    {"deployment_id": "gpt", "default": True},
                    {"deployment_id": "claude"},
                ]
            }
        )
        return _make_setup(application_config=MagicMock(orchestrator=config))

    @pytest.mark.asyncio
    async def test_pick_is_consumed_stripped_and_resolved_to_its_entry(self):
        configuration = {"orchestrator_model": "claude", "other": 1}
        setup, context = self._setup_with_models()

        await setup.setup_context(self._request_with_configuration(configuration))

        assert context.orchestrator_deployment.deployment_id == "claude"
        assert configuration == {"other": 1}

    @pytest.mark.asyncio
    @pytest.mark.parametrize("configuration", [None, {}, {"other": 1}])
    async def test_no_pick_resolves_to_the_default(self, configuration):
        setup, context = self._setup_with_models()

        await setup.setup_context(self._request_with_configuration(configuration))

        assert context.orchestrator_deployment.deployment_id == "gpt"

    @pytest.mark.asyncio
    async def test_configuration_request_resolves_to_the_default(self):
        setup, context = self._setup_with_models()

        await setup.setup_context(_make_config_request())

        assert context.orchestrator_deployment.deployment_id == "gpt"

    @pytest.mark.asyncio
    async def test_unlisted_pick_is_rejected_naming_only_the_value(self):
        setup, _ = self._setup_with_models()

        with pytest.raises(InvalidRequestError) as error:
            await setup.setup_context(
                self._request_with_configuration({"orchestrator_model": "llama"})
            )

        assert "llama" in error.value.message
        assert "claude" not in error.value.message

    @pytest.mark.asyncio
    @pytest.mark.parametrize("value", ["", "  ", 5, ["a"]])
    async def test_invalid_pick_is_rejected(self, value):
        setup, _ = self._setup_with_models()

        with pytest.raises(InvalidRequestError):
            await setup.setup_context(
                self._request_with_configuration({"orchestrator_model": value})
            )
