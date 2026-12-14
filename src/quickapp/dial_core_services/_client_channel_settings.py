from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class ClientChannelSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix='dial_', populate_by_name=True)

    # A field with an alias ignores env_prefix, so the aliases carry the full names.
    # The order is the precedence: the new name wins when both are set.
    client_channel_timeout_seconds: float = Field(
        default=120.0,
        validation_alias=AliasChoices(
            "dial_client_channel_timeout_seconds",
            "dial_interactive_login_timeout_seconds",  # deprecated
        ),
        description=(
            "Wall-clock timeout in seconds for waiting on the user's answer "
            "to a client-channel question."
        ),
    )
