import logging
from typing import Self

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

logger = logging.getLogger(__name__)


class ClientChannelSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix='dial_')

    client_channel_timeout_seconds: float = Field(
        default=120.0,
        description=(
            "Wall-clock timeout in seconds for waiting on the user's answer "
            "to a client-channel question."
        ),
    )
    # Deprecated: DIAL_INTERACTIVE_LOGIN_TIMEOUT_SECONDS, read only when the new variable is unset.
    interactive_login_timeout_seconds: float | None = Field(
        default=None,
        description="Deprecated, use DIAL_CLIENT_CHANNEL_TIMEOUT_SECONDS.",
    )

    @model_validator(mode="after")
    def _migrate_deprecated_timeout(self) -> Self:
        if self.interactive_login_timeout_seconds is None:
            return self
        logger.warning(
            "DIAL_INTERACTIVE_LOGIN_TIMEOUT_SECONDS is deprecated and will be removed in a future "
            "release. Use DIAL_CLIENT_CHANNEL_TIMEOUT_SECONDS instead."
        )
        if "client_channel_timeout_seconds" not in self.model_fields_set:
            self.client_channel_timeout_seconds = self.interactive_login_timeout_seconds
        return self
