import logging

from aidial_sdk.chat_completion import Message
from aidial_sdk.exceptions import InvalidRequestError
from injector import ProviderOf, inject

from quickapp.common._di_types import CLIENT_CHANNEL_HEADER, CLIENT_CHANNEL_ID, ForwardedHeaders
from quickapp.common.completion_inputs import CompletionInputs
from quickapp.common.feature_settings import FeatureSettings
from quickapp.common.project_context import extract_project_context
from quickapp.common.tool_fallback.catch_all_scanner import log_customised_catch_all_strategies
from quickapp.config.application import ApplicationConfig, OrchestratorDeploymentConfig
from quickapp.config.config_template_resolver import ConfigResolver
from quickapp.core.application._messages_setup import _MessagesSetup
from quickapp.core.application._request_context import _RequestContext

logger = logging.getLogger(__name__)


def _extract_client_channel_id(forwarded_headers: ForwardedHeaders) -> CLIENT_CHANNEL_ID:
    """Extract the client channel ID from forwarded headers (case-insensitive)."""
    if forwarded_headers:
        for key, value in forwarded_headers.items():
            if key.lower() == CLIENT_CHANNEL_HEADER.lower():
                return value
    return None


def _resolve_orchestrator_deployment(
    config: ApplicationConfig, pick: str | None
) -> OrchestratorDeploymentConfig:
    """The manifest entry the request runs on: the user's pick, else the default.

    A pick outside the manifest list is rejected here, before any initializer runs. Whether the
    user may access the model is left to DIAL Core, which refuses the call itself.
    """
    if pick is None:
        return config.orchestrator.default_deployment
    for candidate in config.orchestrator.deployments:
        if candidate.deployment_id == pick:
            return candidate
    message = f"Orchestrator model '{pick}' is not available for this application"
    raise InvalidRequestError(message=message, display_message=message)


@inject
class _RequestContextSetup:
    def __init__(
        self,
        context_provider: ProviderOf[_RequestContext],
        config_resolver: ConfigResolver,
        messages_setup: _MessagesSetup,
        feature_settings: FeatureSettings,
    ):
        self.__context_provider = context_provider
        self.__config_resolver = config_resolver
        self.__messages_setup = messages_setup
        self.__feature_settings = feature_settings

    async def setup_context(self, inputs: CompletionInputs) -> None:
        """Populate every request-scoped field that does not depend on
        initializer output (api_key, application_config, forwarded headers,
        choice, response_format). ``context.messages`` is populated later by
        :meth:`setup_messages`, which runs after initializers so that feature
        contexts are available to message transformers.
        """
        context = self.__context_provider.get()
        context.api_key = inputs.api_key
        context.bearer = inputs.bearer

        context.application_config = self.__config_resolver.resolve_config(
            inputs.application_config
        )
        log_customised_catch_all_strategies(context.application_config)
        context.orchestrator_deployment = _resolve_orchestrator_deployment(
            context.application_config, inputs.orchestrator_model
        )
        context.request_messages = inputs.messages
        context.forwarded_headers = inputs.forwarded_headers
        context.client_channel_id = _extract_client_channel_id(inputs.forwarded_headers)
        context.accept_language = inputs.accept_language
        context.timezone_header_value = inputs.timezone_header_value
        # Projects are a preview feature: without the flag the header is ignored.
        if self.__feature_settings.enable_preview_features:
            context.project_context = extract_project_context(inputs.forwarded_headers)
        if inputs.response_format:
            context.response_format = inputs.response_format
        if inputs.tool_choice is not None:
            context.tool_choice = inputs.tool_choice
        if inputs.reasoning_effort is not None:
            context.reasoning_effort = inputs.reasoning_effort
        if inputs.extra_tools:
            context.extra_tools = inputs.extra_tools
        context.tool_allowlist = inputs.tool_allowlist
        if inputs.choice:
            context.choice = inputs.choice

    async def setup_messages(self, messages: list[Message]) -> None:
        """Populate ``context.messages`` from the raw request messages and
        run the transformer chain over them. Called after initializers so
        transformers can see feature contexts populated during initialization.
        """
        context = self.__context_provider.get()
        external_tool_names = frozenset(t.function.name for t in context.extra_tools if t.function)
        self.__messages_setup.validate_external_tool_results(messages, external_tool_names)
        context.messages = self.__messages_setup.extract_tool_calls(messages)
        transformed = await self.__messages_setup.run_transformers(context.messages)
        context.replace_messages(transformed)
