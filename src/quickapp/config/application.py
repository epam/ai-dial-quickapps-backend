import logging
from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from pydantic.fields import FieldInfo

from quickapp.common.base_config import (
    BaseApplicationTypeConfig,
    PreviewField,
    has_preview_marker,
    is_preview_model,
)
from quickapp.common.exceptions import InitializationIssueLevel
from quickapp.common.feature_settings import FeatureSettings
from quickapp.config.agent_settings import AgentSettings
from quickapp.config.context import Context
from quickapp.config.dial_deployment import DialDeploymentConfig
from quickapp.config.dial_files import DialFilesConfig
from quickapp.config.hooks import HookConfig
from quickapp.config.orchestrator_attachment_strategy import LazyOnDemandAttachmentStrategy
from quickapp.config.prompt import AgentSystemPromptConfig, CustomSystemPromptConfig
from quickapp.config.run_task import RunTaskConfig
from quickapp.config.skill import SkillConfig
from quickapp.config.starters import ConversationStartersConfig
from quickapp.config.timestamp import TimestampConfig, ToolCallTimestampConfig
from quickapp.config.tool_access_filter import ToolAccessFilterConfig
from quickapp.config.tool_call_result_offload import ToolCallResultOffloadConfig
from quickapp.config.tool_discovery import ToolDiscoveryConfig
from quickapp.config.toolsets.toolset import ToolSet
from quickapp.config.web_fetch import WebFetchConfig

logger = logging.getLogger(__name__)


class StageDisplayLevel(str, Enum):
    NONE = "none"
    ERROR = "error"
    INFO = "info"
    DEBUG = "debug"


class InitializationIssuesConfig(BaseModel):
    model_config = ConfigDict(frozen=True)

    level: InitializationIssueLevel | None = Field(
        default=None,
        description=(
            "Lowest issue level shown in the Initialization issues stage: warning=all issues; "
            "error=errors and critical failures; critical=critical failures only. "
            "Hidden issues are still logged. Unset defers to `DEFAULT_INITIALIZATION_ISSUES_LEVEL`."
        ),
    )


class StageDisplayConfig(BaseModel):
    model_config = ConfigDict(frozen=True)

    level: StageDisplayLevel = Field(
        default=StageDisplayLevel.INFO,
        description="Threshold for stage visibility. none=no stages at all; errors=failures only; info=user-facing (default); debug=all.",
    )
    propagate_sub_stages: bool = Field(
        default=True,
        description=(
            "Propagate stages from sub-apps called as tools as nested children of the "
            "'Calling X' stage. Set to False to disable."
        ),
    )


def get_max_iterations() -> int:
    return AgentSettings().default_agent_max_iterations


def _max_iterations_field() -> FieldInfo:
    description = "The max count of orchestrator(agent) operations. Default: 15"
    return Field(  # type: ignore[return-value]
        default_factory=get_max_iterations,
        json_schema_extra={"default": 15},
        description=description,
    )


def _orchestrator_deployment_field() -> FieldInfo:
    description = "The configuration for the orchestrator DIAL deployment."
    env_id = AgentSettings().default_orchestrator_deployment_id
    if env_id is None:
        return Field(description=description)
    # `default_factory` produces a fresh instance per validation; `json_schema_extra`
    # injects the minimal `{"deployment_id": ...}` default into the JSON schema so DIAL
    # Core's manifest UI can pre-fill the orchestrator field. Without the extra, pydantic
    # would auto-dump the whole DialDeploymentConfig instance (including nullable
    # parameters) into the schema's default.
    return Field(  # type: ignore[return-value]
        default_factory=lambda: DialDeploymentConfig(deployment_id=env_id),
        json_schema_extra={"default": {"deployment_id": env_id}},
        description=description,
    )


class OrchestratorConfig(BaseModel):
    deployment: DialDeploymentConfig = _orchestrator_deployment_field()  # type: ignore[assignment]
    system_prompt: AgentSystemPromptConfig = Field(  # type: ignore[assignment]
        default_factory=lambda: CustomSystemPromptConfig(content="", variables={}),
        json_schema_extra={"default": {"type": "custom", "content": "", "variables": {}}},
        description="The configuration for the system prompt.",
    )
    max_iterations: int = _max_iterations_field()  # type: ignore[assignment]
    propagate_stages: bool = Field(
        default=True,
        description="When True (default), orchestrator model stages (reasoning steps) are shown on the choice. Set to False to hide them.",
    )
    attachment_strategy: LazyOnDemandAttachmentStrategy | None = Field(
        default=None,
        description=(
            "How the orchestrator receives request-scoped attachments. "
            "When unset, the orchestrator gets no admin/user attachments on the "
            "native path (legacy behaviour: USER `image/*` passes through, other "
            "MIMEs are surfaced as XML metadata only)."
        ),
    )
    tool_discovery: ToolDiscoveryConfig | None = Field(
        default=None,
        description="Dynamic tool discovery configuration. When enabled, toolsets with deferred=true are withheld from the initial LLM payload and discovered on demand via the tool_search meta-tool.",
    )


