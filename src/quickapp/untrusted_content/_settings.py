from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class UntrustedContentSettings(BaseSettings):
    """Operator-level settings for the untrusted-content envelope."""

    model_config = SettingsConfigDict()

    enforce: bool = Field(
        default=False,
        description=(
            "Admin override. When true, every app wraps tool results in the untrusted-content "
            "envelope and `features.untrusted_content_envelope` cannot turn it off. When false, "
            "each app decides for itself (off by default)."
        ),
        alias="ENFORCE_UNTRUSTED_CONTENT_ENVELOPE",
    )
