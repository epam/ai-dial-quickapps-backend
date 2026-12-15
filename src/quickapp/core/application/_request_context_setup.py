import logging

from aidial_sdk.chat_completion import Choice, Message, Request
from aidial_sdk.chat_completion.request import Tool
from aidial_sdk.deployment.configuration import ConfigurationRequest
from aidial_sdk.exceptions import InvalidRequestError
from injector import ProviderOf, inject
from pydantic import SecretStr

from quickapp.common._di_types import (
    CLIENT_CHANNEL_HEADER,
    CLIENT_CHANNEL_ID,
    TIMEZONE_HEADER,
    ForwardedHeaders,
)
from quickapp.common.dial_request_fields import ORCHESTRATOR_MODEL_KEY
from quickapp.common.feature_settings import FeatureSettings
from quickapp.common.forwarded_headers import extract_x_headers_from_request
from quickapp.common.project_context import extract_project_context
from quickapp.common.tool_fallback.catch_all_scanner import log_customised_catch_all_strategies
from quickapp.config.application import ApplicationConfig, OrchestratorDeploymentConfig
from quickapp.config.config_template_resolver import ConfigResolver

from ._messages_setup import _MessagesSetup
from ._proxy_settings import ProxySettings
from ._request_context import _RequestContext

logger = logging.getLogger(__name__)


def _extract_client_channel_id(forwarded_headers: ForwardedHeaders) -> CLIENT_CHANNEL_ID:
    """Extract the client channel ID from forwarded headers (case-insensitive)."""
    if forwarded_headers:
        for key, value in forwarded_headers.items():
            if key.lower() == CLIENT_CHANNEL_HEADER.lower():
                return value
    return None


def _consume_orchestrator_model_pick(request: Request) -> str | None:
    """Take the orchestrator model pick out of ``custom_fields.configuration``.

    The key is removed from the request so nothing downstream (tool parameter merging, an
    outbound model request) can forward it and trigger a 400 on a deployment that does not
    know the property.
    """
    custom_fields = request.custom_fields
    configuration = custom_fields.configuration if custom_fields else None
    if not configuration or ORCHESTRATOR_MODEL_KEY not in configuration:
        return None
    pick = configuration.pop(ORCHESTRATOR_MODEL_KEY)
    if pick is None:
        return None
    if not isinstance(pick, str) or not pick.strip():
        raise InvalidRequestError(
            message=f"Invalid '{ORCHESTRATOR_MODEL_KEY}' in custom_fields.configuration",
            display_message=f"'{ORCHESTRATOR_MODEL_KEY}' must be a non-empty string.",
        )
    return pick.strip()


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
        proxy_settings: ProxySettings,
        feature_settings: FeatureSettings,
    ):
        self.__context_provider = context_provider
        self.__config_resolver = config_resolver
        self.__messages_setup = messages_setup
        self.__proxy_settings = proxy_settings
        self.__feature_settings = feature_settings

    def __resolve_application_config(self, application_properties):
        application_config = ApplicationConfig.model_validate(application_properties)
        return self.__config_resolver.resolve_config(application_config)

    async def setup_context(
        self, request: Request | ConfigurationRequest, choice: Choice | None = None
    ) -> None:
        """Populate every request-scoped field that does not depend on
        initializer output (api_key, application_config, forwarded headers,
        choice, response_format). ``context.messages`` is populated later by
        :meth:`setup_messages`, which runs after initializers so that feature
        contexts are available to message transformers.
        """
        context = self.__context_provider.get()
        context.api_key = SecretStr(request.api_key)
        context.bearer = SecretStr(request.bearer_token) if request.bearer_token else None

        context.application_config = self.__resolve_application_config(
            await request.request_dial_application_properties()
        )
        log_customised_catch_all_strategies(context.application_config)
        # Only a completion request can carry a pick; a configuration request runs on the default.
        pick = _consume_orchestrator_model_pick(request) if isinstance(request, Request) else None
        context.orchestrator_deployment = _resolve_orchestrator_deployment(
            context.application_config, pick
        )
        if isinstance(request, Request):
            context.request_messages = request.messages
            context.forwarded_headers = extract_x_headers_from_request(request)
            context.client_channel_id = _extract_client_channel_id(context.forwarded_headers)
            context.accept_language = request.headers.get(self.__proxy_settings.language_header)
            context.timezone_header_value = request.headers.get(TIMEZONE_HEADER)
            # Projects are a preview feature: without the flag the header is ignored.
            if self.__feature_settings.enable_preview_features:
                context.project_context = extract_project_context(context.forwarded_headers)
            if request.response_format:
                context.response_format = request.response_format
            if request.tool_choice is not None:
                context.tool_choice = request.tool_choice
            if request.tools:
                context.extra_tools = [t for t in request.tools if isinstance(t, Tool)]
        if choice:
            context.choice = choice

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
