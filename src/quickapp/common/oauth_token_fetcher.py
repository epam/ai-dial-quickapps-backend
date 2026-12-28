import asyncio
import hashlib
import time

from authlib.integrations.httpx_client import AsyncOAuth2Client
from injector import singleton

from quickapp.config.toolsets.rest_api import ClientIdSecretAuthorization

_MAX_EXPIRY_MARGIN_SECONDS = 30.0


@singleton
class OAuthTokenFetcher:
    def __init__(self) -> None:
        self._tokens: dict[tuple[str, str, str, str | None, str | None], tuple[str, float]] = {}
        self._locks: dict[tuple[str, str, str, str | None, str | None], asyncio.Lock] = {}
        self._clock = time.monotonic

    @staticmethod
    def _cache_key(
        auth_info: ClientIdSecretAuthorization,
    ) -> tuple[str, str, str, str | None, str | None]:
        secret_hash = hashlib.sha256(auth_info.client_secret.encode("utf-8")).hexdigest()
        return (
            auth_info.token_url,
            auth_info.client_id,
            secret_hash,
            auth_info.scope,
            auth_info.aud,
        )

    async def fetch_oauth_token(self, auth_info: ClientIdSecretAuthorization) -> str:
        key = self._cache_key(auth_info)
        cached = self._tokens.get(key)
        if cached is not None and self._clock() < cached[1]:
            return cached[0]

        lock = self._locks.setdefault(key, asyncio.Lock())
        async with lock:
            cached = self._tokens.get(key)
            if cached is not None and self._clock() < cached[1]:
                return cached[0]

            async with AsyncOAuth2Client(  # type: ignore[attr-defined]
                client_id=auth_info.client_id, client_secret=auth_info.client_secret
            ) as client:
                token = await client.fetch_token(
                    url=auth_info.token_url,
                    grant_type="client_credentials",
                    scope=auth_info.scope,
                    audience=auth_info.aud,
                    auth=None,
                    headers={"Content-Type": "application/x-www-form-urlencoded"},
                )
                access_token = token.get("access_token")
                expires_in = token.get("expires_in")
                if (
                    access_token
                    and isinstance(expires_in, (int, float))
                    and not isinstance(expires_in, bool)
                    and expires_in > 0
                ):
                    margin = min(_MAX_EXPIRY_MARGIN_SECONDS, float(expires_in) * 0.1)
                    ttl = float(expires_in) - margin
                    if ttl > 0:
                        self._tokens[key] = (access_token, self._clock() + ttl)
                return access_token
