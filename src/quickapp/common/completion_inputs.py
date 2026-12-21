from typing import Annotated

from aidial_sdk.chat_completion import Choice, Message, Request, ResponseFormat
from aidial_sdk.chat_completion.request import Tool
from aidial_sdk.deployment.configuration import ConfigurationRequest
from aidial_sdk.exceptions import InvalidRequestError
from pydantic import BaseModel, ConfigDict, Field, SecretStr, SkipValidation

from quickapp.common._di_types import (
    ACCEPT_LANGUAGE,
    REASONING_EFFORT,
    TIMEZONE_HEADER,
    TIMEZONE_HEADER_VALUE,
    TOOL_CHOICE,
    ForwardedHeaders,
)
from quickapp.common.dial_request_fields import ORCHESTRATOR_MODEL_KEY
from quickapp.common.forwarded_headers import extract_x_headers_from_request
from quickapp.common.tool_allowlist import ToolAllowlist
from quickapp.config.application import ApplicationConfig


class CompletionInputs(BaseModel):
    """Everything one completion run needs, independent of where it came from.

    The HTTP handler builds this from the SDK request; a delegated task builds it
    from values it already holds. Either way ``CompletionRunner`` sees the same shape.
    """

    model_config = ConfigDict(frozen=True, arbitrary_types_allowed=True)

    api_key: SecretStr
    bearer: SecretStr | None = None
    # Raw from HTTP, already resolved for a task; `_RequestContextSetup` resolves it either way.
    application_config: ApplicationConfig
    messages: list[Message] = Field(default_factory=list)
    # The SDK Choice is not a Pydantic model; it is passed through, never validated.
    choice: Annotated[Choice | None, SkipValidation] = None
    forwarded_headers: ForwardedHeaders = None
    accept_language: ACCEPT_LANGUAGE = None
    timezone_header_value: TIMEZONE_HEADER_VALUE = None
    response_format: ResponseFormat | None = None
    tool_choice: TOOL_CHOICE = None
    # Overrides the manifest value on the orchestrator call only; a delegated task never sets it.
    reasoning_effort: REASONING_EFFORT = None
    extra_tools: list[Tool] = Field(default_factory=list)
    # Only a completion request can carry a pick; a configuration request runs on the default.
    orchestrator_model: str | None = None
    # Never set from an HTTP request: only a delegated task narrows its own run.
    tool_allowlist: ToolAllowlist = Field(default_factory=ToolAllowlist)
    # Set only by a delegated task; tags its lifecycle logs.
    is_task: bool = False

    @classmethod
    async def from_request(
        cls,
        request: Request | ConfigurationRequest,
        choice: Choice | None = None,
        language_header: str | None = None,
    ) -> "CompletionInputs":
        """The only place the SDK request is read."""
        application_config = ApplicationConfig.model_validate(
            await request.request_dial_application_properties()
        )
        if not isinstance(request, Request):
            return cls(
                api_key=SecretStr(request.api_key),
                bearer=_bearer(request),
                application_config=application_config,
                choice=choice,
            )
        return cls(
            api_key=SecretStr(request.api_key),
            bearer=_bearer(request),
            application_config=application_config,
            messages=request.messages,
            choice=choice,
            forwarded_headers=extract_x_headers_from_request(request),
            accept_language=request.headers.get(language_header) if language_header else None,
            timezone_header_value=request.headers.get(TIMEZONE_HEADER),
            response_format=request.response_format,
            tool_choice=request.tool_choice,
            reasoning_effort=request.reasoning_effort.value if request.reasoning_effort else None,
            extra_tools=[t for t in request.tools or [] if isinstance(t, Tool)],
            orchestrator_model=_consume_orchestrator_model_pick(request),
        )


def _bearer(request: Request | ConfigurationRequest) -> SecretStr | None:
    return SecretStr(request.bearer_token) if request.bearer_token else None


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
