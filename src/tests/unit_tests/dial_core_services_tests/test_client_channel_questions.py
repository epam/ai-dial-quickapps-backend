import asyncio
from unittest.mock import AsyncMock

import pytest

from quickapp.common.background_execution import background_execution
from quickapp.dial_core_services.client_channel_questions import ClientChannelQuestions
from quickapp.dial_core_services.client_channel_result import ClientChannelResult

_CONSENT = ("resource/consent", "applications/bucket/app")
_OTHER = ("resource/consent", "applications/bucket/other")


def _waiting_for(answer: asyncio.Future[ClientChannelResult]) -> AsyncMock:
    async def _wait() -> ClientChannelResult:
        return await answer

    return AsyncMock(side_effect=_wait)


@pytest.mark.asyncio
async def test_concurrent_calls_share_one_question():
    answer: asyncio.Future[ClientChannelResult] = asyncio.get_running_loop().create_future()
    ask = _waiting_for(answer)
    questions = ClientChannelQuestions()

    callers = [asyncio.create_task(questions.ask_once(_CONSENT, ask)) for _ in range(3)]
    await asyncio.sleep(0)
    answer.set_result(ClientChannelResult.SUCCESS)

    assert await asyncio.gather(*callers) == [ClientChannelResult.SUCCESS] * 3
    ask.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "outcome",
    [
        ClientChannelResult.SUCCESS,
        ClientChannelResult.DENIED,
        ClientChannelResult.TIMEOUT,
        ClientChannelResult.ERROR,
        ClientChannelResult.NO_CHANNEL,
    ],
)
async def test_every_outcome_is_remembered_for_the_request(outcome):
    ask = AsyncMock(return_value=outcome)
    questions = ClientChannelQuestions()

    assert await questions.ask_once(_CONSENT, ask) == outcome
    assert await questions.ask_once(_CONSENT, ask) == outcome
    ask.assert_awaited_once()


@pytest.mark.asyncio
async def test_each_key_gets_its_own_question():
    ask = AsyncMock(return_value=ClientChannelResult.SUCCESS)
    questions = ClientChannelQuestions()

    await questions.ask_once(_CONSENT, ask)
    await questions.ask_once(_OTHER, ask)

    assert ask.await_count == 2


@pytest.mark.asyncio
async def test_different_methods_with_the_same_id_are_separate_questions():
    ask = AsyncMock(return_value=ClientChannelResult.DENIED)
    questions = ClientChannelQuestions()

    await questions.ask_once(("toolset/signin", "x"), ask)
    await questions.ask_once(("resource/consent", "x"), ask)

    assert ask.await_count == 2


@pytest.mark.asyncio
async def test_cancelled_first_caller_does_not_cancel_the_question():
    answer: asyncio.Future[ClientChannelResult] = asyncio.get_running_loop().create_future()
    ask = _waiting_for(answer)
    questions = ClientChannelQuestions()

    first = asyncio.create_task(questions.ask_once(_CONSENT, ask))
    second = asyncio.create_task(questions.ask_once(_CONSENT, ask))
    await asyncio.sleep(0)
    first.cancel()
    await asyncio.sleep(0)
    answer.set_result(ClientChannelResult.SUCCESS)

    with pytest.raises(asyncio.CancelledError):
        await first
    assert await second == ClientChannelResult.SUCCESS
    assert await questions.ask_once(_CONSENT, ask) == ClientChannelResult.SUCCESS
    ask.assert_awaited_once()


@pytest.mark.asyncio
async def test_background_run_neither_asks_nor_leaves_an_outcome():
    ask = AsyncMock(return_value=ClientChannelResult.SUCCESS)
    questions = ClientChannelQuestions()

    with background_execution():
        assert await questions.ask_once(_CONSENT, ask) == ClientChannelResult.NO_CHANNEL
    ask.assert_not_called()

    assert await questions.ask_once(_CONSENT, ask) == ClientChannelResult.SUCCESS
    ask.assert_awaited_once()
