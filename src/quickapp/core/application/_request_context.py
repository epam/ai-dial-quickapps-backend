from aidial_sdk.chat_completion import Choice, ResponseFormat
from aidial_sdk.chat_completion.request import Tool
from aidial_sdk.exceptions import InvalidRequestError

from quickapp.common import (
    ACCEPT_LANGUAGE,
    CLIENT_CHANNEL_ID,
    DIAL_API_KEY,
    DIAL_BEARER,
    REASONING_EFFORT,
    TIMEZONE_HEADER_VALUE,
    TOOL_CHOICE,
    ForwardedHeaders,
)
from quickapp.common.messages_mixin import MessagesMixin, RequestMessagesMixin
from quickapp.common.project_context import PROJECT_CONTEXT
from quickapp.common.tool_allowlist import ToolAllowlist
from quickapp.config.application import ORCHESTRATOR_DEPLOYMENT, ApplicationConfig

# The _RequestContext class serves as a temporary storage for data extracted from a request.
# It is filled by _QuickAppCompletion with values such as api_key, application_config, messages, and choice.
# The AppModule DI module then uses _RequestContext to provide dependencies (api_key, choice, application_config, choice)
# to other parts of the application during the request lifecycle.


_FORBIDDEN_FORWARDED_HEADERS = frozenset({"api-key", "authorization"})


def _validate_response_format(response_format: ResponseFormat | None) -> None:
    """Validate that response_format has the correct structure."""
    if response_format is None:
        return

    if response_format.type == "json_schema":
        if not hasattr(response_format, 'json_schema') or response_format.json_schema is None:
            raise InvalidRequestError(
                message="Invalid response format",
                display_message="When type is 'json_schema', the 'json_schema' field must be provided",
            )


def _validate_forwarded_headers(value: ForwardedHeaders) -> None:
    if not value:
        return
    forbidden = sorted({key.lower() for key in value} & _FORBIDDEN_FORWARDED_HEADERS)
    if forbidden:
        raise RuntimeError(
            f"Forwarded headers must not contain auth headers: {', '.join(forbidden)}"
        )


