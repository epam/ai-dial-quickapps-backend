from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest

from quickapp.dial_core_services._resource_consent_recovery import ResourceConsentRecovery
from quickapp.dial_core_services.client_channel_questions import ClientChannelQuestions
from quickapp.dial_core_services.client_channel_result import ClientChannelResult
from quickapp.dial_core_services.client_channel_service import ClientChannelService
from quickapp.dial_core_services.response_recovery import RecoveryDecision

_APP = "applications/bucket/app"


def _consent_refusal() -> httpx.Response:
    return httpx.Response(
        403,
        json={
            "error": {
                "message": "Consent required",
                "code": "resource_consent_required",
                "applications": [_APP],
            }
        },
    )


def _client_channel(outcome: ClientChannelResult) -> MagicMock:
    client_channel = MagicMock(spec=ClientChannelService)
    client_channel.ask = AsyncMock(
        side_effect=lambda _method, params_by_key: {key: outcome for key in params_by_key}
    )
    return client_channel


def _recovery(client_channel: MagicMock) -> ResourceConsentRecovery:
    return ResourceConsentRecovery(ClientChannelQuestions(), client_channel)


def test_looks_only_at_403():
    assert ResourceConsentRecovery.statuses == frozenset({403})


@pytest.mark.asyncio
async def test_plain_403_is_not_mine():
    client_channel = _client_channel(ClientChannelResult.SUCCESS)

    decision = await _recovery(client_channel).recover(
        httpx.Response(403, json={"error": {"message": "Forbidden"}})
    )

    assert decision is RecoveryDecision.NOT_MINE
    client_channel.ask.assert_not_called()


@pytest.mark.asyncio
async def test_asks_the_consent_question_for_the_application_core_names():
    client_channel = _client_channel(ClientChannelResult.SUCCESS)

    await _recovery(client_channel).recover(_consent_refusal())

    client_channel.ask.assert_awaited_once_with("resource/consent", {_APP: {"application": _APP}})


@pytest.mark.asyncio
async def test_asks_through_ask_once_with_the_method_and_application_as_key():
    questions = MagicMock(spec=ClientChannelQuestions)
    questions.ask_once = AsyncMock(return_value=ClientChannelResult.SUCCESS)
    recovery = ResourceConsentRecovery(questions, _client_channel(ClientChannelResult.SUCCESS))

    await recovery.recover(_consent_refusal())

    assert questions.ask_once.await_args.args[0] == ("resource/consent", _APP)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "outcome, decision",
    [
        (ClientChannelResult.SUCCESS, RecoveryDecision.REPEAT),
        (ClientChannelResult.DENIED, RecoveryDecision.GIVE_UP),
        (ClientChannelResult.TIMEOUT, RecoveryDecision.GIVE_UP),
        (ClientChannelResult.ERROR, RecoveryDecision.GIVE_UP),
        (ClientChannelResult.NO_CHANNEL, RecoveryDecision.GIVE_UP),
    ],
)
async def test_maps_the_outcome_to_a_decision(outcome, decision):
    assert await _recovery(_client_channel(outcome)).recover(_consent_refusal()) is decision


@pytest.mark.asyncio
async def test_refusal_is_not_asked_again_in_the_same_request():
    client_channel = _client_channel(ClientChannelResult.DENIED)
    recovery = _recovery(client_channel)

    await recovery.recover(_consent_refusal())
    await recovery.recover(_consent_refusal())

    client_channel.ask.assert_awaited_once()
