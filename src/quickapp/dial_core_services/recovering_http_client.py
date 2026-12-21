import logging
from typing import Any

import httpx
from aidial_client._constants import DEFAULT_MAX_RETRIES
from aidial_client._http_client import AsyncHTTPClient

from quickapp.common.abstract.response_recovery import RecoveryDecision, ResponseRecovery
from quickapp.common.lifecycle_logging import format_event

logger = logging.getLogger(__name__)


class RecoveringHttpClient(httpx.AsyncClient):
    """The ``httpx`` client of the app's ``AsyncDial``: lets ``ResponseRecovery`` handlers recover
    from a Core refusal, and repeats the request once when one of them fixed it.

    It knows no specific refusal. A response whose status no handler declares is returned
    untouched, with no extra reads. Anything a handler does not fix returns the original
    response, so callers keep their own error handling. A subclass rather than a transport
    wrapper: redirects, cookies and proxy mounts stay with the base class.
    """

    def __init__(self, recoveries: list[ResponseRecovery], **kwargs: Any):
        super().__init__(**kwargs)
        self.__recoveries = recoveries
        self.__statuses = frozenset().union(*(r.statuses for r in recoveries))

    async def send(self, request: httpx.Request, **kwargs: Any) -> httpx.Response:
        response = await super().send(request, **kwargs)
        if response.status_code not in self.__statuses:
            return response
        # A small JSON error; reading it leaves the body available to the caller.
        await response.aread()
        recovery = await self.__decide(response)
        if recovery is None:
            return response
        return await self.__repeat(request, response, recovery, **kwargs)

    async def __decide(self, response: httpx.Response) -> ResponseRecovery | None:
        """The handler that asks for a repeat, or ``None`` when nobody does."""
        for recovery in self.__recoveries:
            if response.status_code not in recovery.statuses:
                continue
            decision = await recovery.recover(response)
            if decision is RecoveryDecision.NOT_MINE:
                continue
            logger.info(
                format_event(
                    "Response recovery requested",
                    recovery=type(recovery).__name__,
                    status=response.status_code,
                    decision=decision.value,
                )
            )
            return recovery if decision is RecoveryDecision.REPEAT else None
        return None

    async def __repeat(
        self,
        request: httpx.Request,
        refused: httpx.Response,
        recovery: ResponseRecovery,
        **kwargs: Any,
    ) -> httpx.Response:
        """Send the refused request once more; whatever comes back goes to the caller."""
        try:
            repeated = await super().send(request, **kwargs)
        except httpx.StreamConsumed:
            # A body that can be sent only once (an async iterator): keep the refusal.
            logger.warning(
                "Response recovery cannot repeat a request whose body was already sent (%s)",
                type(recovery).__name__,
            )
            return refused
        await refused.aclose()
        logger.info(
            format_event(
                "Response recovery repeat sent",
                recovery=type(recovery).__name__,
                status=repeated.status_code,
            )
        )
        return repeated


def recovering_dial_http_client(
    *,
    base_url: str,
    api_key: str | None,
    bearer_token: str | None,
    timeout: httpx.Timeout,
    recoveries: list[ResponseRecovery],
    transport: httpx.AsyncBaseTransport | None,
) -> AsyncHTTPClient:
    """Build the ``http_client`` of an ``AsyncDial`` that sends through ``RecoveringHttpClient``.

    A prebuilt internal client skips ``AsyncHTTPClient``'s own timeout setup, so the same
    ``timeout`` goes to both. ``transport`` is the shared connection pool (``CoreHttpPool``);
    ``None`` lets the client build its own.
    """
    return AsyncHTTPClient(
        base_url,
        api_key,
        bearer_token,
        DEFAULT_MAX_RETRIES,
        timeout,
        internal_http_client=RecoveringHttpClient(recoveries, timeout=timeout, transport=transport),
    )
