from aidial_sdk.chat_completion import CustomContent, Message, Role

from quickapp.core.agent._context_usage_state_stripper import _ContextUsageStateStripper
from quickapp.core.agent.models import STATE_KEY_CONTEXT_USAGE
from quickapp.core.agent.models import STATE_KEY_ORCHESTRATOR as ORCH

_USAGE = {"prompt_tokens": 1, "completion_tokens": 2}


def _transform(message: Message) -> Message:
    return _ContextUsageStateStripper().transform([message])[0]


def test_strips_context_usage_and_keeps_other_state() -> None:
    message = Message(
        role=Role.ASSISTANT,
        content="ok",
        custom_content=CustomContent(
            state={STATE_KEY_CONTEXT_USAGE: _USAGE, ORCH: {"claude_message_content": "x"}}
        ),
    )

    result = _transform(message)

    assert result.custom_content is not None
    assert result.custom_content.state == {ORCH: {"claude_message_content": "x"}}


def test_history_message_keeps_no_empty_state_when_only_usage_was_present() -> None:
    message = Message(
        role=Role.ASSISTANT,
        content="ok",
        custom_content=CustomContent(state={STATE_KEY_CONTEXT_USAGE: _USAGE}),
    )

    assert _transform(message).custom_content is None


def test_canonical_message_is_not_mutated() -> None:
    message = Message(
        role=Role.ASSISTANT,
        content="ok",
        custom_content=CustomContent(state={STATE_KEY_CONTEXT_USAGE: _USAGE}),
    )

    _transform(message)

    assert message.custom_content is not None
    assert message.custom_content.state == {STATE_KEY_CONTEXT_USAGE: _USAGE}