class _RequestContext(MessagesMixin, RequestMessagesMixin):
    _choice: Choice | None = None
    _api_key: DIAL_API_KEY | None = None
    _application_config: ApplicationConfig | None = None
    _bearer_set: bool = False
    _bearer: DIAL_BEARER = None
    _response_format: ResponseFormat | None = None
    _forwarded_headers: ForwardedHeaders | None = None
    _client_channel_id: CLIENT_CHANNEL_ID = None
    _tool_choice: TOOL_CHOICE = None
    _reasoning_effort: REASONING_EFFORT = None
    _extra_tools: list[Tool] | None = None
    _accept_language: ACCEPT_LANGUAGE = None
    _timezone_header_value: TIMEZONE_HEADER_VALUE = None
    _project_context: PROJECT_CONTEXT = None
    _tool_allowlist: ToolAllowlist | None = None
    _orchestrator_deployment: ORCHESTRATOR_DEPLOYMENT | None = None

    @property
    def orchestrator_deployment(self) -> ORCHESTRATOR_DEPLOYMENT:
        if self._orchestrator_deployment is None:
            raise RuntimeError("Orchestrator deployment is not set")
        return self._orchestrator_deployment

    @orchestrator_deployment.setter
    def orchestrator_deployment(self, value: ORCHESTRATOR_DEPLOYMENT) -> None:
        if self._orchestrator_deployment is not None:
            raise RuntimeError("Orchestrator deployment is already set")
        self._orchestrator_deployment = value

    @property
    def bearer(self) -> DIAL_BEARER:
        if not self._bearer_set:
            raise RuntimeError("Bearer is not set")
        return self._bearer

    @bearer.setter
    def bearer(self, bearer: DIAL_BEARER) -> None:
        if self._bearer_set:
            raise RuntimeError("Bearer is already set")
        self._bearer_set = True
        self._bearer = bearer

    @property
    def api_key(self) -> DIAL_API_KEY:
        if not self._api_key:
            raise RuntimeError("API key is not set")
        return self._api_key

    @api_key.setter
    def api_key(self, api_key: DIAL_API_KEY) -> None:
        if self._api_key:
            raise RuntimeError("API key is already set")
        self._api_key = api_key

    @property
    def application_config(self) -> ApplicationConfig:
        if not self._application_config:
            raise RuntimeError("Application config is not set")
        return self._application_config

    @application_config.setter
    def application_config(self, application_config: ApplicationConfig) -> None:
        if self._application_config:
            raise RuntimeError("Application config is already set")
        self._application_config = application_config

    @property
    def choice(self) -> Choice:
        if not self._choice:
            raise RuntimeError("Choice is not set")
        return self._choice

    @choice.setter
    def choice(self, choice: Choice) -> None:
        if self._choice:
            raise RuntimeError("Choice is already set")
        self._choice = choice

    @property
    def response_format(self) -> ResponseFormat | None:
        return self._response_format

    @response_format.setter
    def response_format(self, response_format: ResponseFormat | None) -> None:
        if self._response_format is not None:
            raise RuntimeError("Response format is already set")
        _validate_response_format(response_format)
        self._response_format = response_format

    @property
    def forwarded_headers(self) -> ForwardedHeaders:
        return self._forwarded_headers

    @forwarded_headers.setter
    def forwarded_headers(self, value: ForwardedHeaders) -> None:
        if self._forwarded_headers is not None:
            raise RuntimeError("Forwarded headers are already set")
        _validate_forwarded_headers(value)
        self._forwarded_headers = value

    @property
    def client_channel_id(self) -> CLIENT_CHANNEL_ID:
        return self._client_channel_id

    @client_channel_id.setter
    def client_channel_id(self, value: CLIENT_CHANNEL_ID) -> None:
        if self._client_channel_id is not None:
            raise RuntimeError("Client channel ID is already set")
        self._client_channel_id = value

    @property
    def tool_choice(self) -> TOOL_CHOICE:
        return self._tool_choice

    @tool_choice.setter
    def tool_choice(self, value: TOOL_CHOICE) -> None:
        if self._tool_choice is not None:
            raise RuntimeError("Tool choice is already set")
        self._tool_choice = value

    @property
    def reasoning_effort(self) -> REASONING_EFFORT:
        return self._reasoning_effort

    @reasoning_effort.setter
    def reasoning_effort(self, value: REASONING_EFFORT) -> None:
        if self._reasoning_effort is not None:
            raise RuntimeError("Reasoning effort is already set")
        self._reasoning_effort = value

    @property
    def extra_tools(self) -> list[Tool]:
        return self._extra_tools if self._extra_tools is not None else []

    @extra_tools.setter
    def extra_tools(self, value: list[Tool]) -> None:
        if self._extra_tools is not None:
            raise RuntimeError("Extra tools are already set")
        self._extra_tools = value

    @property
    def tool_allowlist(self) -> ToolAllowlist:
        return self._tool_allowlist if self._tool_allowlist is not None else ToolAllowlist()

    @tool_allowlist.setter
    def tool_allowlist(self, value: ToolAllowlist) -> None:
        if self._tool_allowlist is not None:
            raise RuntimeError("Tool allowlist is already set")
        self._tool_allowlist = value

    @property
    def accept_language(self) -> ACCEPT_LANGUAGE:
        return self._accept_language

    @accept_language.setter
    def accept_language(self, value: ACCEPT_LANGUAGE) -> None:
        if self._accept_language is not None:
            raise RuntimeError("Accept-Language is already set")
        self._accept_language = value

    @property
    def timezone_header_value(self) -> TIMEZONE_HEADER_VALUE:
        return self._timezone_header_value

    @timezone_header_value.setter
    def timezone_header_value(self, value: TIMEZONE_HEADER_VALUE) -> None:
        if self._timezone_header_value is not None:
            raise RuntimeError("Timezone header value is already set")
        self._timezone_header_value = value

    @property
    def project_context(self) -> PROJECT_CONTEXT:
        return self._project_context

    @project_context.setter
    def project_context(self, value: PROJECT_CONTEXT) -> None:
        if self._project_context is not None:
            raise RuntimeError("Project context is already set")
        self._project_context = value
