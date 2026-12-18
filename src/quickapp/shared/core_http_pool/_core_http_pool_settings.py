from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class CoreHttpPoolSettings(BaseSettings):
    """Limits of the connection pool shared by the DIAL Core clients."""

    model_config = SettingsConfigDict(env_prefix="core_http_pool_")

    keepalive_expiry_seconds: float = Field(
        default=5.0,
        gt=0,
        description=(
            "Seconds an idle pooled connection to DIAL Core stays open. Must stay below the idle "
            "timeout of Core and of every proxy, load balancer or mesh in between, so this side "
            "always closes an idle connection first."
        ),
    )
    max_keepalive_connections: int = Field(
        default=100,
        gt=0,
        description="Most idle connections to DIAL Core the pool keeps open for reuse.",
    )
