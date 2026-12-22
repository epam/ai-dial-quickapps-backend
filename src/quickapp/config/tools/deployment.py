from typing import Literal

from pydantic import BaseModel, Field

from quickapp.config.dial_deployment import DialDeploymentToolConfig
from quickapp.config.prompt import ToolSystemPromptConfig
from quickapp.config.tools.base import (
    BaseOpenAITool,
    ConfigurableSchemaArray,
    ConfigurableSchemaSimpleType,
    JsonSchemaSimpleType,
    JsonTypeEnum,
    OpenAiToolConfig,
)
from quickapp.config.tools.display.paramenter import (
    FormattedParameterConfig,
    ParameterDisplayConfig,
)

DEFAULT_QUERY_PARAM = ConfigurableSchemaSimpleType(
    type=JsonTypeEnum.string,
    description="Query prompt to the tool",
    display=ParameterDisplayConfig(
        stage=FormattedParameterConfig(show_value_in_stage_title=True, name="**Prompt:** ")
    ),
)

DEFAULT_ATTACHMENT_URLS_PARAM = ConfigurableSchemaArray(
    type=JsonTypeEnum.array,
    description="A list of full URLs for each attachment related to the tool call. Each item is a reference, never inline content: a DIAL file or resource path or an external `https://` URL. Personal file storage uses `files/bucket/foo.pdf`; composite resources include `projects/bucket/My%20Project/files/context/foo.pdf` and `skills/bucket/my-skill/files/reference.md`. These are examples, not a naming rule for all resources. Preserve the supplied resource path verbatim when adding `file:url::`; never change its root or prepend `files/`. Support for a resource type depends on the tool and receiving deployment. Inline forms (`file:data::`, `file:base64::`, `file:text::`, a literal `data:` URI) are not accepted and will be rejected. *Always provide a list*, even if there is only one attachment. Do not provide a single string; use a list with one element instead. If there are no attachments, provide an empty list.",
    items=JsonSchemaSimpleType(type=JsonTypeEnum.string),
    display=ParameterDisplayConfig(stage=FormattedParameterConfig(name="**Files:** ")),
)


def append_default_deployment_params(open_ai_tool: OpenAiToolConfig) -> OpenAiToolConfig:
    """Add the `query` and `attachment_urls` parameters a deployment tool does not declare itself.

    Shared by the eager tool list and the deferred tool definitions, so a tool has the same schema
    whether it is listed up front or found by `internal_tool_search`.
    """
    properties = open_ai_tool.function.parameters.properties
    if "query" not in properties:
        properties["query"] = DEFAULT_QUERY_PARAM
    if "attachment_urls" not in properties:
        properties["attachment_urls"] = DEFAULT_ATTACHMENT_URLS_PARAM
    return open_ai_tool


class ConversationMode(BaseModel):
    resumable: bool = Field(
        default=False,
        description=(
            "Whether the deployment tool maintains a resumable conversation. When true, "
            "the tool issues a session_id on the first call, accepts it back on follow-up "
            "calls, and the backend threads prior [user, assistant] history — including the "
            "subagent's internal tool-execution state — for that session. When false "
            "(default), each call is independent."
        ),
    )


class ContentPropagation(BaseModel):
    propagate_history: bool = Field(
        default=False,
        deprecated=(
            "Deprecated and will be removed in a future release. "
            "Use 'conversation_mode.resumable: true' instead."
        ),
        description=(
            "**Deprecated, use `conversation_mode.resumable: true`**. "
            "Flag to propagate messages to deployment. If True, the messages will be "
            "propagated in such way: [assistant, tool] -> [user, assistant]."
        ),
    )
    propagate_headers: list[str] | None = Field(
        default=None,
        description="List of headers to propagate to the DIAL deployment. If None, the default headers will be used.",
    )


class DialDeploymentTool(BaseOpenAITool):
    type: Literal["deployment-tool"] = Field(default="deployment-tool")
    deployment: DialDeploymentToolConfig = Field(
        description="The configuration for the DIAL deployment tool."
    )
    system_prompt: ToolSystemPromptConfig | None = Field(
        default=None,
        description="The configuration for the system prompt used in the DIAL deployment tool.",
    )
    content_propagation: ContentPropagation | None = Field(
        default=None, description="The configuration with propagations to DIAL deployment."
    )
    conversation_mode: ConversationMode | None = Field(
        default=None,
        description="Conversation session behavior for the DIAL deployment tool.",
    )
    propagate_annotations_to_choice: bool | None = Field(
        default=None,
        description=(
            "Propagate citation annotations returned by the deployment "
            "(`choices[].delta.custom_fields.annotations`) onto the app's choice. "
            "Annotations are forwarded unchanged; the orchestrator is instructed to copy "
            "the matching `<cit data-id=\"...\"></cit>` anchors verbatim into its answer."
        ),
    )
    propagate_form_schema_to_choice: bool | None = Field(
        default=None,
        description=(
            "Propagate the form returned by the deployment onto the app's choice. "
            "The deployment's `custom_content.form_schema` is sent to the client. "
            "Within one deployment stream the last schema wins; across tools in one "
            "response the first one wins (the SDK allows a single form per choice)."
        ),
    )
    propagate_form_value_to_content: bool | None = Field(
        default=None,
        description=(
            "When the form's source tool is not resumable, append the submitted "
            "`custom_content.form_value` to the message content as a `<form_value>` block "
            "so the orchestrator model can use it. When false or unset, the value is only "
            "kept in `custom_content` (consumed by deployment tools)."
        ),
    )
    supports_url_attachments: bool = Field(
        default=False,
        description=(
            "Whether the underlying DIAL deployment advertises "
            "`features.url_attachments`. Snapshotted at tool-config build time. "
            "When true, external URLs are forwarded as `reference_url` attachments; "
            "when false, they are materialised into DIAL files first."
        ),
    )
