import logging
from http import HTTPStatus

import httpx
from injector import inject

from quickapp.common.lifecycle_logging import format_event
from quickapp.common.url_sanitization import sanitize_url
from quickapp.dial_core_services._consent_refusal import consent_required_application
from quickapp.dial_core_services.client_channel_questions import ClientChannelQuestions
from quickapp.dial_core_services.client_channel_result import ClientChannelResult
from quickapp.dial_core_services.client_channel_service import ClientChannelService
from quickapp.dial_core_services.response_recovery import RecoveryDecision, ResponseRecovery

logger = logging.getLogger(__name__)

_RESOURCE_CONSENT = "resource/consent"


@inject
class ResourceConsentRecovery(ResponseRecovery):
    """``403 resource_consent_required``: ask the user to let the application Core names access
    their data, and repeat the call when they allow it."""

    statuses = frozenset({HTTPStatus.FORBIDDEN})

    def __init__(self, questions: ClientChannelQuestions, client_channel: ClientChannelService):
        self.__questions = questions
        self.__client_channel = client_channel

    async def recover(self, response: httpx.Response) -> RecoveryDecision:
        application = consent_required_application(response)
        if application is None:
            return RecoveryDecision.NOT_MINE
        logger.info(
            format_event("Resource consent required", application=sanitize_url(application))
        )
        result = await self.__questions.ask_once(
            (_RESOURCE_CONSENT, application), lambda: self.__ask(application)
        )
        return (
            RecoveryDecision.REPEAT
            if result is ClientChannelResult.SUCCESS
            else RecoveryDecision.GIVE_UP
        )

    async def __ask(self, application: str) -> ClientChannelResult:
        results = await self.__client_channel.ask(
            _RESOURCE_CONSENT, {application: {"application": application}}
        )
        return results[application]
