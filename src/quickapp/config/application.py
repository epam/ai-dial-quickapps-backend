import functools
import logging
from collections import Counter
from enum import Enum
from typing import Annotated, Any

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, field_validator, model_validator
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
from quickapp.config.untrusted_content import UntrustedContentEnvelopeConfig
from quickapp.config.web_fetch import WebFetchConfig

logger = logging.getLogger(__name__)


@functools.cache
def _warn_legacy_deployment() -> None:
    """Emit the deprecation notice once per process (the config is re-validated on every request)."""
    logger.warning(
        "'orchestrator.deployment' is deprecated; use 'orchestrator.deployments' "
        "with a single entry marked \"default\": true instead."
    )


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


class OrchestratorDeploymentConfig(DialDeploymentConfig):
    """One orchestrator model a Quick App offers, with its own model parameters."""

    default: bool = Field(
        default=False,
        description=(
            "Marks the deployment used when a request does not pick one. Exactly one entry "
            "must be the default; a single-entry list may omit it."
        ),
    )
    display_name: str | None = Field(
        default=None,
        description=(
            "The label shown in the model picker. Defaults to the deployment's display name "
            "from DIAL Core, else its id. Must be unique across entries."
        ),
    )


# The orchestrator entry the request runs on: the user's pick from `custom_fields.configuration`
# (validated against the manifest list), else the manifest default. Every reader of the
# orchestrator deployment or its parameters goes through it. Declared here, not in `common/`:
# `config.application` imports from `common`, so a type in `common/_di_types.py` that needs
# `OrchestratorDeploymentConfig` would close an import cycle.
ORCHESTRATOR_DEPLOYMENT = Annotated[OrchestratorDeploymentConfig, "ORCHESTRATOR_DEPLOYMENT"]


def _check_deployments(
    deployments: list[OrchestratorDeploymentConfig],
) -> list[OrchestratorDeploymentConfig]:
    """The list rules. A lone entry is the default whether or not it says so."""
    if len(deployments) == 1 and not deployments[0].default:
        return [deployments[0].model_copy(update={"default": True})]
    defaults = [d.deployment_id for d in deployments if d.default]
    if not defaults:
        raise ValueError(
            "No default deployment: mark one 'orchestrator.deployments' entry " '"default": true'
        )
    if len(defaults) > 1:
        raise ValueError(
            "More than one default deployment in 'orchestrator.deployments': "
            + ", ".join(repr(i) for i in defaults)
        )
    for label, values in (
        ("deployment id", [d.deployment_id for d in deployments]),
        ("display name", [d.display_name for d in deployments if d.display_name]),
    ):
        duplicate = next((v for v, n in Counter(values).items() if n > 1), None)
        if duplicate is not None:
            raise ValueError(f"Duplicate {label} {duplicate!r} in 'orchestrator.deployments'")
    return deployments


# JSON-schema constraints on the list (`minItems` comes from `min_length`) are best effort:
# `contains`/`maxContains` need 2019-09+, and uniqueness by property is not expressible, so
# `_check_deployments` is the source of truth. `minContains: 0` because a single-entry list
# may omit `default`.
OrchestratorDeployments = Annotated[
    list[OrchestratorDeploymentConfig],
    Field(min_length=1),
    AfterValidator(_check_deployments),
]


def _env_default_deployments() -> list[OrchestratorDeploymentConfig]:
    """The env default as a one-entry list; empty (so it fails `min_length`) when unset."""
    env_id = AgentSettings().default_orchestrator_deployment_id
    return [OrchestratorDeploymentConfig(deployment_id=env_id, default=True)] if env_id else []


def _orchestrator_deployments_field() -> FieldInfo:
    description = (
        "The orchestrator DIAL deployments the app can run on, each with its own parameters. "
        "Exactly one entry has `default: true`. When more than one is listed, the user can "
        "pick one per request."
    )
    schema_extra: dict[str, Any] = {
        "contains": {"properties": {"default": {"const": True}}, "required": ["default"]},
        "minContains": 0,
        "maxContains": 1,
    }
    env_id = AgentSettings().default_orchestrator_deployment_id
    if env_id is not None:
        # Lets DIAL Core's manifest UI pre-fill the field. At validation time the same value
        # comes from `_env_default_deployments` when `deployments` is missing.
        schema_extra["default"] = [{"deployment_id": env_id, "default": True}]
    return Field(  # type: ignore[return-value]
        default_factory=_env_default_deployments,
        validate_default=True,
        json_schema_extra=schema_extra,
        description=description,
    )


class OrchestratorConfig(BaseModel):
    model_config = ConfigDict(
        # `deployment` is deprecated and mutually exclusive with `deployments`. A `null`
        # `deployment` counts as unset (clients serialize unset fields as `null`), matching
        # `_migrate_legacy_deployment`, so only a non-null `deployment` conflicts.
        json_schema_extra={
            "not": {
                "required": ["deployment", "deployments"],
                "properties": {"deployment": {"not": {"type": "null"}}},
            }
        }
    )

    deployment: DialDeploymentConfig | None = Field(
        default=None,
        description=(
            "**Deprecated, use `deployments`.** The configuration for the orchestrator DIAL "
            "deployment. Cannot be combined with `deployments`."
        ),
        deprecated=(
            "This field is deprecated and will be removed in a future major version. "
            "Please use 'deployments' instead."
        ),
        exclude=True,
    )
    deployments: OrchestratorDeployments = _orchestrator_deployments_field()  # type: ignore[assignment]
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

    @model_validator(mode="before")
    @classmethod
    def _migrate_legacy_deployment(cls, data: Any) -> Any:
        """Rewrite the deprecated `deployment` into a one-entry `deployments` before validation.

        Working on the raw input means the deprecated field is never read from a built model
        (no deprecation warning of its own) and never set on it.
        """
        if not isinstance(data, dict) or data.get("deployment") is None:
            return data
        if "deployments" in data:
            raise ValueError(
                "Ambiguous orchestrator deployment: set either 'deployment' (deprecated) "
                "or 'deployments', not both"
            )
        _warn_legacy_deployment()
        legacy = data["deployment"]
        entry = legacy.model_dump() if isinstance(legacy, BaseModel) else dict(legacy)
        rest = {k: v for k, v in data.items() if k != "deployment"}
        return {**rest, "deployments": [{**entry, "default": True}]}

    @property
    def default_deployment(self) -> OrchestratorDeploymentConfig:
        return next(d for d in self.deployments if d.default)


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
    untrusted_content_envelope: UntrustedContentEnvelopeConfig | None = PreviewField(  # type: ignore[assignment]
        default=None,
        description=(
            "Mark tool results as untrusted content (spotlighting) against indirect prompt "
            "injection. Omit or set to null to leave it off; set `enabled` to true to turn it on. "
            "The admin env switch `ENFORCE_UNTRUSTED_CONTENT_ENVELOPE` can force it on for all apps."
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
