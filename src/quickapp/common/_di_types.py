from typing import Annotated

from aidial_sdk.chat_completion import Message, ResponseFormat
from aidial_sdk.chat_completion.request import ToolChoice
from openai.lib.azure import AsyncAzureOpenAI
from pydantic import SecretStr

DIAL_API_KEY = Annotated[SecretStr, "DIAL_API_KEY"]
DIAL_BEARER = Annotated[SecretStr | None, "DIAL_BEARER"]
RESPONSE_FORMAT = Annotated[ResponseFormat | None, "RESPONSE_FORMAT"]
TOOL_CHOICE = Annotated[ToolChoice | str | None, "TOOL_CHOICE"]
EXTERNAL_TOOL_NAMES = Annotated[frozenset[str], "EXTERNAL_TOOL_NAMES"]
ForwardedHeaders = Annotated[dict[str, str] | None, "ForwardedHeaders"]
CLIENT_CHANNEL_ID = Annotated[str | None, "CLIENT_CHANNEL_ID"]
CLIENT_CHANNEL_HEADER = "X-DIAL-CLIENT-CHANNEL-ID"
ORCHESTRATOR_AZURE_CLIENT = Annotated[AsyncAzureOpenAI, "ORCHESTRATOR_AZURE_CLIENT"]
DEPLOYMENT_AZURE_CLIENT = Annotated[AsyncAzureOpenAI, "DEPLOYMENT_AZURE_CLIENT"]
ACCEPT_LANGUAGE = Annotated[str | None, "ACCEPT_LANGUAGE"]
# The orchestrator deployment id the user picked in `custom_fields.configuration`, already consumed
# (stripped) from the request configuration. Unvalidated: resolve it through
# `OrchestratorModelResolver`.
ORCHESTRATOR_MODEL_PICK = Annotated[str | None, "ORCHESTRATOR_MODEL_PICK"]
TIMEZONE_HEADER = "X-Timezone"
# Raw, unvalidated value of the TIMEZONE_HEADER request header. Resolve it through
# the timestamp feature, never use it as a zone directly.
TIMEZONE_HEADER_VALUE = Annotated[str | None, "TIMEZONE_HEADER_VALUE"]
# Raw request messages, as they arrived. Available to initializers, which run
# before `_RequestContextSetup.setup_messages` populates `context.messages`.
REQUEST_MESSAGES = Annotated[list[Message], "REQUEST_MESSAGES"]