def nullify_preview_fields(model: BaseModel) -> None:
    """Recursively nullify preview fields on a config model tree.

    Recurses into nested BaseModel instances, including those held in lists (tool
    configs live in ``toolsets[].tools[]``). Preview-marked model instances inside
    lists are removed (with a warning).
    """
    for field_name, field_info in type(model).model_fields.items():
        value = getattr(model, field_name)
        if has_preview_marker(field_info) and value is not None:
            setattr(model, field_name, None)
            logger.warning(
                'Preview feature "%s" is configured but preview features are disabled '
                "(ENABLE_PREVIEW_FEATURES is not set). The feature has been deactivated.",
                field_name,
            )
        elif isinstance(value, list):
            kept: list[Any] = []
            removed = 0
            for item in value:
                if isinstance(item, BaseModel):
                    if is_preview_model(type(item)):
                        removed += 1
                        continue
                    nullify_preview_fields(item)
                kept.append(item)
            if removed:
                entry_noun = "entry" if removed == 1 else "entries"
                logger.warning(
                    'Preview feature "%s" is configured (%d %s) but preview features are '
                    "disabled (ENABLE_PREVIEW_FEATURES is not set). Those entries have been "
                    "removed.",
                    field_name,
                    removed,
                    entry_noun,
                )
                setattr(model, field_name, kept)
        elif isinstance(value, BaseModel):
            nullify_preview_fields(value)


class FileLoadingConfig(BaseModel):
    size_limit: int | None = Field(
        default=None,
        gt=0,
        description=(
            "Maximum size (in bytes) of a single file the agent will download. "
            "When unset, the env default `DEFAULT_FILE_LOADING_SIZE_LIMIT` is used "
            "(default 10 MiB)."
        ),
    )


class ExternalUrlFetchConfig(BaseModel):
    enabled: bool | None = Field(
        default=None,
        description=(
            "Per-app override for fetching external (non-DIAL) URLs. "
            "`null` (default) defers to the admin env switch `EXTERNAL_URL_FETCH_ENABLED`. "
            "`false` opts this app out even when the admin allows it. "
            "`true` is a no-op when admin allows; the admin gate is a hard cap."
        ),
    )
    host_allowlist: list[str] | None = Field(
        default=None,
        description=(
            "Per-app override for the allowed hosts on external URL fetches. "
            "`null` (default) defers to the admin env var "
            "`EXTERNAL_URL_FETCH_HOST_ALLOWLIST`. A non-empty list narrows the admin "
            "list (intersection); a host must be in both to be allowed. An explicit "
            "empty list locks this app out of all hosts. Patterns: exact host "
            "(`example.com`) or `*.example.com` for any subdomain."
        ),
    )


class RepresentationToolingConfig(BaseModel):
    add_attachment: bool = Field(
        default=True,
        description="Set to false to disable the internal_representation_add_attachment tool.",
    )


