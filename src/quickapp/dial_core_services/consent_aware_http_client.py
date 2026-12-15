import logging
from http import HTTPStatus
from typing import Any

import httpx
from aidial_client._constants import DEFAULT_MAX_RETRIES
from aidial_client._http_client import AsyncHTTPClient

from quickapp.common.lifecycle_logging import format_event
from quickapp.common.url_sanitization import sanitize_url
from quickapp.dial_core_services._consent_refusal import consent_required_application
from quickapp.dial_core_services.client_channel_result import ClientChannelResult
from quickapp.dial_core_services.resource_consent_service import ResourceConsentService

logger = logging.getLogger(__name__)


class ConsentAwareHttpClient(httpx.AsyncClient):
    """The ``httpx`` client of the app's ``AsyncDial``: when Core refuses a call because the user
    has not consented, it asks the user and, on ``SUCCESS``, repeats the call once.

    Every outcome other than ``SUCCESS`` returns the original refusal, so callers keep their
    own 403 handling. A subclass rather than a transport wrapper: redirects, cookies and proxy
    mounts stay with the base class.
    """

    def __init__(self, consent: ResourceConsentService, **kwargs: Any):
        super().__init__(**kwargs)
        self.__consent = consent

    async def send(self, request: httpx.Request, **kwargs: Any) -> httpx.Response:
        response = await super().send(request, **kwargs)
        if response.status_code != HTTPStatus.FORBIDDEN:
            return response
        # A small JSON error; reading it leaves the body available to the caller.
        await response.aread()
        application = consent_required_application(response)
        if application is None:
            return response
        logger.info(
            format_event("Resource consent required", application=sanitize_url(application))
        )
        if await self.__consent.ensure(application) != ClientChannelResult.SUCCESS:
            return response
        return await self.__repeat(request, response, application, **kwargs)

    async def __repeat(
        self, request: httpx.Request, refused: httpx.Response, application: str, **kwargs: Any
    ) -> httpx.Response:
        """Send the refused request once more; whatever comes back goes to the caller."""
        try:
            repeated = await super().send(request, **kwargs)
        except httpx.StreamConsumed:
            # A body that can be sent only once (an async iterator): keep the refusal.
            logger.warning(
                "Resource consent granted but the request body cannot be repeated for %s",
                sanitize_url(application),
            )
            return refused
        await refused.aclose()
        logger.info(
            format_event(
                "Resource consent repeat sent",
                application=sanitize_url(application),
                status=repeated.status_code,
            )
        )
        return repeated


def consent_aware_dial_http_client(
    *,
    base_url: str,
    api_key: str | None,
    bearer_token: str | None,
    timeout: httpx.Timeout,
    consent: ResourceConsentService,
) -> AsyncHTTPClient:
    """Build the ``http_client`` of an ``AsyncDial`` that sends through ``ConsentAwareHttpClient``.

    A prebuilt internal client skips ``AsyncHTTPClient``'s own timeout setup, so the same
    ``timeout`` goes to both.
    """
    return AsyncHTTPClient(
        base_url,
        api_key,
        bearer_token,
        DEFAULT_MAX_RETRIES,
        timeout,
        internal_http_client=ConsentAwareHttpClient(consent, timeout=timeout),
    )
