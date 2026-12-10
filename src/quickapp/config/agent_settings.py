"""Agent module settings. Env vars use aliases to match existing names."""

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class AgentSettings(BaseSettings):
    """Settings for the agent module. Loaded from env with aliases below."""

    model_config = SettingsConfigDict()

    default_agent_max_iterations: int = Field(
        default=15,
        description="Max orchestrator(agent) operations",
        alias="DEFAULT_AGENT_MAX_ITERATIONS",
    )
    default_orchestrator_deployment_id: str | None = Field(
        default=None,
        description=(
            "Default DIAL deployment id used as the orchestrator model when a "
            "QuickApp manifest sets no orchestrator.deployments."
        ),
        alias="DEFAULT_ORCHESTRATOR_DEPLOYMENT_ID",
    )

    allow_override_system_message: bool = Field(
        default=False,
        description=(
            "Allow a system message in the inbound request to replace the system prompt "
            "configured in the application. When false, a request whose system message has text is "
            "rejected with HTTP 400."
        ),
        alias="ALLOW_OVERRIDE_SYSTEM_MESSAGE",
    )

    prompt_cache_breakpoints_enabled: bool = Field(
        default=True,
        description=(
            "Mark the system message, last message and last tool with prompt-cache breakpoints "
            "when the orchestrator deployment advertises features.cache (Core cacheSupported)."
        ),
        alias="PROMPT_CACHE_BREAKPOINTS_ENABLED",
    )

    @field_validator("default_orchestrator_deployment_id", mode="after")
    @classmethod
    def _blank_to_none(cls, value: str | None) -> str | None:
        # BaseSettings returns "" (not None) for an empty/whitespace env value.
        # Normalize so downstream code only sees a real id or None.
        if value is None:
            return None
        stripped = value.strip()
        return stripped or None