class Features(BaseModel):
    timestamp: TimestampConfig | None = Field(
        default_factory=ToolCallTimestampConfig,
        description="Time awareness configuration.",
    )
    file_loading: FileLoadingConfig = Field(
        default_factory=FileLoadingConfig,
        description="File loader configuration (download size limits, etc.).",
    )
    external_url_fetch: ExternalUrlFetchConfig = Field(
        default_factory=ExternalUrlFetchConfig,
        description=(
            "Per-app override for fetching external (non-DIAL) URLs. "
            "Operates within the admin cap set by `EXTERNAL_URL_FETCH_ENABLED`."
        ),
    )
    tool_access_filter: ToolAccessFilterConfig | None = Field(
        default=None,
        description="Per-user tool access filtering. When enabled, configured DIAL deployment tools, DIAL applications and `dial-mcp` toolsets are intersected with the ones DIAL Core reports as accessible to the calling user. Disabled by default.",
    )
    stage_display: StageDisplayConfig = Field(
        default_factory=StageDisplayConfig,
        description="Controls which stage levels are rendered to the user.",
    )
    initialization_issues: InitializationIssuesConfig = Field(
        default_factory=InitializationIssuesConfig,
        description="Controls which issue levels the Initialization issues stage shows.",
    )
    dial_files: DialFilesConfig | None = Field(
        default_factory=DialFilesConfig,
        description=(
            "Built-in DIAL files tools (list / read / search / write / edit / delete / copy / move). "
            "When omitted, null or empty, all tools are exposed; use "
            "`enabled_tools: read_only` to expose only the non-mutating ones. "
            "`null` is accepted for backward compatibility only and is treated as the default."
        ),
    )
    tool_call_result_offload: ToolCallResultOffloadConfig = Field(
        default_factory=ToolCallResultOffloadConfig,
        description=(
            "Offload oversized tool-call responses to a file, read back on demand via the "
            "read_lines / search file tools. Toggled by its `enabled` flag, whose default is "
            "governed by TOOL_CALL_RESULT_OFFLOAD__ENABLED_BY_DEFAULT. "
            "Requires read_lines and search to be exposed via `dial_files.enabled_tools`."
        ),
    )
    web_fetch: WebFetchConfig | None = Field(
        default=None,
        description=(
            "Built-in internal_web_fetch tool: fetch an external resource and return "
            "it inline, or persist it to the workspace when a save_path is given "
            "(binary / oversized content must be saved rather than read inline)."
        ),
    )
    representation_tooling: RepresentationToolingConfig | None = Field(
        default_factory=RepresentationToolingConfig,
        description=(
            "Tools that control how the agent surfaces its output to the user. "
            "Enabled by default: when omitted or set to {}, all tools are exposed. "
            "Set individual sub-fields to false to disable specific tools, or set the "
            "section to null to disable it entirely (null keeps its pre-existing "
            "meaning for backward compatibility)."
        ),
    )
    run_task: RunTaskConfig | None = PreviewField(  # type: ignore[assignment]
        default=None,
        description=(
            "Built-in internal_run_task tool: run a self-contained task in an isolated "
            "child run that returns only its final answer. Omit or set to null to disable; "
            "set `enabled` to true to turn it on."
        ),
    )

    @field_validator("dial_files", mode="after")
    @classmethod
    def _null_dial_files_means_default(cls, value: DialFilesConfig | None) -> DialFilesConfig:
        # `null` stays in the field type only so manifests written when `null` meant "file
        # tools off" (and the published schema) keep validating.
        return DialFilesConfig() if value is None else value

    @model_validator(mode="after")
    def _migrate_deprecated_offload(self) -> "Features":
        legacy = self.dial_files.tool_call_result_offload if self.dial_files else None
        if legacy is None:
            return self
        logger.warning(
            "'features.dial_files.tool_call_result_offload' is deprecated; "
            "use 'features.tool_call_result_offload' instead."
        )
        if "tool_call_result_offload" not in self.model_fields_set:
            self.tool_call_result_offload = legacy
        return self


class ToolDefaults(BaseModel):
    """Defaults applied to every tool call unless overridden locally.

    Container (rather than a bare field on `ApplicationConfig`) so future
    tool-wide defaults can land as sibling fields without a breaking schema
    change.
    """

    timeout_seconds: float | None = Field(
        default=None,
        gt=0,
        le=3600,
        description=(
            "Timeout (in seconds) applied to all tool calls in this app. "
            "When unset, the env default `DEFAULT_TOOL_TIMEOUT_SECONDS` is used, "
            "or each client's library default if neither is set."
        ),
    )


class ApplicationConfig(BaseApplicationTypeConfig):
    _dial_schema_id = "quickapps2"
    _dial_application_type_display_name = "Quick App 2.0"
    _dial_append_application_properties_header = False

    orchestrator: OrchestratorConfig = Field(description="The configuration for the orchestrator.")
    contexts: list[Context] = Field(description="The list of contexts.")
    tool_sets: list[ToolSet] = Field(description="The list of tool sets.")
    starters: list[str] | None = Field(
        description="**Deprecated, use conversation_starters**. The list of starters, which can be used to start the conversation with the agent.",
        default=None,
        deprecated="This field is deprecated and will be removed in future versions. Please use 'conversation_starters' instead.",
    )
    conversation_starters: ConversationStartersConfig | None = Field(
        description="The configuration for conversation starters.", default=None
    )
    skills: list[SkillConfig] | None = Field(
        default=None,
        description="Optional list of user-configured agent skills.",
    )
    hooks: list[HookConfig] | None = Field(
        default=None,
        description="Config-driven hooks fired at named orchestrator seams.",
    )
    features: Features | None = Field(
        default_factory=Features,
        description="QuickApps Agent features configuration.",
    )
    tool_defaults: ToolDefaults = Field(
        default_factory=ToolDefaults,
        description="Defaults applied to every tool call (e.g. timeout).",
    )

    @model_validator(mode="after")
    def _gate_preview_fields(self) -> "ApplicationConfig":
        if FeatureSettings().enable_preview_features:
            return self
        nullify_preview_fields(self)
        return self
