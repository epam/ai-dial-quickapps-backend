import asyncio
import json
import logging
import time
from collections.abc import Iterable
from uuid import uuid4

import httpx
from httpx_sse import aconnect_sse
from injector import inject

from quickapp.common import CLIENT_CHANNEL_ID, DIAL_API_KEY
from quickapp.common._di_types import CLIENT_CHANNEL_HEADER
from quickapp.common.background_execution import is_background_execution
from quickapp.common.dial_settings import DialSettings
from quickapp.common.lifecycle_logging import format_duration, format_event
from quickapp.common.payload_logging import log_payload
from quickapp.common.url_sanitization import sanitize_url
from quickapp.dial_core_services._client_channel_settings import ClientChannelSettings
from quickapp.dial_core_services.client_channel_result import ClientChannelResult

logger = logging.getLogger(__name__)

_INTERACT_PATH = "/v1/ops/client-channel/interact"


@inject
class ClientChannelService:
    """Asks the user questions (sign-in, external-service sign-in, consent to access their data)
    via DIAL Core's client channel."""

    def __init__(
        self,
        api_key: DIAL_API_KEY,
        dial_settings: DialSettings,
        client_channel_id: CLIENT_CHANNEL_ID,
        settings: ClientChannelSettings,
    ):
        self.__api_key = api_key
        self.__dial_settings = dial_settings
        self.__client_channel_id = client_channel_id
        self.__settings = settings

    async def request_signin_batch(
        self, toolset_dial_ids: list[str]
    ) -> dict[str, ClientChannelResult]:
        """Request interactive sign-in for multiple toolsets in a single batch.

        Returns a dict mapping each dial_id to its ClientChannelResult.
        This method never raises exceptions — all failures are mapped to ClientChannelResult values.
        """
        return await self.__ask(
            "toolset/signin", {tid: {"toolsetId": tid} for tid in toolset_dial_ids}
        )

    async def request_signin(self, toolset_dial_id: str) -> ClientChannelResult:
        """Request interactive sign-in for a single toolset. Convenience wrapper."""
        results = await self.request_signin_batch([toolset_dial_id])
        return results[toolset_dial_id]

    async def request_external_service_signin(self, url: str) -> ClientChannelResult:
        """Request interactive sign-in for an external service via its signin url."""
        results = await self.__ask("external-service/signin", {url: {"url": url}})
        return results[url]

    async def request_resource_consent(self, application: str) -> ClientChannelResult:
        """Ask the user to let ``application`` access their data with the user's own rights.

        On ``SUCCESS`` the user has recorded the consent in Core: the caller repeats its refused
        call at once, with the same key.
        """
        results = await self.__ask("resource/consent", {application: {"application": application}})
        return results[application]

    async def __ask(
        self, method: str, params_by_key: dict[str, dict[str, str]]
    ) -> dict[str, ClientChannelResult]:
        """Ask one question per key (toolset ID, external-service URL, application ID) in one batch.

        Never raises: every failure maps to a ClientChannelResult for each key.
        """
        keys = list(params_by_key)
        start = time.perf_counter()
        logger.info(
            format_event(
                "Client channel question requested", method=method, targets=_log_targets(keys)
            )
        )

        # A background call has no user to ask: its request, and so the client channel, is over.
        if self.__client_channel_id is None or is_background_execution():
            return self.__log_resolved({key: ClientChannelResult.NO_CHANNEL for key in keys}, start)

        # Core keys questions by id within the client channel: a reused id joins the old
        # question instead of asking a new one.
        id_to_key = {str(uuid4()): key for key in keys}
        rpc_batch = [
            {"jsonrpc": "2.0", "method": method, "params": params_by_key[key], "id": rpc_id}
            for rpc_id, key in id_to_key.items()
        ]

        try:
            results = await asyncio.wait_for(
                self._do_interact(rpc_batch, id_to_key),
                timeout=self.__settings.client_channel_timeout_seconds,
            )
        except TimeoutError:
            results = {key: ClientChannelResult.TIMEOUT for key in keys}
        except Exception:
            # Handled (mapped to an ERROR outcome, request continues) -> WARNING.
            logger.warning(
                "Client channel question failed for %s %s",
                method,
                _log_targets(keys),
                exc_info=True,
            )
            results = {key: ClientChannelResult.ERROR for key in keys}
        return self.__log_resolved(results, start)

    def __log_resolved(
        self, results: dict[str, ClientChannelResult], start: float
    ) -> dict[str, ClientChannelResult]:
        logger.info(
            format_event(
                "Client channel question resolved",
                outcomes={sanitize_url(key): res.value for key, res in results.items()},
                duration=format_duration(time.perf_counter() - start),
            )
        )
        return results

    async def _do_interact(
        self, rpc_batch: list[dict], id_to_key: dict[str, str]
    ) -> dict[str, ClientChannelResult]:
        """Execute the interact call and parse the SSE response."""
        assert self.__client_channel_id is not None  # guaranteed by caller
        async with httpx.AsyncClient(
            base_url=self.__dial_settings.url,
            headers={
                "Api-Key": self.__api_key.get_secret_value(),
                CLIENT_CHANNEL_HEADER: self.__client_channel_id,
            },
            timeout=httpx.Timeout(5.0, read=None),
        ) as client:
            async with aconnect_sse(client, "POST", _INTERACT_PATH, json=rpc_batch) as event_source:
                event_source.response.raise_for_status()

                async for sse_event in event_source.aiter_sse():
                    if sse_event.data:
                        return self._parse_batch_response(sse_event.data, id_to_key)

        # Stream ended without a data event
        logger.warning(
            "Client channel SSE stream ended without data for %s",
            _log_targets(id_to_key.values()),
        )
        return {key: ClientChannelResult.ERROR for key in id_to_key.values()}

    @staticmethod
    def _parse_batch_response(
        data: str, id_to_key: dict[str, str]
    ) -> dict[str, ClientChannelResult]:
        """Parse a JSON-RPC batch response and map to ClientChannelResult per key."""
        try:
            entries = json.loads(data)
        except (json.JSONDecodeError, TypeError):
            logger.exception(
                "Failed to parse client channel response (length=%d)", len(data) if data else 0
            )
            log_payload(logger, "Client channel response body: %s", data)
            return {key: ClientChannelResult.ERROR for key in id_to_key.values()}

        if not isinstance(entries, list):
            entries = [entries]

        result_map: dict[str, ClientChannelResult] = {}
        for entry in entries:
            rpc_id = entry.get("id")
            key = id_to_key.get(str(rpc_id)) if rpc_id is not None else None
            if key is None:
                continue

            if "error" in entry:
                result_map[key] = ClientChannelResult.ERROR
            elif entry.get("result") == "success":
                result_map[key] = ClientChannelResult.SUCCESS
            else:
                result_map[key] = ClientChannelResult.DENIED

        # Fill in any missing entries as ERROR
        for key in id_to_key.values():
            result_map.setdefault(key, ClientChannelResult.ERROR)

        return result_map


def _log_targets(keys: Iterable[str]) -> list[str]:
    """Toolset and application IDs pass through unchanged; URLs lose query and userinfo."""
    return [sanitize_url(key) for key in keys]
